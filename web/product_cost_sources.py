"""Per-RFQ-row costing alternatives and supplementary workbook evidence."""

from contextlib import closing
from decimal import Decimal
from hashlib import sha256
import json
from typing import Literal

from openpyxl import load_workbook
from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
from pydantic import Field, TypeAdapter
from starlette.responses import JSONResponse

from product_retrieval.registry import workbook_hash
from rfq_analysis.contracts import Number, Record, RecordId
from .calculator_mappings import load_calculator_set
from .catalogs import catalog_action
from .mappings import template
from .rfq_jobs import ensure_jobs, job_record


class CellSource(Record):
    upload_id: RecordId
    sheet: str = Field(min_length=1, max_length=31)
    cell: str = Field(pattern=r"^[A-Za-z]{1,3}[1-9][0-9]{0,6}$")


class ProductSelection(Record):
    kind: Literal["manual", "calculator", "supplement"]
    cost: Number | None = Field(default=None, ge=0)
    unit: str = Field(default="", max_length=80)
    note: str = Field(default="", max_length=500)
    workbook_id: RecordId | None = None
    mapping_version: int | None = Field(default=None, ge=1)
    calculator_id: RecordId | None = None
    cell_source: CellSource | None = None


class ProductSourceUpdate(Record):
    row: int = Field(ge=1)
    selection: ProductSelection | None = None
    supplement_ids: list[RecordId] = Field(default_factory=list, max_length=30)


def ensure_sources(connection):
    connection.execute("""CREATE TABLE IF NOT EXISTS product_cost_sources (
        job_id TEXT NOT NULL, template_id TEXT NOT NULL, row_number INTEGER NOT NULL,
        payload TEXT NOT NULL, PRIMARY KEY(job_id, template_id, row_number)
    )""")


def supplement_metadata(request, upload_id):
    uploads = request.app.state.uploads
    item = uploads.get(upload_id, "supplement")
    if workbook_hash(uploads.path(item)) != item["sha256"]:
        raise ValueError("The supplementary workbook changed. Upload it again.")
    return {key: item[key] for key in ("upload_id", "filename", "sha256", "sheets")}


def read_supplement_cell(request, source, attachments):
    attachment = next((entry for entry in attachments if entry["upload_id"] == source.upload_id), None)
    if attachment is None:
        raise ValueError("Attach the supplementary workbook to this RFQ row first.")
    item = supplement_metadata(request, source.upload_id)
    if item != attachment:
        raise ValueError("The supplementary workbook changed.")
    column, row = coordinate_from_string(source.cell.upper())
    if row > 1048576 or column_index_from_string(column) > 16384:
        raise ValueError("Choose a valid Excel cell.")
    uploads = request.app.state.uploads
    path = uploads.path(uploads.get(source.upload_id, "supplement"))
    with closing(load_workbook(path, read_only=True, data_only=False)) as book:
        if source.sheet not in book.sheetnames:
            raise ValueError("Choose a worksheet in the supplementary workbook.")
        cell = book[source.sheet][source.cell.upper()]
        if cell.data_type != "n" or type(cell.value) not in (int, float):
            raise ValueError("Choose a numeric source cell. Use a calculator workbook for formula-based costing.")
        value = TypeAdapter(Number).validate_python(Decimal(str(cell.value)))
    if workbook_hash(path) != item["sha256"]:
        raise ValueError("The supplementary workbook changed.")
    return {**item, "sheet": source.sheet, "cell": source.cell.upper(), "value": str(value)}


def resolved_source(request, update):
    attachments = [supplement_metadata(request, key) for key in dict.fromkeys(update.supplement_ids)]
    result = {"row": update.row, "selection": update.selection.model_dump(mode="json") if update.selection else None,
              "supplements": attachments}
    selection = update.selection
    if selection is None:
        return result
    if selection.kind == "calculator":
        if not (selection.workbook_id and selection.mapping_version and selection.calculator_id):
            raise ValueError("Select a saved calculator in the product workbook.")
        mapping = load_calculator_set(request, selection.workbook_id, selection.mapping_version)
        calculator = next((item for item in mapping["calculators"] if item["id"] == selection.calculator_id), None)
        if not calculator:
            raise ValueError("Choose a reviewed product calculator.")
        path, digest = template(request, selection.workbook_id)
        result["calculator"] = calculator
        result["workbook"] = {"template_id": selection.workbook_id, "sha256": digest,
                              "filename": path.name, "mapping_version": mapping["version"]}
    else:
        if not selection.unit:
            raise ValueError("Enter the unit or currency of the individual unit cost.")
        if selection.kind == "manual":
            if selection.cost is None:
                raise ValueError("Enter the unit cost.")
            result["cost"] = str(selection.cost)
        else:
            if not selection.cell_source:
                raise ValueError("Choose the supplementary cost cell.")
            result["evidence"] = read_supplement_cell(request, selection.cell_source, attachments)
            result["cost"] = result["evidence"]["value"]
            if Decimal(result["cost"]) < 0:
                raise ValueError("Unit cost must be non-negative.")
    return result


