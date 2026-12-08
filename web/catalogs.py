"""Browser catalog operations with server-resolved file choices."""

from pathlib import Path
from zipfile import BadZipFile

from openpyxl.utils.exceptions import InvalidFileException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse

from product_retrieval.indexer import CatalogIndexer
from product_retrieval.ingestion import HEADER_ALIASES, _find_header_row
from product_retrieval.registry import SheetMapping, SourceMetadata
from product_retrieval.search import CatalogSearch
from product_retrieval.spreadsheets import READABLE_SPREADSHEETS, open_spreadsheet

FIELDS = sorted(set(HEADER_ALIASES.values()))


class CatalogFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file: str = Field(min_length=1, max_length=230)


class Registration(CatalogFile):
    source_id: str = Field(max_length=64)
    name: str = Field(max_length=180)
    category: str | None = Field(default=None, max_length=120)
    sheets: list[SheetMapping] | None = None


class Refresh(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(max_length=64)
    file: str | None = Field(default=None, max_length=230)


def catalog_choices(request: Request) -> list[dict]:
    registry = request.app.state.registry
    uploads = request.app.state.uploads
    bundled = [
        {"key": f"local:{path.name}", "label": path.name}
        for path in sorted(registry.source_root.glob("*"))
        if path.is_file() and path.suffix.lower() in READABLE_SPREADSHEETS
        and path.resolve().is_relative_to(registry.source_root)
    ]
    return bundled + [
        {"key": f'upload:{item["upload_id"]}', "label": f'{item["filename"]} (version {item["version"]})'}
        for item in uploads.list() if item["kind"] == "catalog"
    ]


def catalog_path(request: Request, key: str) -> Path:
    registry = request.app.state.registry
    origin, _, value = key.partition(":")
    if origin == "local" and value and value == Path(value).name and "\\" not in value:
        return registry.resolve_source(value)
    if origin == "upload":
        store = request.app.state.uploads
        item = store.get(value, "catalog")
        return registry.resolve_source(str(store.path(item)))
    raise ValueError("Choose a catalog file from the workspace.")


def preview_workbook(path: Path) -> dict:
    with open_spreadsheet(path) as workbook:
        sheets = []
        for sheet in workbook.worksheets:
            rows = [
                {"row": index, "cells": [str(value)[:120] if value is not None else "" for value in values]}
                for index, values in enumerate(sheet.iter_rows(max_row=20, max_col=min(sheet.max_column or 30, 40),
                                                               values_only=True), 1)
                if any(value is not None for value in values)
            ]
            try:
                header, columns = _find_header_row(sheet)
            except ValueError:
                header, columns = None, {}
            sheets.append({"name": sheet.title, "rows": rows, "header_row": header, "columns": columns})
    return {"filename": path.name, "sheets": sheets, "fields": FIELDS}


def catalog_files(request: Request) -> JSONResponse:
    return JSONResponse({"files": catalog_choices(request)})


async def catalog_preview(request: Request) -> JSONResponse:
    return await catalog_action(request, CatalogFile, lambda data: preview_workbook(catalog_path(request, data.file)))


async def catalog_register(request: Request) -> JSONResponse:
    def register(data):
        path = catalog_path(request, data.file)
        metadata = SourceMetadata(**data.model_dump(exclude={"file"}), file_path=str(path))
        return CatalogIndexer(request.app.state.registry).register(metadata)

    return await catalog_action(request, Registration, register, 201)


async def catalog_refresh(request: Request) -> JSONResponse:
    def refresh(data):
        path = str(catalog_path(request, data.file)) if data.file else None
        return CatalogIndexer(request.app.state.registry).refresh(data.source_id, file_path=path)

    return await catalog_action(request, Refresh, refresh)


async def catalog_action(request, model, action, status=200):
    if request.headers.get("content-type") != "application/json":
        return JSONResponse({"error": "Send a JSON request."}, status_code=415)
    try:
        data = model.model_validate(await request.json())
        return JSONResponse(await run_in_threadpool(action, data), status_code=status)
    except ValidationError as exc:
        item = exc.errors()[0]
        field = ".".join(str(part) for part in item["loc"])
        return JSONResponse({"error": f'{field}: {item["msg"]}'}, status_code=400)
    except (BadZipFile, InvalidFileException, KeyError, SyntaxError):
        return JSONResponse({"error": "The catalog could not be read as an Excel workbook."}, status_code=400)
    except (FileNotFoundError, ValueError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


def catalog_search(request: Request) -> JSONResponse:
    params = request.query_params
    filters = {field: params[field] for field in (
        "source_id", "manufacturer", "category", "currency", "min_price", "max_price",
    ) if params.get(field)}
    try:
        return JSONResponse(CatalogSearch(request.app.state.registry).search(
            params.get("query", ""), offset=int(params.get("offset", 0)), **filters,
        ))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
