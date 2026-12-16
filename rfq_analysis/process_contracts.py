"""Process instructions translated into operator-reviewed workbook steps."""

from pydantic import Field

from .contracts import Citation, Label, Record


class ProcessCell(Record):
    sheet: str = Field(min_length=1, max_length=31)
    cell: str = Field(pattern=r"^[A-Za-z]{1,3}[1-9][0-9]{0,6}$")


class ProcessStep(Record):
    title: Label
    action: str = Field(min_length=1, max_length=2000)
    reads: list[ProcessCell] = Field(default_factory=list, max_length=25)
    writes: list[ProcessCell] = Field(default_factory=list, max_length=25)
    decision: str = Field(default="", max_length=1000)
    citations: list[Citation] = Field(min_length=1, max_length=8)


class ProcessSteps(Record):
    steps: list[ProcessStep] = Field(min_length=1, max_length=25)


class ProcessPlanApproval(ProcessSteps):
    expected_version: int = Field(ge=0)
    instructions_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    template_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
