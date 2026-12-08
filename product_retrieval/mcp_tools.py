"""Catalog endpoints for the shared local MCP server."""

import os
from pathlib import Path

from .indexer import CatalogIndexer
from .registry import ROOT, SourceMetadata, SourceRegistry
from .search import CatalogSearch


def register_catalog_tools(mcp):
    registry = SourceRegistry(
        Path(os.environ.get("EXCEL_CATALOG_DB", ROOT / "data" / "catalog.db")),
        Path(os.environ.get("EXCEL_CATALOG_DIR", ROOT / "data" / "sources")),
    )
    indexer = CatalogIndexer(registry)
    search = CatalogSearch(registry)

    @mcp.tool()
    def preview_data_source(metadata: SourceMetadata) -> dict:
        """Preview detected headers or validate manual mappings for an Excel catalog."""
        prepared, digest = registry.prepare(metadata)
        return {**prepared.model_dump(), "sha256": digest}

    @mcp.tool()
    def register_data_source(metadata: SourceMetadata) -> dict:
        """Register and index a catalog within the configured local catalog directory."""
        return indexer.register(metadata)

    @mcp.tool()
    def list_data_sources() -> list[dict]:
        """List registered Excel catalogs and their indexing status."""
        return registry.list()

    @mcp.tool()
    def describe_data_source(source_id: str) -> dict:
        """Describe the catalog, its sheet mappings, and its indexed version."""
        return registry.describe(source_id)

    @mcp.tool()
    def refresh_data_source(source_id: str) -> dict:
        """Manually refresh a registered catalog after updating its Excel file."""
        return indexer.refresh(source_id)

    @mcp.tool()
    def search_products(
        query: str, source_id: str | None = None, sheet_name: str | None = None,
        manufacturer: str | None = None, category: str | None = None,
        currency: str | None = None, min_price: str | None = None,
        max_price: str | None = None, limit: int = 20, offset: int = 0,
    ) -> dict:
        """Search all registered catalogs with exact, full-text and fuzzy matching."""
        return search.search(
            query, source_id=source_id, sheet_name=sheet_name, manufacturer=manufacturer,
            category=category, currency=currency, min_price=min_price, max_price=max_price,
            limit=limit, offset=offset,
        )

    @mcp.tool()
    def get_product_details(record_id: int) -> dict:
        """Read a specific indexed product, raw row, and source citation."""
        return search.details(record_id)

    @mcp.tool()
    def compare_products(record_ids: list[int]) -> dict:
        """Return source-cited catalog records for side-by-side review."""
        if not 2 <= len(record_ids) <= 10:
            raise ValueError("Supply between 2 and 10 product record IDs.")
        return {"products": [search.details(record_id) for record_id in record_ids]}

    @mcp.tool()
    def get_product_price(record_id: int) -> dict:
        """Return the exact source record's price, currency, unit and provenance."""
        product = search.details(record_id)
        return {field: product[field] for field in (
            "record_id", "product_name", "model", "price", "price_raw", "currency", "unit", "source",
        )}
