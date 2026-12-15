"""Resolve a saved AI mapping into explicit, auditable costing inputs."""

from contextlib import closing
from decimal import Decimal
from typing import Annotated, Literal
import json

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.utils import get_column_letter
from starlette.responses import JSONResponse
from pydantic import Field

from product_retrieval.registry import workbook_hash
from product_retrieval.indexer import normalized
from product_retrieval.spreadsheets import open_spreadsheet
from rfq_analysis.contracts import Extraction, FormulaConstant, Number, Record, RecordId, exact_conversion
from rfq_analysis.formulas import formula_source

from .dependencies import DependencyChoice
from .mappings import template
from .rfq_analysis import create_schema, get_cell, rfq_source


class ManualValue(Record):
    kind: Literal["manual"]
    name: str = Field(min_length=1, max_length=160)
    value: Number
    unit: str = Field(min_length=1, max_length=80)
    currency: str = Field(default="", pattern=r"^(?:[A-Z]{3})?$")


class SupplementValue(Record):
    kind: Literal["supplement"]
    upload_id: RecordId
    sheet: str = Field(min_length=1, max_length=31)
    cell: str = Field(pattern=r"^[A-Za-z]{1,3}[1-9][0-9]{0,6}$")
    unit: str = Field(min_length=1, max_length=80)
    currency: str = Field(default="", pattern=r"^(?:[A-Z]{3})?$")


class RfqChoice(Record):
    kind: Literal["rfq"]
    candidate: int = Field(ge=0, le=11)


Resolution = Annotated[ManualValue | SupplementValue | RfqChoice, Field(discriminator="kind")]


class AiReview(Record):
    proposal_id: int = Field(ge=1)
    resolutions: dict[str, Resolution] = Field(default_factory=dict, max_length=250)
    destination_units: dict[str, Annotated[str, Field(min_length=1, max_length=80)]] = Field(
        default_factory=dict, max_length=250,
    )
    external_resolutions: dict[str, DependencyChoice] | None = Field(default=None, max_length=100)
    acknowledge_unmapped: bool = False
    supplementary_uploads: list[RecordId] = Field(default_factory=list, max_length=25)


def saved_draft(request, data, draft):
    with request.app.state.registry.connect() as connection:
        create_schema(connection)
        row = connection.execute("""
            SELECT p.*, e.rfq_id, e.source_sha256, e.payload AS extraction
            FROM rfq_mapping_proposals p JOIN rfq_extractions e USING (extraction_id)
            WHERE p.proposal_id = ?
        """, (data.ai.proposal_id,)).fetchone()
    if row is None or row["template_id"] != data.template_id or row["rfq_id"] != data.rfq_id:
        raise ValueError("Choose a saved AI mapping for this RFQ and workbook.")
    rfq, _ = rfq_source(request, data.rfq_id)
    if row["template_sha256"] != draft["template_sha256"] or row["source_sha256"] != rfq["sha256"]:
        raise ValueError("The RFQ or workbook version changed. Propose a new mapping.")
    mapping = json.loads(row["payload"])
    extraction = Extraction.model_validate_json(row["extraction"])
    item = next(item for item in extraction.items if item.id == mapping["item_id"])
    return row, rfq, item, mapping


def resolve_value(request, resolution, unit, *, rate=False):
    if isinstance(resolution, RfqChoice):
        raise ValueError("A product rate requires a catalog, supplementary, or manual price source.")
    if rate != bool(resolution.currency):
        raise ValueError("Enter a currency for a product price only.")
    if isinstance(resolution, ManualValue):
        source = {"kind": "manual", "name": resolution.name,
                  "type": "product_value" if rate else "variable_value"}
        original = resolution.value
    else:
        uploads = request.app.state.uploads
        item = uploads.get(resolution.upload_id, "supplement")
        if not any(row["upload_id"] == item["upload_id"] and row["is_latest"] for row in uploads.list()):
            raise ValueError("Use the latest supplementary workbook version.")
        path = uploads.path(item)
        if workbook_hash(path) != item["sha256"]:
            raise ValueError("The supplementary workbook changed.")
        with closing(load_workbook(path, data_only=True, keep_links=False)) as book:
            if resolution.sheet not in book.sheetnames:
                raise ValueError("The supplementary worksheet does not exist.")
            cell = get_cell(book[resolution.sheet], resolution.cell)
            if cell.data_type == "e" or isinstance(cell.value, bool) or not isinstance(cell.value, (int, float)):
                raise ValueError("Choose a supplementary cell with an available numeric value.")
            original = Decimal(str(cell.value))
        if workbook_hash(path) != item["sha256"]:
            raise ValueError("The supplementary workbook changed while reading it.")
        source = {"kind": "supplement", "upload_id": item["upload_id"], "filename": item["filename"],
                  "sha256": item["sha256"], "version": item["version"], "sheet": resolution.sheet,
                  "cell": resolution.cell.upper()}
    value = convert(original, resolution.unit, unit, rate=rate)
    return {**source, "value": value, "original_value": format(original, "f"), "unit": unit,
            "original_unit": resolution.unit, "currency": resolution.currency}


