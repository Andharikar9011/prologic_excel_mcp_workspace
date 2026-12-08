from openpyxl import Workbook

from product_retrieval.indexer import CatalogIndexer
from product_retrieval.registry import SourceMetadata, SourceRegistry
from product_retrieval.search import CatalogSearch


def test_combined_search(tmp_path):
    registry = SourceRegistry(tmp_path / "catalog.db", tmp_path)
    indexer = CatalogIndexer(registry)
    for source, headers, records, map_ in [
        ("first", ["Name", "Model", "Make", "Currency", "Price"], [
            ["Inductive sensor", "AB-20", "IFM", "EUR", "15.01"],
            ["Inductive sensor", "AB-200", "Other", "USD", 10],
        ], None),
        ("second", ["Item", "Code", "Vendor", "ISO", "Rate"], [
            ["Inductive sensor", "AB-20", "IFM", "EUR", "15.02"],
        ], [{"sheet_name": "Sheet", "header_row": 1, "columns": {
            "product_name": 1, "model": 2, "manufacturer": 3, "currency": 4, "unit_price": 5,
        }}]),
    ]:
        wb = Workbook()
        wb.active.append(headers)
        for row in records:
            wb.active.append(row)
        wb.save(tmp_path / f"{source}.xlsx")
        indexer.register(SourceMetadata(
            source_id=source, name=source, file_path=f"{source}.xlsx", category="Sensor", sheets=map_,
        ))

    search = CatalogSearch(registry)
    hits = search.search("AB-20")["results"]
    assert [item["match_type"] for item in hits[:2]] == ["exact", "exact"]
    assert {item["source"]["filename"] for item in hits[:2]} == {"first.xlsx", "second.xlsx"}
    assert search.search("inductive sensor", limit=1)["has_more"]
    assert search.search("inductve sensor")["results"][0]["match_type"] == "fuzzy"
    filtered = search.search("sensor", manufacturer="ifm", currency="eur", category="sensor",
                             min_price="15.011", max_price="15.02")["results"]
    assert [result["price"] for result in filtered] == ["15.02"]
    assert search.details(filtered[0]["record_id"])["raw_values"][1] == "AB-20"
    assert search.search("wooden giraffe")["results"] == []
