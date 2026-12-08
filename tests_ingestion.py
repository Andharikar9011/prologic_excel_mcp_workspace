from pathlib import Path

from product_retrieval.ingestion import inspect_excel_source, iter_product_records, normalize_price


def test_price_normalization():
    assert str(normalize_price("8,04,377")) == "804377"
    assert str(normalize_price("₹ 4,000")) == "4000"
    assert str(normalize_price(147.69)) == "147.69"
    assert normalize_price("N/A") is None


def test_electrical_workbook():
    workbook = Path(__file__).parent / "data" / "sources" / "Electrical_Cost_Centre_R2.xlsx"
    result = inspect_excel_source(workbook)
    assert len(result["worksheets"]) == 8
    assert result["total_records"] == 404
    records = list(iter_product_records(workbook, "electrical_cost_centre"))
    assert len(records) == 404
    assert records[0].product_name
    assert records[0].sheet_name == "PLC_Cost"


if __name__ == "__main__":
    test_price_normalization()
    test_electrical_workbook()
    print("Ingestion tests passed.")
