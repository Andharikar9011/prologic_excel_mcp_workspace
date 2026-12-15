"""Versioned, validated drafts for workbook-owner review."""

from contextlib import closing
from datetime import datetime, timezone
from typing import Literal

from openpyxl import load_workbook
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string
from pydantic import BaseModel, ConfigDict, Field
from starlette.requests import Request
from starlette.responses import JSONResponse

from product_retrieval.registry import ROOT, workbook_hash

from .catalogs import catalog_action

SAMPLE = ROOT / "workbooks/input/slat_conveyor_source.xlsm"


class MappingField(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    label: str = Field(min_length=1, max_length=180)
    sheet: str = Field(min_length=1, max_length=31)
    cell: str = Field(pattern=r"^[A-Za-z]{1,3}[1-9][0-9]{0,6}$")
    role: Literal["input", "rate", "output"]
    unit: str = Field(default="", max_length=80)
    rfq_field: str = Field(default="", max_length=180)
    price_source: str = Field(default="", max_length=180)
    approval_rule: str = Field(default="", max_length=400)


class MappingDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_id: str = Field(max_length=64)
    instructions_id: str | None = Field(default=None, max_length=64)
    fields: list[MappingField] = Field(min_length=1, max_length=100)


def template(request: Request, template_id: str):
    if template_id == "sample":
        return SAMPLE, workbook_hash(SAMPLE)
    store = request.app.state.uploads
    item = store.get(template_id, "template")
    path = store.path(item)
    if workbook_hash(path) != item["sha256"]:
        raise ValueError("The uploaded template changed. Upload it as a new version.")
    return path, item["sha256"]


def create_schema(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS template_mapping_drafts (
            template_id TEXT NOT NULL, template_sha256 TEXT NOT NULL, version INTEGER NOT NULL,
            instructions_sha256 TEXT, saved_at TEXT NOT NULL, draft_json TEXT NOT NULL,
            PRIMARY KEY (template_id, template_sha256, version)
        )
    """)


def matches_slat_layout(path, digest):
    if digest == workbook_hash(SAMPLE):
        return True
    summary, workout, calc = "Slat Conveyor_Costing_Summary", "Slat Conveyor_Work_out", "Calculation sheet"
    anchors = {
        summary: ("G13", "G17", "L23"),
        workout: ("O71",),
        calc: ("C7", "C9", "C13", "C33", "C35", "E57", "E74"),
    }
    inputs = {summary: ("H13", "H17"), calc: ("E7", "E9", "E33", "E35")}
    with closing(load_workbook(path, read_only=True)) as book, closing(load_workbook(SAMPLE, read_only=True)) as sample:
        if set(book.sheetnames) != set(sample.sheetnames):
            return False
        return all(book[sheet][cell].value == sample[sheet][cell].value
                   for sheet, cells in anchors.items() for cell in cells) and all(
            book[sheet][cell].data_type == "n" for sheet, cells in inputs.items() for cell in cells
        )


def get_mapping_draft(request: Request, template_id: str) -> dict:
    path, digest = template(request, template_id)
    with request.app.state.registry.connect() as connection:
        create_schema(connection)
        row = connection.execute("""
            SELECT draft_json, version FROM template_mapping_drafts
            WHERE template_id = ? AND template_sha256 = ? ORDER BY version DESC LIMIT 1
        """, (template_id, digest)).fetchone()
    if row:
        draft = MappingDraft.model_validate_json(row["draft_json"]).model_dump()
        return {**draft, "version": row["version"], "status": "draft", "template_sha256": digest}
    fields = []
    if matches_slat_layout(path, digest):
        fields = [
            MappingField(label=label, sheet=sheet, cell=cell, role=role, unit=unit).model_dump()
            for label, sheet, cell, role, unit in [
                ("Slat length", "Slat Conveyor_Costing_Summary", "H13", "input", "mm"),
                ("Conveyor length", "Slat Conveyor_Costing_Summary", "H17", "input", "m"),
                ("Mechanical total", "Slat Conveyor_Work_out", "O71", "output", ""),
                ("Costing total", "Slat Conveyor_Costing_Summary", "L23", "output", ""),
            ]
        ]
    return {"template_id": template_id, "template_sha256": digest, "instructions_id": None,
            "fields": fields, "version": None, "status": "draft"}

def mapping_draft(request: Request) -> JSONResponse:
    try:
        template_id = request.query_params.get("template_id", "sample")
        result = get_mapping_draft(request, template_id)
        if request.query_params.get("preset") == "conveyor-demo":
            path, digest = template(request, template_id)
            if not matches_slat_layout(path, digest):
                raise ValueError("The demo mapping requires the supplied conveyor template.")
            summary, calc = "Slat Conveyor_Costing_Summary", "Calculation sheet"
            result["fields"] = [
                MappingField(label=label, sheet=sheet, cell=cell, role=role, unit=unit).model_dump()
                for label, sheet, cell, role, unit in [
                    ("Slat length", summary, "H13", "input", "mm"),
                    ("Conveyor length", summary, "H17", "input", "m"),
                    ("Unit component mass", calc, "E7", "input", "kg"),
                    ("Number of stations", calc, "E9", "input", "each"),
                    ("Conveyor speed", calc, "E33", "input", "m/min"),
                    ("Sprocket diameter", calc, "E35", "input", "mm"),
                    ("Total mass", calc, "E57", "output", "kg"),
                    ("Motor power", calc, "E74", "output", "kW"),
                    ("Conveyor cost", summary, "L23", "output", ""),
                ]
            ]
        return JSONResponse(result)
    except (OSError, ValueError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)

async def save_mapping_draft(request: Request) -> JSONResponse:
    def save(draft):
        path, digest = template(request, draft.template_id)
        instructions_hash = None
        if draft.instructions_id:
            instructions = request.app.state.uploads.get(draft.instructions_id, "instructions")
            instructions_hash = instructions["sha256"]
        with closing(load_workbook(path, read_only=False, data_only=False, keep_links=False)) as workbook:
            seen = set()
            for field in draft.fields:
                address = field.cell.upper()
                column, row = coordinate_from_string(address)
                if row > 1048576 or column_index_from_string(column) > 16384:
                    raise ValueError(f"Invalid Excel cell {address}.")
                key = (field.sheet, address)
                if key in seen:
                    raise ValueError(f"Duplicate mapping for {field.sheet}!{address}.")
                seen.add(key)
                if field.sheet not in workbook.sheetnames:
                    raise ValueError(f"Unknown worksheet: {field.sheet}.")
                cell = workbook[field.sheet][address]
                if field.role in {"input", "rate"} and cell.data_type == "f":
                    raise ValueError(f"{field.sheet}!{address} contains a formula.")
                if field.role == "output" and cell.value is None:
                    raise ValueError(f"{field.sheet}!{address} is blank.")
        if workbook_hash(path) != digest:
            raise ValueError("The template changed during validation.")
        with request.app.state.registry.connect() as connection:
            create_schema(connection)
            connection.execute("BEGIN IMMEDIATE")
            version = connection.execute("""
                SELECT coalesce(max(version), 0) + 1 FROM template_mapping_drafts
                WHERE template_id = ? AND template_sha256 = ?
            """, (draft.template_id, digest)).fetchone()[0]
            connection.execute("INSERT INTO template_mapping_drafts VALUES (?, ?, ?, ?, ?, ?)", (
                draft.template_id, digest, version, instructions_hash,
                datetime.now(timezone.utc).isoformat(), draft.model_dump_json(),
            ))
        return {**draft.model_dump(), "version": version, "status": "draft"}

    return await catalog_action(request, MappingDraft, save, 201)
