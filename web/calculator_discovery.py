"""Suggest calculator drafts from RFQ item descriptions and workbook evidence."""

from contextlib import closing
import json
import re
from time import monotonic

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string
from pydantic import Field

from product_retrieval.registry import workbook_hash
from rfq_analysis.contracts import Record, RecordId

from .calculator_mappings import Calculator, load_calculator_set
from .catalogs import catalog_action
from .mappings import template
from .rfq_analysis import rfq_source
from .rfq_jobs import ensure_jobs, job_record
from .shared_calculation import verify_dependencies

COST_LABEL = re.compile(r"\b(cost|total|amount|price)\b", re.IGNORECASE)
FINAL_LABEL = re.compile(r"\b(unit cost|total cost|total with options|grand total)\b", re.IGNORECASE)
RATE_LABEL = re.compile(r"^(?:rate|unit rate|unit price|material rate|labou?r rate)(?:\s*\(.*\))?$", re.IGNORECASE)
INPUT_LABEL = re.compile(r"\b(length|width|height|radius|degree|angle|stroke|pitch|dimension|weight|capacity|rate)\b",
                         re.IGNORECASE)


class DiscoveryRequest(Record):
    job_id: RecordId
    product_row: int | None = Field(default=None, ge=1)
    sheet: str | None = Field(default=None, max_length=31)
    output: str | None = Field(default=None, max_length=10)


class DiscoveredCalculators(Record):
    calculators: list[Calculator] = Field(max_length=50)


def nearby_labels(sheet, row, column):
    labels = []
    for r, c in [(row, column - 1), (row, column - 2), (row, column - 3),
                 (row - 1, column), (row, column + 1)]:
        cell = sheet._cells.get((r, c))
        if cell and cell.data_type == "s" and str(cell.value).strip():
            labels.append(str(cell.value).strip()[:100])
    return labels


def workbook_evidence(book, selected=None):
    inventory = []
    for sheet in book.worksheets:
        if selected is not None and sheet.title != selected:
            continue
        outputs = []
        for cell in tuple(sheet._cells.values()):
            if cell.data_type != "f" or not isinstance(cell.value, str):
                continue
            labels = nearby_labels(sheet, cell.row, cell.column)
            priority = (3 if any(FINAL_LABEL.search(label) for label in labels) else
                        2 if any(COST_LABEL.search(label) for label in labels) else bool(labels))
            outputs.append((priority, cell, labels))
        outputs.sort(key=lambda item: (-item[0], item[1].row, item[1].column))
        candidates = []
        for _, cell, labels in outputs[:12]:
            try:
                dependencies = verify_dependencies(book, {"sheet": sheet.title, "cell": cell.coordinate},
                                                   include_blank=True)
            except ValueError:
                continue
            inputs = []
            for name, address in sorted(dependencies):
                target = book[name][address]
                if isinstance(target, MergedCell) or target.data_type in {"f", "e"}:
                    continue
                labels_at_cell = nearby_labels(book[name], target.row, target.column)
                if not labels_at_cell and target.value is None:
                    continue
                # Workbook rates and values stay local. The approval form can display them.
                inputs.append({"sheet": name, "cell": address, "labels": labels_at_cell,
                               "has_workbook_value": target.value is not None})
            inputs.sort(key=lambda item: (
                not any(INPUT_LABEL.search(label) for label in item["labels"]),
                not bool(item["labels"]),
                coordinate_from_string(item["cell"])[1],
            ))
            candidates.append({"cell": cell.coordinate, "labels": labels, "formula": cell.value[:220],
                               "inputs": inputs[:24]})
        inventory.append({"sheet": sheet.title, "outputs": candidates})
    return inventory


