"""Review and pin an approved costing run before any workbook writes."""

from datetime import datetime, timezone
from hashlib import sha256
import json

from pydantic import BaseModel, ConfigDict, Field
from starlette.requests import Request
from starlette.responses import JSONResponse

from product_retrieval.indexer import normalized
from product_retrieval.registry import workbook_hash
from rfq_analysis.contracts import Record, RecordId

from .ai_review import AiReview, build_ai_fields, resolve_value
from .catalogs import catalog_action
from .dependencies import dependency_report, resolve_dependency
from .graphs import Graph, build_plan, get_graph
from .mappings import get_mapping_draft
from .process_plans import approved_process_plan
from .prices import create_schema as create_price_schema
from .rfq import ExtractionRequest, review_rfq
from .rfq_jobs import assigned_product
from .workbook_values import WorkbookReview, apply_workbook_review


class WorkflowSources(BaseModel):
    model_config = ConfigDict(extra="forbid")

    catalogs: list[str] = Field(default_factory=list, max_length=25)
    supplements: list[str] = Field(default_factory=list, max_length=25)


class JobProduct(Record):
    job_id: RecordId
    item_id: RecordId


class RunReview(ExtractionRequest):
    prices: dict[str, int] = Field(default_factory=dict, max_length=100)
    workflow: WorkflowSources | None = None
    workflow_id: str | None = Field(default=None, max_length=64)
    ai: AiReview | None = None
    job_product: JobProduct | None = None
    workbook_review: WorkbookReview | None = None


class RunApproval(RunReview):
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


def target(field):
    return f'{field["sheet"]}!{field["cell"].upper()}'


