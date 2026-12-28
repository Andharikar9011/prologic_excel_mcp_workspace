"""Save local RFQ jobs and bind extracted items to reusable costing workflows."""

from datetime import datetime, timezone
import json
from uuid import uuid4

from typing import Literal

from pydantic import Field
from starlette.responses import JSONResponse

from rfq_analysis.contracts import Evidence, Extraction, Label, Record, RecordId

from .catalogs import catalog_action
from .graphs import Graph, build_plan, get_graph
from .mappings import template
from .rfq_lines import LineLayout, read_lines
from .rfq_analysis import create_schema as ensure_extractions, find_extraction, rfq_source, store_extraction


class NewJob(Record):
    extraction_id: int = Field(ge=1)


class Assignment(Record):
    workflow_id: RecordId | None
    revision: int = Field(ge=1)


class JobWorkbook(Record):
    upload_id: RecordId
    label: Label
    role: Literal["costing", "supplement", "destination"]


class WorkbookSetup(Record):
    workbooks: list[JobWorkbook] = Field(default_factory=list, max_length=49)
    primary_workbook_id: RecordId | None = None
    instructions: str = Field(default="", max_length=30000)
    instructions_source: str = Field(default="", max_length=200)


def checked_workbook_setup(request, setup):
    ids = [item.upload_id for item in setup.workbooks]
    if setup.primary_workbook_id:
        ids.append(setup.primary_workbook_id)
        template(request, setup.primary_workbook_id)
    if len(ids) != len(set(ids)):
        raise ValueError("Add each workbook once.")
    if sum(item.role == "destination" for item in setup.workbooks) > 1:
        raise ValueError("Choose one destination workbook.")
    for item in setup.workbooks:
        request.app.state.uploads.get(item.upload_id, "supplement" if item.role == "supplement" else "template")
    return setup.model_dump(mode="json")


async def save_workbook_setup(request):
    def save(setup):
        payload = checked_workbook_setup(request, setup)
        job_id = request.path_params["job_id"]
        with request.app.state.registry.connect() as connection:
            ensure_jobs(connection)
            job_record(connection, job_id)
            if not connection.execute("SELECT 1 FROM rfq_job_lines WHERE job_id = ?", (job_id,)).fetchone():
                raise ValueError("Import spreadsheet RFQ lines first.")
            connection.execute("""
                INSERT INTO rfq_job_workbook_setup VALUES (?, ?)
                ON CONFLICT(job_id) DO UPDATE SET payload = excluded.payload
            """, (job_id, json.dumps(payload)))
        return payload

    return await catalog_action(request, WorkbookSetup, save)


