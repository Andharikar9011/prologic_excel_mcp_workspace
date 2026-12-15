"""History and artifacts for approved costing runs."""

import json
from pathlib import Path, PurePosixPath
import re
from tempfile import TemporaryDirectory
from urllib.parse import unquote
from xml.etree import ElementTree
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from starlette.background import BackgroundTask
from starlette.responses import FileResponse, JSONResponse

from excel import workbook_engine
from product_retrieval.registry import workbook_hash

from .calculation import create_schema
from .runs import ensure_runs_table


def run_history(request):
    try:
        offset = int(request.query_params.get("offset", 0))
        if not 0 <= offset <= 10000:
            raise ValueError
    except ValueError:
        return JSONResponse({"error": "Invalid history page."}, status_code=400)
    with request.app.state.registry.connect() as connection:
        ensure_runs_table(connection)
        create_schema(connection)
        rows = connection.execute("""
            SELECT r.run_id, r.approved_at, r.snapshot_json, c.status, c.updated_at, c.result_json
            FROM costing_runs r LEFT JOIN run_calculations c USING (run_id)
            ORDER BY r.run_id DESC LIMIT 26 OFFSET ?
        """, (offset,)).fetchall()
    results = []
    for row in rows[:25]:
        snapshot = json.loads(row["snapshot_json"])
        results.append({
            "run_id": row["run_id"], "approved_at": row["approved_at"],
            "status": row["status"] or "approved",
            "updated_at": row["updated_at"], "rfq": snapshot["rfq"],
            "mapping_version": snapshot["mapping_version"],
            "result": json.loads(row["result_json"]) if row["result_json"] else None,
            "outputs": snapshot.get("outputs", []),
            "inputs": [
                {"label": field["label"], "sheet": field["target_sheet"], "cell": field["target_cell"],
                 "value": field["candidates"][0]["value"], "unit": field["candidates"][0]["unit"]}
                for field in snapshot.get("fields", []) if field.get("candidates")
            ],
        })
    return JSONResponse({"runs": results, "offset": offset, "has_more": len(rows) > 25 and offset < 10000})


def portable_workbook(source: Path, destination: Path, links: Path) -> dict[str, Path]:
    """Copy the calculated package while rebasing external relationships."""
    approved = {}
    with ZipFile(source) as workbook, ZipFile(destination, "w") as export:
        for entry in workbook.infolist():
            contents = workbook.read(entry)
            if entry.filename.startswith("xl/externalLinks/_rels/") and entry.filename.endswith(".rels"):
                tree = ElementTree.fromstring(contents)
                for relation in tree:
                    old_target = relation.attrib.get("Target", "")
                    filename = PurePosixPath(unquote(old_target)).name
                    if not re.fullmatch(r"approved-source-[1-9]\d*\.xlsx", filename):
                        raise ValueError("The workbook has an external link outside its approved snapshots.")
                    path = links / filename
                    if not path.is_file() or not path.resolve().is_relative_to(links.resolve()):
                        raise ValueError("An approved supplementary snapshot is missing.")
                    relative = f"approved-sources/{filename}"
                    approved[relative] = path
                    relation.set("Target", relative)
                contents = ElementTree.tostring(tree, encoding="utf-8", xml_declaration=True)
            export.writestr(entry, contents)
    return approved


def download_run(request):
    run_id = request.path_params["run_id"]
    kind = request.path_params["artifact"]
    types = {
        "workbook": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "audit": "application/json",
        "bundle": "application/zip",
    }
    if kind not in types:
        return JSONResponse({"error": "Unknown download."}, status_code=404)
    with request.app.state.registry.connect() as connection:
        ensure_runs_table(connection)
        create_schema(connection)
        row = export_row(connection, run_id)
    if row is None:
        return JSONResponse({"error": "Unknown run."}, status_code=404)
    if row["status"] != "completed" or not row["session_id"]:
        return JSONResponse({"error": "Downloads are available after successful validation."}, status_code=409)

    temp = TemporaryDirectory(prefix="costing-download-")
    try:
        folder = Path(temp.name)
        workbook, audit, sources = write_run_artifacts(run_id, row, folder)
        bundle = folder / f"costing-run-{run_id}.zip"
        if kind == "bundle":
            with ZipFile(bundle, "w", compression=ZIP_DEFLATED) as archive:
                archive.write(workbook, workbook.name)
                archive.write(audit, audit.name)
                for name, path in sources.items():
                    archive.write(path, name)
        artifact = {"workbook": workbook, "audit": audit, "bundle": bundle}[kind]
        return FileResponse(artifact, media_type=types[kind], filename=artifact.name,
                            headers={"Cache-Control": "no-store"}, background=BackgroundTask(temp.cleanup))
    except FileNotFoundError as exc:
        temp.cleanup()
        return JSONResponse({"error": str(exc)}, status_code=404)
    except (OSError, ValueError, BadZipFile, ElementTree.ParseError) as exc:
        temp.cleanup()
        return JSONResponse({"error": str(exc)}, status_code=409)
    except Exception:
        temp.cleanup()
        raise

def export_row(connection, run_id):
    return connection.execute("""
        SELECT r.approved_at, r.snapshot_json, c.status, c.updated_at, c.session_id, c.result_json
        FROM costing_runs r LEFT JOIN run_calculations c USING (run_id)
        WHERE r.run_id = ?
    """, (run_id,)).fetchone()


def write_run_artifacts(run_id, row, folder):
    session_id = row["session_id"]
    source = workbook_engine._session_path(session_id)
    if not source.is_file():
        raise FileNotFoundError("The calculated workbook is missing from this workspace.")
    workbook = folder / f"costing-run-{run_id}.xlsx"
    sources = portable_workbook(source, workbook, source.parent / f"{session_id}_links")
    audit = folder / f"costing-run-{run_id}-audit.json"
    audit.write_text(json.dumps({
        "run_id": run_id, "status": row["status"], "approved_at": row["approved_at"],
        "completed_at": row["updated_at"], "approved_inputs": json.loads(row["snapshot_json"]),
        "calculation": json.loads(row["result_json"]),
        "artifacts": {
            "workbook": {"filename": workbook.name, "sha256": workbook_hash(workbook)},
            "external_sources": [
                {"filename": name, "sha256": workbook_hash(path)} for name, path in sorted(sources.items())
            ],
        },
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return workbook, audit, sources
