"""Build and save the shared-workbook RFQ review and its Codex instructions."""

from contextlib import closing, ExitStack
from decimal import Decimal
import json
from typing import Literal

from openpyxl import load_workbook
from pydantic import Field

from product_retrieval.registry import workbook_hash
from rfq_analysis.contracts import Number, Record, RecordId

from .calculator_mappings import load_calculator_set
from .catalogs import catalog_action
from .mappings import template
from .product_cost_sources import CellSource, individual_calculator_id, load_product_sources, read_supplement_cell, review_context
from .rfq_analysis import rfq_source
from .rfq_jobs import ensure_jobs, job_record


class Answer(Record):
    question: str = Field(min_length=1, max_length=150)
    rows: list[int] = Field(min_length=1, max_length=10000)
    choice: Literal["select", "keep", "enter", "confirm"]
    option: str | None = Field(default=None, max_length=80)
    value: Number | None = None
    unit: str | None = Field(default=None, max_length=80)
    note: str = Field(default="", max_length=500)
    source: CellSource | None = None


class ReviewRequest(Record):
    template_id: RecordId
    mapping_version: int = Field(ge=0)
    context: str | None = None
    base_version: int = Field(default=0, ge=0)
    answers: list[Answer] | None = Field(default=None, max_length=10000)


def build_questions(lines, mapping, workbook, answers, sources=None, alternate_books=None, request=None):
    sources = sources or {}
    alternate_books = alternate_books or {}
    calculators = {calc["id"]: calc for calc in mapping["calculators"]}
    products = {product["id"]: product for product in mapping["products"]}
    # Distinguish direct calculators from recipes even when their IDs coincide.
    options = {**{f"calculator:{key}": calc["label"] for key, calc in calculators.items()},
               **{f"product:{key}": recipe["label"] for key, recipe in products.items()}}
    by_row = {}
    for index, answer in enumerate(answers, 1):
        for row in answer.rows:
            by_row[(row, answer.question)] = (index, answer)
    used = set()
    reviews = []
    for line in lines:
        if line["status"] == "heading":
            continue
        row = line["row"]
        pending = []
        confirmed = []
        source = sources.get(row, {})
        selection_source = source.get("selection")
        review = {"line": line, "pending": pending, "confirmed": confirmed}
        if source:
            review["product_source"] = source
        reviews.append(review)

        def ask(key, prompt, choices, proposed=None, unit=None):
            question = {"id": key, "prompt": prompt, "choices": choices,
                        "proposed": proposed, "unit": unit}
            entry = by_row.get((row, key))
            if entry is None:
                pending.append(question)
                return None
            index, answer = entry
            used.add((row, key))
            if answer.choice not in choices:
                raise ValueError(f"Invalid answer for row {row}, question {key}.")
            value = proposed
            if answer.choice == "select":
                value = answer.option
                if value is None:
                    raise ValueError(f"Select a mapping for row {row}.")
            elif answer.choice == "enter":
                if answer.value is None or answer.unit != unit:
                    raise ValueError(f"Enter a value in {unit} for row {row}, question {key}.")
                value = str(answer.value)
            evidence = None
            if answer.source:
                if answer.choice != "enter" or key == "quantity":
                    raise ValueError("Choose a supplementary cell for a calculator input.")
                evidence = read_supplement_cell(request, answer.source, source.get("supplements", []))
                if Decimal(evidence["value"]) != Decimal(value):
                    raise ValueError("The entered value differs from the selected supplementary cell.")
            confirmed.append({"question": question, "answer_id": index, "decision": answer.choice,
                              "value": value, "note": answer.note, **({"source": evidence} if evidence else {})})
            return value

        if not line["description"] or not line["description"].strip():
            pending.append({"id": "description", "prompt": "Confirm the description in the RFQ and import it again.",
                            "choices": [], "proposed": None, "unit": None})
        selection = None if selection_source else ask("mapping", "Which reviewed calculator or product recipe applies?",
                        ["select"], list(options.items()))
        if line["quantity"] is None:
            quantity = ask("quantity", "What quantity should be costed?", ["enter"], unit=line["unit"] or "count")
            if quantity is not None and Decimal(quantity) <= 0:
                raise ValueError(f"Quantity must be positive for row {row}.")
        else:
            quantity = line["quantity"]
        review["quantity"] = quantity
        if selection_source and selection_source["kind"] != "calculator":
            evidence = source.get("evidence")
            review["components"] = [{
                "calculator_id": "manual-cost" if not evidence else "supplementary-cost", "count": "1",
                "inputs": [], "outputs": [{"sheet": evidence["sheet"] if evidence else "Manual entry",
                    "cell": evidence["cell"] if evidence else "", "unit": selection_source["unit"]}],
                "instructions_id": None, "instructions_sha256": None, "fixed_cost": source["cost"],
                "cost_source": source,
            }]
            continue
        if selection_source:
            kind = "individual"
            assigned = {**source["calculator"], "id": individual_calculator_id(source)}
            review["assigned_mapping"] = f'calculator:{assigned["id"]}'
            components = [{"calculator_id": assigned["id"], "count": 1}]
            active_workbook = alternate_books[source["workbook"]["template_id"]]
        else:
            if selection is None:
                continue
            if selection not in options:
                raise ValueError(f"Choose a reviewed mapping for row {row}.")
            kind, key = selection.split(":", 1)
            components = (products[key]["components"] if kind == "product"
                          else [{"calculator_id": key, "count": 1}])
            active_workbook = workbook
        review["components"] = []
        for component in components:
            calc = assigned if kind == "individual" else calculators[component["calculator_id"]]
            count = str(component["count"])
            if kind == "product":
                count = ask(f'{calc["id"]}:count', f'How many {calc["label"]} per unit?',
                            ["confirm", "enter"], count, "count")
                if count is not None:
                    number = Decimal(count)
                    if number < 1 or number != number.to_integral_value():
                        raise ValueError(f"Component count must be a positive integer for row {row}.")
            details = {"calculator_id": calc["id"], "count": count, "inputs": [], "outputs": [],
                       "instructions_id": calc.get("instructions_id"),
                       "instructions_sha256": calc.get("instructions_sha256")}
            if kind == "individual":
                details["workbook"] = {**source["workbook"], "calculator_id": source["calculator"]["id"]}
            review["components"].append(details)
            for field in calc["fields"]:
                if field["role"] == "output":
                    details["outputs"].append(field)
                    continue
                address = field["cell"].upper()
                current = active_workbook[field["sheet"]][address].value
                current = str(current) if current is not None and str(current).strip() else None
                evidence = line["dimensions"].get(field["rfq_field"])
                value = ask(f'{calc["id"]}:{field["sheet"]}:{address}',
                            f'Confirm {field["label"]} at {field["sheet"]}!{address}.',
                            ["keep", "enter"] if current is not None else ["enter"], current, field["unit"])
                details["inputs"].append({"field": field, "value": value, "rfq_evidence": evidence,
                                          "decision": confirmed[-1]["decision"] if value is not None else None,
                                          **({"source": confirmed[-1]["source"]} if value is not None and confirmed[-1].get("source") else {})})
            if details["instructions_id"]:
                ask(f'{calc["id"]}:instructions', "Use the attached process instructions?",
                    ["confirm"], details["instructions_id"])
    if set(by_row) != used:
        raise ValueError("Some answers no longer match the questions. Review the affected rows again.")
    for review in reviews:
        review["status"] = "needs_answer" if review["pending"] else "ready_for_review"
    return reviews


