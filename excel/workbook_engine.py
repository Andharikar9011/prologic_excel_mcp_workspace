from __future__ import annotations

import re
import shutil
import subprocess
import uuid
from contextlib import closing
from tempfile import TemporaryDirectory
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils.cell import coordinate_from_string, column_index_from_string

ROOT = Path(__file__).resolve().parents[1]
SESSION_DIR = ROOT / "workbooks" / "sessions"
SESSION_DIR.mkdir(parents=True, exist_ok=True)

CELL_REF_RE = re.compile(r"(?:(?:'(?P<quoted_sheet>[^']+)'|(?P<sheet>[A-Za-z_][A-Za-z0-9_. ]*))!)?(?P<cell>\$?[A-Z]{1,3}\$?\d+)")
EXTERNAL_REF_RE = re.compile(r"\[[^\]]+\][^!]*!")


def _session_path(session_id: str) -> Path:
    path = (SESSION_DIR / f"{session_id}.xlsx").resolve()
    if SESSION_DIR.resolve() not in path.parents:
        raise ValueError("Invalid session id")
    return path


def _normalise_source(path: str) -> Path:
    p = Path(path).expanduser().resolve()
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(f"Workbook not found: {p}")
    if p.suffix.lower() not in {".xlsx", ".xlsm"}:
        raise ValueError("Only .xlsx and .xlsm workbooks are supported")
    return p


def load_session(file_path: str) -> dict[str, Any]:
    source = _normalise_source(file_path)
    session_id = uuid.uuid4().hex[:12]
    target = _session_path(session_id)
    # This workbook contains no VBA project, so an xlsx working copy is suitable for this POC.
    # The original source file remains untouched.
    wb = load_workbook(source, data_only=False, keep_links=True, keep_vba=(source.suffix.lower() == ".xlsm"))
    wb.save(target)
    return {
        "session_id": session_id,
        "source_file": str(source),
        "working_file": str(target),
        "sheets": wb.sheetnames,
        "note": "Created an isolated working copy. Original workbook was not modified.",
    }


def inspect_workbook(session_id: str) -> dict[str, Any]:
    path = _session_path(session_id)
    if not path.exists():
        raise FileNotFoundError(f"Unknown session: {session_id}")
    wb = load_workbook(path, data_only=False, keep_links=True)
    sheets = []
    total_formulas = 0
    external_formulas = []
    for ws in wb.worksheets:
        formulas = []
        nonempty = 0
        for row in ws.iter_rows():
            for cell in row:
                if cell.value is not None:
                    nonempty += 1
                    if isinstance(cell.value, str) and cell.value.startswith("="):
                        total_formulas += 1
                        formulas.append({"cell": cell.coordinate, "formula": cell.value})
                        if EXTERNAL_REF_RE.search(cell.value):
                            external_formulas.append({"sheet": ws.title, "cell": cell.coordinate, "formula": cell.value})
        sheets.append({
            "name": ws.title,
            "max_row": ws.max_row,
            "max_column": ws.max_column,
            "non_empty_cells": nonempty,
            "formula_count": len(formulas),
            "formula_examples": formulas[:8],
        })
    return {
        "session_id": session_id,
        "sheet_count": len(sheets),
        "total_formula_count": total_formulas,
        "sheets": sheets,
        "external_references": external_formulas,
        "warnings": ["External workbook references must be resolved or supplied before dependent outputs can be trusted."] if external_formulas else [],
    }


def _parse_refs(formula: str, current_sheet: str) -> list[dict[str, str]]:
    refs: list[dict[str, str]] = []
    for match in CELL_REF_RE.finditer(formula):
        sheet = match.group("quoted_sheet") or match.group("sheet") or current_sheet
        cell = match.group("cell").replace("$", "")
        # Ignore a bare token that is not actually a cell reference (regex already limits this).
        item = {"sheet": sheet.strip(), "cell": cell}
        if item not in refs:
            refs.append(item)
    return refs


