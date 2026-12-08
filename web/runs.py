"""Review and pin an approved costing run before any workbook writes."""

from datetime import datetime, timezone
from hashlib import sha256
import json

from pydantic import Field
from starlette.requests import Request
from starlette.responses import JSONResponse

from product_retrieval.indexer import normalized
from product_retrieval.registry import workbook_hash

from .catalogs import catalog_action
from .dependencies import dependency_report
from .mappings import get_mapping_draft
from .prices import create_schema as create_price_schema
from .rfq import ExtractionRequest, review_rfq


class RunReview(ExtractionRequest):
    prices: dict[str, int] = Field(default_factory=dict, max_length=100)


class RunApproval(RunReview):
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


def target(field):
    return f'{field["sheet"]}!{field["cell"].upper()}'


def build_review(request, data):
    registry = request.app.state.registry
    store = request.app.state.uploads
    draft = get_mapping_draft(request, data.template_id)
    rfq = review_rfq(request, data, draft)
    external = dependency_report(request, data.template_id)["external"]
    blockers = []
    if not rfq["fields"]:
        blockers.append("Map RFQ input fields in Template mapping before approving a run.")
    uploads = {item["upload_id"]: item for item in store.list()}

    for upload_id, caption in ((data.template_id, "template"), (data.rfq_id, "RFQ"),
                               (draft["instructions_id"], "process instructions")):
        if upload_id and upload_id != "sample" and (
            upload_id not in uploads or not uploads[upload_id]["is_latest"]
        ):
            blockers.append(f"Select the current {caption} version.")
    for field in rfq["fields"]:
        if field["status"] != "ready_for_review":
            blockers.append(f'Review {field["label"]} in the RFQ ({field["status"].replace("_", " ")}).')
    for item in external:
        label = f'{item["sheet"]}!{item["cell"]}'
        resolution = item["resolution"]
        if not resolution:
            blockers.append(f"Resolve the external reference at {label}.")
        elif resolution["kind"] == "supplement":
            source = uploads.get(resolution["upload_id"])
            if (not source or not source["is_latest"] or not store.path(source).is_file()
                    or workbook_hash(store.path(source)) != resolution["sha256"]):
                blockers.append(f"Map {label} to the current supplementary upload.")

    rates = [field for field in draft["fields"] if field["role"] == "rate" and not field["rfq_field"]]
    requested_catalog = any(normalized(item["label"]) == "requested catalog model" and item["value"]
                            for item in rfq["other_fields"])
    if requested_catalog and not rates:
        blockers.append("Map a writable catalog rate cell in Template mapping for the requested product.")
    if draft["version"] is None:
        blockers.append("Save a template mapping draft before approving a run.")
    if data.prices.keys() - {target(field) for field in rates}:
        blockers.append("One or more price destinations changed. Review the template mapping again.")

    catalog_rates = []
    with registry.connect() as connection:
        create_price_schema(connection)
        for field in rates:
            destination = target(field)
            approval_id = data.prices.get(destination)
            selection = None
            if approval_id is None:
                blockers.append(f"Choose the approved catalog row for {field['label']} ({destination}).")
            else:
                row = connection.execute("""
                    SELECT snapshot_json FROM rfq_price_approvals
                    WHERE approval_id = ? AND rfq_id = ? AND template_id = ?
                """, (approval_id, data.rfq_id, data.template_id)).fetchone()
                if row:
                    selection = json.loads(row["snapshot_json"])
                if (not selection or selection["mapping_version"] != draft["version"]
                        or selection["template_sha256"] != draft["template_sha256"]
                        or selection["rfq"]["sha256"] != rfq["rfq"]["sha256"]):
                    blockers.append(f"Approve a price for {destination} using the current RFQ and mapping.")
                    selection = None
                if selection:
                    product = selection["product"]
                    current = connection.execute("""
                        SELECT s.sha256 FROM products p JOIN data_sources s USING (source_id)
                        WHERE p.record_id = ?
                    """, (product["record_id"],)).fetchone()
                    if current is None or current["sha256"] != product["source"]["sha256"]:
                        blockers.append(f"Catalog data changed. Review and approve a current price for {destination}.")
                    if not field["unit"] or normalized(field["unit"]) != normalized(product["unit"]):
                        blockers.append(f"Confirm the mapped unit for {destination} matches the catalog unit.")
            catalog_rates.append({"field": field, "target": destination, "approval_id": approval_id,
                                  "product": selection["product"] if selection else None})

    snapshot = {
        "template_id": data.template_id, "template_sha256": draft["template_sha256"],
        "mapping_version": draft["version"], "instructions_id": draft["instructions_id"],
        "rfq": rfq["rfq"], "fields": rfq["fields"], "catalog_rates": catalog_rates,
        "external": external, "outputs": [field for field in draft["fields"] if field["role"] == "output"],
        "blockers": blockers,
    }
    payload = json.dumps(snapshot, sort_keys=True, ensure_ascii=False)
    return {**snapshot, "fingerprint": sha256(payload.encode()).hexdigest()}


