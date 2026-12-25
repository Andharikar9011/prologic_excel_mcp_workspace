"""Export saved shared-workbook costing results with source and review evidence."""

from collections import defaultdict
from contextlib import closing
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.hyperlink import Hyperlink
from starlette.background import BackgroundTask
from starlette.responses import FileResponse, JSONResponse

from excel.workbook_engine import EXTERNAL_REF_RE
from product_retrieval.registry import workbook_hash

from .calculator_mappings import load_calculator_set
from .mappings import template
from .shared_calculation import SharedCalculation, approved_review


def append_values(sheet, values, formulas=None):
    sheet.append(values)
    for cell in sheet[sheet.max_row]:
        if isinstance(cell.value, str) and cell.column not in (formulas or ()):
            cell.data_type = "s"


def add_sheet(book, title, headers, widths):
    name = title
    suffix = 2
    while name.casefold() in {existing.casefold() for existing in book.sheetnames}:
        name = f"{title} ({suffix})"
        suffix += 1
    sheet = book.create_sheet(name)
    append_values(sheet, headers)
    sheet.freeze_panes = "A2"
    for cell, width in zip(sheet[1], widths):
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="23456B")
        sheet.column_dimensions[cell.column_letter].width = width
    return sheet


def number(value):
    return Decimal(value) if value is not None else None


def write_export(source, target, saved):
    result = saved["result"]
    review = saved["review"]
    with closing(load_workbook(source, keep_links=True, keep_vba=source.suffix.lower() == ".xlsm")) as book:
        original_sheets = tuple(book.worksheets)
        final = add_sheet(book, "Finalized Calculations",
                          ["Calculation ID", "RFQ rows", "Calculator", "Count per unit",
                           "Approved inputs and units", "Output sheet", "Output cell", "Source formula",
                           "Component unit cost", "Cost unit", "Combined unit cost"],
                          [19, 30, 24, 18, 46, 25, 15, 36, 22, 20, 22])
        summary = add_sheet(book, "Costing Summary",
                            ["Section", "RFQ sheet", "RFQ row", "Description", "Quantity", "Quantity unit",
                             "Calculation ID", "Unit cost", "Cost unit", "Extended cost", "Status", "Reason"],
                            [30, 20, 12, 60, 14, 17, 19, 19, 17, 19, 19, 58])
        audit = add_sheet(book, "Costing Audit", ["Topic", "Details"], [28, 100])
        by_row = {}
        for index, group in enumerate(result["completed"], 1):
            identifier = f"C{index:04}"
            start = final.max_row + 1
            unit_cost = number(group["unit_cost"])
            unit = group["components"][0]["output"]["unit"]
            source_rows = ", ".join(f'{line["sheet"]}!{line["row"]}' for line in group["lines"])
            for component, config in zip(group["components"], group["configuration"]["components"]):
                output = component["output"]
                inputs = [{
                    "cell": f'{item["field"]["sheet"]}!{item["field"]["cell"]}',
                    "value": item["value"], "unit": item["field"]["unit"], "decision": item["decision"],
                    **({"source": item["source"]} if item.get("source") else {}),
                } for item in config["inputs"]]
                if config.get("cost_source"):
                    inputs.append({"cost_source": config["cost_source"]})
                if config.get("workbook"):
                    inputs.append({"workbook": config["workbook"]})
                append_values(final, [
                    identifier, source_rows if final.max_row + 1 == start else None,
                    config.get("workbook", {}).get("calculator_id", component["calculator_id"]), component["count"],
                    json.dumps(inputs, ensure_ascii=False), output["sheet"], output["cell"],
                    output["formula"], number(component["unit_cost"]), output["unit"],
                    unit_cost if final.max_row + 1 == start else None,
                ])
            for line in group["lines"]:
                by_row[(line["sheet"], line["row"])] = (identifier, start, unit, line["quantity"], "Calculated", None)

        for group in result["blocked"]:
            reason = "; ".join(dict.fromkeys(
                entry.get("error", entry["status"]) for entry in group["components"]
                if entry["status"] != "completed"
            ))
            for line in group["lines"]:
                by_row[(line["sheet"], line["row"])] = (None, None, None, line["quantity"], "Blocked", reason)
        for row in result["pending"]:
            line = row["line"]
            reason = "; ".join(question["prompt"] for question in row["pending"])
            by_row[(line["sheet"], line["row"])] = (None, None, None, row["quantity"], "Unresolved", reason)

        units = defaultdict(str)
        final_name = final.title.replace("'", "''")
        for line in saved["import"]["lines"]:
            index = summary.max_row + 1
            heading = line["status"] == "heading"
            identifier, calc_row, unit, quantity, status, reason = by_row.get(
                (line["sheet"], line["row"]),
                (None, None, None, line["quantity"], "Section" if heading else "Unresolved",
                 None if heading else line["reason"]),
            )
            append_values(summary, [
                line["section"], line["sheet"], line["row"], line["description"], number(quantity), line["unit"],
                identifier, f"='{final_name}'!K{calc_row}" if calc_row else None, unit,
                f"=E{index}*H{index}" if calc_row else None, status, reason,
            ], formulas={8, 10})
            if calc_row:
                units[unit.strip().casefold()] = unit
                link = summary.cell(index, 7)
                link.hyperlink = Hyperlink(ref=link.coordinate, location=f"'{final_name}'!A{calc_row}")
                link.style = "Hyperlink"
        last = summary.max_row
        summary.auto_filter.ref = f"A1:L{last}"
        for unit in units.values():
            index = summary.max_row + 1
            # Escape Excel's criteria wildcards and force an equality comparison.
            criteria = f'SUBSTITUTE(SUBSTITUTE(SUBSTITUTE(I{index},"~","~~"),"*","~*"),"?","~?")'
            append_values(summary, [None, None, None, "Calculated subtotal", None, None, None, None, unit,
                                    f'=SUMIF(I2:I{last},"="&{criteria},J2:J{last})'], formulas={10})
        missing = sum(line["status"] != "heading" and
                      by_row.get((line["sheet"], line["row"]), (None,))[0] is None
                      for line in saved["import"]["lines"])
        append_values(summary, [None, None, None, f"Rows excluded from subtotals: {missing}"])

        append_values(audit, ["Source RFQ", saved["import"]["filename"]])
        append_values(audit, ["Source RFQ checksum", saved["import"]["source_sha256"]])
        append_values(audit, ["Costing workbook checksum", review["template_sha256"]])
        append_values(audit, ["Mapping version", review["mapping_version"]])
        append_values(audit, ["Review version", review["version"]])
        append_values(audit, ["Review context", review["context"]])
        append_values(audit, ["Calculation result", result["result_id"]])
        warnings = set()
        for sheet in original_sheets:
            for cell in sheet._cells.values():
                expression = cell.value if isinstance(cell.value, str) else getattr(cell.value, "text", "")
                if cell.data_type == "e" or cell.data_type == "f" and "#REF!" in expression:
                    warnings.add(f"{sheet.title}!{cell.coordinate}: existing Excel error")
                if cell.data_type == "f" and EXTERNAL_REF_RE.search(expression):
                    warnings.add(f"{sheet.title}!{cell.coordinate}: external workbook reference")
        for group in result["completed"] + result["blocked"]:
            for component in group["components"]:
                warnings.update(component.get("warnings", []))
                for item in component.get("other_formula_errors", []):
                    warnings.add(f'{item["sheet"]}!{item["cell"]}: {item["error"]}')
        for warning in sorted(warnings):
            append_values(audit, ["Workbook warning", warning])
        prompt = review["codex_prompt"]
        for start in range(0, len(prompt), 30000):
            append_values(audit, [f"Codex prompt (part {start // 30000 + 1})", prompt[start:start + 30000]])
        book.active = summary
        book.calculation.fullCalcOnLoad = True
        book.save(target)


