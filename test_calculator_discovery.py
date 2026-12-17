from openpyxl import Workbook

from web.calculator_discovery import DiscoveredCalculators, checked_drafts, workbook_evidence


def test_discovery_checks_single_and_multiple_inputs_across_worksheets():
    book = Workbook()
    sheet = book.active
    sheet.title = "Single"
    sheet["A1"], sheet["B1"] = "Length (m)", 2
    sheet["A2"], sheet["B2"] = "Unit cost", "=B1*10"
    other = book.create_sheet("Second product")
    other["A1"], other["B1"] = "Width (mm)", 0
    other["A2"], other["B2"] = "Unit cost", "=B1+Single!B1+Settings!B1+Settings!D2"
    settings = book.create_sheet("Settings")
    settings["A1"], settings["B1"] = "Pitch (mm)", 8
    settings["A2"], settings["B2"] = "Unrelated", 999
    settings["D1"], settings["D2"] = "Rate", 7000

    def field(sheet, cell, role):
        return {"label": cell, "sheet": sheet, "cell": cell, "role": role, "unit": "mm"}

    proposal = DiscoveredCalculators.model_validate({"calculators": [
        {"id": "one", "label": "Single input", "fields": [
            field("Single", "B1", "input"), field("Single", "B2", "output"),
        ]},
        {"id": "two", "label": "Multiple inputs", "standard_cells": ["Settings!B1", "Settings!B2"],
         "fields": [field("Second product", "B1", "input"), field("Single", "B1", "input"),
                    field("Settings", "B1", "input"), field("Settings", "B2", "input"),
                    field("Settings", "D2", "input"),
                    field("Single", "B2", "input"), field("Second product", "B2", "output")]},
    ]})
    inventory = workbook_evidence(book)
    drafts, warnings = checked_drafts(book, proposal, {"calculators": []}, inventory)
    assert not warnings
    assert [len(draft["fields"]) for draft in drafts] == [2, 4]
    assert drafts[1]["standard_cells"] == ["Settings!B1"]
    assert drafts[1]["fields"][0]["evidence"]["source_value"] == "0"
    assert book["Second product"]["B2"].value == "=B1+Single!B1+Settings!B1+Settings!D2"
    book.close()


def test_product_discovery_preserves_verified_draft_when_another_product_times_out():
    from web.calculator_discovery import DiscoveryRequest, discover_products, product_groups

    book = Workbook()
    book.active.title = "PRB"
    book.create_sheet("TC cost")
    book.create_sheet("Shared inputs")
    book["Shared inputs"]["A1"], book["Shared inputs"]["B1"] = "Length", 4
    for name in ("PRB", "TC cost"):
        book[name]["A2"], book[name]["B2"] = "Unit cost", "='Shared inputs'!B1*10"
    groups = product_groups([
        {"row": 1, "description": "PRB 5.2 m", "status": "unresolved"},
        {"row": 2, "description": "PRB 3 m", "status": "unresolved"},
        {"row": 3, "description": "Transfer car 4.5 m", "status": "unresolved"},
        {"row": 4, "description": "Elevator", "status": "unresolved"},
    ])

    class Provider:
        def discover_calculators(self, model, descriptions, sheets, existing):
            assert len(sheets) == 1
            assert sheets[0]["outputs"][0]["inputs"][0]["sheet"] == "Shared inputs"
            if sheets[0]["sheet"] == "TC cost":
                assert descriptions == ["Transfer car 4.5 m"]
                raise ValueError("Codex analysis timed out.")
            assert descriptions == ["PRB 5.2 m", "PRB 3 m"]
            return model.model_validate({"calculators": [{"id": "prb", "label": "PRB", "fields": [
                {"sheet": "Shared inputs", "cell": "B1", "label": "Length", "role": "input", "unit": "m"},
                {"sheet": "PRB", "cell": "B2", "label": "Unit cost", "role": "output", "unit": "test"},
            ]}]})

    drafts, pending, warnings = discover_products(
        book, groups, {"calculators": []}, Provider(), DiscoveryRequest(job_id="test"),
    )
    assert [item["id"] for item in drafts] == ["prb"]
    assert [item["row"] for item in pending] == [3, 4]
    assert pending[0]["reason"] == "Codex analysis timed out."
    assert pending[0]["selected_sheet"] == "TC cost"
    assert pending[1]["selected_sheet"] is None
    assert not warnings
    book.close()