async def preview_run(request: Request):
    return await catalog_action(request, RunReview, lambda data: build_review(request, data))


def ensure_runs_table(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS costing_runs (
            run_id INTEGER PRIMARY KEY, fingerprint TEXT NOT NULL UNIQUE,
            approved_at TEXT NOT NULL, snapshot_json TEXT NOT NULL
        )
    """)


async def approve_run(request: Request):
    def save(data):
        registry = request.app.state.registry
        with registry.connect() as connection:
            ensure_runs_table(connection)
            # Initialize review tables before taking the write lock used for the final check.
            build_review(request, data)
            connection.execute("BEGIN IMMEDIATE")
            review = build_review(request, data)
            if review["fingerprint"] != data.fingerprint:
                raise ValueError("Inputs or sources changed. Review the calculation again.")
            if review["blockers"]:
                raise ValueError("Resolve the items in the calculation review before approving.")
            timestamp = datetime.now(timezone.utc).isoformat()
            connection.execute("""
                INSERT INTO costing_runs (fingerprint, approved_at, snapshot_json) VALUES (?, ?, ?)
                ON CONFLICT(fingerprint) DO NOTHING
            """, (data.fingerprint, timestamp, json.dumps(review)))
            row = connection.execute(
                "SELECT run_id, approved_at FROM costing_runs WHERE fingerprint = ?", (data.fingerprint,),
            ).fetchone()
        return {**dict(row), "status": "approved_for_calculation"}

    return await catalog_action(request, RunApproval, save, 201)


def get_run(request, run_id):
    with request.app.state.registry.connect() as connection:
        ensure_runs_table(connection)
        return connection.execute("SELECT * FROM costing_runs WHERE run_id = ?", (run_id,)).fetchone()


def current_snapshot(request, row):
    snapshot = json.loads(row["snapshot_json"])
    data = RunReview(
        template_id=snapshot["template_id"], rfq_id=snapshot["rfq"]["upload_id"],
        prices={rate["target"]: rate["approval_id"] for rate in snapshot["catalog_rates"]
                if rate["approval_id"] is not None},
    )
    current = build_review(request, data)
    if current["blockers"] or current["fingerprint"] != row["fingerprint"]:
        raise ValueError("Approved inputs or sources changed. Review the calculation again.")
    return snapshot


def run_status(request: Request):
    row = get_run(request, request.path_params["run_id"])
    if row is None:
        return JSONResponse({"error": "Unknown run."}, status_code=404)
    try:
        current_snapshot(request, row)
        valid = True
    except (OSError, ValueError):
        valid = False
    return JSONResponse({
        "run_id": row["run_id"], "approved_at": row["approved_at"],
        "status": "approved_for_calculation" if valid else "needs_review",
    })
