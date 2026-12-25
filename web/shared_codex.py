"""Turn Codex extraction proposals into evidence-backed questionnaire drafts."""

from contextlib import closing
from decimal import Decimal
import json
import re

from openpyxl import load_workbook
from pydantic import Field

from product_retrieval.registry import workbook_hash

from rfq_analysis.contracts import Record, exact_conversion

from .calculator_mappings import load_calculator_set
from .catalogs import catalog_action
from .costing_questions import Answer, ReviewRequest, build_costing_review
from .mappings import template
from .product_cost_sources import individual_calculator_id


class ExtractedInput(Record):
    question: str = Field(max_length=150)
    quote: str = Field(min_length=1, max_length=100)


class ExtractedRow(Record):
    row: int = Field(ge=1)
    mapping: str | None = Field(max_length=80)
    inputs: list[ExtractedInput] = Field(max_length=40)
    use_standard_inputs: list[str] = Field(default_factory=list, max_length=100)
    use_standard_counts: bool = False


class SharedExtraction(Record):
    rows: list[ExtractedRow] = Field(max_length=20)


UNIT_ALIASES = {
    "mtr": "m", "mtrs": "m", "metre": "m", "metres": "m", "meter": "m", "meters": "m",
    "deg": "degrees", "degree": "degrees", "°": "degrees",
}
NUMBER_WITH_UNIT = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*([A-Za-z°][A-Za-z°/]*)(?:\.)?")


def sourced_value(quote, unit, evidence):
    match = NUMBER_WITH_UNIT.fullmatch(quote)
    if not match or not any(re.search(r"(?<![\w.])" + re.escape(quote) + r"(?![\w.])", value)
                            for value in evidence):
        return None
    # Reject numbers inside ranges, such as the upper end of "0-90 deg".
    if any(re.search(r"\d\s*[-–—]\s*" + re.escape(quote) + r"(?![\w.])", value) for value in evidence):
        return None
    supplied = match[2].casefold()
    target = unit.casefold()
    return exact_conversion(Decimal(match[1]), UNIT_ALIASES.get(supplied, supplied),
                            UNIT_ALIASES.get(target, target))


def input_targets(calculators, ids):
    return {f'{key}:{field["sheet"]}:{field["cell"].upper()}': field
            for key in ids for field in calculators[key]["fields"] if field["role"] == "input"}


def standard_targets(calculators, ids):
    return {f'{key}:{field["sheet"]}:{field["cell"].upper()}': field
            for key in ids for field in calculators[key]["fields"] if field["role"] != "output"
            and f'{field["sheet"]}!{field["cell"].upper()}' in calculators[key].get("standard_cells", [])}


