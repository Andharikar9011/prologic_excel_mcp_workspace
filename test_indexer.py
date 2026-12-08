import pytest
from openpyxl import Workbook

from product_retrieval.indexer import CatalogIndexer
from product_retrieval.registry import SourceMetadata, SourceRegistry
from test_registry import SAMPLE


def test_sample_index(tmp_path):
    registry = SourceRegistry(tmp_path / "catalog.db", SAMPLE.parent)
    indexer = CatalogIndexer(registry)
    result = indexer.register(SourceMetadata(source_id="electrical", name="Electrical", file_path=SAMPLE.name))
    assert result["record_count"] == 404
    assert result["indexed_at"]
    with registry.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM products_fts").fetchone()[0] == 404


def test_atomic_refresh(tmp_path):
    def save(header, rows):
        book = Workbook()
        book.active.append(header)
        for row in rows:
            book.active.append(row)
        book.save(tmp_path / "parts.xlsx")

    header = ["Name", "Model", "Price", "Notes"]
    save(header, [["Sensor", "A-100", "10–20", "original"]])
    registry = SourceRegistry(tmp_path / "catalog.db", tmp_path)
    indexer = CatalogIndexer(registry)
    indexer.register(SourceMetadata(source_id="parts", name="Parts", file_path="parts.xlsx"))
    with registry.connect() as connection:
        row = connection.execute("SELECT * FROM products").fetchone()
        assert row["excel_row"] == 2
        assert row["price_numeric"] is None
        assert row["price_raw"] == "10–20"
        assert '"original"' in row["raw_json"]
    save(header, [["Switch", "B-200", 35]])
    indexer.refresh("parts")
    save(header, [])
    with pytest.raises(ValueError, match="no product rows"):
        indexer.refresh("parts")
    save(["Other", "Model", "Price"], [["Wrong", "B-300", 15]])
    with pytest.raises(ValueError, match="headers changed"):
        indexer.refresh("parts")
    with registry.connect() as connection:
        assert [row["model"] for row in connection.execute("SELECT model FROM products")] == ["B-200"]
        assert connection.execute("SELECT count(*) FROM products_fts WHERE products_fts MATCH 'sensor'").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM products_fts WHERE products_fts MATCH 'switch'").fetchone()[0] == 1