def ensure_jobs(connection):
    ensure_extractions(connection)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS rfq_job_workbook_setup (
            job_id TEXT PRIMARY KEY REFERENCES rfq_jobs,
            payload TEXT NOT NULL
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS rfq_job_lines (
            job_id TEXT PRIMARY KEY REFERENCES rfq_jobs,
            payload TEXT NOT NULL
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS rfq_jobs (
            job_id TEXT PRIMARY KEY,
            extraction_id INTEGER NOT NULL UNIQUE REFERENCES rfq_extractions,
            created_at TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 1
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS rfq_job_assignments (
            job_id TEXT NOT NULL REFERENCES rfq_jobs,
            item_id TEXT NOT NULL,
            assignment_json TEXT NOT NULL,
            PRIMARY KEY (job_id, item_id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS rfq_job_runs (
            job_id TEXT NOT NULL REFERENCES rfq_jobs,
            item_id TEXT NOT NULL,
            run_id INTEGER NOT NULL,
            PRIMARY KEY(job_id, item_id)
        )
    """)


def job_record(connection, job_id, allowed=True):
    row = connection.execute("""
        SELECT j.*, e.rfq_id, e.source_sha256, e.version AS extraction_version, e.payload
        FROM rfq_jobs j JOIN rfq_extractions e USING (extraction_id) WHERE j.job_id = ?
    """, (job_id,)).fetchone()
    if row is None and allowed:
        raise ValueError("Unknown RFQ job.")
    return row


def job_details(connection, row):
    assignments = {item["item_id"]: json.loads(item["assignment_json"]) for item in connection.execute(
        "SELECT item_id, assignment_json FROM rfq_job_assignments WHERE job_id = ?", (row["job_id"],),
    )}
    # Imported here because calculation also revalidates its RFQ job assignment.
    from .calculation import create_schema
    from .runs import ensure_runs_table

    create_schema(connection)
    ensure_runs_table(connection)
    runs = {item["item_id"]: item for item in connection.execute("""
        SELECT j.item_id, j.run_id, c.status, c.result_json, r.fingerprint
        FROM rfq_job_runs j LEFT JOIN run_calculations c USING (run_id)
        JOIN costing_runs r USING (run_id)
        WHERE j.job_id = ?
    """, (row["job_id"],))}
    items = Extraction.model_validate_json(row["payload"]).items
    products = []
    for item in items:
        assignment = assignments.get(item.id)
        product = {**item.model_dump(mode="json"), "assignment": assignment,
                   "status": "needs_review" if assignment else "needs_workflow"}
        run = runs.get(item.id)
        if run:
            product.update(run_id=run["run_id"], approved_fingerprint=run["fingerprint"], status=run["status"] or "approved_for_calculation",
                           result=json.loads(run["result_json"]) if run["result_json"] else None)
        products.append(product)
    completed = sum(product["status"] == "completed" for product in products)
    status = "completed" if completed == len(products) else "partially_costed" if completed else "pending"
    saved_lines = connection.execute(
        "SELECT payload FROM rfq_job_lines WHERE job_id = ?", (row["job_id"],)
    ).fetchone()
    setup = connection.execute(
        "SELECT payload FROM rfq_job_workbook_setup WHERE job_id = ?", (row["job_id"],)
    ).fetchone()
    return {"workbook_setup": json.loads(setup["payload"]) if setup else None,
            "line_import": json.loads(saved_lines["payload"]) if saved_lines else None,
            **{key: row[key] for key in row.keys() if key != "payload"}, "items": products, "status": status}


async def create_job(request):
    def save(data):
        extraction = find_extraction(request, data.extraction_id)
        if extraction is None:
            raise ValueError("Choose a saved RFQ extraction.")
        rfq, _ = rfq_source(request, extraction["rfq_id"])
        if rfq["sha256"] != extraction["source_sha256"]:
            raise ValueError("Analyze the current RFQ before creating a job.")
        with request.app.state.registry.connect() as connection:
            ensure_jobs(connection)
            connection.execute("""
                INSERT INTO rfq_jobs (job_id, extraction_id, created_at) VALUES (?, ?, ?)
                ON CONFLICT(extraction_id) DO NOTHING
            """, (uuid4().hex, data.extraction_id, datetime.now(timezone.utc).isoformat()))
            row = connection.execute("SELECT job_id FROM rfq_jobs WHERE extraction_id = ?", (data.extraction_id,)).fetchone()
            return job_details(connection, job_record(connection, row["job_id"]))

    return await catalog_action(request, NewJob, save, 201)


def list_jobs(request):
    with request.app.state.registry.connect() as connection:
        ensure_jobs(connection)
        rows = connection.execute("""
            SELECT j.*, e.rfq_id, e.version AS extraction_version
            FROM rfq_jobs j JOIN rfq_extractions e USING (extraction_id)
            ORDER BY created_at DESC, job_id DESC LIMIT 50
        """).fetchall()
    filenames = {item["upload_id"]: item["filename"] for item in request.app.state.uploads.list()
                 if item["kind"] == "rfq"}
    return JSONResponse({"jobs": [{**dict(row), "filename": filenames.get(row["rfq_id"])} for row in rows]})


def load_job(request):
    with request.app.state.registry.connect() as connection:
        ensure_jobs(connection)
        connection.execute("BEGIN")
        row = job_record(connection, request.path_params["job_id"], allowed=False)
        if row is None:
            return JSONResponse({"error": "Unknown RFQ job."}, status_code=404)
        return JSONResponse(job_details(connection, row))


def workflow_assignment(request, workflow_id, rfq_id):
    row = get_graph(request, workflow_id)
    graph = Graph.model_validate_json(row["graph_json"])
    # Bind the RFQ input slot to the job without changing the saved workflow.
    graph = graph.model_copy(update={"nodes": [
        node.model_copy(update={"ref": rfq_id}) if node.kind == "rfq" else node for node in graph.nodes
    ]})
    review = build_plan(request, graph)
    if review["plan"] is None:
        raise ValueError(" ".join(review["errors"]))
    plan = review["plan"]
    _, digest = template(request, plan["template_id"])
    return {"workflow_id": workflow_id, "workflow_name": row["name"], "template_sha256": digest, **plan}


async def assign_workflow(request):
    def save(data):
        from .calculation import ACTIVE, create_schema

        job_id, item_id = (request.path_params[key] for key in ("job_id", "item_id"))
        with request.app.state.registry.connect() as connection:
            ensure_jobs(connection)
            row = job_record(connection, job_id)
            extraction = Extraction.model_validate_json(row["payload"])
            if not any(item.id == item_id for item in extraction.items):
                raise ValueError("Choose a product from this RFQ job.")
            assignment = workflow_assignment(request, data.workflow_id, row["rfq_id"]) if data.workflow_id else None
            changed = connection.execute(
                "UPDATE rfq_jobs SET revision = revision + 1 WHERE job_id = ? AND revision = ?",
                (job_id, data.revision),
            )
            if changed.rowcount != 1:
                raise ValueError("The RFQ job changed. Reload it before editing assignments.")
            previous = connection.execute(
                "SELECT assignment_json FROM rfq_job_assignments WHERE job_id = ? AND item_id = ?", (job_id, item_id),
            ).fetchone()
            if previous and json.loads(previous["assignment_json"]) != assignment:
                create_schema(connection)
                running = connection.execute("""
                    SELECT c.status FROM rfq_job_runs j JOIN run_calculations c USING (run_id)
                    WHERE j.job_id = ? AND j.item_id = ?
                """, (job_id, item_id)).fetchone()
                if running and running["status"] in ACTIVE:
                    raise ValueError("Wait for this product calculation to finish before reassigning it.")
                connection.execute("DELETE FROM rfq_job_runs WHERE job_id = ? AND item_id = ?", (job_id, item_id))
            if assignment is None:
                connection.execute("DELETE FROM rfq_job_assignments WHERE job_id = ? AND item_id = ?", (job_id, item_id))
            else:
                connection.execute("""
                    INSERT INTO rfq_job_assignments (job_id, item_id, assignment_json) VALUES (?, ?, ?)
                    ON CONFLICT(job_id, item_id) DO UPDATE SET assignment_json = excluded.assignment_json
                """, (job_id, item_id, json.dumps(assignment)))
            return job_details(connection, job_record(connection, job_id))

    return await catalog_action(request, Assignment, save)


def assigned_product(request, job_id, item_id):
    with request.app.state.registry.connect() as connection:
        ensure_jobs(connection)
        job = job_record(connection, job_id)
        row = connection.execute(
            "SELECT assignment_json FROM rfq_job_assignments WHERE job_id = ? AND item_id = ?", (job_id, item_id),
        ).fetchone()
    if row is None:
        raise ValueError("Assign a saved workflow to this product before reviewing.")
    saved = json.loads(row["assignment_json"])
    if workflow_assignment(request, saved["workflow_id"], job["rfq_id"]) != saved:
        raise ValueError("The product workflow or workbook changed. Confirm the assignment again.")
    return job, saved


async def import_job_lines(request):
    def save(layout):
        job_id = request.path_params["job_id"]
        with request.app.state.registry.connect() as connection:
            ensure_jobs(connection)
            job = job_record(connection, job_id)
            source, path = rfq_source(request, job["rfq_id"])
            if source["sha256"] != job["source_sha256"]:
                raise ValueError("Open a job for the current RFQ version.")
            lines = read_lines(path, layout)
            rfq_source(request, job["rfq_id"])
            if not lines:
                raise ValueError("The selected range contains no RFQ lines.")
            payload = {"filename": source["filename"], "source_sha256": source["sha256"],
                       "layout": layout.model_dump(mode="json"), "lines": lines}
            connection.execute("""
                INSERT INTO rfq_job_lines (job_id, payload) VALUES (?, ?)
                ON CONFLICT(job_id) DO UPDATE SET payload = excluded.payload
            """, (job_id, json.dumps(payload, ensure_ascii=False)))
            return payload

    return await catalog_action(request, LineLayout, save)


class SpreadsheetJob(Record):
    rfq_id: RecordId
    layout: LineLayout
    workbook_setup: WorkbookSetup | None = None


async def create_spreadsheet_job(request):
    def save(data):
        setup = checked_workbook_setup(request, data.workbook_setup) if data.workbook_setup else None
        source, path = rfq_source(request, data.rfq_id)
        lines = read_lines(path, data.layout)
        first = next((line for line in lines if line["description"] and line["status"] != "heading"), None)
        if first is None:
            raise ValueError("Select a range with at least one described product.")
        location = f'{first["sheet"]}!{data.layout.description}{first["row"]}'
        quote = first["description"].strip()[:200]
        extraction = store_extraction(request, data.rfq_id, Extraction.model_validate({
            "provider": "spreadsheet-line-import",
            "items": [{"id": "spreadsheet-lines", "name": "Spreadsheet costing lines",
                       "citations": [{"location": location, "quote": quote}]}],
        }), evidence=[Evidence(location=location, text=first["description"][:30000])],
            source_sha256=source["sha256"])
        job_id = uuid4().hex
        imported = {"filename": source["filename"], "source_sha256": source["sha256"],
                    "layout": data.layout.model_dump(mode="json"), "lines": lines}
        with request.app.state.registry.connect() as connection:
            ensure_jobs(connection)
            connection.execute("INSERT INTO rfq_jobs (job_id, extraction_id, created_at) VALUES (?, ?, ?)",
                               (job_id, extraction["extraction_id"], datetime.now(timezone.utc).isoformat()))
            connection.execute("INSERT INTO rfq_job_lines (job_id, payload) VALUES (?, ?)",
                               (job_id, json.dumps(imported, ensure_ascii=False)))
            if setup is not None:
                connection.execute("INSERT INTO rfq_job_workbook_setup VALUES (?, ?)", (job_id, json.dumps(setup)))
            return {"job_id": job_id, "rfq_id": data.rfq_id, "line_import": imported, "workbook_setup": setup}

    return await catalog_action(request, SpreadsheetJob, save, 201)