def propose_answers(snapshot, mapping, provider, workbook=None):
    calculators = {item["id"]: item for item in mapping["calculators"]}
    choices = {f"calculator:{key}": (item["label"], [key]) for key, item in calculators.items()}
    choices.update({f'product:{item["id"]}': (item["label"], [part["calculator_id"] for part in item["components"]])
                    for item in mapping["products"]})
    primary_choices = set(choices)
    for item in snapshot["rows"]:
        source = item.get("product_source", {})
        if source.get("calculator"):
            key = individual_calculator_id(source)
            calculator = {**source["calculator"], "id": key}
            calculators[key] = calculator
            choices[f"calculator:{key}"] = (calculator["label"], [key])
    standard_counts = {f'product:{item["id"]}' for item in mapping["products"] if item.get("standard_counts")}
    descriptions = [
        {"mapping": key, "label": label, "inputs": [
            {"question": question, "label": field["label"], "unit": field["unit"]}
            for question, field in input_targets(calculators, ids).items()
        ], "standard_inputs": [{"question": question, "label": field["label"]}
                               for question, field in standard_targets(calculators, ids).items()],
            "standard_component_counts": key in standard_counts}
        for key, (label, ids) in choices.items()
    ]
    groups = {}
    for item in snapshot["rows"]:
        if not item["pending"] or (item.get("product_source", {}).get("selection") and not item.get("assigned_mapping")):
            continue
        line = item["line"]
        if not line["description"]:
            continue
        selected = item.get("assigned_mapping") or next((entry["value"] for entry in item["confirmed"] if entry["question"]["id"] == "mapping"), None)
        key = json.dumps([line["description"], line["dimensions"], selected], sort_keys=True)
        groups.setdefault(key, []).append(item)
    representatives = {items[0]["line"]["row"]: (key, items) for key, items in groups.items()}
    batches = list(representatives.values())
    proposed = []
    for start in range(0, len(batches), 20):
        batch = batches[start:start + 20]
        excerpts = [{
            "row": items[0]["line"]["row"], "description": items[0]["line"]["description"],
            "dimensions": items[0]["line"]["dimensions"],
            "confirmed_mapping": json.loads(key)[2],
        } for key, items in batch]
        response = provider.propose_shared_rows(SharedExtraction, excerpts, descriptions)
        seen = set()
        allowed_rows = {entry["row"] for entry in excerpts}
        if any(row.row not in allowed_rows for row in response.rows):
            raise ValueError("Codex returned an unknown RFQ row. Retry extraction.")
        for row in response.rows:
            if row.row in seen:
                raise ValueError("Codex returned a duplicate RFQ row. Retry extraction.")
            seen.add(row.row)
            key, items = representatives[row.row]
            description, dimensions, selected = json.loads(key)
            option = selected or row.mapping
            if option not in choices or (selected is None and option not in primary_choices) or selected and row.mapping not in {None, selected}:
                continue
            rows = [item["line"]["row"] for item in items]
            if selected is None:
                proposed.append(Answer(question="mapping", rows=rows, choice="select", option=option,
                                       note="Codex proposal based on the RFQ description."))
            fields = input_targets(calculators, choices[option][1])
            candidates = {}
            for entry in row.inputs:
                candidates.setdefault(entry.question, set()).add(entry.quote)
            for question, quotes in candidates.items():
                if question not in fields or len(quotes) != 1:
                    continue
                quote = next(iter(quotes))
                unit = fields[question]["unit"]
                value = sourced_value(quote, unit, [description, *(str(v) for v in dimensions.values() if v is not None)])
                affected = [item["line"]["row"] for item in items if not any(
                    answer["question"]["id"] == question for answer in item["confirmed"])]
                if affected and value is not None:
                    proposed.append(Answer(question=question, rows=affected, choice="enter", value=value,
                                           unit=unit, note=f"Codex RFQ citation: {quote}"))
            standards = standard_targets(calculators, choices[option][1])
            for question in sorted(set(row.use_standard_inputs) & standards.keys() - candidates.keys()):
                field = standards[question]
                if items[0].get("assigned_mapping"):
                    value = next((entry["proposed"] for entry in items[0]["pending"] if entry["id"] == question), None)
                elif workbook is not None:
                    value = workbook[field["sheet"]][field["cell"].upper()].value
                else:
                    continue
                affected = [item["line"]["row"] for item in items if not any(
                    answer["question"]["id"] == question for answer in item["confirmed"])]
                if affected and value is not None and str(value).strip():
                    proposed.append(Answer(question=question, rows=affected, choice="keep",
                                           note="Saved standard workbook value."))
            if row.use_standard_counts and option in standard_counts:
                for calculator_id in choices[option][1]:
                    question = f"{calculator_id}:count"
                    affected = [item["line"]["row"] for item in items if not any(
                        answer["question"]["id"] == question for answer in item["confirmed"])]
                    if affected:
                        proposed.append(Answer(question=question, rows=affected, choice="confirm",
                                               note="Saved standard component count."))

    return proposed


async def extract_shared_costing(request):
    def extract(data):
        if data.answers is not None:
            raise ValueError("Save operator answers separately from Codex extraction.")
        snapshot = build_costing_review(request, data)
        mapping = load_calculator_set(request, data.template_id, data.mapping_version)
        path, digest = template(request, data.template_id)
        if digest != snapshot["template_sha256"]:
            raise ValueError("Review the current workbook before filling answers.")
        with closing(load_workbook(path, read_only=True, keep_links=False)) as workbook:
            answers = propose_answers(snapshot, mapping, request.app.state.analysis_provider, workbook)
        if workbook_hash(path) != digest:
            raise ValueError("The workbook changed while preparing suggestions.")
        return {"context": snapshot["context"], "base_version": snapshot["version"],
                "suggestions": [answer.model_dump(mode="json") for answer in answers]}

    return await catalog_action(request, ReviewRequest, extract)