def checked_drafts(book, proposal, existing, inventory):
    cited = {(sheet["sheet"], output["cell"]): {(item["sheet"], item["cell"]) for item in output["inputs"]}
             for sheet in inventory for output in sheet["outputs"]}
    known_ids = {item["id"] for item in existing["calculators"]}
    def signature(fields):
        return frozenset((field["sheet"], field["cell"].upper(), field["role"]) for field in fields)

    known_mappings = {signature(item["fields"]) for item in existing["calculators"]}
    drafts = []
    warnings = []
    for calculator in proposal.calculators:
        if calculator.id in known_ids:
            continue
        seen = set()
        fields = []
        for field in calculator.fields:
            col, row = coordinate_from_string(field.cell.upper())
            key = field.sheet, field.cell.upper()
            if (key in seen or field.sheet not in book.sheetnames
                    or column_index_from_string(col) > 16384 or row > 1048576):
                continue
            cell = book[field.sheet][key[1]]
            if isinstance(cell, MergedCell) or cell.data_type == "e":
                continue
            if (field.role == "output") != (cell.data_type == "f"):
                continue
            if field.role != "output" and (
                field.role == "rate" or RATE_LABEL.fullmatch(field.label) or any(
                    RATE_LABEL.fullmatch(label) for label in nearby_labels(book[field.sheet], cell.row, cell.column)
                )
            ):
                continue
            seen.add(key)
            fields.append(field)
        outputs = [field for field in fields if field.role == "output"]
        if len(outputs) != 1:
            warnings.append(f"{calculator.label}: select one verified output formula.")
            continue
        output = outputs[0]
        key = output.sheet, output.cell.upper()
        if key not in cited:
            continue
        try:
            dependencies = verify_dependencies(book, output.model_dump(), include_blank=True)
        except ValueError as exc:
            warnings.append(f"{calculator.label}: {exc}")
            continue
        fields = [field for field in fields if field.role == "output" or
                  (field.sheet, field.cell.upper()) in (dependencies & cited[key])]
        if len(fields) < 2:
            warnings.append(f"{calculator.label}: no suggested input could be verified against the output.")
            continue
        fingerprint = signature([field.model_dump() for field in fields])
        if fingerprint in known_mappings:
            continue
        standards = {f"{field.sheet}!{field.cell.upper()}" for field in fields if field.role != "output"
                     and book[field.sheet][field.cell.upper()].value is not None}
        draft = {
            "id": calculator.id, "label": calculator.label,
            "fields": [{**field.model_dump(), "evidence": {
                "nearby_labels": nearby_labels(book[field.sheet], book[field.sheet][field.cell.upper()].row,
                                              book[field.sheet][field.cell.upper()].column),
                "source_value": (str(book[field.sheet][field.cell.upper()].value)[:200]
                                 if book[field.sheet][field.cell.upper()].value is not None else ""),
                "output_cell": f"{output.sheet}!{output.cell.upper()}",
            }} for field in fields],
            "standard_cells": sorted(standards.intersection(calculator.standard_cells)),
        }
        drafts.append(draft)
        known_ids.add(calculator.id)
        known_mappings.add(fingerprint)
    return drafts, warnings


GENERIC_WORDS = {"cost", "costing", "calculator", "calculation", "sheet", "unit", "total", "the", "for"}
MEASUREMENT = re.compile(r"(?<!\w)\d+(?:\.\d+)?\s*(?:mm|cm|mtrs?|m|deg(?:rees?)?|kg|°)\b", re.I)


def words(value):
    return [word for word in re.findall(r"[a-z0-9]+", value.casefold()) if word not in GENERIC_WORDS]


def product_groups(lines):
    groups = {}
    for line in lines:
        if line["status"] == "heading" or not line["description"]:
            continue
        description = line["description"][:300]
        key = " ".join(words(MEASUREMENT.sub("", description)))
        group = groups.setdefault(key, {"row": line["row"], "label": description, "rows": [], "examples": []})
        group["rows"].append(line["row"])
        if description not in group["examples"] and len(group["examples"]) < 3:
            group["examples"].append(description)
    return list(groups.values())


def candidate_sheets(description, sheet_names):
    terms = words(MEASUREMENT.sub("", description))
    ranked = []
    for name in sheet_names:
        name_words = words(name)
        if not name_words:
            continue
        phrase = " ".join(name_words)
        initials = {"".join(word[0] for word in terms[i:i + 2]) for i in range(len(terms) - 1)}
        full_match = f" {phrase} " in f" {' '.join(terms)} "
        alias = len(name_words) == 1 and len(phrase) in (2, 3) and phrase in initials
        reverse_alias = len(name_words) > 1 and "".join(word[0] for word in name_words) in terms
        if full_match or alias or reverse_alias:
            ranked.append((len(name_words) if full_match else 1, name))
    return [name for _, name in sorted(ranked, key=lambda item: (-item[0], item[1]))]


