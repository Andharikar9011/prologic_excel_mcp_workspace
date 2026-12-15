"""Inspect template dependencies and record explicit, version-bound resolutions."""

from contextlib import closing
from decimal import Decimal
import json
from pathlib import PurePosixPath
import re
from urllib.parse import unquote

from openpyxl import load_workbook
from openpyxl.formula import Tokenizer
from openpyxl.formula.tokenizer import TokenizerError
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import JSONResponse

from excel.workbook_engine import EXTERNAL_REF_RE
from product_retrieval.registry import workbook_hash

from .catalogs import catalog_action
from .mappings import template

EXTERNAL_CELL = re.compile(r"^=?'?\[(\d+)\]([^!]+?)'?!\$?([A-Z]{1,3})\$?([1-9]\d*)$", re.I)


class DependencyChoice(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)

    supplement_id: str | None = Field(default=None, max_length=64)
    value: Decimal | None = None
    unit: str = Field(default="", max_length=80)


class Resolution(DependencyChoice):
    template_id: str = Field(max_length=64)
    sheet: str = Field(max_length=31)
    cell: str = Field(max_length=10)


def inspect_dependencies(path):
    internal, external = set(), []
    with closing(load_workbook(path, read_only=True, data_only=False, keep_links=True)) as book:
        tabs = set(book.sheetnames)
        links = [link.file_link.Target if link.file_link else "" for link in book._external_links]
        for sheet in book:
            for row in sheet.iter_rows():
                for cell in row:
                    formula = cell.value if cell.data_type == "f" else None
                    if not isinstance(formula, str):
                        continue
                    try:
                        tokens = Tokenizer(formula).items
                    except TokenizerError:
                        tokens = []
                    ranges = [token.value for token in tokens if token.type == "OPERAND" and token.subtype == "RANGE"]
                    for operand in ranges:
                        prefix, sep, _ = operand.rpartition("!")
                        target = prefix.strip("'").replace("''", "'")
                        if sep and target in tabs and target != sheet.title:
                            internal.add((sheet.title, target))
                    if not any(EXTERNAL_REF_RE.search(operand) for operand in ranges) and (
                        tokens or not EXTERNAL_REF_RE.search(formula)
                    ):
                        continue
                    direct = EXTERNAL_CELL.fullmatch(formula)
                    reference = None
                    if direct:
                        index = int(direct[1])
                        target = links[index - 1] if 0 < index <= len(links) else ""
                        reference = {
                            "filename": unquote(PurePosixPath(target.replace("\\", "/")).name),
                            "sheet": direct[2].replace("''", "'"),
                            "cell": direct[3].upper() + direct[4],
                        }
                    external.append({"sheet": sheet.title, "cell": cell.coordinate,
                                     "formula": formula, "reference": reference})
        return {
            "tabs": book.sheetnames,
            "internal": [{"from_sheet": source, "sheet": target} for source, target in sorted(internal)],
            "external": external,
        }


def ensure_table(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS template_dependencies (
            template_id TEXT NOT NULL, template_sha256 TEXT NOT NULL,
            sheet TEXT NOT NULL, cell TEXT NOT NULL, resolution_json TEXT NOT NULL,
            PRIMARY KEY (template_id, template_sha256, sheet, cell)
        )
    """)


def dependency_report(request, template_id):
    path, digest = template(request, template_id)
    inspection = inspect_dependencies(path)
    with request.app.state.registry.connect() as connection:
        ensure_table(connection)
        stored = {
            (row["sheet"], row["cell"]): json.loads(row["resolution_json"])
            for row in connection.execute("""
                SELECT sheet, cell, resolution_json FROM template_dependencies
                WHERE template_id = ? AND template_sha256 = ?
            """, (template_id, digest))
        }
    for item in inspection["external"]:
        item["resolution"] = stored.get((item["sheet"], item["cell"]))
        item["status"] = "mapped" if item["resolution"] else "unresolved"
    return inspection

def load_dependencies(request):
    try:
        return JSONResponse(dependency_report(request, request.query_params.get("template_id", "sample")))
    except (OSError, ValueError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


def resolve_dependency(request, match, data):
    if data.supplement_id and data.value is not None:
        raise ValueError("Choose one supplementary workbook or one approved override.")
    resolution = None
    if data.supplement_id:
        reference = match["reference"]
        if not reference:
            raise ValueError("Workbook mapping requires a direct external cell reference.")
        store = request.app.state.uploads
        item = store.get(data.supplement_id, "supplement")
        source = store.path(item)
        if workbook_hash(source) != item["sha256"]:
            raise ValueError("The supplementary workbook changed. Upload a new version.")
        with closing(load_workbook(source, read_only=True, data_only=True, keep_links=False)) as book:
            if reference["sheet"] not in book.sheetnames:
                raise ValueError(f'The upload is missing the sheet {reference["sheet"]}.')
            cell = book[reference["sheet"]][reference["cell"]]
            if cell.value is None or cell.data_type == "e":
                raise ValueError("The referenced cell is blank, uncalculated, or contains an Excel error.")
        resolution = {"kind": "supplement", "upload_id": item["upload_id"],
                      "filename": item["filename"], "version": item["version"], "sha256": item["sha256"]}
    elif data.value is not None:
        if not match["reference"]:
            raise ValueError("An override requires a direct external cell reference.")
        if not data.unit:
            raise ValueError("Enter the unit or type dimensionless.")
        resolution = {"kind": "override", "value": str(data.value), "unit": data.unit}
    return resolution


async def save_dependency(request):
    def save(data):
        path, digest = template(request, data.template_id)
        match = next((item for item in inspect_dependencies(path)["external"]
                      if item["sheet"] == data.sheet and item["cell"] == data.cell), None)
        if match is None:
            raise ValueError("Choose an external formula from the selected template.")
        resolution = resolve_dependency(request, match, data)
        with request.app.state.registry.connect() as connection:
            ensure_table(connection)
            key = (data.template_id, digest, data.sheet, data.cell)
            if resolution:
                connection.execute("""
                    INSERT INTO template_dependencies VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(template_id, template_sha256, sheet, cell)
                    DO UPDATE SET resolution_json = excluded.resolution_json
                """, (*key, json.dumps(resolution)))
            else:
                connection.execute("""
                    DELETE FROM template_dependencies WHERE template_id = ? AND template_sha256 = ?
                    AND sheet = ? AND cell = ?
                """, key)
        return {"resolution": resolution, "status": "mapped" if resolution else "unresolved"}

    return await catalog_action(request, Resolution, save)
