from web.shared_codex import SharedExtraction, propose_answers, sourced_value


def test_shared_codex_suggestions_are_grounded_and_grouped():
    def line(row, description, answered=()):
        return {"line": {"row": row, "description": description, "dimensions": {}},
                "pending": [{}], "confirmed": list(answered)}

    class Provider:
        def propose_shared_rows(self, model, rows, mappings):
            assert model is SharedExtraction
            assert [row["row"] for row in rows] == [6, 8]
            assert mappings[0]["mapping"] == "calculator:prb"
            return model.model_validate({"rows": [
                {"row": 6, "mapping": "calculator:prb", "inputs": [
                    {"question": "prb:PRB:D5", "quote": "5.2 mtr"},
                    {"question": "prb:PRB:D6", "quote": "1.3 mtr"},
                    {"question": "prb:PRB:D7", "quote": "990 mm"},
                ]},
                {"row": 8, "mapping": "calculator:invented", "inputs": []},
            ]})

    snapshot = {"rows": [line(6, "PRB 5.2 mtr L x 1.3 mtr W"), line(7, "PRB 5.2 mtr L x 1.3 mtr W"),
                         line(8, "Unmapped transfer")]}
    mapping = {"products": [], "calculators": [{
        "id": "prb", "label": "PRB", "fields": [
            {"role": "input", "sheet": "PRB", "cell": "D5", "label": "Length", "unit": "m"},
            {"role": "input", "sheet": "PRB", "cell": "D6", "label": "Width", "unit": "mm"},
            {"role": "input", "sheet": "PRB", "cell": "D7", "label": "Height", "unit": "mm"},
        ],
    }]}
    answers = propose_answers(snapshot, mapping, Provider())
    assert [answer.question for answer in answers] == ["mapping", "prb:PRB:D5", "prb:PRB:D6"]
    assert all(answer.rows == [6, 7] for answer in answers)
    assert answers[1].value == sourced_value("5.2 mtr", "m", ["PRB 5.2 mtr L"])
    assert answers[2].value == 1300
    assert sourced_value("90 deg", "degrees", ["0–90 deg"]) is None
    assert sourced_value("5.2 m", "m", ["15.2 m"]) is None


def test_shared_codex_prefills_only_opted_in_workbook_defaults():
    from openpyxl import Workbook

    class Provider:
        def propose_shared_rows(self, model, rows, mappings):
            recipe = next(entry for entry in mappings if entry["mapping"] == "product:combined")
            assert recipe["standard_component_counts"] is True
            assert recipe["standard_inputs"] == [{"question": "prb:PRB:D6", "label": "Width"}]
            return model.model_validate({"rows": [{
                "row": 6, "mapping": "product:combined", "inputs": [
                    {"question": "prb:PRB:D5", "quote": "5.2 m"},
                    {"question": "prb:PRB:D7", "quote": "9 m"},
                ], "use_standard_inputs": ["prb:PRB:D6", "prb:PRB:D7"],
                "use_standard_counts": True,
            }]})

    workbook = Workbook()
    workbook.active.title = "PRB"
    workbook.active["D6"] = 1300
    workbook.active["D7"] = 2000
    mapping = {"products": [{"id": "combined", "label": "Combined", "standard_counts": True,
                             "components": [{"calculator_id": "prb", "count": 1}]}],
               "calculators": [{"id": "prb", "label": "PRB", "standard_cells": ["PRB!D6"],
                                "fields": [
                                    {"role": "input", "sheet": "PRB", "cell": cell, "label": label, "unit": unit}
                                    for cell, label, unit in [("D5", "Length", "m"), ("D6", "Width", "mm"),
                                                             ("D7", "Height", "mm")]
                                ]}]}
    snapshot = {"rows": [{"line": {"row": 6, "description": "PRB length 5.2 m", "dimensions": {}},
                          "pending": [{}], "confirmed": []}]}
    answers = propose_answers(snapshot, mapping, Provider(), workbook)
    assert [(item.question, item.choice) for item in answers] == [
        ("mapping", "select"), ("prb:PRB:D5", "enter"), ("prb:PRB:D6", "keep"), ("prb:count", "confirm"),
    ]
    workbook.close()
