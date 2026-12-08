"""Local browser API backed by the same catalog as the MCP server."""

from html import escape
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from product_retrieval.registry import ROOT, SourceRegistry

from .calculation import calculation_status, start_calculation
from .catalogs import catalog_files, catalog_preview, catalog_refresh, catalog_register, catalog_search
from .dependencies import load_dependencies, save_dependency
from .exports import download_run, run_history
from .mappings import mapping_draft, save_mapping_draft
from .prices import load_price_approvals, save_price_approval
from .rfq import extract_rfq
from .rfq_edits import download_rfq, save_rfq_edits
from .runs import approve_run, preview_run, run_status
from .uploads import MAX_BYTES, UploadConflict, UploadStore, upload_filename

STATIC = Path(__file__).with_name("static")


def home(request: Request) -> HTMLResponse:
    uploads = request.app.state.uploads.list()
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    for kind in ("template", "instructions"):
        options = "".join(
            f'<option value="{escape(item["upload_id"])}">'
            f'{escape(item["filename"])} (version {item["version"]})</option>'
            for item in uploads if item["kind"] == kind
        )
        page = page.replace(f"<!-- {kind} options -->", options)
    return HTMLResponse(page, headers={"Cache-Control": "no-store"})


def workspace(request: Request) -> JSONResponse:
    registry = request.app.state.registry
    uploads = request.app.state.uploads.list()
    template = next((item for item in uploads if item["kind"] == "template"), None)
    return JSONResponse({
        "template": (
            {"filename": template["filename"], "origin": f'Uploaded · version {template["version"]}'}
            if template else {"filename": "slat_conveyor_source.xlsm", "origin": "Bundled sample"}
        ),
        "uploads": uploads,
        "catalogs": [
            {key: source[key] for key in ("source_id", "name", "file_name", "status", "indexed_at")}
            for source in registry.list()
        ],
    })


async def upload(request: Request) -> JSONResponse:
    store = request.app.state.uploads
    temp = None
    try:
        kind = request.query_params.get("kind", "")
        name = upload_filename(request.query_params.get("filename", ""), kind)
        replaces = request.query_params.get("replaces")
        if request.headers.get("content-type") != "application/octet-stream":
            return JSONResponse({"error": "Send the file as application/octet-stream."}, status_code=415)
        if int(request.headers.get("content-length", "0")) > MAX_BYTES:
            return JSONResponse({"error": "Files can be up to 25 MB."}, status_code=413)
        folder = store.root(kind)
        folder.mkdir(parents=True, exist_ok=True)
        size = 0
        with NamedTemporaryFile(dir=folder, delete=False) as file:
            temp = Path(file.name)
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_BYTES:
                    return JSONResponse({"error": "Files can be up to 25 MB."}, status_code=413)
                file.write(chunk)
        if not size:
            raise ValueError("Choose a non-empty file.")
        item = await run_in_threadpool(store.save, temp, kind, name, replaces)
        return JSONResponse(item, status_code=201)
    except UploadConflict as failure:
        return JSONResponse({"error": str(failure)}, status_code=409)
    except ValueError as failure:
        return JSONResponse({"error": str(failure)}, status_code=400)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def delete_upload(request: Request) -> JSONResponse:
    upload_id = request.path_params["upload_id"]
    if not request.app.state.uploads.delete(upload_id):
        return JSONResponse({"error": "This upload is no longer in the workspace."}, status_code=404)
    return JSONResponse({"upload_id": upload_id, "status": "deleted"})


def create_app(registry: SourceRegistry | None = None) -> Starlette:
    app = Starlette(routes=[
        Route("/", home),
        Route("/api/workspace", workspace),
        Route("/api/uploads", upload, methods=["POST"]),
        Route("/api/uploads/{upload_id}", delete_upload, methods=["DELETE"]),
        Route("/api/catalogs/files", catalog_files),
        Route("/api/catalogs/preview", catalog_preview, methods=["POST"]),
        Route("/api/catalogs/register", catalog_register, methods=["POST"]),
        Route("/api/catalogs/refresh", catalog_refresh, methods=["POST"]),
        Route("/api/catalogs/search", catalog_search),
        Route("/api/mappings/draft", mapping_draft),
        Route("/api/mappings/draft", save_mapping_draft, methods=["POST"]),
        Route("/api/mappings/dependencies", load_dependencies),
        Route("/api/mappings/dependencies", save_dependency, methods=["POST"]),
        Route("/api/rfq/extract", extract_rfq, methods=["POST"]),
        Route("/api/rfq/edit", save_rfq_edits, methods=["POST"]),
        Route("/api/rfq/{upload_id}/download", download_rfq),
        Route("/api/rfq/prices", load_price_approvals),
        Route("/api/rfq/prices", save_price_approval, methods=["POST"]),
        Route("/api/runs", run_history),
        Route("/api/runs/{run_id:int}/download/{artifact}", download_run),
        Route("/api/runs/review", preview_run, methods=["POST"]),
        Route("/api/runs/approve", approve_run, methods=["POST"]),
        Route("/api/runs/{run_id:int}", run_status),
        Route("/api/runs/{run_id:int}/calculate", start_calculation, methods=["POST"]),
        Route("/api/runs/{run_id:int}/calculate", calculation_status),
        Mount("/static", StaticFiles(directory=STATIC), name="static"),
    ], middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])])
    app.state.registry = registry or SourceRegistry(
        Path(os.environ.get("EXCEL_CATALOG_DB", ROOT / "data" / "catalog.db")),
        Path(os.environ.get("EXCEL_CATALOG_DIR", ROOT / "data" / "sources")),
    )
    app.state.uploads = UploadStore(app.state.registry)
    return app


app = create_app()
