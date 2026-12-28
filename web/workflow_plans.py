"""Propose and retain reviewable multi-workbook workflow drafts."""

from contextlib import ExitStack, closing
from hashlib import sha256
import json
from pathlib import PurePosixPath
from urllib.parse import unquote

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string
from pydantic import Field
from starlette.responses import JSONResponse

from product_retrieval.registry import workbook_hash
from rfq_analysis.contracts import Record, RecordId
from rfq_analysis.workflow_contracts import (
    ExportWorkbook, ReadValues, Recalculate, ResolveReference, TransferValue, WorkbookWorkflowPlan,
    WorkflowStep, WriteInputs,
)

from .calculator_mappings import load_calculator_set
from .catalogs import catalog_action
from .rfq_analysis import rfq_source
from .rfq_jobs import ensure_jobs, job_record
from .shared_codex import sourced_value


class InputProposal(Record):
    sheet: str
    cell: str
    quote: str = Field(min_length=1, max_length=100)


class CalculatorAssignment(Record):
    row: int = Field(ge=1)
    workbook_id: RecordId
    calculator_id: RecordId
    inputs: list[InputProposal] = Field(max_length=100)


class WorkflowProposal(Record):
    steps: list[WorkflowStep] = Field(min_length=1, max_length=100)
    assignments: list[CalculatorAssignment] = Field(max_length=1000)
    issues: list[str] = Field(max_length=100)


def job_context(request, connection):
    ensure_jobs(connection)
    job_id = request.path_params["job_id"]
    job = job_record(connection, job_id)
    source, _ = rfq_source(request, job["rfq_id"])
    if source["sha256"] != job["source_sha256"]:
        raise ValueError("Import the current RFQ revision.")
    imported = connection.execute("SELECT payload FROM rfq_job_lines WHERE job_id = ?", (job_id,)).fetchone()
    saved = connection.execute("SELECT payload FROM rfq_job_workbook_setup WHERE job_id = ?", (job_id,)).fetchone()
    if not imported or not saved:
        raise ValueError("Import RFQ lines and save the workbook setup first.")
    setup = json.loads(saved["payload"])
    files = list(setup["workbooks"])
    if primary := setup["primary_workbook_id"]:
        files.insert(0, {"upload_id": primary, "role": "costing", "label": "Primary costing workbook"})
    uploads = request.app.state.uploads
    revisions, paths, mappings, metadata = {}, {}, {}, {}
    for item in files:
        key = item["upload_id"]
        upload = uploads.get(key, "supplement" if item["role"] == "supplement" else "template")
        path = uploads.path(upload)
        if workbook_hash(path) != upload["sha256"]:
            raise ValueError(f'Upload the current revision of {upload["filename"]}.')
        revisions[key] = {"id": key, "label": item["label"], "sha256": upload["sha256"]}
        metadata[key] = {"filename": upload["filename"], "role": item["role"]}
        paths[key] = path
        if item["role"] == "costing":
            mappings[key] = load_calculator_set(request, key)
    digest = sha256(json.dumps([setup, imported["payload"], revisions, mappings], sort_keys=True).encode()).hexdigest()
    return setup, json.loads(imported["payload"])["lines"], revisions, paths, mappings, metadata, digest


def inventory(book):
    sheets = {}
    for sheet in book:
        cells = []
        for row in sheet.iter_rows(max_row=12, max_col=20):
            for cell in row:
                if cell.value is not None:
                    cells.append({"cell": cell.coordinate, "evidence": str(cell.value)[:120]})
                    if len(cells) == 24:
                        break
            if len(cells) == 24:
                break
        sheets[sheet.title] = cells
    return sheets


def workbook_references(book):
    return [unquote(PurePosixPath(link.file_link.Target.replace("\\", "/")).name)
            for link in book._external_links if link.file_link and link.file_link.Target]


def validate_operations(plan, books, metadata):
    def check(workbook_id, sheet, address, *, write=False, output=False):
        column, row = coordinate_from_string(address.upper())
        book = books[workbook_id]
        if sheet not in book.sheetnames or column_index_from_string(column) > 16384 or row > 1048576:
            raise ValueError(f"Unknown or invalid cell {sheet}!{address} in {workbook_id}.")
        if write and metadata[workbook_id]["role"] == "supplement":
            raise ValueError("Supplementary workbooks are read-only.")
        cell = book[sheet][address.upper()]
        if write and (isinstance(cell, MergedCell) or cell.data_type in {"f", "e"}):
            raise ValueError(f"Choose a writable input instead of {sheet}!{address}.")
        if output and (cell.value is None or cell.data_type not in {"f", "n"}):
            raise ValueError(f"Choose a numeric output or formula at {sheet}!{address}.")

    for step in plan.steps:
        op = step.operation
        if isinstance(op, TransferValue):
            check(op.source.workbook_id, op.source.sheet, op.source.cell, output=True)
            check(op.destination.workbook_id, op.destination.sheet, op.destination.cell, write=True)
        elif isinstance(op, (ReadValues, WriteInputs)):
            for cell in op.cells if isinstance(op, ReadValues) else op.inputs:
                check(cell.workbook_id, cell.sheet, cell.cell, write=isinstance(op, WriteInputs))
        elif isinstance(op, Recalculate):
            if metadata[op.workbook_id]["role"] == "supplement":
                raise ValueError("Supplementary workbooks are read-only.")
            for cell in op.outputs:
                check(op.workbook_id, cell.sheet, cell.cell, output=True)
        elif isinstance(op, ExportWorkbook) and metadata[op.workbook_id]["role"] == "supplement":
            raise ValueError("Choose a costing or destination workbook to export.")
        elif isinstance(op, ResolveReference):
            if (op.reference_workbook_id == op.workbook_id or
                    metadata[op.workbook_id]["role"] == "supplement"):
                raise ValueError("Resolve the reference against a separate attached workbook.")
            if op.reference.casefold() not in {name.casefold() for name in workbook_references(books[op.workbook_id])}:
                raise ValueError("Select an existing external reference filename from the workbook.")


