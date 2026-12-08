"""Manual, transactional catalog indexing."""

from contextlib import closing
from datetime import datetime, timezone
from itertools import islice
import json

from .database import migrate_products
from .ingestion import iter_product_records
from .registry import SourceMetadata, SourceRegistry, workbook_hash


def normalized(value: str | None) -> str | None:
    return " ".join(value.casefold().split()) if value else None


class CatalogIndexer:
    def __init__(self, registry: SourceRegistry):
        self.registry = registry

    def register(self, metadata: SourceMetadata) -> dict:
        prepared, digest = self.registry.prepare(metadata)
        with self.registry.connect() as connection:
            migrate_products(connection)
            self.registry.insert(connection, prepared, digest)
            count = self._replace(connection, prepared, digest)
        return {**self.registry.describe(metadata.source_id), "record_count": count}

    def refresh(self, source_id: str, *, file_path: str | None = None) -> dict:
        with self.registry.connect() as connection:
            migrate_products(connection)
            row = connection.execute(
                "SELECT metadata_json FROM data_sources WHERE source_id = ?", (source_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"Unknown source ID: {source_id}")
            metadata = SourceMetadata.model_validate_json(row["metadata_json"])
            if file_path is not None:
                metadata = metadata.model_copy(update={"file_path": file_path})
            prepared, digest = self.registry.prepare(metadata)
            count = self._replace(connection, prepared, digest)
        return {**self.registry.describe(source_id), "record_count": count}

    def _replace(self, connection, metadata: SourceMetadata, digest: str) -> int:
        path = self.registry.resolve_source(metadata.file_path)
        timestamp = datetime.now(timezone.utc).isoformat()
        mappings = {sheet.sheet_name: (sheet.header_row, sheet.columns) for sheet in metadata.sheets}
        connection.execute("DELETE FROM products WHERE source_id = ?", (metadata.source_id,))
        count = 0
        with closing(iter_product_records(path, metadata.source_id, sheet_mappings=mappings)) as records:
            while batch := list(islice(records, 1000)):
                connection.executemany("""
                    INSERT INTO products (
                        source_id, sheet_name, excel_row, product_name, model, model_key, name_key,
                        manufacturer, manufacturer_key, category, category_key, unit, currency,
                        currency_key, price_numeric, price_raw, description, comment, remarks,
                        serial_number, raw_json, indexed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, [
                    (
                        r.source_id, r.sheet_name, r.excel_row, r.product_name, r.model,
                        normalized(r.model), normalized(r.product_name), r.manufacturer,
                        normalized(r.manufacturer), r.category or metadata.category,
                        normalized(r.category or metadata.category), r.unit, r.currency,
                        normalized(r.currency), r.unit_price, r.unit_price_raw, r.description,
                        r.comment, r.remarks, r.serial_number,
                        json.dumps(r.raw_values, default=str, ensure_ascii=False), timestamp,
                    )
                    for r in batch
                ])
                count += len(batch)
        if not count:
            raise ValueError("Catalog contains no product rows. Existing index was preserved.")
        if workbook_hash(path) != digest:
            raise ValueError("Excel source changed during indexing. Retry with a stable file.")
        connection.execute(
            "UPDATE data_sources SET sha256 = ?, indexed_at = ?, metadata_json = ? WHERE source_id = ?",
            (digest, timestamp, metadata.model_dump_json(), metadata.source_id),
        )
        return count
