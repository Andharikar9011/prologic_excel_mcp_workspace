"""Structured proposals exchanged between the workspace and an extraction provider."""

from decimal import Decimal, localcontext
from fractions import Fraction
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

RecordId = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
Label = Annotated[str, Field(min_length=1, max_length=200)]
Number = Annotated[Decimal, Field(max_digits=24, decimal_places=12)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class Evidence(Record):
    location: str = Field(min_length=1, max_length=160)
    text: str = Field(max_length=30000)


class Citation(Record):
    location: str = Field(min_length=1, max_length=160)
    quote: str = Field(min_length=1, max_length=1000)


class Candidate(Record):
    number: Number | None = None
    minimum: Number | None = None
    maximum: Number | None = None
    text: str | None = Field(default=None, min_length=1, max_length=2000)
    unit: str = Field(default="", max_length=80)
    qualifier: Literal["exact", "approximate", "minimum", "maximum", "proposed", "unspecified"] = "unspecified"
    citations: list[Citation] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def value_shape(self):
        span = self.minimum is not None or self.maximum is not None
        if sum((self.number is not None, self.text is not None, span)) != 1:
            raise ValueError("Use a number, text, or a bounded range for each candidate.")
        if span and (self.minimum is None or self.maximum is None or self.minimum > self.maximum):
            raise ValueError("A range needs an ordered minimum and maximum.")
        return self


class Requirement(Record):
    id: RecordId
    label: Label
    candidates: list[Candidate] = Field(default_factory=list, max_length=12)
    question: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def unresolved_needs_question(self):
        if len(self.candidates) != 1 and not self.question:
            raise ValueError("Record a question for missing or competing values.")
        return self


class QuoteItem(Record):
    id: RecordId
    name: Label
    proposed_family: str = Field(default="", max_length=200)
    citations: list[Citation] = Field(min_length=1, max_length=16)
    requirements: list[Requirement] = Field(default_factory=list, max_length=250)


class Extraction(Record):
    provider: Label
    items: list[QuoteItem] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique_ids(self):
        quote_ids = [item.id for item in self.items]
        requirement_ids = [requirement.id for item in self.items for requirement in item.requirements]
        if len(set(quote_ids)) != len(quote_ids) or len(set(requirement_ids)) != len(requirement_ids):
            raise ValueError("Quote item IDs and requirement IDs must each be unique.")
        return self


class WorkbookDestination(Record):
    sheet: str = Field(min_length=1, max_length=31)
    cell: str = Field(pattern=r"^[A-Za-z]{1,3}[1-9][0-9]{0,6}$")
    label_cell: str = Field(pattern=r"^[A-Za-z]{1,3}[1-9][0-9]{0,6}$")
    expected_unit: str = Field(default="", max_length=80)
    unit_cell: str | None = Field(default=None, pattern=r"^[A-Za-z]{1,3}[1-9][0-9]{0,6}$")


class MappingField(WorkbookDestination):
    requirement_id: RecordId


class FormulaConstant(Record):
    value: Number
    unit: str = Field(min_length=1, max_length=80)


class FormulaMapping(WorkbookDestination):
    label: Label
    expression: str = Field(min_length=1, max_length=400)
    source_item_id: RecordId | None = None
    expected_unit: str = Field(min_length=1, max_length=80)
    constants: dict[Label, FormulaConstant] = Field(default_factory=dict, max_length=20)
    choices: dict[str, int] = Field(default_factory=dict, max_length=50)
    operand_units: dict[str, Annotated[str, Field(min_length=1, max_length=80)]] = Field(default_factory=dict, max_length=50)


class MappingProposal(Record):
    template_id: RecordId
    item_id: RecordId
    proposed_family: Label
    fields: list[MappingField] = Field(default_factory=list, max_length=250)


class ReviewedMappingProposal(MappingProposal):
    derived_fields: list[FormulaMapping] = Field(default_factory=list, max_length=50)


class AnalysisProvider(Protocol):
    """P2-03 implements this boundary for Codex."""

    def extract(self, evidence: list[Evidence]) -> Extraction: ...

    def propose_mapping(
        self, extraction: Extraction, template_id: str, workbook_evidence: list[Evidence], item_id: str,
    ) -> MappingProposal: ...


UNITS = {
    "mm": ("length", Decimal("0.001")), "cm": ("length", Decimal("0.01")),
    "m": ("length", Decimal("1")), "km": ("length", Decimal("1000")),
    "g": ("mass", Decimal("0.001")), "kg": ("mass", Decimal("1")),
    "t": ("mass", Decimal("1000")),
    "s": ("time", Decimal("1")), "min": ("time", Decimal("60")), "h": ("time", Decimal("3600")),
    "w": ("power", Decimal("1")), "kw": ("power", Decimal("1000")),
    "mm/min": ("speed", Decimal("0.001")), "m/min": ("speed", Decimal("1")),
    "m/s": ("speed", Decimal("60")),
}


def exact_conversion(number: Decimal, original: str, target: str) -> Decimal | None:
    original, target = original.strip().lower(), target.strip().lower()
    if not original or not target:
        return None
    if original == target:
        return number
    source_spec, target_spec = UNITS.get(original), UNITS.get(target)
    if not source_spec or not target_spec or source_spec[0] != target_spec[0]:
        return None
    ratio = Fraction(number) * Fraction(source_spec[1]) / Fraction(target_spec[1])
    remainder = ratio.denominator
    for prime in (2, 5):
        while remainder % prime == 0:
            remainder //= prime
    if remainder != 1:
        return None
    with localcontext() as arithmetic:
        arithmetic.prec = 64
        return Decimal(ratio.numerator) / Decimal(ratio.denominator)