def review_assignments(proposal, lines, mappings):
    by_row = {line["row"]: line for line in lines if line["status"] != "heading"}
    calculators = {(key, calc["id"]): calc for key, mapping in mappings.items() for calc in mapping["calculators"]}
    seen, assignments = set(), []
    for assignment in proposal.assignments:
        key = (assignment.workbook_id, assignment.calculator_id)
        identity = (assignment.row, *key)
        if assignment.row not in by_row or key not in calculators or identity in seen:
            raise ValueError("The draft contains an unknown or duplicate RFQ calculator assignment.")
        seen.add(identity)
        line, calc = by_row[assignment.row], calculators[key]
        evidence = [line["description"] or "", *(str(value) for value in line["dimensions"].values())]
        fields = {(field["sheet"], field["cell"].upper()): field for field in calc["fields"] if field["role"] != "output"}
        quotes = {}
        for item in assignment.inputs:
            location = (item.sheet, item.cell.upper())
            if location not in fields:
                raise ValueError("The draft proposed a value for an unmapped calculator input.")
            quotes.setdefault(location, set()).add(item.quote)
        questions = []
        for location, field in fields.items():
            options = quotes.get(location, set())
            quote = next(iter(options)) if len(options) == 1 else None
            value = sourced_value(quote, field["unit"], evidence) if quote and field["role"] == "input" else None
            questions.append({"label": field["label"], "sheet": field["sheet"], "cell": field["cell"],
                              "unit": field["unit"], "value": str(value) if value is not None else None,
                              "quote": quote if value is not None else None})
        assignments.append({"row": assignment.row, "description": line["description"],
                            "workbook_id": key[0], "calculator_id": key[1], "calculator": calc["label"],
                            "mapping_version": mappings[key[0]]["version"], "questions": questions})

    issues = list(proposal.issues)
    unmatched = sorted(by_row.keys() - {item["row"] for item in assignments})
    if unmatched:
        issues.append("RFQ rows without a proposed calculator: " + ", ".join(map(str, unmatched)))
    return assignments, issues


def draft_revision(context, payload):
    return sha256(json.dumps([context, payload], sort_keys=True).encode()).hexdigest()


def ensure_drafts(connection):
    connection.execute("""CREATE TABLE IF NOT EXISTS workbook_workflow_drafts (
        job_id TEXT PRIMARY KEY REFERENCES rfq_jobs, context TEXT NOT NULL, payload TEXT NOT NULL
    )""")


async def propose_workbook_plan(request):
    def propose(_):
        registry = request.app.state.registry
        job_id = request.path_params["job_id"]
        with registry.connect() as connection:
            setup, lines, revisions, paths, mappings, metadata, context = job_context(request, connection)
        if not setup["instructions"].strip() or not mappings:
            raise ValueError("Save workbook instructions and at least one costing workbook first.")
        with ExitStack() as stack:
            books = {key: stack.enter_context(closing(load_workbook(path))) for key, path in paths.items()}
            workbooks = [{**revisions[key], **metadata[key], "sheets": inventory(book),
                          "external_references": workbook_references(book), "mapping": mappings.get(key)} for key, book in books.items()]
            rows = [{key: line[key] for key in ("row", "description", "quantity", "dimensions", "section")}
                    for line in lines if line["status"] != "heading"]
            proposal = request.app.state.analysis_provider.propose_workbook_workflow(
                WorkflowProposal, setup["instructions"], {"workbooks": workbooks, "rfq_rows": rows})
            plan = WorkbookWorkflowPlan(instructions_sha256=sha256(setup["instructions"].encode()).hexdigest(),
                                        workbooks=list(revisions.values()), steps=proposal.steps)
            validate_operations(plan, books, metadata)
            assignments, issues = review_assignments(proposal, lines, mappings)
        draft = {"plan": plan.model_dump(mode="json"), "assignments": assignments, "issues": issues}
        with registry.connect() as connection:
            ensure_drafts(connection)
            connection.execute("BEGIN IMMEDIATE")
            if job_context(request, connection)[-1] != context:
                raise ValueError("The job changed during planning. Generate a fresh draft.")
            connection.execute("""INSERT INTO workbook_workflow_drafts VALUES (?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET context=excluded.context, payload=excluded.payload""",
                (job_id, context, json.dumps(draft)))
        return {**draft, "revision": draft_revision(context, draft)}

    return await catalog_action(request, Record, propose)


def get_workbook_plan(request):
    with request.app.state.registry.connect() as connection:
        ensure_jobs(connection)
        ensure_drafts(connection)
        draft = connection.execute("SELECT context, payload FROM workbook_workflow_drafts WHERE job_id = ?",
                                   (request.path_params["job_id"],)).fetchone()
        if draft is None:
            return JSONResponse({"draft": None})
        try:
            stale = job_context(request, connection)[-1] != draft["context"]
        except (ValueError, FileNotFoundError):
            stale = True
        payload = json.loads(draft["payload"])
        return JSONResponse({"draft": {**payload, "revision": draft_revision(draft["context"], payload)}, "stale": stale})