def build_review(request, data):
    registry = request.app.state.registry
    store = request.app.state.uploads
    draft = get_mapping_draft(request, data.template_id)
    blockers = []
    ai_context = None
    if data.ai is not None:
        rfq, ai_context = build_ai_fields(request, data, draft, blockers)
    else:
        rfq = review_rfq(request, data, draft)
    external = dependency_report(request, data.template_id)["external"]
    if data.job_product:
        job, plan = assigned_product(request, data.job_product.job_id, data.job_product.item_id)
        if (not ai_context or ai_context["extraction_id"] != job["extraction_id"]
                or ai_context["item_id"] != data.job_product.item_id
                or data.rfq_id != job["rfq_id"] or data.template_id != plan["template_id"]
                or data.workflow_id != plan["workflow_id"] or data.workflow is None
                or data.workflow.model_dump() != plan["workflow"]):
            blockers.append("Review the correct RFQ product, workflow and workbook.")
        if plan["instructions_id"] and plan["instructions_id"] != draft["instructions_id"]:
            blockers.append("Select the connected process instructions in Template mapping and save the draft.")
    elif data.workflow_id:
        graph = Graph.model_validate_json(get_graph(request, data.workflow_id)["graph_json"])
        validation = build_plan(request, graph)
        plan = validation["plan"]
        if plan is None:
            blockers.extend(validation["errors"])
        elif (plan["rfq_id"] != data.rfq_id or plan["template_id"] != data.template_id
              or data.workflow is None or plan["workflow"] != data.workflow.model_dump()):
            blockers.append("The selected files differ from the finalized workflow. Finalize the edited graph again.")
        elif plan["instructions_id"] and plan["instructions_id"] != draft["instructions_id"]:
            blockers.append("Select the connected process instructions in Template mapping and save the draft.")

    if not rfq["fields"] and data.ai is None:
        blockers.append("Map RFQ input fields in Template mapping before approving a run.")
    uploads = {item["upload_id"]: item for item in store.list()}

    for upload_id, caption in ((data.template_id, "template"), (data.rfq_id, "RFQ"),
                               (draft["instructions_id"], "process instructions")):
        if upload_id and upload_id != "sample" and (
            upload_id not in uploads or not uploads[upload_id]["is_latest"]
        ):
            blockers.append(f"Select the current {caption} version.")
    for field in rfq["fields"]:
        if field["status"] != "ready_for_review" and data.ai is None:
            blockers.append(f'Review {field["label"]} in the RFQ ({field["status"].replace("_", " ")}).')
    connected = None
    if data.workflow is not None:
        catalogs = {source["source_id"]: source for source in registry.list() if source["indexed_at"]}
        connected = {"catalogs": [], "supplements": []}
        for source_id in sorted(set(data.workflow.catalogs)):
            saved = catalogs.get(source_id)
            if saved is None:
                blockers.append(f"Connect an indexed catalog for {source_id}.")
            else:
                connected["catalogs"].append({key: saved[key] for key in ("source_id", "sha256", "indexed_at")})
        for upload_id in sorted(set(data.workflow.supplements)):
            saved = uploads.get(upload_id)
            if not saved or saved["kind"] != "supplement" or not saved["is_latest"]:
                blockers.append("Reconnect a current supplementary workbook.")
            else:
                connected["supplements"].append({key: saved[key] for key in ("upload_id", "sha256", "version")})

    external_choices = (data.ai.external_resolutions or {}) if data.job_product and data.ai else {}
    if external_choices.keys() - {target(item) for item in external}:
        blockers.append("A dependency choice refers to a cell outside this workflow.")
    for item in external:
        label = f'{item["sheet"]}!{item["cell"]}'
        choice = external_choices.get(label)
        if choice:
            try:
                item["resolution"] = resolve_dependency(request, item, choice)
                item["status"] = "mapped" if item["resolution"] else "unresolved"
            except (OSError, ValueError) as exc:
                item["resolution"] = None
                item["status"] = "unresolved"
                blockers.append(f"{label}: {exc}")
        resolution = item["resolution"]
        if not resolution:
            blockers.append(f"Resolve the external reference at {label}.")
        elif resolution["kind"] == "supplement":
            source = uploads.get(resolution["upload_id"])
            job_sources = ai_context["supplementary_sources"] if data.job_product and ai_context else []
            active_supplements = {entry["upload_id"] for entry in job_sources}
            if data.workflow is not None and not choice and resolution["upload_id"] not in (
                set(data.workflow.supplements) | active_supplements
            ):
                blockers.append(f"Connect the supplementary workbook mapped to {label}.")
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
    if data.ai is not None:
        destinations = {target(field) for field in rates}
        input_destinations = {f'{field["target_sheet"]}!{field["target_cell"]}' for field in rfq["fields"]}
        if destinations & input_destinations:
            blockers.append("A workbook cell cannot receive both an RFQ value and a catalog rate.")
        if data.ai.resolutions.keys() - (destinations | input_destinations):
            blockers.append("A resolution refers to a destination no longer present in the mapping.")
        if not rfq["fields"] and not rates:
            blockers.append("Map at least one RFQ input or catalog rate before approving.")
        if not any(field["role"] == "output" for field in draft["fields"]):
            blockers.append("Save at least one output cell in Template mapping.")
    with registry.connect() as connection:
        create_price_schema(connection)
        for field in rates:
            destination = target(field)
            approval_id = data.prices.get(destination)
            selection = None
            choice = data.ai.resolutions.get(destination) if data.ai else None
            if choice:
                try:
                    resolved = resolve_value(request, choice, field["unit"], rate=True)
                    catalog_rates.append({
                        "field": field, "target": destination, "approval_id": None, "resolution": resolved,
                        "product": {"price": resolved["value"], "unit": resolved["unit"],
                                    "currency": resolved["currency"], "source": resolved},
                    })
                    continue
                except (ValueError, OSError) as exc:
                    blockers.append(f"{field['label']} ({destination}): {exc}")
            elif approval_id is None:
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
                    if data.workflow is not None and product["source"]["source_id"] not in data.workflow.catalogs:
                        blockers.append(f"Choose a price from a connected catalog for {destination}.")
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
    if ai_context:
        snapshot["ai_review"] = ai_context
    if data.workflow is not None:
        snapshot["workflow"] = {
            "catalogs": sorted(set(data.workflow.catalogs)), "supplements": sorted(set(data.workflow.supplements)),
        }
        snapshot["connected_sources"] = connected
    if data.workflow_id:
        snapshot["workflow_id"] = data.workflow_id
        process_plan = approved_process_plan(request, data.workflow_id, draft["template_sha256"])
        if process_plan:
            snapshot["process_plan"] = process_plan
    if data.job_product:
        snapshot["job_product"] = data.job_product.model_dump()
    workbook_inputs = apply_workbook_review(request, data, snapshot) if data.workbook_review is not None else None
    if process_plan := snapshot.get("process_plan"):
        stage_inputs = {(cell["sheet"], cell["cell"].upper()) for step in process_plan["steps"] for cell in step["writes"]}
        for output in snapshot["outputs"]:
            if (output["sheet"], output["cell"].upper()) in stage_inputs:
                blockers.append(f'Process steps cannot write to mapped output {output["sheet"]}!{output["cell"]}.')
        for field in snapshot["fields"]:
            destination = field["target_sheet"], field["target_cell"].upper()
            if destination not in stage_inputs:
                continue
            if data.ai and field.get("reason") == "Choose a source value.":
                message = f'{field["label"]} ({destination[0]}!{destination[1]}): {field["reason"]}'
            elif not data.ai and field["status"] == "missing":
                message = f'Review {field["label"]} in the RFQ (missing).'
            else:
                continue
            if message in blockers:
                blockers.remove(message)
                field["status"] = "deferred_to_process"
                field["reason"] = "Enter this value when the process reaches this step."
                field["candidates"] = []
    payload = json.dumps(snapshot, sort_keys=True, ensure_ascii=False)
    return {**snapshot, "fingerprint": sha256(payload.encode()).hexdigest(),
            **({"workbook_inputs": workbook_inputs} if workbook_inputs is not None else {})}


