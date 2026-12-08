"""Edit a structured RFQ by saving a new workbook version."""

from contextlib import closing
import math
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.utils.cell import coordinate_from_string
from pydantic import BaseModel, ConfigDict, Field
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse

from product_retrieval.indexer import normalized
from product_retrieval.registry import workbook_hash

from .catalogs import catalog_action
from .rfq import MAX_ROWS, find_table_header
from .uploads import MAX_BYTES

EDITABLE = {".xlsx", ".xlsm"}
NUMBER = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?")


class EditRow(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    sheet: str | None = Field(default=None, max_length=31)
    cell: str | None = Field(default=None, pattern=r"^[A-Z]{1,3}[1-9][0-9]{0,6}$")
    label: str = Field(min_length=1, max_length=180)
    value: str = Field(default="", max_length=10000)
    unit: str = Field(default="", max_length=80)


class RfqEdits(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rfq_id: str = Field(min_length=1, max_length=64)
    rows: list[EditRow] = Field(min_length=1, max_length=200)


def edit_cell(target, value, *, numeric=False):
    previous = "" if target.value is None else str(target.value)
    if previous == value:
        return
    if isinstance(target, MergedCell) or target.data_type == "f":
        raise ValueError(f"{target.parent.title}!{target.coordinate} is a formula or merged cell.")
    if not value:
        target.value = None
    elif numeric and NUMBER.fullmatch(value) and math.isfinite(float(value)):
        target.value = float(value)
    else:
        target.value = value
        target.data_type = "s"


def update_workbook(book, rows):
    tables = {}
    for sheet in book.worksheets:
        hit = find_table_header(enumerate(sheet.iter_rows(max_row=min(20, sheet.max_row), max_col=min(40, sheet.max_column)), 1))
        if hit:
            tables[sheet.title] = hit
    if not tables:
        raise ValueError("No RFQ table found. Add Field and Value headers to the workbook first.")
    used = set()
    for edit in rows:
        sheet_name = edit.sheet or next(iter(tables))
        if sheet_name not in tables:
            raise ValueError("Choose a worksheet containing an RFQ table.")
        sheet = book[sheet_name]
        header_row, columns = tables[sheet_name]
        field_column, value_column = columns["field"] + 1, columns["value"] + 1
        if edit.cell:
            column, row = coordinate_from_string(edit.cell)
            if (column != sheet.cell(header_row, value_column).column_letter
                    or not header_row < row <= min(sheet.max_row, header_row + MAX_ROWS)
                    or not normalized(str(sheet.cell(row, field_column).value or ""))):
                raise ValueError("Choose an existing RFQ data row.")
        else:
            row = max(header_row, sheet.max_row) + 1
            if row > min(1048576, header_row + MAX_ROWS):
                raise ValueError("The RFQ table has reached its row limit.")
        if (sheet_name, row) in used:
            raise ValueError("Supply one edit per RFQ row.")
        used.add((sheet_name, row))
        if edit.unit and "unit" not in columns:
            column = sheet.max_column + 1
            if column > 40:
                raise ValueError("Add a Unit header within the first 40 columns.")
            sheet.cell(header_row, column, "Unit")
            columns["unit"] = column - 1
        edit_cell(sheet.cell(row, field_column), edit.label)
        value = sheet.cell(row, value_column)
        edit_cell(value, edit.value, numeric=value.value is None or value.data_type == "n")
        if "unit" in columns:
            edit_cell(sheet.cell(row, columns["unit"] + 1), edit.unit)


async def save_rfq_edits(request: Request):
    def save(data):
        store = request.app.state.uploads
        item = store.get(data.rfq_id, "rfq")
        source = store.path(item)
        if source.suffix.lower() not in EDITABLE:
            raise ValueError("Save RFQ edits in XLSX or XLSM. To edit another format, first upload an XLSX copy.")
        if workbook_hash(source) != item["sha256"]:
            raise ValueError("The RFQ changed. Upload the current file before editing.")
        with NamedTemporaryFile(dir=store.root("rfq"), delete=False) as stream:
            temp = Path(stream.name)
        try:
            with closing(load_workbook(source, keep_vba=source.suffix.lower() == ".xlsm", keep_links=True)) as book:
                update_workbook(book, data.rows)
                book.save(temp)
            if temp.stat().st_size > MAX_BYTES:
                raise ValueError("The edited RFQ exceeds the 25 MB upload limit.")
            return store.save(temp, "rfq", item["filename"], item["upload_id"])
        finally:
            temp.unlink(missing_ok=True)

    return await catalog_action(request, RfqEdits, save, 201)


def download_rfq(request: Request):
    store = request.app.state.uploads
    try:
        item = store.get(request.path_params["upload_id"], "rfq")
        path = store.path(item)
        if not path.is_file():
            raise ValueError("RFQ file is unavailable.")
    except ValueError as failure:
        return JSONResponse({"error": str(failure)}, status_code=404)
    return FileResponse(path, filename=item["filename"], headers={"Cache-Control": "no-store"})
