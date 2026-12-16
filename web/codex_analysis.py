"""Browser-driven Codex analysis using only selected RFQ excerpts and workbook labels."""

from contextlib import closing
import json
import re

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell

from product_retrieval.indexer import normalized
from product_retrieval.registry import workbook_hash
from rfq_analysis.contracts import Evidence, Extraction, Record, RecordId
from rfq_analysis.evidence import read_evidence

from .catalogs import catalog_action
from .graphs import Graph, build_plan, get_graph
from .mappings import template
from .rfq_analysis import create_schema, find_extraction, rfq_source, store_extraction, store_mapping

MAX_LABELS = 900


class StartAnalysis(Record):
    workflow_id: RecordId | None = None


class StartMapping(StartAnalysis):
    template_id: RecordId
    item_id: RecordId


def validated_workflow(request, workflow_id, *, rfq_id, template_id=None):
    if not workflow_id:
        return
    row = get_graph(request, workflow_id)
    validation = build_plan(request, Graph.model_validate_json(row["graph_json"]))
    plan = validation["plan"]
    if plan is None:
        raise ValueError("Finalize a valid workflow before running analysis.")
    if plan["rfq_id"] != rfq_id or template_id is not None and plan["template_id"] != template_id:
        raise ValueError("The files differ from the finalized workflow. Finalize it again.")


def workbook_labels(path, item):
    """Expose nearby labels and possible destinations without exposing workbook data values."""
    terms = set(re.findall(r"[a-z0-9]{3,}", " ".join(
        [item.name, *[field.label for field in item.requirements]],
    ).casefold()))
    candidates = []
    units = {"mm", "cm", "m", "km", "g", "kg", "t", "s", "min", "h", "w", "kw",
             "mm/min", "m/min", "m/s", "each", "nos", "jph", "dimensionless"}

    with closing(load_workbook(path, data_only=False, keep_links=False)) as book:
        for sheet in book.worksheets:
            for row in sheet.iter_rows(max_row=min(sheet.max_row, 500), max_col=min(sheet.max_column + 2, 65)):
                for index, label in enumerate(row):
                    if (label.data_type == "f" or not isinstance(label.value, str)
                            or not 2 <= len(label.value.strip()) <= 140
                            or not re.search(r"[A-Za-z]", label.value)
                            or normalized(label.value) in units):
                        continue
                    nearby = row[max(0, index - 1):index + 4]
                    writable = [cell for cell in row[index + 1:index + 4]
                                if not isinstance(cell, MergedCell) and cell.data_type == "n"]
                    targets = [cell.coordinate for cell in writable]
                    existing_inputs = [cell.coordinate for cell in writable if cell.value is not None]
                    if not targets:
                        continue
                    unit_cells = {cell.coordinate: cell.value for cell in nearby
                                  if isinstance(cell.value, str) and normalized(cell.value) in units}
                    tokens = set(re.findall(r"[a-z0-9]{3,}", label.value.casefold()))
                    candidates.append((len(terms & tokens), Evidence(
                        location=f"{sheet.title}!{label.coordinate}",
                        text=json.dumps({"label": label.value, "target_cells": targets,
                                         "existing_numeric_inputs": existing_inputs, "unit_cells": unit_cells},
                                        ensure_ascii=False),
                    )))
    candidates.sort(key=lambda item: -item[0])
    return [label for _, label in candidates[:MAX_LABELS]]


class ExtractionRequest(StartAnalysis):
    reuse_saved: bool = False


async def analyze_with_codex(request):
    def extract(data):
        rfq_id = request.path_params["rfq_id"]
        validated_workflow(request, data.workflow_id, rfq_id=rfq_id)
        item, path = rfq_source(request, rfq_id)
        if data.reuse_saved:
            with request.app.state.registry.connect() as connection:
                create_schema(connection)
                saved = connection.execute("""
                    SELECT * FROM rfq_extractions WHERE rfq_id = ? AND source_sha256 = ?
                    ORDER BY version DESC LIMIT 1
                """, (item["upload_id"], item["sha256"])).fetchone()
            if saved:
                return {**{key: saved[key] for key in saved.keys() if key != "payload"},
                        "extraction": json.loads(saved["payload"]), "reused": True}
        evidence = read_evidence(path)
        extract = request.app.state.analysis_provider.extract(evidence)
        return store_extraction(request, rfq_id, extract, evidence=evidence, source_sha256=item["sha256"])

    return await catalog_action(request, ExtractionRequest, extract, 201)


async def map_with_codex(request):
    def propose(data):
        extraction_id = request.path_params["extraction_id"]
        row = find_extraction(request, extraction_id)
        if row is None:
            raise ValueError("Unknown RFQ extraction.")
        validated_workflow(request, data.workflow_id, rfq_id=row["rfq_id"], template_id=data.template_id)
        extraction = Extraction.model_validate_json(row["payload"])
        item = next((item for item in extraction.items if item.id == data.item_id), None)
        if item is None:
            raise ValueError("Choose a quote item from this RFQ extraction.")
        path, digest = template(request, data.template_id)
        evidence = workbook_labels(path, item)
        if not evidence:
            raise ValueError("No candidate workbook inputs were found. Review the workbook layout.")
        if workbook_hash(path) != digest:
            raise ValueError("The workbook changed while collecting its labels.")
        proposed = request.app.state.analysis_provider.propose_mapping(
            extraction, data.template_id, evidence, data.item_id,
        )
        if proposed.template_id != data.template_id or proposed.item_id != data.item_id:
            raise ValueError("Codex returned a proposal for a different quote item or workbook.")
        allowed = {entry.location: json.loads(entry.text) for entry in evidence}
        checked = []
        for field in proposed.fields:
            label = field.label_cell.upper()
            entry = allowed.get(f"{field.sheet}!{label}", {})
            if field.cell.upper() not in entry.get("target_cells", []):
                raise ValueError("Codex proposed a destination outside the inspected workbook input candidates.")
            if field.unit_cell and field.unit_cell.upper() not in {label, *entry.get("unit_cells", {})}:
                # Retain the destination but verify its unit from its label or via human review.
                field = field.model_copy(update={"unit_cell": None})
            checked.append(field)
        proposed = proposed.model_copy(update={"fields": checked})
        return store_mapping(request, extraction_id, proposed, template_sha256=digest)

    return await catalog_action(request, StartMapping, propose, 201)