async def preview_run(request: Request):
    return await catalog_action(request, RunReview, lambda data: build_review(request, data))


def ensure_runs_table(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS costing_runs (
            run_id INTEGER PRIMARY KEY, fingerprint TEXT NOT NULL UNIQUE,
            approved_at TEXT NOT NULL, snapshot_json TEXT NOT NULL
        )
    """)


def save_approval(connection, review, fingerprint):
    if review["fingerprint"] != fingerprint:
        raise ValueError("Inputs or sources changed. Review the calculation again.")
    if review["blockers"]:
        raise ValueError("Resolve the items in the calculation review before approving.")
    timestamp = datetime.now(timezone.utc).isoformat()
    connection.execute("""
        INSERT INTO costing_runs (fingerprint, approved_at, snapshot_json) VALUES (?, ?, ?)
        ON CONFLICT(fingerprint) DO NOTHING
    """, (fingerprint, timestamp, json.dumps({key: value for key, value in review.items() if key != "workbook_inputs"})))
    row = connection.execute(
        "SELECT run_id, approved_at FROM costing_runs WHERE fingerprint = ?", (fingerprint,),
    ).fetchone()
    return row


async def approve_run(request: Request):
    def save(data):
        if data.job_product:
            raise ValueError("Approve RFQ job products through the batch endpoint.")
        registry = request.app.state.registry
        with registry.connect() as connection:
            ensure_runs_table(connection)
            # Initialize review tables before taking the write lock used for the final check.
            build_review(request, data)
            connection.execute("BEGIN IMMEDIATE")
            review = build_review(request, data)
            row = save_approval(connection, review, data.fingerprint)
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
        workflow=snapshot.get("workflow"), workflow_id=snapshot.get("workflow_id"),
        ai=snapshot.get("ai_review", {}).get("request"), job_product=snapshot.get("job_product"),
        workbook_review=snapshot.get("workbook_values", {}).get("request"),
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