def saved_run(request):
    job_id = request.path_params["job_id"]
    result_id = request.path_params["result_id"]
    with request.app.state.registry.connect() as connection:
        try:
            row = connection.execute("SELECT payload FROM shared_workbook_runs WHERE job_id = ? AND result_id = ?",
                                     (job_id, result_id)).fetchone()
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc):
                raise
            row = None
    if row is None:
        raise LookupError("Run shared costing first. No saved result was found.")
    saved = json.loads(row["payload"])
    data = SharedCalculation.model_validate(saved["request"])
    mapping = load_calculator_set(request, data.template_id, data.mapping_version)
    source, digest = template(request, data.template_id)
    if digest != saved["review"]["template_sha256"]:
        raise ValueError("The costing workbook changed. Review and calculate again.")
    with request.app.state.registry.connect() as connection:
        approved_review(request, connection, data, mapping)
    return saved, data, mapping, source, digest


def shared_workbook_status(request):
    try:
        saved, _, _, _, _ = saved_run(request)
        return JSONResponse(saved["result"])
    except LookupError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    except (ValueError, FileNotFoundError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


def download_shared_workbook(request):
    temp = None
    try:
        saved, data, mapping, source, digest = saved_run(request)
        result_id = saved["result"]["result_id"]
        temp = TemporaryDirectory(prefix="shared-costing-")
        suffix = source.suffix.lower()
        if suffix not in {".xlsx", ".xlsm"}:
            raise ValueError("Shared workbook export requires an XLSX or XLSM template.")
        target = Path(temp.name) / f"Costing-{result_id[:8]}{suffix}"
        write_export(source, target, saved)
        if workbook_hash(source) != digest:
            raise ValueError("The costing workbook changed during export.")
        with request.app.state.registry.connect() as connection:
            approved_review(request, connection, data, mapping)
        return FileResponse(target, filename=target.name, background=BackgroundTask(temp.cleanup))
    except LookupError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    except (ValueError, FileNotFoundError) as exc:
        if temp:
            temp.cleanup()
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception:
        if temp:
            temp.cleanup()
        raise
