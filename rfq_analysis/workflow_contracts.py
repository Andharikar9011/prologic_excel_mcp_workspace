"""Structured proposals for prompt-driven multi-workbook costing."""

from graphlib import CycleError, TopologicalSorter
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .contracts import Label, Record, RecordId
from .process_contracts import ProcessCell


class WorkbookRevision(Record):
    id: RecordId
    label: Label
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class WorkbookCell(ProcessCell):
    workbook_id: RecordId


class InspectWorkbook(Record):
    kind: Literal["inspect"]
    workbook_id: RecordId


class ResolveReference(Record):
    kind: Literal["resolve_reference"]
    workbook_id: RecordId
    reference_workbook_id: RecordId
    reference: Label


class ReadValues(Record):
    kind: Literal["read"]
    cells: list[WorkbookCell] = Field(min_length=1, max_length=100)


class WriteInputs(Record):
    kind: Literal["write"]
    rfq_row: int | None = Field(default=None, ge=1)
    inputs: list[WorkbookCell] = Field(min_length=1, max_length=100)


class Recalculate(Record):
    kind: Literal["recalculate"]
    workbook_id: RecordId
    outputs: list[ProcessCell] = Field(min_length=1, max_length=100)


class TransferValue(Record):
    kind: Literal["transfer"]
    source: WorkbookCell
    destination: WorkbookCell


class ExportWorkbook(Record):
    kind: Literal["export"]
    workbook_id: RecordId
    allow_partial: bool = False


Operation = Annotated[
    InspectWorkbook | ResolveReference | ReadValues | WriteInputs | Recalculate | TransferValue | ExportWorkbook,
    Field(discriminator="kind"),
]


class Checkpoint(Record):
    kind: Literal["approval", "missing_input", "resolve_ambiguity"]
    prompt: str = Field(min_length=1, max_length=2000)


class WorkflowStep(Record):
    id: RecordId
    title: Label
    operation: Operation
    depends_on: list[RecordId] = Field(default_factory=list, max_length=100)
    checkpoint_before: Checkpoint | None = None

    def workbook_ids(self) -> set[str]:
        operation = self.operation
        match operation:
            case TransferValue(source=source, destination=destination):
                return {source.workbook_id, destination.workbook_id}
            case ReadValues(cells=cells) | WriteInputs(inputs=cells):
                return {cell.workbook_id for cell in cells}
            case ResolveReference(workbook_id=workbook, reference_workbook_id=reference):
                return {workbook, reference}
            case _:
                return {operation.workbook_id}


class WorkbookWorkflowPlan(Record):
    schema_version: Literal[1] = 1
    instructions_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    workbooks: list[WorkbookRevision] = Field(min_length=1, max_length=50)
    steps: list[WorkflowStep] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_graph(self):
        workbook_ids = {workbook.id for workbook in self.workbooks}
        if len(workbook_ids) != len(self.workbooks):
            raise ValueError("Workbook IDs must be unique.")
        step_ids = {step.id for step in self.steps}
        if len(step_ids) != len(self.steps):
            raise ValueError("Step IDs must be unique.")
        for step in self.steps:
            if unknown := step.workbook_ids() - workbook_ids:
                raise ValueError(f"Step {step.id} references unknown workbooks: {', '.join(sorted(unknown))}.")
            if unknown := set(step.depends_on) - step_ids:
                raise ValueError(f"Step {step.id} depends on unknown steps: {', '.join(sorted(unknown))}.")
        try:
            tuple(TopologicalSorter({step.id: step.depends_on for step in self.steps}).static_order())
        except CycleError as error:
            raise ValueError("Workflow dependencies must not contain cycles.") from error
        return self
