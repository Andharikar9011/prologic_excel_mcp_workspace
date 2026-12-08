"""Record a human's exact catalog price selection for an RFQ."""

from datetime import datetime, timezone
import json

from pydantic import BaseModel, ConfigDict, Field
from starlette.requests import Request
from starlette.responses import JSONResponse

from product_retrieval.database import migrate_products
from product_retrieval.registry import workbook_hash
from product_retrieval.search import SELECT_PRODUCTS, product_result

from .catalogs import catalog_action
from .mappings import get_mapping_draft


class PriceApproval(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    rfq_id: str = Field(min_length=1, max_length=64)
    template_id: str = Field(min_length=1, max_length=64)
    mapping_version: int | None = Field(ge=1)
    query: str = Field(min_length=1, max_length=250)
    record_id: int = Field(ge=1)
    catalog_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


def create_schema(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS rfq_price_approvals (
            approval_id INTEGER PRIMARY KEY,
            rfq_id TEXT NOT NULL, template_id TEXT NOT NULL, approved_at TEXT NOT NULL,
            snapshot_json TEXT NOT NULL
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS approvals_context
        ON rfq_price_approvals (rfq_id, template_id, approval_id)
    """)


def load_price_approvals(request: Request) -> JSONResponse:
    ids = request.query_params
    with request.app.state.registry.connect() as connection:
        create_schema(connection)
        records = connection.execute("""
            SELECT approval_id, approved_at, snapshot_json FROM rfq_price_approvals
            WHERE rfq_id = ? AND template_id = ? ORDER BY approval_id DESC LIMIT 25
        """, (ids.get("rfq_id"), ids.get("template_id"))).fetchall()
    return JSONResponse({"approvals": [
        {**json.loads(row["snapshot_json"]), "approval_id": row["approval_id"], "approved_at": row["approved_at"]}
        for row in records
    ]})


async def save_price_approval(request: Request) -> JSONResponse:
    def save(approval):
        store = request.app.state.uploads
        rfq = store.get(approval.rfq_id, "rfq")
        if workbook_hash(store.path(rfq)) != rfq["sha256"]:
            raise ValueError("The RFQ changed. Upload and review the new version.")
        draft = get_mapping_draft(request, approval.template_id)
        if draft["version"] != approval.mapping_version:
            raise ValueError("The template mapping changed. Extract the RFQ again.")
        timestamp = datetime.now(timezone.utc).isoformat()
        with request.app.state.registry.connect() as connection:
            migrate_products(connection)
            create_schema(connection)
            row = connection.execute(
                SELECT_PRODUCTS + "WHERE p.record_id = ?", (approval.record_id,),
            ).fetchone()
            if row is None or row["source_sha256"] != approval.catalog_sha256:
                raise ValueError("This catalog record changed. Search again and review the current price.")
            product = product_result(row)
            if product["price"] is None or not product["currency"] or not product["unit"]:
                raise ValueError("An approval requires a price, currency, and unit from the source row.")
            snapshot = {
                "query": approval.query, "product": product,
                "rfq": {key: rfq[key] for key in ("upload_id", "filename", "version", "sha256")},
                "template_sha256": draft["template_sha256"], "mapping_version": draft["version"],
            }
            cursor = connection.execute("""
                INSERT INTO rfq_price_approvals (rfq_id, template_id, approved_at, snapshot_json)
                VALUES (?, ?, ?, ?)
            """, (approval.rfq_id, approval.template_id, timestamp, json.dumps(snapshot)))
            approval_id = cursor.lastrowid
        return {**snapshot, "approval_id": approval_id, "approved_at": timestamp}

    return await catalog_action(request, PriceApproval, save, 201)
