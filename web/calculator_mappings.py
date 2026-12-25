"""Reviewed calculator sets scoped to a specific costing workbook revision."""

from contextlib import closing
import json
from datetime import datetime, timezone
from typing import Literal

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string
from pydantic import Field
from starlette.responses import JSONResponse

from product_retrieval.registry import workbook_hash
from rfq_analysis.contracts import Label, Record, RecordId

from .catalogs import catalog_action
from .mappings import MappingField, get_mapping_draft, template


class Calculator(Record):
    id: RecordId
    label: Label
    fields: list[MappingField] = Field(default_factory=list, max_length=100)
    use_saved_fields: bool = False
    standard_cells: list[str] = Field(default_factory=list, max_length=100)
    instructions_id: RecordId | None = None


class Component(Record):
    calculator_id: RecordId
    count: int = Field(ge=1, strict=True)


class ProductRecipe(Record):
    id: RecordId
    label: Label
    components: list[Component] = Field(min_length=1, max_length=50)
    standard_counts: bool = False


class CalculatorSet(Record):
    template_id: RecordId
    template_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    base_version: int = Field(ge=0)
    reviewed: Literal[True]
    calculators: list[Calculator] = Field(min_length=1, max_length=50)
    products: list[ProductRecipe] = Field(default_factory=list, max_length=100)


def validate_calculator(workbook, calculator):
    outputs = [field for field in calculator.fields if field.role == "output"]
    if len(outputs) != 1:
        raise ValueError(f"{calculator.label} needs exactly one unit-cost output.")
    seen = set()
    for field in calculator.fields:
        address = field.cell.upper()
        column, row = coordinate_from_string(address)
        destination = (field.sheet, address)
        if row > 1048576 or column_index_from_string(column) > 16384:
            raise ValueError(f"Invalid Excel cell {address}.")
        if destination in seen:
            raise ValueError(f"Duplicate mapping for {field.sheet}!{address}.")
        seen.add(destination)
        if field.sheet not in workbook.sheetnames:
            raise ValueError(f"Unknown worksheet: {field.sheet}.")
        cell = workbook[field.sheet][address]
        if isinstance(cell, MergedCell) or cell.data_type == "e":
            raise ValueError(f"{field.sheet}!{address} is merged or contains an Excel error.")
        if field.role == "output":
            if cell.data_type != "f" and (cell.data_type != "n" or cell.value is None):
                raise ValueError(f"{field.sheet}!{address} needs a numeric value or formula.")
        elif cell.data_type == "f":
            raise ValueError(f"{field.sheet}!{address} contains a formula.")
        if not field.unit.strip():
            raise ValueError(f"Confirm the unit for {field.sheet}!{address}.")
    fields_by_cell = {f"{field.sheet}!{field.cell.upper()}": field for field in calculator.fields}
    for key in calculator.standard_cells:
        field = fields_by_cell.get(key)
        if field is None or field.role == "output":
            raise ValueError(f"Choose a mapped input or rate for the standard value at {key}.")
        value = workbook[field.sheet][field.cell.upper()].value
        if value is None or not str(value).strip():
            raise ValueError(f"Enter a workbook value before marking {key} as standard.")



