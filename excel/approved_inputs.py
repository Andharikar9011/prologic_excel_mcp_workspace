"""Apply verified inputs to an isolated session while retaining Excel formulas."""

from contextlib import closing
from decimal import Decimal, InvalidOperation
import math
import re

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.workbook.external_link.external import (
    ExternalCell, ExternalRow, ExternalSheetData, ExternalSheetDataSet,
)

from . import workbook_engine


def numeric(value):
    try:
        result = float(Decimal(str(value)))
    except (InvalidOperation, ValueError, OverflowError) as exc:
        raise ValueError(f"Expected a finite numeric value, received {value!r}.") from exc
    if not math.isfinite(result):
        raise ValueError("Expected a finite numeric value.")
    return result


def external_value(item, upload_store):
    source = item["resolution"]
    if source["kind"] == "override":
        return numeric(source["value"])
    upload = upload_store.get(source["upload_id"], "supplement")
    from product_retrieval.registry import workbook_hash

    path = upload_store.path(upload)
    if workbook_hash(path) != source["sha256"]:
        raise ValueError("The approved supplementary workbook changed.")
    ref = item["reference"]
    with closing(load_workbook(path, read_only=True, data_only=True, keep_links=False)) as workbook:
        cell = workbook[ref["sheet"]][ref["cell"]]
        if cell.value is None or cell.data_type == "e":
            raise ValueError(f'The approved reference {ref["sheet"]}!{ref["cell"]} is unavailable.')
        if isinstance(cell.value, (float, int)) and not isinstance(cell.value, bool):
            return numeric(cell.value)
        if isinstance(cell.value, (str, bool)):
            return cell.value
        raise ValueError("Supplementary source cells must contain a number, text, or boolean.")


def set_value(cell, value):
    if isinstance(cell, MergedCell) or cell.data_type == "f":
        raise ValueError(f"{cell.parent.title}!{cell.coordinate} is a formula or merged cell.")
    cell.value = value
    if isinstance(value, str):
        cell.data_type = "s"


def prepare_session(session_id, snapshot, uploads):
    path = workbook_engine._session_path(session_id)
    values = {}
    with closing(load_workbook(path, keep_links=True)) as workbook:
        for field in snapshot["fields"]:
            cell = workbook[field["target_sheet"]][field["target_cell"]]
            source = field["candidates"][0]
            if source.get("kind") == "workbook":
                continue
            candidate = source["value"]
            expects_number = bool(field["expected_unit"]) or cell.data_type == "n" and cell.value is not None
            set_value(cell, numeric(candidate) if expects_number else candidate)
        for rate in snapshot["catalog_rates"]:
            field = rate["field"]
            set_value(workbook[field["sheet"]][field["cell"]], numeric(rate["product"]["price"]))

        for decision in snapshot.get("workbook_values", {}).get("decisions", []):
            if decision["action"] == "change":
                value = numeric(decision["value"]) if decision["kind"] == "number" else decision["value"]
                set_value(workbook[decision["sheet"]][decision["cell"]], value)

        source_cells = {}
        for item in snapshot["external"]:
            cell = workbook[item["sheet"]][item["cell"]]
            if cell.value != item["formula"] or not item["reference"]:
                raise ValueError(f"External formula changed at {item['sheet']}!{item['cell']}.")
            index = int(re.match(r"^=?'?\[(\d+)\]", cell.value)[1]) - 1
            if not 0 <= index < len(workbook._external_links):
                raise ValueError("The template external workbook link is missing.")
            ref = item["reference"]
            value = external_value(item, uploads)
            key = (index, ref["sheet"], ref["cell"])
            if key in source_cells and source_cells[key] != value:
                raise ValueError("Conflicting approvals for the same external source cell.")
            source_cells[key] = value
            values[(item["sheet"], item["cell"])] = value
        if workbook._external_links:
            stage_external_links(workbook, path.parent / f"{session_id}_links", source_cells)
        workbook.save(path)
    return values


def stage_external_links(workbook, directory, source_cells):
    """Bind formula links and their OOXML caches to approved local values."""
    directory.mkdir()
    for index, link in enumerate(workbook._external_links):
        destination = directory / f"approved-source-{index + 1}.xlsx"
        link.file_link.Target = destination.as_uri()
        entries = [(sheet, address, value) for (link_index, sheet, address), value in source_cells.items()
                   if link_index == index]
        # Unused template links point at an empty local target instead of network paths.
        link.externalBook.sheetDataSet = None
        if not entries:
            continue
        generated = Workbook()
        generated.remove(generated.active)
        data = {}
        for sheet, address, value in entries:
            names = link.externalBook.sheetNames.sheetName
            sheet_id = names.index(sheet)
            worksheet = generated[sheet] if sheet in generated.sheetnames else generated.create_sheet(sheet)
            cell = worksheet[address]
            set_value(cell, value)
            kind = "b" if isinstance(value, bool) else "str" if isinstance(value, str) else "n"
            encoded = str(int(value)) if kind == "b" else str(value)
            data.setdefault(sheet_id, {}).setdefault(cell.row, []).append(ExternalCell(r=address, t=kind, v=encoded))
        link.externalBook.sheetDataSet = ExternalSheetDataSet(sheetData=[
            ExternalSheetData(sheetId=sheet_id, row=[
                ExternalRow(r=row, cell=cells) for row, cells in sorted(rows.items())
            ])
            for sheet_id, rows in sorted(data.items())
        ])
        generated.save(destination)
        generated.close()


def verify_external_results(session_id, expected):
    with closing(load_workbook(workbook_engine._session_path(session_id), read_only=True, data_only=True)) as book:
        for (sheet, cell), approved in expected.items():
            actual = book[sheet][cell].value
            if isinstance(approved, float):
                matches = (isinstance(actual, (float, int)) and not isinstance(actual, bool)
                           and math.isclose(actual, approved, rel_tol=1e-12, abs_tol=0))
            else:
                matches = type(actual) is type(approved) and actual == approved
            if not matches:
                raise ValueError(f"{sheet}!{cell} did not recalculate to its approved external value.")


def restore_local_link_targets(session_id):
    """Rebase LibreOffice's relative links after moving its output into the session."""
    from pathlib import PurePosixPath
    from tempfile import NamedTemporaryFile
    from urllib.parse import unquote
    from xml.etree import ElementTree
    from zipfile import ZipFile

    path = workbook_engine._session_path(session_id)
    directory = path.parent / f"{session_id}_links"
    if not directory.is_dir():
        return
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        destination = path.parent / temporary.name
    try:
        with ZipFile(path) as source, ZipFile(destination, "w") as target:
            for entry in source.infolist():
                content = source.read(entry)
                if entry.filename.startswith("xl/externalLinks/_rels/") and entry.filename.endswith(".rels"):
                    tree = ElementTree.fromstring(content)
                    for relationship in tree:
                        filename = PurePosixPath(unquote(relationship.attrib.get("Target", ""))).name
                        approved = directory / filename
                        if not re.fullmatch(r"approved-source-[1-9]\d*\.xlsx", filename) or not approved.is_file():
                            raise ValueError("LibreOffice output contains an unapproved external workbook target.")
                        relationship.set("Target", approved.as_uri())
                    content = ElementTree.tostring(tree, encoding="utf-8", xml_declaration=True)
                target.writestr(entry, content)
        destination.replace(path)
    finally:
        destination.unlink(missing_ok=True)
