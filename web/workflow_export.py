"""Assemble workflow deliverables from the approved run's committed journal."""

from contextlib import closing
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile

from openpyxl import load_workbook
from starlette.background import BackgroundTask
from starlette.responses import FileResponse, JSONResponse

from excel.approved_inputs import numeric, set_value

from .mappings import template
from .shared_export import add_sheet, append_values
from .workflow_execution import ensure_runs


SPREADSHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


def export_steps(run):
    completed = set(run["completed_steps"])
    return [step for step in run["approved_draft"]["plan"]["steps"]
            if step["id"] in completed and step["operation"]["kind"] == "export"
            and (run["status"] == "completed" or step["operation"].get("allow_partial", False))]


def workbook_run(request):
    with request.app.state.registry.connect() as connection:
        ensure_runs(connection)
        record = connection.execute(
            "SELECT payload FROM workbook_workflow_runs WHERE job_id = ? AND revision = ?",
            (request.path_params["job_id"], request.path_params["revision"]),
        ).fetchone()
    if record is None:
        raise LookupError("No saved workflow run was found.")
    return json.loads(record["payload"])


def workflow_audit(request):
    try:
        run = workbook_run(request)
    except LookupError as error:
        return JSONResponse({"error": str(error)}, status_code=404)
    return JSONResponse(run, headers={
        "Content-Disposition": f'attachment; filename="workflow-{run["revision"][:12]}-audit.json"',
        "Cache-Control": "no-store",
    })


def snapshot_at_export(book, run, step_id, workbook_id):
    """Restore writes in execution order and collect still-current formula caches."""
    snapshot = run["completed_steps"][:run["completed_steps"].index(step_id) + 1]
    caches = {}
    for step in snapshot:
        for entry in run["inputs"] + run["transfers"]:
            destination = entry["destination"]
            if entry["step"] != step or destination["workbook_id"] != workbook_id:
                continue
            caches.clear()
            if entry.get("kind") == "reference":
                continue
            value = entry["value"] if entry.get("kind") == "value" else numeric(entry["value"])
            set_value(book[destination["sheet"]][destination["cell"]], value)
        for entry in run["outputs"]:
            if entry["step"] == step and entry["workbook_id"] == workbook_id and entry.get("formula"):
                caches[(entry["sheet"], entry["cell"])] = numeric(entry["value"])
    return set(snapshot), caches


def append_audit(book, run, step_id, included):
    labels = {item["id"]: item["label"] for item in run["approved_draft"]["plan"]["workbooks"]}
    def location(cell):
        return f'{labels[cell["workbook_id"]]} [{cell["workbook_id"]}] · {cell["sheet"]}!{cell["cell"]}'

    audit = add_sheet(book, "Workflow Audit",
                      ["Record", "Step", "Source", "Destination", "Value", "Evidence"],
                      [22, 27, 56, 56, 24, 70])
    append_values(audit, ["Run revision", run["revision"]])
    append_values(audit, ["Run status", run["status"]])
    append_values(audit, ["Export step", step_id])
    for workbook in run["approved_draft"]["plan"]["workbooks"]:
        append_values(audit, ["Workbook revision", None, workbook["label"], workbook["id"], workbook["sha256"]])
    if run.get("error"):
        append_values(audit, ["Execution error", run.get("current_step"), None, None, None, run["error"]])
    for step in run["approved_draft"]["plan"]["steps"]:
        state = "In export snapshot" if step["id"] in included else (
            "Completed after export" if step["id"] in run["completed_steps"] else "Unfinished")
        append_values(audit, ["Step status", step["id"], step["title"], None, state])
    for item in run["inputs"]:
        if item["step"] in included:
            append_values(audit, ["Approved input", item["step"], None, location(item["destination"]), item["value"],
                                  json.dumps({"unit": item["unit"], "source": item["evidence"]}, ensure_ascii=False)])
    for item in run["transfers"]:
        if item["step"] in included:
            append_values(audit, ["External reference" if item["kind"] == "reference" else "Transfer",
                                  item["step"], location(item["source"]), location(item["destination"]), item["value"]])
    for item in run["outputs"]:
        if item["step"] in included:
            append_values(audit, ["Calculated output" if item.get("formula") else "Read value", item["step"],
                                  location(item), None, item["value"], item.get("formula")])
    for step, decision in run.get("decisions", {}).items():
        if step in included:
            append_values(audit, ["Checkpoint decision", step, None, None, None, json.dumps(decision, ensure_ascii=False)])
    if book._external_links:
        append_values(audit, ["External links", None, None, None, None,
                              "Original link targets are preserved. Verified values are recorded in this audit."])


