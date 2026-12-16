"""Run approved calculations in isolated sessions and expose their progress."""

from datetime import datetime, timedelta, timezone
import json
import logging
from uuid import uuid4

from starlette.background import BackgroundTask
from starlette.responses import JSONResponse

from excel import workbook_engine
from excel.approved_inputs import prepare_session, restore_local_link_targets, verify_external_results
from product_retrieval.registry import workbook_hash

from .catalogs import catalog_action
from .mappings import template
from .process_execution import StepResponse, execute_process, record_response, staged_snapshot
from .runs import current_snapshot, get_run

LOGGER = logging.getLogger(__name__)
ACTIVE = {"queued", "preparing", "recalculating", "validating"}


def create_schema(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS run_calculations (
            run_id INTEGER PRIMARY KEY, attempt TEXT NOT NULL, status TEXT NOT NULL,
            updated_at TEXT NOT NULL, session_id TEXT, result_json TEXT
        )
    """)


def update_progress(registry, run_id, attempt, status, session_id=None, result=None):
    with registry.connect() as connection:
        connection.execute("""
            UPDATE run_calculations SET status = ?, updated_at = ?,
                session_id = coalesce(?, session_id), result_json = ?
            WHERE run_id = ? AND attempt = ?
        """, (status, datetime.now(timezone.utc).isoformat(), session_id,
              json.dumps(result, default=str) if result else None, run_id, attempt))


def calculate(request, run, attempt):
    registry = request.app.state.registry
    run_id = run["run_id"]
    try:
        with registry.connect() as connection:
            claimed = connection.execute("""
                UPDATE run_calculations SET status = 'preparing', updated_at = ?
                WHERE run_id = ? AND attempt = ? AND status = 'queued'
            """, (datetime.now(timezone.utc).isoformat(), run_id, attempt))
            if claimed.rowcount != 1:
                return
        snapshot = current_snapshot(request, run)
        source, digest = template(request, snapshot["template_id"])
        if digest != snapshot["template_sha256"]:
            raise ValueError("The template changed. Review the calculation again.")
        session_id = workbook_engine.load_session(str(source))["session_id"]
        if workbook_hash(source) != digest:
            raise ValueError("The template changed while copying it.")
        base, staged = staged_snapshot(snapshot)
        expected = prepare_session(session_id, base, request.app.state.uploads)

        def publish(status, session_id, result):
            update_progress(registry, run_id, attempt, status, session_id, result)

        process_steps = execute_process(request, run_id, attempt, snapshot, session_id, staged, publish)
        if process_steps is None:
            return
        update_progress(registry, run_id, attempt, "recalculating", session_id)
        response = workbook_engine.recalculate(session_id)
        if not response["success"]:
            update_progress(registry, run_id, attempt, "failed", result={
                "error": response.get("error", "LibreOffice recalculation failed."),
                "formula_errors": response.get("formula_errors", []),
                "warnings": response.get("warnings", []),
            })
            return
        update_progress(registry, run_id, attempt, "validating")
        restore_local_link_targets(session_id)
        verify_external_results(session_id, expected)
        current_snapshot(request, run)
        destinations = {}
        for field in snapshot["outputs"]:
            destinations.setdefault(field["sheet"], []).append(field["cell"].upper())
        outputs = workbook_engine.final_results(session_id, destinations)["results"]
        missing = [
            f"{sheet}!{cell}" for sheet, cells in outputs.items()
            for cell, result in cells.items()
            if not isinstance(result, dict) or result.get("value") is None
        ]
        if missing:
            raise ValueError(f"Calculated output cells have no value: {', '.join(missing)}.")
        update_progress(registry, run_id, attempt, "completed", result={
            "outputs": outputs, "formula_errors": [],
            **({"process_steps": process_steps} if process_steps else {}),
            "verified_external": [{"sheet": sheet, "cell": cell, "value": value}
                                  for (sheet, cell), value in expected.items()],
        })
    except (KeyError, OSError, ValueError) as failure:
        update_progress(registry, run_id, attempt, "failed", result={"error": str(failure)})
    except Exception:
        LOGGER.exception("Calculation failed for run %s", run_id)
        update_progress(registry, run_id, attempt, "failed", result={"error": "Could not prepare or validate the workbook."})


def calculation_status(request):
    registry = request.app.state.registry
    run_id = request.path_params["run_id"]
    if get_run(request, run_id) is None:
        return JSONResponse({"error": "Unknown run."}, status_code=404)
    with registry.connect() as connection:
        create_schema(connection)
        row = connection.execute("SELECT * FROM run_calculations WHERE run_id = ?", (run_id,)).fetchone()
    if row is None:
        return JSONResponse({"run_id": run_id, "status": "pending"})
    return JSONResponse({
        "run_id": run_id, "status": row["status"], "updated_at": row["updated_at"],
        "result": json.loads(row["result_json"]) if row["result_json"] else None,
    })


def start_calculation(request):
    if request.headers.get("content-type") != "application/json":
        return JSONResponse({"error": "Send a JSON request."}, status_code=415)
    registry = request.app.state.registry
    run_id = request.path_params["run_id"]
    run = get_run(request, run_id)
    if run is None:
        return JSONResponse({"error": "Unknown run."}, status_code=404)
    try:
        current_snapshot(request, run)
    except (OSError, ValueError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)

    with registry.connect() as connection:
        create_schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        status, attempt = queue_calculation(connection, run_id)
    if attempt is None:
        return JSONResponse({"run_id": run_id, "status": status})
    return JSONResponse(
        {"run_id": run_id, "status": "queued"}, status_code=202,
        background=BackgroundTask(calculate, request, run, attempt),
    )


def queue_calculation(connection, run_id, *, retry_failed=True, resume=False):
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(minutes=5)).isoformat()
    existing = connection.execute("SELECT * FROM run_calculations WHERE run_id = ?", (run_id,)).fetchone()
    if existing and (
        existing["status"] == "completed"
        or (existing["status"] == "paused" and not resume)
        or (existing["status"] == "failed" and not retry_failed)
        or (existing["status"] in ACTIVE and existing["updated_at"] > cutoff)
    ):
        return existing["status"], None
    attempt = uuid4().hex
    connection.execute("""
        INSERT INTO run_calculations VALUES (?, ?, 'queued', ?, NULL, NULL)
        ON CONFLICT(run_id) DO UPDATE SET attempt = excluded.attempt,
            status = 'queued', updated_at = excluded.updated_at, session_id = NULL, result_json = NULL
    """, (run_id, attempt, now.isoformat()))
    return "queued", attempt


async def resume_calculation(request):
    tasks = []

    def resume(data):
        registry = request.app.state.registry
        run_id = request.path_params["run_id"]
        run = get_run(request, run_id)
        if run is None:
            raise ValueError("Unknown run.")
        current_snapshot(request, run)
        with registry.connect() as connection:
            create_schema(connection)
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT status, result_json FROM run_calculations WHERE run_id = ?", (run_id,),
            ).fetchone()
            if row is None or row["status"] != "paused":
                raise ValueError("This calculation is no longer waiting for a process decision.")
            record_response(connection, run_id, json.loads(row["result_json"]), data)
            status, attempt = queue_calculation(connection, run_id, resume=True)
            tasks.append((run, attempt))
        return {"run_id": run_id, "status": status}

    response = await catalog_action(request, StepResponse, resume, 202)
    if response.status_code == 202 and tasks:
        response.background = BackgroundTask(calculate, request, *tasks[0])
    return response
