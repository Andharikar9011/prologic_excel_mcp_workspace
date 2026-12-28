"""Run approved shared-workbook configurations and retain their results."""

from contextlib import closing
from decimal import Decimal
from hashlib import sha256
import json
import math
from time import time
from uuid import uuid4

from openpyxl import load_workbook
from openpyxl.formula import Tokenizer
from openpyxl.formula.tokenizer import TokenizerError
from pydantic import Field

from excel import workbook_engine
from excel.approved_inputs import numeric, set_value
from product_retrieval.registry import workbook_hash
from rfq_analysis.contracts import Record, RecordId

from .calculator_mappings import load_calculator_set
from .catalogs import catalog_action
from .costing_questions import ensure_question_reviews
from .mappings import template
from .product_cost_sources import load_product_sources, review_context
from .rfq_analysis import rfq_source
from .rfq_jobs import ensure_jobs, job_record
from .rfq_lines import group_approved_lines
from .workbook_values import bounds_for


class SharedCalculation(Record):
    template_id: RecordId
    mapping_version: int = Field(ge=0)
    context: str = Field(pattern=r"^[a-f0-9]{64}$")
    version: int = Field(ge=1)
    approved: bool


def verify_dependencies(book, output, *, include_blank=False, resolved_external=()):
    """Reject external or unresolved references on the selected output path."""
    pending = [(output["sheet"], output["cell"].upper())]
    seen = set()
    while pending:
        sheet, address = pending.pop()
        if (sheet, address) in seen:
            continue
        seen.add((sheet, address))
        cell = book[sheet][address]
        if cell.data_type == "e":
            raise ValueError(f"Resolve the Excel error at {sheet}!{address}.")
        if cell.data_type != "f" or (sheet, address) in resolved_external:
            continue
        try:
            tokens = Tokenizer(cell.value).items
        except (TokenizerError, AttributeError, TypeError) as exc:
            raise ValueError(f"Review the formula dependencies at {sheet}!{address}.") from exc
        for token in tokens:
            if token.type == "FUNC" and token.value.upper().split(".")[-1] in {"INDIRECT(", "OFFSET("}:
                raise ValueError(f"Review the dynamic reference at {sheet}!{address}.")
            if token.type == "OPERAND" and token.subtype == "ERROR" and token.value == "#REF!":
                raise ValueError(f"Resolve the broken reference at {sheet}!{address}.")
            if token.type != "OPERAND" or token.subtype != "RANGE":
                continue
            ranges = bounds_for(book, book[sheet], token.value)
            if not ranges:
                raise ValueError(f"Review the unresolved reference at {sheet}!{address}: {token.value}")
            for name, left, top, right, bottom in ranges:
                if include_blank and left == right and top == bottom:
                    pending.append((name, book[name].cell(top, left).coordinate))
                pending.extend((name, target.coordinate) for (row, col), target in book[name]._cells.items()
                               if top <= row <= bottom and left <= col <= right
                               and target.value is not None)
    return seen


def run_component(source, digest, component):
    if component["instructions_id"]:
        raise ValueError("This calculator has process instructions that need an executable shared-workbook plan.")
    output = component["outputs"][0]
    session_id = workbook_engine.load_session(str(source))["session_id"]
    session = workbook_engine._session_path(session_id)
    try:
        if workbook_hash(source) != digest:
            raise ValueError("The workbook changed while copying it.")
        with closing(load_workbook(session, keep_links=True)) as book:
            for item in component["inputs"]:
                field = item["field"]
                cell = book[field["sheet"]][field["cell"].upper()]
                if item["decision"] == "enter":
                    set_value(cell, numeric(item["value"]))
                elif item["decision"] != "keep" or str(cell.value) != item["value"]:
                    raise ValueError("A retained workbook value changed. Review the input again.")
            dependencies = verify_dependencies(book, output)
            book.save(session)
        location = output["sheet"], output["cell"].upper()
        recalc = workbook_engine.recalculate(session_id, checkpoint_cells={location}, dependency_cells=dependencies)
        if not recalc["success"]:
            return {"status": "failed", "error": recalc["error"],
                    "formula_errors": recalc.get("formula_errors", []),
                    "warnings": recalc.get("warnings", [])}
        sheet, address = location
        result = recalc["checkpoint_results"][sheet][address]
        value = result["value"]
        if type(value) not in {float, int} or not math.isfinite(value):
            raise ValueError(f"The output at {sheet}!{address} needs a finite numeric cost.")
        return {"status": "completed", "output": {**result, "sheet": sheet, "cell": address,
                "unit": output["unit"]}, "unit_cost": str(value),
                "warnings": recalc["warnings"], "other_formula_errors": recalc.get("other_formula_errors", [])}
    finally:
        session.unlink(missing_ok=True)


def approved_review(request, connection, data, mapping):
    job_id = request.path_params["job_id"]
    job = job_record(connection, job_id)
    source, _ = rfq_source(request, job["rfq_id"])
    imported = connection.execute("SELECT payload FROM rfq_job_lines WHERE job_id = ?", (job_id,)).fetchone()
    if imported is None or source["sha256"] != job["source_sha256"]:
        raise ValueError("Review the current RFQ lines first.")
    sources = load_product_sources(request, connection, job_id, data.template_id)
    context = review_context(job_id, imported["payload"], mapping, sources)
    saved = connection.execute("""
        SELECT version, payload FROM costing_question_reviews WHERE job_id = ? AND context = ?
        ORDER BY version DESC LIMIT 1
    """, (job_id, context)).fetchone()
    if context != data.context or saved is None or saved["version"] != data.version:
        raise ValueError("The review changed. Approve the latest saved instructions.")
    return json.loads(saved["payload"])


