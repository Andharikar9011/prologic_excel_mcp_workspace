"""Draft and persist process steps against a saved workflow's file versions."""

from contextlib import closing
from datetime import datetime, timezone
import json

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from starlette.responses import JSONResponse

from product_retrieval.registry import workbook_hash
from rfq_analysis.contracts import Record
from rfq_analysis.evidence import read_evidence
from rfq_analysis.process_contracts import ProcessPlanApproval

from .catalogs import catalog_action
from .graphs import get_graph
from .mappings import get_mapping_draft, template
from .rfq_analysis import get_cell


def ensure_process_plans(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS workflow_process_plans (
            workflow_id TEXT NOT NULL REFERENCES workflow_graphs,
            version INTEGER NOT NULL,
            instructions_sha256 TEXT NOT NULL,
            template_sha256 TEXT NOT NULL,
            saved_at TEXT NOT NULL,
            plan_json TEXT NOT NULL,
            PRIMARY KEY (workflow_id, version)
        )
    """)


def latest_process_plan(request, workflow_id):
    with request.app.state.registry.connect() as connection:
        ensure_process_plans(connection)
        return connection.execute("""
            SELECT * FROM workflow_process_plans WHERE workflow_id = ? ORDER BY version DESC LIMIT 1
        """, (workflow_id,)).fetchone()


def process_sources(request, workflow_id):
    plan = json.loads(get_graph(request, workflow_id)["plan_json"])
    if not plan["instructions_id"]:
        raise ValueError("Attach process instructions to the workflow and save it first.")
    store = request.app.state.uploads
    item = store.get(plan["instructions_id"], "instructions")
    path = store.path(item)
    if workbook_hash(path) != item["sha256"]:
        raise ValueError("The process instructions changed. Upload a new version.")
    book, digest = template(request, plan["template_id"])
    instructions = {key: item[key] for key in ("upload_id", "filename", "version", "sha256")}
    return plan, instructions, path, book, digest


def public_plan(row, instructions, digest):
    if row is None:
        return None
    if row["instructions_sha256"] != instructions["sha256"] or row["template_sha256"] != digest:
        return None
    return {"version": row["version"], "saved_at": row["saved_at"], "instructions": instructions,
            "template_sha256": digest, **json.loads(row["plan_json"])}


def approved_process_plan(request, workflow_id, template_sha256):
    row = latest_process_plan(request, workflow_id)
    if row is None or row["template_sha256"] != template_sha256:
        return None
    _, instructions, _, _, digest = process_sources(request, workflow_id)
    return public_plan(row, instructions, digest)


def editor_data(request, workflow_id):
    _, instructions, path, book, digest = process_sources(request, workflow_id)
    evidence = read_evidence(path)
    row = latest_process_plan(request, workflow_id)
    return {"instructions": instructions, "template_sha256": digest,
            "latest_version": row["version"] if row else 0, "approved": public_plan(row, instructions, digest),
            "evidence": [item.model_dump() for item in evidence]}, book


def load_process_plan(request):
    try:
        editor, _ = editor_data(request, request.path_params["workflow_id"])
        return JSONResponse(editor)
    except (OSError, ValueError) as failure:
        return JSONResponse({"error": str(failure)}, status_code=400)


def validate_process_steps(steps, evidence, path):
    citations = {entry["location"]: " ".join(entry["text"].split()) for entry in evidence}
    with closing(load_workbook(path, data_only=False, keep_links=False)) as book:
        for step in steps:
            for citation in step.citations:
                if " ".join(citation.quote.split()) not in citations.get(citation.location, ""):
                    raise ValueError(f"Check the instruction citation for {step.title!r}.")
            for cells, writes in ((step.reads, False), (step.writes, True)):
                for reference in cells:
                    if reference.sheet not in book.sheetnames:
                        raise ValueError(f"Unknown worksheet {reference.sheet!r} in {step.title!r}.")
                    cell = get_cell(book[reference.sheet], reference.cell)
                    if writes and (cell.data_type == "f" or isinstance(cell, MergedCell)):
                        raise ValueError(f"{reference.sheet}!{cell.coordinate} cannot be written as a process input.")


async def propose_process_plan(request):
    def propose(_):
        workflow_id = request.path_params["workflow_id"]
        editor, book = editor_data(request, workflow_id)
        plan = json.loads(get_graph(request, workflow_id)["plan_json"])
        with closing(load_workbook(book, read_only=True, keep_links=False)) as workbook:
            worksheets = workbook.sheetnames
        fields = get_mapping_draft(request, plan["template_id"])["fields"]
        proposed = request.app.state.analysis_provider.propose_process_plan(editor["evidence"], worksheets, fields)
        # Validate evidence and cell addresses before presenting them for operator review.
        validate_process_steps(proposed.steps, editor["evidence"], book)
        return {"steps": [step.model_dump() for step in proposed.steps]}

    return await catalog_action(request, Record, propose)


async def save_process_plan(request):
    def save(data):
        workflow_id = request.path_params["workflow_id"]
        editor, book = editor_data(request, workflow_id)
        instructions = editor["instructions"]
        if (data.instructions_sha256 != instructions["sha256"]
                or data.template_sha256 != editor["template_sha256"]):
            raise ValueError("The process files changed. Reload and review the current versions.")
        validate_process_steps(data.steps, editor["evidence"], book)
        with request.app.state.registry.connect() as connection:
            ensure_process_plans(connection)
            connection.execute("BEGIN IMMEDIATE")
            version = connection.execute("""
                SELECT coalesce(max(version), 0) FROM workflow_process_plans WHERE workflow_id = ?
            """, (workflow_id,)).fetchone()[0]
            if version != data.expected_version:
                raise ValueError("Another process plan version was saved. Reload it before saving.")
            version += 1
            connection.execute("""
                INSERT INTO workflow_process_plans VALUES (?, ?, ?, ?, ?, ?)
            """, (workflow_id, version, instructions["sha256"], data.template_sha256,
                  datetime.now(timezone.utc).isoformat(),
                  json.dumps({"steps": [step.model_dump() for step in data.steps]})))
        return {"version": version}

    return await catalog_action(request, ProcessPlanApproval, save, 201)