def convert(number, source_unit, expected, *, rate=False):
    if rate and source_unit.casefold() != expected.casefold():
        raise ValueError("Price units must match the workbook rate unit.")
    converted = exact_conversion(number, source_unit, expected)
    if converted is None:
        raise ValueError("The source unit does not match an exact conversion to the workbook unit.")
    return format(converted, "f")


def source_candidate(candidate, unit):
    if candidate.number is not None:
        value = convert(candidate.number, candidate.unit, unit)
        original = format(candidate.number, "f")
    elif candidate.text is not None and not candidate.unit and not unit:
        value = original = candidate.text
    else:
        raise ValueError("Supply an approved value for this text or range.")
    first = candidate.citations[0]
    return {"kind": "rfq", "value": value, "original_value": original, "unit": unit,
            "original_unit": candidate.unit, "qualifier": candidate.qualifier,
            "sheet": "RFQ", "cell": first.location,
            "citations": [citation.model_dump() for citation in candidate.citations]}


def build_ai_fields(request, data, draft, blockers):
    row, rfq, item, mapping = saved_draft(request, data, draft)
    requirements = {value.id: value for value in item.requirements}
    planned = {(field["sheet"], field["cell"].upper()): field for field in mapping["fields"]}
    derived = {(field["sheet"], field["cell"].upper()): field for field in mapping.get("derived_fields", [])}
    required = {(field["sheet"], field["cell"].upper()): field for field in draft["fields"]
                if field["role"] == "input" or (field["role"] == "rate" and field["rfq_field"])}
    mapped_ids = {field["requirement_id"] for field in planned.values()}
    mapped_ids.update(operand["requirement_id"] for field in derived.values() for operand in field["operands"])
    unmatched = [req for key, req in requirements.items() if key not in mapped_ids]
    unmapped = [req.label for req in unmatched]
    if unmapped and not data.ai.acknowledge_unmapped:
        blockers.append("Review and acknowledge the unmapped RFQ requirements.")
    fields = []
    destinations = dict.fromkeys([*required, *planned, *derived])
    if data.ai.destination_units.keys() - {f"{sheet}!{cell}" for sheet, cell in destinations}:
        blockers.append("A destination unit confirmation refers to a cell no longer in the input mapping.")
    path, _ = template(request, data.template_id)
    import_context = {"proposal_id": row["proposal_id"], "extraction_id": row["extraction_id"],
                      "mapping_version": row["version"], "quote_item": item.name,
                      "unmapped_requirements": unmapped, "request": data.ai.model_dump(mode="json"),
                      "proposed_destinations": mapping["fields"], "quote_item_citations": [
                          citation.model_dump() for citation in item.citations
                      ]}
    if data.ai.external_resolutions is None:
        import_context["request"].pop("external_resolutions", None)
    if data.job_product:
        import_context["item_id"] = item.id
    if derived:
        import_context["derived_destinations"] = list(derived.values())
    import_context["unmapped_evidence"] = [requirement.model_dump(mode="json") for requirement in unmatched]
    outputs = {(field["sheet"], field["cell"].upper()) for field in draft["fields"] if field["role"] == "output"}
    with closing(load_workbook(path, data_only=False, keep_links=False)) as book:
        for sheet, cell in destinations:
            formula = derived.get((sheet, cell))
            mapped = planned.get((sheet, cell)) or formula
            configured = required.get((sheet, cell))
            key = f"{sheet}!{cell}"
            req = requirements[mapped["requirement_id"]] if mapped and not formula else None
            label = formula["label"] if formula else req.label if req else configured["label"]
            confirmed_unit = data.ai.destination_units.get(key, "").strip()
            proposed_unit = configured["unit"] if configured else mapped["expected_unit"]
            unit = confirmed_unit or proposed_unit
            can_confirm_unit = configured is None and not mapped.get("workbook_unit_verified")
            requires_unit = bool(can_confirm_unit and (
                proposed_unit or req and (not req.candidates or any(
                    candidate.number is not None or candidate.minimum is not None for candidate in req.candidates
                ))
            ) and not confirmed_unit)
            source = None
            error = ""
            try:
                if (sheet, cell) in outputs or book[sheet][cell].data_type == "f" or isinstance(book[sheet][cell], MergedCell):
                    raise ValueError("A formula, output, or merged cell cannot be used as an input.")
                if confirmed_unit and not can_confirm_unit:
                    raise ValueError("Use the unit already verified for this cell.")
                if requires_unit:
                    raise ValueError("Confirm the workbook destination unit in the review dialog.")
                choice = data.ai.resolutions.get(key)
                if formula:
                    if choice:
                        raise ValueError("Edit the formula mapping to change this input.")
                    constants = {name: FormulaConstant.model_validate(value)
                                 for name, value in formula.get("constants", {}).items()}
                    source_requirements = requirements
                    if formula.get("source_item_id") and formula["source_item_id"] != item.id:
                        extraction = Extraction.model_validate_json(row["extraction"])
                        source_item = next(quote for quote in extraction.items if quote.id == formula["source_item_id"])
                        source_requirements = {req.id: req for req in source_item.requirements}
                    source = formula_source(
                        formula["expression"], formula["choices"], source_requirements, unit,
                        formula.get("operand_units"), constants,
                    )
                elif isinstance(choice, RfqChoice):
                    if not req or choice.candidate >= len(req.candidates):
                        raise ValueError("Choose a cited candidate for this requirement.")
                    source = source_candidate(req.candidates[choice.candidate], unit)
                elif choice:
                    source = resolve_value(request, choice, unit)
                elif req and len(req.candidates) == 1 and not req.question and (mapped["status"] == "proposed" or confirmed_unit):
                    source = source_candidate(req.candidates[0], unit)
                else:
                    error = "Choose a source value."
            except (ValueError, OSError) as exc:
                error = str(exc)
            if error:
                blockers.append(f"{label} ({key}): {error}")
            fields.append({**({"formula": True} if formula else {}), "label": label, "target_sheet": sheet, "target_cell": cell, "expected_unit": unit,
                           "status": "ready_for_review" if source else "needs_review", "reason": error,
                           "requires_destination_unit": requires_unit, "confirmed_destination_unit": confirmed_unit,
                           "candidates": [source] if source else [],
                           "alternatives": [value.model_dump(mode="json") for value in req.candidates] if req else []})
    sources = []
    uploads = request.app.state.uploads
    current = {entry["upload_id"]: entry for entry in uploads.list() if entry["is_latest"]}
    cited_uploads = {choice.upload_id for choice in data.ai.resolutions.values()
                     if isinstance(choice, SupplementValue)}
    for upload_id in sorted(set(data.ai.supplementary_uploads) | cited_uploads):
        entry = current.get(upload_id)
        if not entry or entry["kind"] != "supplement":
            blockers.append("Reconnect the current version of each added supplementary file.")
            continue
        if workbook_hash(uploads.path(entry)) != entry["sha256"]:
            blockers.append("A supplementary file changed. Upload it again.")
            continue
        sources.append({key: entry[key] for key in ("upload_id", "filename", "version", "sha256")})
    import_context["supplementary_sources"] = sources
    return {"rfq": {key: rfq[key] for key in ("upload_id", "filename", "version", "sha256")},
            "fields": fields, "other_fields": []}, import_context