def get_formula(session_id: str, sheet_name: str, cell_ref: str) -> dict[str, Any]:
    path = _session_path(session_id)
    wb = load_workbook(path, data_only=False, keep_links=True)
    if sheet_name not in wb.sheetnames:
        raise ValueError(f"Unknown sheet: {sheet_name}")
    ws = wb[sheet_name]
    value = ws[cell_ref].value
    if not (isinstance(value, str) and value.startswith("=")):
        return {"sheet": sheet_name, "cell": cell_ref, "value": value, "is_formula": False}
    refs = _parse_refs(value, sheet_name)
    details = []
    for ref in refs:
        if ref["sheet"] in wb.sheetnames:
            source_value = wb[ref["sheet"]][ref["cell"]].value
            details.append({**ref, "current_value_or_formula": source_value})
        else:
            details.append({**ref, "current_value_or_formula": None, "warning": "Referenced sheet may be external or unavailable"})
    return {"sheet": sheet_name, "cell": cell_ref, "formula": value, "dependencies": details}


def read_cells(session_id: str, sheet_name: str, cell_refs: list[str], values_only: bool = False) -> dict[str, Any]:
    path = _session_path(session_id)
    wb = load_workbook(path, data_only=values_only, keep_links=True)
    if sheet_name not in wb.sheetnames:
        raise ValueError(f"Unknown sheet: {sheet_name}")
    ws = wb[sheet_name]
    return {ref: ws[ref].value for ref in cell_refs}


def update_cells(session_id: str, sheet_name: str, updates: dict[str, Any]) -> dict[str, Any]:
    path = _session_path(session_id)
    wb = load_workbook(path, data_only=False, keep_links=True)
    if sheet_name not in wb.sheetnames:
        raise ValueError(f"Unknown sheet: {sheet_name}")
    ws = wb[sheet_name]
    changed = []
    for ref, value in updates.items():
        old = ws[ref].value
        if ws[ref].data_type == "f":
            raise ValueError(f"Refusing to overwrite formula cell {sheet_name}!{ref}")
        ws[ref] = value
        changed.append({"cell": ref, "old_value": old, "new_value": value})
    wb.calculation.fullCalcOnLoad = True
    wb.calculation.forceFullCalc = True
    wb.calculation.calcMode = "auto"
    wb.save(path)
    return {"session_id": session_id, "sheet": sheet_name, "updated": changed}


