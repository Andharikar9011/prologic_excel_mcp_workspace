"""Structured RFQ extraction for review."""

from collections import defaultdict
from itertools import islice
from pathlib import Path

from openpyxl.utils import get_column_letter
from pydantic import BaseModel, ConfigDict, Field
from starlette.requests import Request

from product_retrieval.indexer import normalized
from product_retrieval.registry import workbook_hash
from product_retrieval.spreadsheets import READABLE_LABEL, READABLE_SPREADSHEETS, open_spreadsheet

from .catalogs import catalog_action
from .mappings import get_mapping_draft

MAX_ROWS = 10000


class ExtractionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_id: str = Field(max_length=64)
    rfq_id: str = Field(min_length=1, max_length=64)


def find_table_header(rows):
    for row_number, row in islice(rows, 20):
        headers = {normalized(str(cell.value)): idx for idx, cell in enumerate(row) if cell.value is not None}
        if {"field", "value"} <= headers.keys():
            return row_number, headers
    return None


def extract_rows(path: Path) -> dict:
    """Read tables with Field, Value, and optional Unit headers."""
    candidates = defaultdict(list)
    found = False
    remaining = MAX_ROWS
    with open_spreadsheet(path) as book:
        for sheet in book.worksheets:
            rows = enumerate(sheet.iter_rows(max_col=40), 1)
            table = find_table_header(rows)
            if table is None:
                continue
            _, headers = table
            found = True
            for row_number, row in rows:
                remaining -= 1
                if remaining < 0:
                    raise ValueError(f"RFQ tables exceed the {MAX_ROWS:,}-row review limit.")
                field, value = row[headers["field"]], row[headers["value"]]
                if field.value is None:
                    continue
                key = normalized(str(field.value))
                if not key:
                    continue
                unit = row[headers["unit"]].value if "unit" in headers else None
                candidates[key].append({
                    "label": str(field.value),
                    "value": None if value.value is None or value.data_type == "e" else str(value.value),
                    "unit": str(unit).strip() if unit is not None else "",
                    "sheet": sheet.title,
                    "cell": f'{get_column_letter(headers["value"] + 1)}{row_number}',
                })
    if not found:
        raise ValueError("No RFQ table found. Add Field and Value headers within the first 20 rows. Unit is optional.")
    return candidates


def review_status(candidates: list[dict], expected_unit: str) -> str:
    if not candidates or all(item["value"] is None or not item["value"].strip() for item in candidates):
        return "missing"
    if len({(item["value"], normalized(item["unit"])) for item in candidates}) != 1:
        return "conflict"
    if expected_unit and normalized(candidates[0]["unit"]) != normalized(expected_unit):
        return "unit_mismatch"
    return "ready_for_review"


def review_rfq(request: Request, data, draft: dict) -> dict:
    store = request.app.state.uploads
    upload = store.get(data.rfq_id, "rfq")
    path = store.path(upload)
    if path.suffix.lower() not in READABLE_SPREADSHEETS:
        raise ValueError(f"RFQ extraction requires a structured spreadsheet table. Use {READABLE_LABEL}.")
    if workbook_hash(path) != upload["sha256"]:
        raise ValueError("The RFQ file changed. Upload the updated file as a new version.")
    fields = [
        field for field in draft["fields"] if field["role"] == "input"
        or (field["role"] == "rate" and field["rfq_field"])
    ]
    candidates = extract_rows(path)
    used = set()
    review = []
    for field in fields:
        source_label = field["rfq_field"] or field["label"]
        key = normalized(source_label)
        used.add(key)
        matches = candidates.get(key, [])
        review.append({
            "label": field["label"], "rfq_field": source_label,
            "target_sheet": field["sheet"], "target_cell": field["cell"],
            "expected_unit": field["unit"],
            "status": review_status(matches, field["unit"]), "candidates": matches,
        })
    return {
        "rfq": {key: upload[key] for key in ("upload_id", "filename", "version", "sha256")},
        "template_sha256": draft["template_sha256"], "mapping_version": draft["version"],
        "fields": review,
        "other_fields": [item for key, items in candidates.items() if key not in used for item in items],
    }


async def extract_rfq(request: Request):
    return await catalog_action(request, ExtractionRequest, lambda data: review_rfq(
        request, data, get_mapping_draft(request, data.template_id),
    ))