def supplementary_candidates(request):
    try:
        uploads = request.app.state.uploads
        item = uploads.get(request.path_params["upload_id"], "supplement")
        path = uploads.path(item)
        if workbook_hash(path) != item["sha256"]:
            raise ValueError("The supplementary workbook changed.")
        search = request.query_params.get("query", "")
        if len(search) > 160:
            raise ValueError("Use a shorter supplementary search.")
        words = (normalized(search) or "").split()
        values = []
        with open_spreadsheet(path) as book:
            for sheet in book.worksheets:
                for row_id, row in enumerate(sheet.iter_rows(max_row=500, max_col=30, values_only=True), 1):
                    labels = " · ".join(str(cell)[:120] for cell in row if isinstance(cell, str) and cell.strip())[:500]
                    for index, value in enumerate(row, 1):
                        if isinstance(value, bool) or not isinstance(value, (int, float)):
                            continue
                        address = f"{get_column_letter(index)}{row_id}"
                        searchable = normalized(f"{sheet.title} {address} {labels}")
                        if not all(word in searchable for word in words):
                            continue
                        values.append({"sheet": sheet.title, "cell": address, "value": str(value), "labels": labels})
                        if len(values) == 75:
                            return JSONResponse({"values": values, "limited": True})
        return JSONResponse({"values": values, "limited": False})
    except (OSError, ValueError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
