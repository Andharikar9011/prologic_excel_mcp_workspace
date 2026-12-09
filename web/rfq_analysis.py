"""Store verified RFQ extractions and versioned workbook mapping proposals."""

from contextlib import closing
from datetime import datetime, timezone
import json
import re
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string
from starlette.requests import Request
from starlette.responses import JSONResponse

from product_retrieval.registry import workbook_hash
from rfq_analysis.contracts import Extraction, MappingProposal, exact_conversion
from rfq_analysis.evidence import read_evidence, verify_citations

from .catalogs import catalog_action
from .mappings import template


def create_schema(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS rfq_extractions (
            extraction_id INTEGER PRIMARY KEY,
            rfq_id TEXT NOT NULL,
            source_sha256 TEXT NOT NULL,
            version INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            payload TEXT NOT NULL,
            UNIQUE (rfq_id, version)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS rfq_mapping_proposals (
            proposal_id INTEGER PRIMARY KEY,
            extraction_id INTEGER NOT NULL REFERENCES rfq_extractions,
            template_id TEXT NOT NULL,
            template_sha256 TEXT NOT NULL,
            version INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            payload TEXT NOT NULL,
            UNIQUE (extraction_id, template_id, template_sha256, version)
        )
    """)


def rfq_source(request, rfq_id):
    uploads = request.app.state.uploads
    item = uploads.get(rfq_id, "rfq")
    path = uploads.path(item)
    if workbook_hash(path) != item["sha256"]:
        raise ValueError("The RFQ changed. Upload a new version before analysis.")
    return item, path


def get_evidence(request: Request):
    try:
        item, path = rfq_source(request, request.path_params["rfq_id"])
        excerpts = read_evidence(path)
        if workbook_hash(path) != item["sha256"]:
            raise ValueError("The RFQ changed while reading evidence.")
        return JSONResponse({"rfq_id": item["upload_id"], "sha256": item["sha256"],
                             "evidence": [excerpt.model_dump() for excerpt in excerpts]})
    except (BadZipFile, SyntaxError):
        return JSONResponse({"error": "The RFQ document could not be read."}, status_code=400)
    except (ValueError, OSError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


def list_extractions(request: Request):
    with request.app.state.registry.connect() as connection:
        create_schema(connection)
        rows = connection.execute("""
            SELECT extraction_id, rfq_id, source_sha256, version, created_at
            FROM rfq_extractions WHERE rfq_id = ? ORDER BY version DESC LIMIT 50
        """, (request.path_params["rfq_id"],)).fetchall()
    return JSONResponse({"extractions": [dict(row) for row in rows]})


def store_extraction(request, rfq_id, extraction, *, evidence=None, source_sha256=None):
    item, path = rfq_source(request, rfq_id)
    if source_sha256 is not None and source_sha256 != item["sha256"]:
        raise ValueError("The RFQ changed during analysis.")
    verify_citations(extraction, evidence if evidence is not None else read_evidence(path))
    if workbook_hash(path) != item["sha256"]:
        raise ValueError("The RFQ changed while verifying the extraction.")
    store = request.app.state.registry
    with store.connect() as connection:
        create_schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        version = connection.execute("""
            SELECT coalesce(max(version), 0) + 1 FROM rfq_extractions WHERE rfq_id = ?
        """, (item["upload_id"],)).fetchone()[0]
        cursor = connection.execute("""
            INSERT INTO rfq_extractions (rfq_id, source_sha256, version, created_at, payload)
            VALUES (?, ?, ?, ?, ?)
        """, (item["upload_id"], item["sha256"], version, datetime.now(timezone.utc).isoformat(),
              extraction.model_dump_json()))
        extraction_id = cursor.lastrowid
    return {"extraction_id": extraction_id, "rfq_id": item["upload_id"],
            "source_sha256": item["sha256"], "version": version, "extraction": extraction.model_dump(mode="json")}


async def save_extraction(request: Request):
    return await catalog_action(
        request, Extraction, lambda data: store_extraction(request, request.path_params["rfq_id"], data), 201,
    )


def find_extraction(request, extraction_id):
    with request.app.state.registry.connect() as connection:
        create_schema(connection)
        return connection.execute(
            "SELECT * FROM rfq_extractions WHERE extraction_id = ?", (extraction_id,),
        ).fetchone()


def get_extraction(request: Request):
    row = find_extraction(request, request.path_params["extraction_id"])
    if row is None:
        return JSONResponse({"error": "Unknown RFQ extraction."}, status_code=404)
    metadata = {key: row[key] for key in row.keys() if key != "payload"}
    return JSONResponse({**metadata, "extraction": json.loads(row["payload"])})


def get_cell(sheet, address):
    address = address.upper()
    column, row = coordinate_from_string(address)
    if row > 1048576 or column_index_from_string(column) > 16384:
        raise ValueError(f"Invalid Excel cell {address}.")
    return sheet[address]


def review_mapping_field(book, field, requirement):
    if field.sheet not in book.sheetnames:
        raise ValueError(f"Unknown worksheet: {field.sheet}.")
    sheet = book[field.sheet]
    target = get_cell(sheet, field.cell)
    if target.data_type == "f" or isinstance(target, MergedCell):
        raise ValueError(f"{field.sheet}!{field.cell} is a formula or merged cell.")
    label = get_cell(sheet, field.label_cell)
    if label.coordinate == target.coordinate or field.unit_cell and field.unit_cell.upper() == target.coordinate:
        raise ValueError("The target cell must be separate from its label and unit evidence.")
    if not isinstance(label.value, str) or not label.value.strip() or label.data_type == "f":
        raise ValueError(f"{field.sheet}!{field.label_cell} has no verified input label.")
    result = {**field.model_dump(), "cell": target.coordinate, "workbook_label": label.value,
              "status": "needs_review", "reason": requirement.question}
    unit_text = get_cell(sheet, field.unit_cell).value if field.unit_cell else label.value
    unit = field.expected_unit.lower()
    unit_is_cited = unit and isinstance(unit_text, str) and re.search(
        rf"(?<![\w/]){re.escape(unit)}(?![\w/])", unit_text.lower(),
    )
    result["workbook_unit_verified"] = bool(unit_is_cited)
    if len(requirement.candidates) != 1 or requirement.question:
        return result
    candidate = requirement.candidates[0]
    if candidate.number is None:
        if candidate.text is not None and not candidate.unit and not field.expected_unit:
            result.update(status="proposed", value=candidate.text)
        else:
            result["reason"] = "Review the text or range before selecting a workbook value."
        return result
    number = exact_conversion(candidate.number, candidate.unit, unit) if unit_is_cited else None
    if number is None:
        result["reason"] = "Confirm the source and workbook units or supply the approved value."
    else:
        result.update(status="proposed", original_value=format(candidate.number, "f"),
                      original_unit=candidate.unit, value=format(number, "f"),
                      automatic_conversion=candidate.unit.lower() != unit, qualifier=candidate.qualifier)
    return result


def store_mapping(request, extraction_id, proposal, *, template_sha256=None):
    row = find_extraction(request, extraction_id)
    if row is None:
        raise ValueError("Unknown RFQ extraction.")
    extraction = Extraction.model_validate_json(row["payload"])
    item = next((quote for quote in extraction.items if quote.id == proposal.item_id), None)
    if item is None:
        raise ValueError("Choose a quote item from this RFQ extraction.")
    requirements = {requirement.id: requirement for requirement in item.requirements}
    path, digest = template(request, proposal.template_id)
    if template_sha256 is not None and template_sha256 != digest:
        raise ValueError("The costing workbook changed during analysis.")
    used = set()
    fields = []
    with closing(load_workbook(path, data_only=False, keep_links=False)) as book:
        for field in proposal.fields:
            if field.requirement_id not in requirements:
                raise ValueError(f"Unknown requirement {field.requirement_id} for this quote item.")
            key = (field.sheet, field.cell.upper())
            if key in used:
                raise ValueError(f"Duplicate destination {field.sheet}!{field.cell}.")
            used.add(key)
            fields.append(review_mapping_field(book, field, requirements[field.requirement_id]))
    if workbook_hash(path) != digest:
        raise ValueError("The template changed while reviewing the proposed mapping.")

    payload = {"item_id": item.id, "proposed_family": proposal.proposed_family,
               "status": "draft", "fields": fields}
    key = (extraction_id, proposal.template_id, digest)
    with request.app.state.registry.connect() as connection:
        create_schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        version = connection.execute("""
            SELECT coalesce(max(version), 0) + 1 FROM rfq_mapping_proposals
            WHERE extraction_id = ? AND template_id = ? AND template_sha256 = ?
        """, key).fetchone()[0]
        cursor = connection.execute("""
            INSERT INTO rfq_mapping_proposals
            (extraction_id, template_id, template_sha256, version, created_at, payload)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (*key, version, datetime.now(timezone.utc).isoformat(), json.dumps(payload)))
        proposal_id = cursor.lastrowid
    return {"proposal_id": proposal_id, "extraction_id": extraction_id, "template_id": proposal.template_id,
            "template_sha256": digest, "version": version, **payload}


async def save_mapping(request: Request):
    return await catalog_action(
        request, MappingProposal, lambda data: store_mapping(request, request.path_params["extraction_id"], data), 201,
    )


def get_mapping(request: Request):
    with request.app.state.registry.connect() as connection:
        create_schema(connection)
        row = connection.execute("SELECT * FROM rfq_mapping_proposals WHERE proposal_id = ?",
                                 (request.path_params["proposal_id"],)).fetchone()
    if row is None:
        return JSONResponse({"error": "Unknown mapping proposal."}, status_code=404)
    return JSONResponse({**{key: row[key] for key in row.keys() if key != "payload"}, **json.loads(row["payload"])})