def component_result(registry, source, digest, component):
    key = sha256(json.dumps([digest, component], sort_keys=True).encode()).hexdigest()
    attempt = uuid4().hex
    with registry.connect() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS shared_calculation_results (
                key TEXT PRIMARY KEY, attempt TEXT NOT NULL, started REAL NOT NULL, result TEXT
            )
        """)
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT * FROM shared_calculation_results WHERE key = ?", (key,)).fetchone()
        if row:
            prior = json.loads(row["result"]) if row["result"] else None
            if prior and prior["status"] == "completed":
                return prior
            if prior is None and time() - row["started"] < 180:
                return {"status": "running"}
        connection.execute("""
            INSERT INTO shared_calculation_results VALUES (?, ?, ?, NULL)
            ON CONFLICT(key) DO UPDATE SET attempt = excluded.attempt, started = excluded.started, result = NULL
        """, (key, attempt, time()))
    try:
        result = run_component(source, digest, component)
    except (ValueError, OSError, KeyError) as exc:
        result = {"status": "failed", "error": str(exc)}
    with registry.connect() as connection:
        connection.execute("UPDATE shared_calculation_results SET result = ? WHERE key = ? AND attempt = ?",
                           (json.dumps(result), key, attempt))
    return result


async def calculate_shared_workbook(request):
    def calculate(data):
        if not data.approved:
            raise ValueError("Approve the saved instructions before calculating.")
        registry = request.app.state.registry
        mapping = load_calculator_set(request, data.template_id, data.mapping_version)
        source, digest = template(request, data.template_id)
        if digest != mapping["template_sha256"]:
            raise ValueError("Review the current workbook revision.")
        with registry.connect() as connection:
            ensure_jobs(connection)
            ensure_question_reviews(connection)
            snapshot = approved_review(request, connection, data, mapping)
        lines = []
        configurations = {}
        for row in snapshot["rows"]:
            line = {**row["line"], "quantity": row["quantity"]}
            lines.append(line)
            if row["status"] != "ready_for_review":
                continue
            decisions = {entry["question"]["id"]: entry["decision"] for entry in row["confirmed"]}
            components = [{
                **component, "count": int(Decimal(component["count"])),
                "inputs": [{**{key: value for key, value in item.items() if key != "rfq_evidence"},
                            "decision": decisions.get(
                                f'{component["calculator_id"]}:{item["field"]["sheet"]}:{item["field"]["cell"].upper()}'
                            )} for item in component["inputs"]],
            } for component in row["components"]]
            configurations[(line["sheet"], line["row"])] = {
                "mapping_version": data.mapping_version, "components": components,
            }
        groups = group_approved_lines(lines, configurations)
        failed_rows = []
        results = []
        for group in groups:
            components = []
            for component in group["configuration"]["components"]:
                config = {key: value for key, value in component.items() if key != "count"}
                if "fixed_cost" in component:
                    fixed = component["fixed_cost"]
                    result = {"status": "completed", "unit_cost": fixed,
                              "output": {**component["outputs"][0], "value": fixed, "formula": None}}
                elif "workbook" in component:
                    alternate, alternate_digest = template(request, component["workbook"]["template_id"])
                    if alternate_digest != component["workbook"]["sha256"]:
                        raise ValueError("Review the current individual workbook revision.")
                    result = component_result(registry, alternate, alternate_digest, config)
                else:
                    result = component_result(registry, source, digest, config)
                components.append({**result, "calculator_id": component["calculator_id"], "count": component["count"]})
            if all(entry["status"] == "completed" for entry in components):
                unit_cost = sum(Decimal(entry["unit_cost"]) * entry["count"] for entry in components)
                results.append({**group, "components": components, "unit_cost": str(unit_cost),
                                "lines": [{**line, "extended_cost": str(unit_cost * Decimal(line["quantity"]))}
                                          for line in group["lines"]]})
            else:
                failed_rows.append({**group, "components": components})
        if workbook_hash(source) != digest:
            raise ValueError("The workbook changed during calculation. Review the current revision.")
        result_id = uuid4().hex
        result = {"result_id": result_id, "context": data.context, "version": data.version,
                  "completed": results, "blocked": failed_rows,
                  "pending": [row for row in snapshot["rows"] if row["pending"]]}
        with registry.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            approved_review(request, connection, data, mapping)
            imported = connection.execute("SELECT payload FROM rfq_job_lines WHERE job_id = ?",
                                          (snapshot["job_id"],)).fetchone()
            connection.execute("""
                CREATE TABLE IF NOT EXISTS shared_workbook_runs (
                    result_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, payload TEXT NOT NULL
                )
            """)
            connection.execute("INSERT INTO shared_workbook_runs VALUES (?, ?, ?)", (
                result_id, snapshot["job_id"], json.dumps({
                    "request": data.model_dump(), "review": snapshot,
                    "import": json.loads(imported["payload"]), "result": result,
                }),
            ))
        return result

    return await catalog_action(request, SharedCalculation, calculate)