def load_product_sources(request, connection, job_id, template_id, *, validate=True):
    ensure_sources(connection)
    records = connection.execute("""SELECT payload FROM product_cost_sources
        WHERE job_id = ? AND template_id = ? ORDER BY row_number""", (job_id, template_id)).fetchall()
    result = {}
    imported = connection.execute("SELECT payload FROM rfq_job_lines WHERE job_id = ?", (job_id,)).fetchone()
    lines = {line["row"]: line for line in json.loads(imported["payload"])["lines"]} if imported else {}
    for record in records:
        saved = json.loads(record["payload"])
        try:
            line = lines.get(saved["row"])
            if line is None or saved.get("line_sha256") != sha256(json.dumps(line, sort_keys=True).encode()).hexdigest():
                raise ValueError("The RFQ product row changed. Select its individual cost source again.")
            current = resolved_source(request, ProductSourceUpdate.model_validate({
                "row": saved["row"], "selection": saved["selection"],
                "supplement_ids": [item["upload_id"] for item in saved["supplements"]],
            }))
            current["line_sha256"] = saved["line_sha256"]
            if current != saved:
                raise ValueError("A product cost source changed. Review its source again.")
        except (ValueError, FileNotFoundError) as exc:
            if validate:
                raise
            saved["invalid"] = str(exc)
        result[saved["row"]] = saved
    return result


def individual_calculator_id(source):
    workbook = source["workbook"]
    identity = [workbook["template_id"], workbook["mapping_version"], source["calculator"]["id"]]
    return "individual-" + sha256(json.dumps(identity).encode()).hexdigest()[:24]


def review_context(job_id, imported, mapping, sources):
    payload = [job_id, imported, mapping]
    if sources:
        payload.append(sources)
    return sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


async def product_sources(request):
    job_id = request.path_params["job_id"]
    template_id = request.path_params["template_id"]
    def save(update):
        template(request, template_id)
        with request.app.state.registry.connect() as connection:
            ensure_jobs(connection)
            ensure_sources(connection)
            connection.execute("BEGIN IMMEDIATE")
            job_record(connection, job_id)
            imported = connection.execute("SELECT payload FROM rfq_job_lines WHERE job_id = ?", (job_id,)).fetchone()
            line = next((line for line in json.loads(imported["payload"])["lines"]
                         if line["row"] == update.row and line["status"] != "heading"), None) if imported else None
            if line is None:
                raise ValueError("Select an imported product row.")
            record = resolved_source(request, update)
            record["line_sha256"] = sha256(json.dumps(line, sort_keys=True).encode()).hexdigest()
            if update.selection or update.supplement_ids:
                connection.execute("""INSERT INTO product_cost_sources VALUES (?, ?, ?, ?)
                    ON CONFLICT(job_id, template_id, row_number) DO UPDATE SET payload=excluded.payload""",
                    (job_id, template_id, update.row, json.dumps(record)))
            else:
                connection.execute("DELETE FROM product_cost_sources WHERE job_id=? AND template_id=? AND row_number=?",
                                   (job_id, template_id, update.row))
            return record
    if request.method == "POST":
        return await catalog_action(request, ProductSourceUpdate, save)
    try:
        template(request, template_id)
        with request.app.state.registry.connect() as connection:
            ensure_jobs(connection)
            job_record(connection, job_id)
            sources = load_product_sources(request, connection, job_id, template_id, validate=False)
        return JSONResponse({"sources": list(sources.values())})
    except (ValueError, FileNotFoundError, LookupError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


class SupplementValueRequest(Record):
    row: int = Field(ge=1)
    source: CellSource


async def product_supplement_value(request):
    def read(data):
        with request.app.state.registry.connect() as connection:
            sources = load_product_sources(request, connection, request.path_params["job_id"],
                                           request.path_params["template_id"])
        return read_supplement_cell(request, data.source, sources.get(data.row, {}).get("supplements", []))

    return await catalog_action(request, SupplementValueRequest, read)
