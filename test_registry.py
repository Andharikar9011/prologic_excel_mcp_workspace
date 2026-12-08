from pathlib import Path

import pytest
from openpyxl import Workbook

from product_retrieval.registry import SourceMetadata, SourceRegistry, workbook_hash

SAMPLE = Path(__file__).parent / "data" / "sources" / "Electrical_Cost_Centre_R2.xlsx"


def test_sample_registry(tmp_path):
    registry = SourceRegistry(tmp_path / "catalog.db", SAMPLE.parent)
    metadata = SourceMetadata(source_id="electrical", file_path=SAMPLE.name, name="Electrical")
    result = registry.register(metadata)
    assert len(result["sheets"]) == 8
    assert result["sha256"] == workbook_hash(SAMPLE)
    assert result["status"] == "registered"
    assert SourceRegistry(registry.database, SAMPLE.parent).list() == [result]
    with pytest.raises(ValueError, match="already exists"):
        registry.register(metadata)


def test_manual_mapping_and_path_validation(tmp_path):
    wb = Workbook()
    wb.active.title = "Inventory"
    wb.active.append(["Stock list"])
    wb.active.append(["SKU code", "Net amount", "Item title"])
    wb.save(tmp_path / "inventory.xlsx")
    registry = SourceRegistry(tmp_path / "catalog.db", tmp_path)
    config = dict(source_id="stock", name="Stock", category="Mechanical")
    metadata = SourceMetadata(**config, file_path="inventory.xlsx", sheets=[{
        "sheet_name": "Inventory", "header_row": 2,
        "columns": {"model": 1, "unit_price": 2, "product_name": 3},
    }])
    assert registry.register(metadata)["sheets"][0]["columns"]["unit_price"] == 2
    with pytest.raises(FileNotFoundError):
        registry.register(SourceMetadata(**config, file_path="missing.xlsx"))
    with pytest.raises(ValueError, match="configured catalog"):
        registry.register(SourceMetadata(**config, file_path="../outside.xlsx"))
    with pytest.raises(ValueError, match="empty or missing"):
        registry.prepare(metadata.model_copy(update={"sheets": [
            metadata.sheets[0].model_copy(update={"columns": {"model": 4}})
        ]}))
