from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterator

from .spreadsheets import open_spreadsheet


HEADER_ALIASES = {
    "type": "category",
    "sr.no.": "serial_number",
    "sr.no": "serial_number",
    "name": "product_name",
    "product name": "product_name",
    "model no": "model",
    "model": "model",
    "make": "manufacturer",
    "manufacturer": "manufacturer",
    "uom": "unit",
    "unit": "unit",
    "currency": "currency",
    "unit price": "unit_price",
    "price": "unit_price",
    "comment": "comment",
    "remarks": "remarks",
    "description": "description",
}


def clean_header(value: Any) -> str:
    """Normalize a worksheet header while preserving its meaning."""
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value).replace("\n", " ")).strip().lower()


def normalize_price(value: Any) -> Decimal | None:
    """Convert common spreadsheet price representations to Decimal.

    Examples: 804377, '8,04,377', '₹ 4,000', '4 000'.
    Non-numeric values remain unavailable (None); the original value is retained
    separately in each record.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            return Decimal(str(value)) if Decimal(str(value)).is_finite() else None
        except InvalidOperation:
            return None

    text = str(value).strip()
    if not text or text.lower() in {"na", "n/a", "-", "--", "tbd", "not available"}:
        return None

    # Accept explicit numeric formats and preserve ambiguous text as unavailable.
    match = re.fullmatch(
        r"(?:[₹$€£]\s*|(?:INR|USD|EUR|GBP)\s+)?"
        r"([+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+|"
        r"[0-9]{1,2}(?:,[0-9]{2})+,[0-9]{3}|[0-9]{1,3}(?: [0-9]{3})+)"
        r"(?:\.[0-9]+)?)",
        " ".join(text.split()), re.IGNORECASE,
    )
    return Decimal(match[1].replace(",", "").replace(" ", "")) if match else None


def _find_header_row(ws, max_scan_rows: int = 20) -> tuple[int, dict[str, int]]:
    """Find a row containing recognizable product column headers."""
    for row_number, row in enumerate(
        ws.iter_rows(min_row=1, max_row=min(ws.max_row or 1, max_scan_rows), values_only=True),
        start=1,
    ):
        mapped: dict[str, int] = {}
        for column_number, value in enumerate(row, start=1):
            alias = HEADER_ALIASES.get(clean_header(value))
            if alias:
                mapped[alias] = column_number
        if "product_name" in mapped and ("model" in mapped or "unit_price" in mapped):
            return row_number, mapped
    raise ValueError(
        f"Could not find a product header row in worksheet '{ws.title}'. "
        "Expected at least NAME and Model No or UNIT PRICE columns."
    )


def _cell(row: tuple[Any, ...], column_number: int | None) -> Any:
    if column_number is None or column_number > len(row):
        return None
    return row[column_number - 1]


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


@dataclass
class ProductRecord:
    source_id: str
    source_file: str
    sheet_name: str
    excel_row: int
    category: str | None
    serial_number: str | None
    product_name: str | None
    model: str | None
    manufacturer: str | None
    unit: str | None
    currency: str | None
    unit_price: str | None
    unit_price_raw: str | None
    comment: str | None
    remarks: str | None
    description: str | None = None
    raw_values: tuple[Any, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def iter_product_records(
    file_path: str | Path,
    source_id: str,
    *,
    sheet_names: list[str] | None = None,
    header_scan_rows: int = 20,
    sheet_mappings: dict[str, tuple[int, dict[str, int]]] | None = None,
) -> Iterator[ProductRecord]:
    """Yield normalized product records from one or more Excel worksheets.

    A row is treated as a product record only when NAME or Model No has a value.
    This intentionally excludes template filler rows such as 'SPARE' with no
    product identity.
    """
    path = Path(file_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Excel source does not exist: {path}")

    with open_spreadsheet(path) as workbook:
        selected = list(sheet_mappings) if sheet_mappings is not None else (sheet_names or workbook.sheetnames)
        missing = [name for name in selected if name not in workbook.sheetnames]
        if missing:
            raise ValueError(f"Unknown worksheet(s): {', '.join(missing)}")

        for sheet_name in selected:
            ws = workbook[sheet_name]
            header_row, columns = (sheet_mappings[sheet_name] if sheet_mappings is not None
                                   else _find_header_row(ws, header_scan_rows))
            for row_number, row in enumerate(
                ws.iter_rows(min_row=header_row + 1, values_only=True),
                start=header_row + 1,
            ):
                name = _text(_cell(row, columns.get("product_name")))
                model = _text(_cell(row, columns.get("model")))
                # Ignore category-only placeholders and completely blank rows.
                if not name and not model:
                    continue

                raw_price_value = _cell(row, columns.get("unit_price"))
                parsed_price = normalize_price(raw_price_value)
                yield ProductRecord(
                    source_id=source_id,
                    source_file=path.name,
                    sheet_name=sheet_name,
                    excel_row=row_number,
                    category=_text(_cell(row, columns.get("category"))),
                    serial_number=_text(_cell(row, columns.get("serial_number"))),
                    product_name=name,
                    model=model,
                    manufacturer=_text(_cell(row, columns.get("manufacturer"))),
                    unit=_text(_cell(row, columns.get("unit"))),
                    currency=_text(_cell(row, columns.get("currency"))),
                    unit_price=str(parsed_price) if parsed_price is not None else None,
                    unit_price_raw=_text(raw_price_value),
                    comment=_text(_cell(row, columns.get("comment"))),
                    remarks=_text(_cell(row, columns.get("remarks"))),
                    description=_text(_cell(row, columns.get("description"))),
                    raw_values=row,
                )


def inspect_excel_source(
    file_path: str | Path,
    *,
    header_scan_rows: int = 20,
) -> dict[str, Any]:
    """Return a compact schema and record-count preview for an Excel source."""
    path = Path(file_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Excel source does not exist: {path}")

    result: dict[str, Any] = {
        "file_name": path.name,
        "file_path": str(path),
        "worksheets": [],
    }
    with open_spreadsheet(path) as workbook:
        for ws in workbook.worksheets:
            header_row, columns = _find_header_row(ws, header_scan_rows)
            record_count = 0
            sample_records: list[dict[str, Any]] = []
            for record in iter_product_records(path, "inspection", sheet_names=[ws.title], header_scan_rows=header_scan_rows):
                record_count += 1
                if len(sample_records) < 3:
                    sample_records.append(record.to_dict())
            result["worksheets"].append({
                "sheet_name": ws.title,
                "header_row": header_row,
                "columns": columns,
                "record_count": record_count,
                "sample_records": sample_records,
            })
    result["total_records"] = sum(sheet["record_count"] for sheet in result["worksheets"])
    return result
