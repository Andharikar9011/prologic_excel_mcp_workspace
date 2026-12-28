import pytest
from pydantic import ValidationError

from rfq_analysis.workflow_contracts import WorkbookWorkflowPlan


def step(id, operation, parents=(), checkpoint=None):
    return {"id": id, "title": id, "operation": operation,
            "depends_on": list(parents), "checkpoint_before": checkpoint}


def recalculate(workbook):
    return {"kind": "recalculate", "workbook_id": workbook,
            "outputs": [{"sheet": "Summary", "cell": "B2"}]}


def transfer(source, destination, cell):
    return {"kind": "transfer", "source": {"workbook_id": source, "sheet": "Summary", "cell": "B2"},
            "destination": {"workbook_id": destination, "sheet": "Inputs", "cell": cell}}


def plan(workbooks, steps):
    return WorkbookWorkflowPlan(
        instructions_sha256="a" * 64,
        workbooks=[{"id": name, "label": name, "sha256": "b" * 64} for name in workbooks],
        steps=steps,
    )


def test_mechanical_and_electrical_prompt_plan():
    proposal = plan(["mechanical", "electrical", "catalog", "final"], [
        step("mechanical", recalculate("mechanical")),
        step("rates", {"kind": "resolve_reference", "workbook_id": "electrical",
                       "reference_workbook_id": "catalog", "reference": "Shared rates"}),
        step("electrical", recalculate("electrical"), ["rates"],
             {"kind": "missing_input", "prompt": "Confirm missing critical rates."}),
        step("mechanical_transfer", transfer("mechanical", "final", "B3"), ["mechanical", "electrical"],
             {"kind": "approval", "prompt": "Approve final transfers and confirm markup."}),
        step("electrical_transfer", transfer("electrical", "final", "B4"), ["mechanical_transfer"]),
        step("total", recalculate("final"), ["electrical_transfer"]),
        step("download", {"kind": "export", "workbook_id": "final"}, ["total"]),
    ])
    assert WorkbookWorkflowPlan.model_validate_json(proposal.model_dump_json()) == proposal


def test_sizing_and_quotation_prompt_plan():
    proposal = plan(["sizing", "quote"], [
        step("sizing", recalculate("sizing")),
        step("selection", transfer("sizing", "quote", "C5"), ["sizing"],
             {"kind": "resolve_ambiguity", "prompt": "Select an approved configuration."}),
        step("quote", recalculate("quote"), ["selection"]),
        step("download", {"kind": "export", "workbook_id": "quote"}, ["quote"]),
    ])
    assert proposal.steps[1].checkpoint_before.kind == "resolve_ambiguity"


@pytest.mark.parametrize(("steps", "message"), [
    ([step("a", recalculate("missing"))], "unknown workbooks"),
    ([step("a", recalculate("book"), ["missing"])], "unknown steps"),
    ([step("a", recalculate("book"), ["b"]), step("b", recalculate("book"), ["a"])], "cycles"),
    ([step("a", recalculate("book")), step("a", recalculate("book"))], "IDs must be unique"),
])
def test_reject_invalid_workflow_graph(steps, message):
    with pytest.raises(ValidationError, match=message):
        plan(["book"], steps)