def cache_verified_values(source, target, sheet_values, *, disable_link_updates):
    ns = "{" + SPREADSHEET_NS + "}"
    with ZipFile(source) as original, ZipFile(target, "w") as output:
        for entry in original.infolist():
            data = original.read(entry)
            values = sheet_values.get(entry.filename)
            if values:
                root = ElementTree.fromstring(data)
                for cell in root.iter(ns + "c"):
                    coordinate = cell.get("r")
                    if coordinate not in values or cell.find(ns + "f") is None:
                        continue
                    cached = cell.find(ns + "v")
                    if cached is None:
                        cached = ElementTree.SubElement(cell, ns + "v")
                    cell.set("t", "n")
                    cached.text = str(values[coordinate])
                data = ElementTree.tostring(root, encoding="utf-8")
            if disable_link_updates and entry.filename == "xl/workbook.xml":
                root = ElementTree.fromstring(data)
                properties = root.find(ns + "workbookPr")
                if properties is not None:
                    properties.set("updateLinks", "never")
                data = ElementTree.tostring(root, encoding="utf-8")
            output.writestr(entry, data)


def write_workflow_export(source, target, run, step):
    with closing(load_workbook(source, keep_links=True, keep_vba=source.suffix.lower() == ".xlsm")) as book:
        included, caches = snapshot_at_export(book, run, step["id"], step["operation"]["workbook_id"])
        append_audit(book, run, step["id"], included)
        book.calculation.fullCalcOnLoad = True
        if book._external_links:
            book.calculation.fullCalcOnLoad = False
        staged = target.with_name("uncached" + target.suffix)
        book.save(staged)
        sheet_values = {}
        for index, sheet in enumerate(book.worksheets, 1):
            values = {cell: value for (name, cell), value in caches.items() if sheet.title == name}
            if values:
                sheet_values[f"xl/worksheets/sheet{index}.xml"] = values
        cache_verified_values(staged, target, sheet_values, disable_link_updates=bool(book._external_links))


def download_workflow_workbook(request):
    temporary = None
    try:
        run = workbook_run(request)
        step_id = request.path_params["step_id"]
        step = next((entry for entry in export_steps(run) if entry["id"] == step_id), None)
        if step is None:
            raise LookupError("This export step is unavailable for the saved run.")
        workbook_id = step["operation"]["workbook_id"]
        workbook = next(item for item in run["approved_draft"]["plan"]["workbooks"] if item["id"] == workbook_id)
        source, digest = template(request, workbook_id)
        if digest != workbook["sha256"]:
            raise ValueError("The saved workbook revision is unavailable.")
        temporary = TemporaryDirectory(prefix="workflow-export-")
        title = re.sub(r"[^\w-]+", "-", workbook["label"]).strip("-")[:80] or "Costing"
        target = Path(temporary.name) / f"{title}-{step_id}-{run['revision'][:8]}{source.suffix.lower()}"
        write_workflow_export(source, target, run, step)
        if template(request, workbook_id)[1] != digest:
            raise ValueError("The workbook changed during export.")
        return FileResponse(target, filename=target.name, background=BackgroundTask(temporary.cleanup),
                            headers={"Cache-Control": "no-store"})
    except LookupError as error:
        if temporary:
            temporary.cleanup()
        return JSONResponse({"error": str(error)}, status_code=404)
    except (ValueError, OSError) as error:
        if temporary:
            temporary.cleanup()
        return JSONResponse({"error": str(error)}, status_code=400)
    except Exception:
        if temporary:
            temporary.cleanup()
        raise