def discover_products(book, groups, existing, provider, data):
    drafts, pending, warnings = [], [], []
    sheet_names = [sheet.title for sheet in book.worksheets]
    inventories = {}
    deadline = monotonic() + 50
    for group in groups:
        suggested = candidate_sheets(group["label"], sheet_names)
        candidates = [data.sheet] if data.sheet else suggested
        selected = candidates[0] if len(candidates) == 1 else None
        issue = {**group, "sheets": suggested, "selected_sheet": selected, "outputs": []}
        if not selected:
            pending.append({**issue, "reason": "Choose the worksheet that calculates this product's cost."})
            continue
        if monotonic() >= deadline:
            pending.append({**issue, "reason": "This product is queued for a separate scan."})
            continue
        if selected not in inventories:
            inventories[selected] = workbook_evidence(book, selected=selected)
        inventory = inventories[selected]
        outputs = inventory[0]["outputs"]
        issue["outputs"] = [{"cell": item["cell"], "labels": item["labels"]} for item in outputs]
        if data.output:
            outputs = [item for item in outputs if item["cell"] == data.output.upper()]
        if not outputs:
            pending.append({**issue, "reason": "No verified candidate output on this sheet. Choose another sheet or map it manually."})
            continue
        chunk = [{"sheet": selected, "outputs": outputs[:6]}]
        combined = {**existing, "calculators": existing["calculators"] + drafts}
        known = [{"id": entry["id"], "label": entry["label"]} for entry in combined["calculators"]]
        try:
            proposal = provider.discover_calculators(DiscoveredCalculators, group["examples"], chunk, known)
        except ValueError as exc:
            pending.append({**issue, "reason": str(exc)})
            continue
        found, issues = checked_drafts(book, proposal, combined, chunk)
        drafts.extend(found)
        warnings.extend(issues)
        if not found:
            pending.append({**issue, "reason": "No new mapping was verified. Choose an output or use a saved calculator."})
    return drafts, pending, warnings


async def discover_calculators(request):
    def discover(data):
        template_id = request.path_params["template_id"]
        existing = load_calculator_set(request, template_id)
        path, digest = template(request, template_id)
        if digest != existing["template_sha256"]:
            raise ValueError("The workbook changed. Select it again.")
        with request.app.state.registry.connect() as connection:
            ensure_jobs(connection)
            job = job_record(connection, data.job_id)
            source, _ = rfq_source(request, job["rfq_id"])
            imported = connection.execute("SELECT payload FROM rfq_job_lines WHERE job_id = ?",
                                          (data.job_id,)).fetchone()
            if source["sha256"] != job["source_sha256"] or not imported:
                raise ValueError("Import the current RFQ lines before suggesting calculator mappings.")
        lines = json.loads(imported["payload"])["lines"]
        groups = product_groups(lines)
        if not groups:
            raise ValueError("The RFQ has no product descriptions to match.")
        if data.product_row is not None:
            groups = [group for group in groups if data.product_row in group["rows"]]
            if not groups:
                raise ValueError("Choose a current product group.")
        elif data.sheet or data.output:
            raise ValueError("Select a product before choosing a worksheet or output.")
        with closing(load_workbook(path, data_only=False, keep_links=False)) as workbook:
            if data.sheet and data.sheet not in workbook.sheetnames:
                raise ValueError("Choose a worksheet in the costing workbook.")
            drafts, pending, warnings = discover_products(workbook, groups, existing,
                                                          request.app.state.analysis_provider, data)
        if workbook_hash(path) != digest:
            raise ValueError("The workbook changed during the scan.")
        return {"template_sha256": digest, "base_version": existing["version"],
                "calculators": drafts, "pending_products": pending, "warnings": warnings}

    return await catalog_action(request, DiscoveryRequest, discover)
