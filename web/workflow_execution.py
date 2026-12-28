"""Execute an explicitly approved multi-workbook plan against isolated copies."""

from contextlib import closing, contextmanager
from fcntl import LOCK_EX, LOCK_NB, flock
from typing import Literal
from graphlib import TopologicalSorter
import json
import logging
from math import isclose
from shutil import rmtree

from openpyxl import load_workbook
from pydantic import Field
from starlette.responses import JSONResponse

from excel import workbook_engine
from excel.approved_inputs import numeric, set_value, stage_external_links
from product_retrieval.registry import workbook_hash
from rfq_analysis.contracts import Number, Record, RecordId
from rfq_analysis.workflow_contracts import (
    ExportWorkbook, InspectWorkbook, ReadValues, Recalculate, ResolveReference,
    TransferValue, WorkbookCell, WorkbookWorkflowPlan, WriteInputs,
)

from .catalogs import catalog_action
from .dependencies import EXTERNAL_CELL, inspect_dependencies
from .shared_calculation import verify_dependencies
from .workflow_plans import draft_revision, ensure_drafts, job_context, validate_operations

logger = logging.getLogger(__name__)


class WorkflowApproval(Record):
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")


class WorkflowContinuation(WorkflowApproval):
    step_id: RecordId
    action: Literal["resume", "retry"]
    note: str = Field(default="", max_length=2000)
    values: dict[str, Number] = Field(default_factory=dict, max_length=100)


