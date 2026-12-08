from pathlib import Path

import pytest
from openpyxl import Workbook

from excel import workbook_engine
from excel.workbook_engine import load_session, inspect_workbook, get_formula, recalculate, final_results

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "workbooks" / "input" / "slat_conveyor_source.xlsm"

def test_isolated_sessions_and_export(tmp_path, monkeypatch):
    monkeypatch.setattr(workbook_engine, "SESSION_DIR", tmp_path)
    before = SOURCE.read_bytes()
    first = load_session(str(SOURCE))
    second = load_session(str(SOURCE))
    assert first["working_file"] != second["working_file"]
    sid = first["session_id"]
    assert get_formula(sid, "Calculation sheet", "E57")["formula"].startswith("=")
    with pytest.raises(ValueError, match="overwrite formula"):
        workbook_engine.update_cells(sid, "Calculation sheet", {"E57": 0})
    with pytest.raises(FileExistsError):
        workbook_engine.export_session(sid, str(SOURCE))
    target = tmp_path / "export.xlsx"
    assert workbook_engine.export_session(sid, str(target)) == str(target)
    assert target.read_bytes() == Path(first["working_file"]).read_bytes()
    assert SOURCE.read_bytes() == before


def test_recalculation_rejects_excel_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(workbook_engine, "SESSION_DIR", tmp_path)
    source = tmp_path / "input.xlsx"
    workbook = Workbook()
    workbook.active["A1"] = "=1/0"
    workbook.save(source)
    session = load_session(str(source))
    before = Path(session["working_file"]).read_bytes()

    def convert(command, **kwargs):
        workbook.active["B1"] = "#DIV/0!"
        workbook.save(Path(command[-2]) / "workbook.xlsx")
        return workbook_engine.subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(workbook_engine.shutil, "which", lambda _: "soffice")
    monkeypatch.setattr(workbook_engine.subprocess, "run", convert)
    result = recalculate(session["session_id"])
    assert result["success"] is False
    assert result["formula_errors"] == [{"sheet": "Sheet", "cell": "B1", "error": "#DIV/0!"}]
    assert Path(session["working_file"]).read_bytes() == before


if __name__ == "__main__":
    session = load_session(str(SOURCE))
    sid = session["session_id"]
    print("Loaded:", sid)
    report = inspect_workbook(sid)
    print("Sheets:", report["sheet_count"], "Formulas:", report["total_formula_count"])
    print("E57 formula:", get_formula(sid, "Calculation sheet", "E57"))
    print("Recalculation:", recalculate(sid))
    print("Outputs:", final_results(sid, {
        "Calculation sheet": ["E57", "E58", "E74", "E75", "E39"],
        "Slat Conveyor_Work_out": ["O71"],
        "Slat Conveyor_Costing_Summary": ["L23"]
    }))
