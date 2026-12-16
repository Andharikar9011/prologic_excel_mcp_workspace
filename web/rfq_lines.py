"""Preserve spreadsheet RFQ lines independently of extracted product groups."""

from decimal import Decimal, InvalidOperation
import json
import re
from typing import Annotated

from openpyxl.utils import column_index_from_string, get_column_letter
from pydantic import Field, model_validator

from product_retrieval.spreadsheets import READABLE_SPREADSHEETS, open_spreadsheet
from rfq_analysis.contracts import Record

Column = Annotated[str, Field(pattern=r"^[A-Z]{1,3}$")]


class LineLayout(Record):
    sheet: str
    first_row: int = Field(ge=1, le=1048576)
    last_row: int = Field(ge=1, le=1048576)
    description: Column
    quantity: Column
    unit: Column | None = None
    dimensions: dict[str, Column] = Field(default_factory=dict, max_length=32)
    heading_rows: set[int] = Field(default_factory=set)

    @model_validator(mode="after")
    def check_range(self):
        if not 0 <= self.last_row - self.first_row < 10000:
            raise ValueError("Select a range of up to 10,000 rows.")
        if any(not self.first_row <= row <= self.last_row for row in self.heading_rows):
            raise ValueError("Section headings must be inside the selected range.")
        return self


DESCRIPTION_HEADERS = {"description", "item description", "product description", "tool description",
                       "product", "item", "tool", "equipment", "item name", "product name", "part description"}
QUANTITY_HEADERS = {"quantity", "qty", "required qty", "required quantity", "order qty"}
UNIT_HEADERS = {"unit", "units", "uom", "unit of measure", "quantity unit"}
NUMBER_HEADERS = {"sr no", "s no", "serial no", "serial number", "item no", "item number", "line no", "no"}
DIMENSION_HEADER = re.compile(r"^(?:overall )?(?:length|width|height|diameter|radius|depth|thickness|stroke|pitch|angle)(?:\s.*)?$")


def suggest_line_layout(sheet):
    """Identify a tool-list header and the occupied range in its primary columns."""
    max_row = min(sheet.max_row or 10001, 10001)
    max_col = min(sheet.max_column or 256, 256)
    header = None
    rows_with_values = []
    item_rows = []
    heading_candidates = []
    for number, row in enumerate(sheet.iter_rows(max_row=max_row, max_col=max_col, values_only=True), 1):
        present = {index: value for index, value in enumerate(row) if value is not None and str(value).strip()}
        if not present:
            continue
        rows_with_values.append(number)
        if header is None and number <= 100:
            labels = [(index, str(value).strip(), re.sub(r"[^a-z0-9]+", " ", str(value).casefold()).strip())
                      for index, value in present.items()]
            descriptions = [index for index, _, label in labels if label in DESCRIPTION_HEADERS]
            quantities = [index for index, _, label in labels if label in QUANTITY_HEADERS]
            if descriptions and quantities:
                desc, qty = min(((d, q) for d in descriptions for q in quantities),
                                key=lambda pair: (abs(pair[0] - pair[1]), pair[0]))
                unit = next((index for index, _, label in labels if label in UNIT_HEADERS), None)
                serial = next((index for index, _, label in labels if label in NUMBER_HEADERS and index < desc), None)
                dimensions = {raw: get_column_letter(index + 1) for index, raw, label in labels
                              if label and DIMENSION_HEADER.fullmatch(label)}
                section = next((index for index, _, label in labels
                                if label in {"level", "section", "group"} and index < desc), None)
                header = desc, qty, unit, serial, section, dict(list(dimensions.items())[:32])
                continue
        if header is not None:
            desc, qty, _, serial, section, _ = header
            if desc in present or qty in present:
                item_rows.append(number)
                marker = str(present.get(section, "")).strip()
                if (serial is not None and serial not in present and desc in present and qty not in present
                        and re.fullmatch(r"[A-Z]|(?:section|group)\s+.+", marker, re.IGNORECASE)):
                    heading_candidates.append(number)

    if header is None:
        return {"first_row": rows_with_values[0] if rows_with_values else None,
                "last_row": rows_with_values[-1] if rows_with_values else None,
                "description": None, "quantity": None, "unit": None, "heading_rows": [], "dimensions": {},
                "notice": "No description and quantity headers found. Choose the columns in Edit import settings."}
    desc, qty, unit, _, _, dimensions = header
    last_item = item_rows[-1] if item_rows else None
    return {
        "first_row": item_rows[0] if item_rows else None, "last_row": last_item,
        "description": get_column_letter(desc + 1), "quantity": get_column_letter(qty + 1),
        "unit": get_column_letter(unit + 1) if unit is not None else None,
        "heading_rows": [row for row in heading_candidates if row != last_item],
        "dimensions": dimensions,
        "notice": ("Preview scanned the first 10,001 rows. Check the range before importing."
                   if sheet.max_row and sheet.max_row > max_row else None),
    }


def read_lines(path, layout):
    if path.suffix.lower() not in READABLE_SPREADSHEETS:
        raise ValueError("Line import requires a supported Excel workbook.")
    columns = [layout.description, layout.quantity, *layout.dimensions.values()]
    if layout.unit:
        columns.append(layout.unit)
    indexes = {col: column_index_from_string(col) - 1 for col in columns}
    if max(indexes.values()) >= 16384:
        raise ValueError("Column exceeds Excel's XFD limit.")

    lines = []
    section = None
    with open_spreadsheet(path) as book:
        sheet = next((sheet for sheet in book.worksheets if sheet.title == layout.sheet), None)
        if sheet is None:
            raise ValueError("Choose a worksheet in the RFQ.")
        rows = sheet.iter_rows(min_row=layout.first_row, max_row=layout.last_row,
                               max_col=max(indexes.values()) + 1, values_only=True)
        for number, row in enumerate(rows, layout.first_row):
            raw = {col: str(row[index]) if index < len(row) and row[index] is not None else None
                   for col, index in indexes.items()}
            if not any(value and value.strip() for value in raw.values()):
                continue
            description = raw[layout.description]
            heading = number in layout.heading_rows
            if heading:
                section = description
            quantity = None
            try:
                candidate = Decimal(raw[layout.quantity] or "")
                if candidate.is_finite() and candidate > 0:
                    quantity = str(candidate)
            except InvalidOperation:
                pass
            reason = ("Description is missing." if not description or not description.strip()
                      else "Confirm the quantity." if quantity is None
                      else "Needs an approved calculator configuration.")
            lines.append({
                "sheet": layout.sheet, "row": number, "section": section,
                "description": description, "quantity": None if heading else quantity,
                "unit": raw.get(layout.unit), "dimensions": {
                    name: raw[col] for name, col in layout.dimensions.items()},
                "evidence": {f"{col}{number}": value for col, value in raw.items()},
                "status": "heading" if heading else "unresolved",
                "reason": None if heading else reason,
            })
    return lines


def group_approved_lines(lines, approved_configurations):
    """Group server-approved, normalized configurations by their complete execution inputs.

    Keys in approved_configurations are (sheet, row). Values must include the
    calculator revision and all effective inputs, options, and component counts.
    """
    groups = {}
    for line in lines:
        config = approved_configurations.get((line["sheet"], line["row"]))
        if not config or line["status"] == "heading" or line["quantity"] is None:
            continue
        key = json.dumps(config, sort_keys=True, allow_nan=False)
        groups.setdefault(key, {"configuration": config, "lines": []})["lines"].append(line)
    return list(groups.values())