@contextmanager
def claim_run(registry, job_id, revision):
    directory = registry.database.parent / "workflow-locks"
    directory.mkdir(exist_ok=True)
    with (directory / f"{job_id}-{revision}.lock").open("a") as lock:
        try:
            flock(lock, LOCK_EX | LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def ensure_runs(connection):
    connection.execute("""CREATE TABLE IF NOT EXISTS workbook_workflow_runs (
        job_id TEXT NOT NULL REFERENCES rfq_jobs, revision TEXT NOT NULL,
        payload TEXT NOT NULL, PRIMARY KEY(job_id, revision)
    )""")


def address(cell):
    return cell.workbook_id, cell.sheet, cell.cell.upper()


def execute_workflow(plan, draft, paths, metadata, result, persist=lambda: None):
    sessions = {}
    calculated = {}
    resolutions = {}
    graph = {step.id: step.depends_on for step in plan.steps}
    steps = {step.id: step for step in plan.steps}
    ancestors = {}

    def working_path(key):
        if key not in sessions:
            sessions[key] = workbook_engine.load_session(str(paths[key]))["session_id"]
            if workbook_hash(paths[key]) != revisions[key]:
                raise ValueError("A source workbook changed before it could be copied.")
        return workbook_engine._session_path(sessions[key])

    def write(cell, value):
        key, sheet, coordinate = address(cell)
        with closing(load_workbook(working_path(key))) as book:
            set_value(book[sheet][coordinate], value)
            book.save(working_path(key))
        calculated.pop(key, None)

    def read(cell, step):
        key, sheet, coordinate = address(cell)
        with closing(load_workbook(working_path(key), read_only=True)) as book:
            raw = book[sheet][coordinate]
            if raw.data_type == "f":
                output = calculated.get(key, {}).get((sheet, coordinate))
                if output is None or output["step"] not in ancestors[step.id]:
                    raise ValueError(f"Add a preceding recalculation of {sheet}!{coordinate} as a dependency.")
                return output["value"]
            if raw.data_type == "e" or type(raw.value) not in (int, float, str, bool):
                raise ValueError(f"No usable value at {sheet}!{coordinate}.")
            return raw.value

    def resolve_reference(op, step):
        reference = op.reference.casefold()
        dependencies = inspect_dependencies(paths[op.workbook_id])["external"]
        matched = [entry for entry in dependencies if entry["reference"] and
                   entry["reference"]["filename"].casefold() == reference]
        if not matched:
            raise ValueError("Choose an existing direct workbook reference by filename.")
        resolved = resolutions.setdefault(op.workbook_id, {})
        calculated.pop(op.workbook_id, None)
        for entry in matched:
            ref = entry["reference"]
            source = WorkbookCell(workbook_id=op.reference_workbook_id, sheet=ref["sheet"], cell=ref["cell"])
            value = read(source, step)
            index = int(EXTERNAL_CELL.fullmatch(entry["formula"])[1]) - 1
            key = (entry["sheet"], entry["cell"])
            if key in resolved:
                raise ValueError("The same external input has more than one resolution.")
            resolved[key] = (index, source, value, step.id)
            result["transfers"].append({"step": step.id, "source": source.model_dump(),
                "destination": {"workbook_id": op.workbook_id, "sheet": key[0], "cell": key[1]},
                "value": value, "kind": "reference", "link_index": index})

    def recalculate(op, step):
        key = op.workbook_id
        path = working_path(key)
        resolved = {cell: value for cell, value in resolutions.get(key, {}).items() if value[3] in ancestors[step.id]}
        checkpoints = {(cell.sheet, cell.cell.upper()) for cell in op.outputs}
        with closing(load_workbook(path)) as book:
            dependencies = set().union(*(verify_dependencies(book, cell.model_dump(), resolved_external=resolved)
                                        for cell in op.outputs))
            if book._external_links:
                directory = path.parent / f"{sessions[key]}_links"
                rmtree(directory, ignore_errors=True)
                stage_external_links(book, directory, {(index, cell.sheet, cell.cell.upper()): value
                                     for index, cell, value, _ in resolved.values()})
                book.save(path)
        linked_inputs = dependencies & resolved.keys()
        response = workbook_engine.recalculate(sessions[key], checkpoint_cells=checkpoints | linked_inputs,
                                                 dependency_cells=dependencies)
        if not response["success"]:
            raise ValueError(response["error"])
        for sheet, cell in linked_inputs:
            value = resolved[(sheet, cell)][2]
            actual = response["checkpoint_results"][sheet][cell]["value"]
            if type(value) in (int, float) and type(actual) in (int, float):
                matches = isclose(actual, value, rel_tol=1e-12)
            else:
                matches = type(actual) is type(value) and actual == value
            if not matches:
                raise ValueError(f"Recalculation did not verify the approved link at {sheet}!{cell}.")
        outputs = calculated.setdefault(key, {})
        for sheet, cell in checkpoints:
            evidence = response["checkpoint_results"][sheet][cell]
            value = numeric(evidence["value"])
            outputs[(sheet, cell)] = {"step": step.id, "value": value}
            result["outputs"].append({"step": step.id, "workbook_id": key, "sheet": sheet, "cell": cell,
                                      "value": value, "formula": evidence["formula"]})

    revisions = {workbook.id: workbook.sha256 for workbook in plan.workbooks}
    try:
        with_workbooks = {}
        try:
            for key in paths:
                with_workbooks[key] = load_workbook(working_path(key))
            validate_operations(plan, with_workbooks, metadata)
        finally:
            for book in with_workbooks.values():
                book.close()

        completed = set(result["completed_steps"])
        for step_id in TopologicalSorter(graph).static_order():
            step = steps[step_id]
            ancestors[step_id] = set(step.depends_on).union(*(ancestors[parent] for parent in step.depends_on))
            if step_id in completed:
                # Restore completed mutations and verified outputs without repeating Excel calculations.
                for entry in result["inputs"]:
                    if entry["step"] == step_id:
                        write(WorkbookCell.model_validate(entry["destination"]), numeric(entry["value"]))
                for entry in result["transfers"]:
                    if entry["step"] != step_id:
                        continue
                    destination = WorkbookCell.model_validate(entry["destination"])
                    if entry["kind"] == "reference":
                        key, sheet, cell = address(destination)
                        resolutions.setdefault(key, {})[(sheet, cell)] = (
                            entry["link_index"], WorkbookCell.model_validate(entry["source"]), entry["value"], step_id)
                    else:
                        write(destination, entry["value"])
                if isinstance(step.operation, Recalculate):
                    for entry in result["outputs"]:
                        if entry["step"] == step_id:
                            calculated.setdefault(entry["workbook_id"], {})[(entry["sheet"], entry["cell"])] = entry
                continue
            result["current_step"] = step_id
            persist()
            decision = result.get("decisions", {}).get(step_id)
            if step.checkpoint_before and decision is None:
                result.update(status="paused", checkpoint=step.checkpoint_before.model_dump(),
                              requested_inputs=checkpoint_inputs(step, draft))
                return
            op = step.operation
            if isinstance(op, InspectWorkbook):
                working_path(op.workbook_id)
            elif isinstance(op, ResolveReference):
                resolve_reference(op, step)
            elif isinstance(op, WriteInputs):
                requests = checkpoint_inputs(step, draft)
                supplied = decision["values"] if decision else {}
                if any(item["key"] not in supplied for item in requests):
                    result.update(status="paused",
                                  checkpoint={"kind": "missing_input", "prompt": "Confirm the missing workbook inputs."},
                                  requested_inputs=requests)
                    return
                for cell in op.inputs:
                    candidates = input_candidates(op, cell, draft)
                    key = input_key(cell)
                    if key in supplied:
                        value = supplied[key]
                        unit = next(item["unit"] for item in requests if item["key"] == key)
                        evidence = [{"operator_note": decision["note"]}]
                    else:
                        _, answer = candidates[0]
                        value, unit = answer["value"], answer["unit"]
                        evidence = [{"row": row, "quote": answer["quote"]} for row, answer in candidates]
                    write(cell, numeric(value))
                    result["inputs"].append({"step": step_id, "destination": cell.model_dump(), "value": value,
                                             "unit": unit, "evidence": evidence})
            elif isinstance(op, Recalculate):
                recalculate(op, step)
            elif isinstance(op, ReadValues):
                for cell in op.cells:
                    result["outputs"].append({"step": step_id, **cell.model_dump(), "value": read(cell, step)})
            elif isinstance(op, TransferValue):
                value = read(op.source, step)
                write(op.destination, value)
                result["transfers"].append({"step": step_id, "source": op.source.model_dump(),
                                            "destination": op.destination.model_dump(), "value": value, "kind": "value"})
            elif isinstance(op, ExportWorkbook):
                result["requested_exports"].append(op.workbook_id)
            result["completed_steps"].append(step_id)
            persist()
        result.update(status="completed", current_step=None)
    finally:
        for session_id in sessions.values():
            path = workbook_engine._session_path(session_id)
            path.unlink(missing_ok=True)
            rmtree(path.parent / f"{session_id}_links", ignore_errors=True)


def input_key(cell):
    return ":".join(address(cell))


def input_candidates(op, cell, draft):
    return [(item["row"], answer) for item in draft["assignments"]
            if item["workbook_id"] == cell.workbook_id and (op.rfq_row is None or item["row"] == op.rfq_row)
            for answer in item["questions"] if answer["sheet"] == cell.sheet
            and answer["cell"].upper() == cell.cell.upper()]


def checkpoint_inputs(step, draft):
    op = step.operation
    if not isinstance(op, WriteInputs):
        return []
    requests = []
    for cell in op.inputs:
        candidates = input_candidates(op, cell, draft)
        values = {(answer["value"], answer["unit"]) for _, answer in candidates}
        if len(values) == 1 and all(value is not None for value, _ in values):
            continue
        units = {answer["unit"] for _, answer in candidates}
        if len(units) != 1 or not next(iter(units)):
            raise ValueError(f"Review the calculator mapping and unit for {cell.sheet}!{cell.cell}.")
        requests.append({"key": input_key(cell), **cell.model_dump(), "unit": next(iter(units))})
    return requests


def execute_approved(request, approval, continuation=False):
    registry = request.app.state.registry
    job_id = request.path_params["job_id"]
    with registry.connect() as connection:
        ensure_drafts(connection)
        ensure_runs(connection)
        _, _, _, _, _, _, context = job_context(request, connection)
    with claim_run(registry, job_id, approval.revision) as claimed:
        with registry.connect() as connection:
            record = connection.execute("SELECT context, payload FROM workbook_workflow_drafts WHERE job_id = ?",
                                        (job_id,)).fetchone()
            if record is None or record["context"] != context:
                raise ValueError("Generate a current workflow draft first.")
            draft = json.loads(record["payload"])
            if draft_revision(context, draft) != approval.revision:
                raise ValueError("The draft changed. Review its current revision before proceeding.")
            _, _, _, paths, _, metadata, latest_context = job_context(request, connection)
            if latest_context != context:
                raise ValueError("The job changed. Generate a current workflow draft first.")
            existing = connection.execute("SELECT payload FROM workbook_workflow_runs WHERE job_id = ? AND revision = ?",
                                          (job_id, approval.revision)).fetchone()
            if not claimed:
                raise ValueError("This workflow is already running.")
            if continuation:
                if not existing:
                    raise ValueError("Approve the workflow before continuing.")
                result = json.loads(existing["payload"])
                if result["current_step"] != approval.step_id:
                    raise ValueError("The workflow moved to a different step. Reload its current state.")
                if approval.action == "resume":
                    if result["status"] != "paused":
                        raise ValueError("Only a paused workflow can be resumed.")
                    expected = {item["key"] for item in result.get("requested_inputs", [])}
                    if expected != approval.values.keys():
                        raise ValueError("Provide a value for each requested input.")
                    if result["checkpoint"]["kind"] == "resolve_ambiguity" and not approval.note:
                        raise ValueError("Describe the approved decision before continuing.")
                    if result["checkpoint"]["kind"] == "missing_input" and not expected:
                        raise ValueError("Resolve the missing input in the workbook setup or mappings and generate a new plan.")
                    result.setdefault("decisions", {})[approval.step_id] = {
                        "note": approval.note, "values": {key: str(value) for key, value in approval.values.items()},
                    }
                elif result["status"] not in {"failed", "running"}:
                    raise ValueError("Retry is available for failed or interrupted workflow steps.")
            elif existing:
                return json.loads(existing["payload"])
            else:
                result = {"revision": approval.revision, "current_step": next(TopologicalSorter(
                    {step["id"]: step["depends_on"] for step in draft["plan"]["steps"]}).static_order()),
                          "completed_steps": [],
                          "inputs": [], "outputs": [], "transfers": [], "requested_exports": [],
                          "approved_draft": draft}
            result["status"] = "running"
            for key in ("error", "checkpoint", "requested_inputs"):
                result.pop(key, None)
            connection.execute("""INSERT INTO workbook_workflow_runs VALUES (?, ?, ?)
                ON CONFLICT(job_id, revision) DO UPDATE SET payload=excluded.payload""",
                (job_id, approval.revision, json.dumps(result)))

        committed = json.dumps(result)

        def persist():
            nonlocal committed
            snapshot = json.dumps(result)
            with registry.connect() as connection:
                connection.execute("UPDATE workbook_workflow_runs SET payload = ? WHERE job_id = ? AND revision = ?",
                                   (snapshot, job_id, approval.revision))
            committed = snapshot

        try:
            execute_workflow(WorkbookWorkflowPlan.model_validate(draft["plan"]), draft, paths, metadata, result, persist)
        except (ValueError, OSError, KeyError) as error:
            result = json.loads(committed)
            result.update(status="failed", error=str(error))
        except Exception:
            logger.exception("Unexpected workbook workflow failure for job %s", job_id)
            result = json.loads(committed)
            result.update(status="failed", error="The workbook workflow stopped due to an unexpected calculation error.")
        persist()
        return result


async def run_workbook_plan(request):
    return await catalog_action(request, WorkflowApproval, lambda approval: execute_approved(request, approval))


async def continue_workbook_plan(request):
    return await catalog_action(request, WorkflowContinuation,
                                lambda approval: execute_approved(request, approval, continuation=True))


def get_workbook_run(request):
    with request.app.state.registry.connect() as connection:
        ensure_runs(connection)
        record = connection.execute("SELECT payload FROM workbook_workflow_runs WHERE job_id = ? AND revision = ?",
                                    (request.path_params["job_id"], request.path_params["revision"])).fetchone()
    return JSONResponse(json.loads(record["payload"])) if record else JSONResponse({"run": None})