def ensure_schema(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS calculator_mapping_sets (
            template_id TEXT NOT NULL, template_sha256 TEXT NOT NULL,
            version INTEGER NOT NULL, saved_at TEXT NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY (template_id, template_sha256, version)
        )
    """)


def load_calculator_set(request, template_id, version=None):
    _, digest = template(request, template_id)
    if version == 0:
        return {"template_id": template_id, "template_sha256": digest, "version": 0, "calculators": [], "products": []}
    with request.app.state.registry.connect() as connection:
        ensure_schema(connection)
        row = connection.execute("""
            SELECT version, saved_at, payload FROM calculator_mapping_sets
            WHERE template_id = ? AND template_sha256 = ? AND (? IS NULL OR version = ?)
            ORDER BY version DESC LIMIT 1
        """, (template_id, digest, version, version)).fetchone()
    if row is None:
        if version is not None:
            raise ValueError("No mapping for that version of this workbook.")
        return {"template_id": template_id, "template_sha256": digest, "version": 0,
                "calculators": [], "products": []}
    return {**json.loads(row["payload"]), "version": row["version"], "saved_at": row["saved_at"]}


def get_calculator_set(request):
    try:
        version = request.query_params.get("version")
        return JSONResponse(load_calculator_set(
            request, request.path_params["template_id"], int(version) if version is not None else None
        ))
    except (ValueError, FileNotFoundError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def save_calculator_set(request):
    def save(data):
        template_id = request.path_params["template_id"]
        if template_id != data.template_id:
            raise ValueError("Mapping workbook does not match the requested workbook.")
        path, digest = template(request, template_id)
        if data.template_sha256 != digest:
            raise ValueError("Review the current workbook version before saving.")
        calculators = {calculator.id: calculator for calculator in data.calculators}
        if len(calculators) != len(data.calculators):
            raise ValueError("Calculator IDs must be unique.")
        if len({product.id for product in data.products}) != len(data.products):
            raise ValueError("Product IDs must be unique.")
        payload = data.model_dump(exclude={"base_version"})
        with closing(load_workbook(path, data_only=False, keep_links=False)) as workbook:
            for calculator, record in zip(data.calculators, payload["calculators"]):
                if calculator.use_saved_fields:
                    if calculator.fields:
                        raise ValueError("Choose saved fields or supply fields for this calculator.")
                    draft = get_mapping_draft(request, template_id)
                    if draft["version"] is None:
                        raise ValueError("Save a template mapping before reusing its fields.")
                    calculator.fields = [MappingField.model_validate(field) for field in draft["fields"]]
                    record["fields"] = [field.model_dump() for field in calculator.fields]
                    record["source_mapping_version"] = draft["version"]
                    record["use_saved_fields"] = False
                validate_calculator(workbook, calculator)
                if calculator.instructions_id:
                    uploads = request.app.state.uploads
                    instructions = uploads.get(calculator.instructions_id, "instructions")
                    if workbook_hash(uploads.path(instructions)) != instructions["sha256"]:
                        raise ValueError("Upload the current process instructions before saving.")
                    record["instructions_sha256"] = instructions["sha256"]
        for product in data.products:
            ids = [component.calculator_id for component in product.components]
            if set(ids) - calculators.keys():
                raise ValueError(f"{product.label} references an unknown calculator.")
            if len(set(ids)) != len(ids):
                raise ValueError(f"Set one explicit count per calculator for {product.label}.")
            units = {next(field.unit.strip().casefold() for field in calculators[key].fields
                          if field.role == "output") for key in ids}
            if len(units) > 1:
                raise ValueError(f"Confirm a common cost unit for {product.label}.")
        if workbook_hash(path) != digest:
            raise ValueError("The workbook changed during validation.")
        saved_at = datetime.now(timezone.utc).isoformat()
        with request.app.state.registry.connect() as connection:
            ensure_schema(connection)
            connection.execute("BEGIN IMMEDIATE")
            latest = connection.execute("""
                SELECT coalesce(max(version), 0) FROM calculator_mapping_sets
                WHERE template_id = ? AND template_sha256 = ?
            """, (template_id, digest)).fetchone()[0]
            if data.base_version != latest:
                raise ValueError("Mappings changed. Reload and review the latest version.")
            version = latest + 1
            connection.execute("INSERT INTO calculator_mapping_sets VALUES (?, ?, ?, ?, ?)",
                               (template_id, digest, version, saved_at, json.dumps(payload)))
        return {**payload, "version": version, "saved_at": saved_at}

    return await catalog_action(request, CalculatorSet, save, 201)