def recalculate(session_id: str, *, checkpoint_cells=None, dependency_cells=None) -> dict[str, Any]:
    path = _session_path(session_id)
    if not path.exists():
        raise FileNotFoundError(f"Unknown session: {session_id}")
    soffice = shutil.which("libreoffice") or shutil.which("soffice")
    if not soffice:
        return {"success": False, "error": "LibreOffice was not found. Install LibreOffice to recalculate formulas."}
    with TemporaryDirectory(prefix=f"recalc_{session_id}_", dir=SESSION_DIR) as temp:
        job_dir = Path(temp)
        input_dir = job_dir / "input"
        output_dir = job_dir / "output"
        input_dir.mkdir()
        output_dir.mkdir()
        temp_in = input_dir / "workbook.xlsx"
        shutil.copy2(path, temp_in)
        cmd = [
            soffice, "-env:UserInstallation=" + (job_dir / "lo_profile").as_uri(),
            "--headless", "--convert-to", "xlsx", "--outdir", str(output_dir), str(temp_in),
        ]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        except subprocess.TimeoutExpired:
            return {"success": False, "error": "LibreOffice recalculation timed out after 90 seconds."}
        recalculated = output_dir / "workbook.xlsx"
        if result.returncode != 0 or not recalculated.exists():
            return {"success": False, "stdout": result.stdout, "stderr": result.stderr,
                    "error": "LibreOffice recalculation did not produce an output file."}
        try:
            original_formulas = _workbook_formulas(path)
            formulas = _workbook_formulas(recalculated)
            compared = formulas.keys() | original_formulas.keys() if dependency_cells is None else dependency_cells
            changed = [cell for cell in sorted(compared) if
                       _normalize_external_index(formulas.get(cell, "")) !=
                       _normalize_external_index(original_formulas.get(cell, ""))]
            if changed:
                sheet, address = changed[0]
                return {"success": False, "error": f"Recalculation changed workbook formulas at {sheet}!{address}."}

            with closing(load_workbook(recalculated, read_only=True, data_only=True)) as values:
                errors = [
                    {"sheet": sheet.title, "cell": cell.coordinate, "error": cell.value}
                    for sheet in values for row in sheet.iter_rows() for cell in row
                    if cell.data_type == "e"
                ]
                checkpoint_results = {}
                if dependency_cells is not None:
                    for sheet, cell in checkpoint_cells:
                        checkpoint_results.setdefault(sheet, {})[cell] = {
                            "value": values[sheet][cell].value,
                            "formula": original_formulas.get((sheet, cell)),
                        }
            external = [
                {"sheet": sheet, "cell": cell, "formula": formula}
                for (sheet, cell), formula in formulas.items() if EXTERNAL_REF_RE.search(formula)
            ]
            warnings = ["External workbook references require human verification."] if external else []
            error_scope = dependency_cells if dependency_cells is not None else checkpoint_cells
            blocking_errors = errors if error_scope is None else [
                error for error in errors if (error["sheet"], error["cell"]) in error_scope
            ]
            if blocking_errors:
                return {"success": False, "error": "Recalculation produced Excel errors.",
                        "formula_errors": blocking_errors, "external_references": external, "warnings": warnings}
            if dependency_cells is None:
                recalculated.replace(path)
            elif any(formulas.get(cell) != original_formulas.get(cell)
                     for cell in formulas.keys() | original_formulas.keys()):
                warnings.append("LibreOffice changed formulas outside the reviewed calculation. "
                                "The converted workbook was discarded.")
        except Exception as exc:
            return {"success": False, "error": f"Could not validate recalculated workbook: {exc}"}
    return {
        "success": True, "session_id": session_id, "working_file": str(path),
        "stdout": result.stdout.strip(), "stderr": result.stderr.strip(),
        "formula_errors": [], "external_references": external, "warnings": warnings,
        "other_formula_errors": errors if checkpoint_cells is not None else [],
        **({"checkpoint_results": checkpoint_results} if dependency_cells is not None else {}),
    }


def _workbook_formulas(path: Path) -> dict[tuple[str, str], str]:
    with closing(load_workbook(path, read_only=True, data_only=False)) as workbook:
        return {
            (sheet.title, cell.coordinate): cell.value
            for sheet in workbook for row in sheet.iter_rows() for cell in row
            if isinstance(cell.value, str) and cell.data_type == "f"
        }


def _normalize_external_index(formula: str) -> str:
    return EXTERNAL_REF_RE.sub(lambda match: re.sub(r"\[\d+\]", "[]", match[0], count=1), formula)


def final_results(session_id: str, cells: dict[str, list[str]]) -> dict[str, Any]:
    path = _session_path(session_id)
    wb_values = load_workbook(path, data_only=True, keep_links=True)
    wb_formulas = load_workbook(path, data_only=False, keep_links=True)
    result: dict[str, Any] = {}
    for sheet, refs in cells.items():
        if sheet not in wb_values.sheetnames:
            result[sheet] = {"error": "Unknown sheet"}
            continue
        result[sheet] = {}
        for ref in refs:
            result[sheet][ref] = {
                "value": wb_values[sheet][ref].value,
                "formula": wb_formulas[sheet][ref].value if isinstance(wb_formulas[sheet][ref].value, str) and wb_formulas[sheet][ref].value.startswith("=") else None,
            }
    wb_values.close(); wb_formulas.close()
    return {"session_id": session_id, "results": result}


def export_session(session_id: str, destination: str | None = None) -> str:
    path = _session_path(session_id)
    if not path.exists():
        raise FileNotFoundError(f"Unknown session: {session_id}")
    target = Path(destination).expanduser().resolve() if destination else ROOT / "workbooks" / f"slat_conveyor_result_{session_id}.xlsx"
    target.parent.mkdir(parents=True, exist_ok=True)
    with path.open("rb") as source, target.open("xb") as output:
        try:
            shutil.copyfileobj(source, output)
        except OSError:
            output.close()
            target.unlink(missing_ok=True)
            raise
    return str(target)