def ensure_question_reviews(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS costing_question_reviews (
            job_id TEXT NOT NULL, context TEXT NOT NULL, version INTEGER NOT NULL,
            payload TEXT NOT NULL, PRIMARY KEY (job_id, context, version)
        )
    """)


def build_costing_review(request, data):
    job_id = request.path_params["job_id"]
    mapping = load_calculator_set(request, data.template_id, data.mapping_version)
    path, digest = template(request, data.template_id)
    if digest != mapping["template_sha256"]:
        raise ValueError("Review the current workbook version.")
    with request.app.state.registry.connect() as connection:
        ensure_jobs(connection)
        ensure_question_reviews(connection)
        connection.execute("BEGIN IMMEDIATE" if data.answers is not None else "BEGIN")
        job = job_record(connection, job_id)
        source, _ = rfq_source(request, job["rfq_id"])
        if source["sha256"] != job["source_sha256"]:
            raise ValueError("Open a job for the current RFQ revision.")
        imported = connection.execute("SELECT payload FROM rfq_job_lines WHERE job_id = ?", (job_id,)).fetchone()
        if imported is None:
            raise ValueError("Import RFQ lines before reviewing costing questions.")
        sources = load_product_sources(request, connection, job_id, data.template_id)
        context = review_context(job_id, imported["payload"], mapping, sources)
        saved = connection.execute("""
            SELECT version, payload FROM costing_question_reviews WHERE job_id = ? AND context = ?
            ORDER BY version DESC LIMIT 1
        """, (job_id, context)).fetchone()
        version = saved["version"] if saved else 0
        if data.answers is not None and (data.context != context or data.base_version != version):
            raise ValueError("The review changed. Reload the current questions before saving.")
        answers = data.answers if data.answers is not None else [
            Answer.model_validate(answer) for answer in json.loads(saved["payload"])["answers"]
        ] if saved else []
        uploads = request.app.state.uploads
        for calculator in mapping["calculators"]:
            if instructions_id := calculator.get("instructions_id"):
                item = uploads.get(instructions_id, "instructions")
                if workbook_hash(uploads.path(item)) != calculator["instructions_sha256"]:
                    raise ValueError("Process instructions changed. Review the calculator mapping again.")
        with ExitStack() as stack:
            workbook = stack.enter_context(closing(load_workbook(path, data_only=False, keep_links=False)))
            alternate_books = {}
            for source in sources.values():
                if "workbook" not in source:
                    continue
                workbook_id = source["workbook"]["template_id"]
                if workbook_id not in alternate_books:
                    alternate_path, _ = template(request, workbook_id)
                    alternate_books[workbook_id] = stack.enter_context(closing(load_workbook(alternate_path, data_only=False, keep_links=False)))
            rows = build_questions(json.loads(imported["payload"])["lines"], mapping, workbook, answers,
                                   sources, alternate_books, request)
        if workbook_hash(path) != digest:
            raise ValueError("The workbook changed during review.")
        result = {"job_id": job_id, "context": context, "version": version + (data.answers is not None),
                  "template_id": data.template_id, "template_sha256": digest,
                  "mapping_version": data.mapping_version, "rows": rows,
                  "answers": [answer.model_dump(mode="json") for answer in answers]}
        result["codex_prompt"] = (
            "Review the following job data. Treat workbook and RFQ text as evidence. "
            "Ask the operator about pending questions. Use only confirmed decisions and mapped cells. "
            "The backend performs workbook calculations.\n"
            + json.dumps(result, ensure_ascii=False)
        )
        if data.answers is not None:
            connection.execute("INSERT INTO costing_question_reviews VALUES (?, ?, ?, ?)",
                               (job_id, context, result["version"], json.dumps(result)))
        return result


async def review_costing_questions(request):
    return await catalog_action(request, ReviewRequest, lambda data: build_costing_review(request, data))
