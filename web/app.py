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
from rfq_analysis.codex_provider import CodexProvider
from rfq_analysis.evidence import ANALYSIS_FORMATS

from .ai_review import supplementary_candidates
from .calculation import calculation_status, resume_calculation, start_calculation
from .catalogs import catalog_files, catalog_preview, catalog_refresh, catalog_register, catalog_search
from .codex_analysis import analyze_with_codex, map_with_codex
from .codex_login import CodexLogin, codex_login
from .dependencies import load_dependencies, save_dependency
from .exports import download_run, run_history
from .graphs import list_graphs, load_graph, save_graph, validate_graph
from .calculator_discovery import discover_calculators
from .calculator_mappings import get_calculator_set, save_calculator_set
from .mappings import mapping_draft, save_mapping_draft
from .process_plans import load_process_plan, propose_process_plan, save_process_plan
from .prices import load_price_approvals, save_price_approval
from .rfq import extract_rfq
from .rfq_batch import calculate_batch, download_job, retry_product, review_product
from .product_cost_sources import product_sources, product_supplement_value
from .shared_codex import extract_shared_costing
from .shared_export import download_shared_workbook, shared_workbook_status
from .shared_calculation import calculate_shared_workbook
from .costing_questions import review_costing_questions
from .workflow_export import download_workflow_workbook, workflow_audit
from .workflow_execution import continue_workbook_plan, get_workbook_run, run_workbook_plan
from .workflow_plans import get_workbook_plan, propose_workbook_plan
from .rfq_jobs import assign_workflow, create_job, create_spreadsheet_job, import_job_lines, list_jobs, load_job, save_workbook_setup
from .rfq_analysis import get_evidence, get_extraction, get_mapping, list_extractions, list_mappings, save_extraction, save_mapping, save_mapping_batch, workbook_coordinates, rfq_worksheets
from .rfq_edits import download_rfq, save_rfq_edits
from .runs import approve_run, preview_run, run_status
from .uploads import FORMATS, MAX_BYTES, UploadConflict, UploadStore, upload_filename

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
        "workflow_upload_formats": {
            kind: sorted(suffixes & ANALYSIS_FORMATS if kind == "rfq" else suffixes)
            for kind, suffixes in FORMATS.items()
        },
        "catalogs": [
            {key: source[key] for key in ("source_id", "name", "file_name", "status", "indexed_at", "sha256")}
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
        Route("/api/templates/{template_id}/calculators", get_calculator_set),
        Route("/api/templates/{template_id}/suggest-calculators", discover_calculators, methods=["POST"]),
        Route("/api/templates/{template_id}/calculators", save_calculator_set, methods=["POST"]),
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
        Route("/api/runs/{run_id:int}/resume", resume_calculation, methods=["POST"]),
        Route("/api/rfq-jobs", list_jobs),
        Route("/api/rfq-jobs", create_job, methods=["POST"]),
        Route("/api/rfq-jobs/from-spreadsheet", create_spreadsheet_job, methods=["POST"]),
        Route("/api/rfq-jobs/{job_id}", load_job),
        Route("/api/rfq-jobs/{job_id}/workbook-plan", get_workbook_plan),
        Route("/api/rfq-jobs/{job_id}/workbook-plan/run", run_workbook_plan, methods=["POST"]),
        Route("/api/rfq-jobs/{job_id}/workbook-plan/continue", continue_workbook_plan, methods=["POST"]),
        Route("/api/rfq-jobs/{job_id}/workbook-plan/run/{revision}", get_workbook_run),
        Route("/api/rfq-jobs/{job_id}/workbook-plan/run/{revision}/audit", workflow_audit),
        Route("/api/rfq-jobs/{job_id}/workbook-plan/run/{revision}/export/{step_id}", download_workflow_workbook),
        Route("/api/rfq-jobs/{job_id}/workbook-plan", propose_workbook_plan, methods=["POST"]),
        Route("/api/rfq-jobs/{job_id}/workbook-setup", save_workbook_setup, methods=["POST"]),
        Route("/api/rfq-jobs/{job_id}/shared-calculation/{result_id}", shared_workbook_status),
        Route("/api/rfq-jobs/{job_id}/shared-calculation/{result_id}/download", download_shared_workbook),
        Route("/api/rfq-jobs/{job_id}/shared-calculation", calculate_shared_workbook, methods=["POST"]),
        Route("/api/rfq-jobs/{job_id}/codex-extraction", extract_shared_costing, methods=["POST"]),
        Route("/api/rfq-jobs/{job_id}/product-sources/{template_id}/supplement-value", product_supplement_value, methods=["POST"]),
        Route("/api/rfq-jobs/{job_id}/product-sources/{template_id}", product_sources, methods=["GET", "POST"]),
        Route("/api/rfq-jobs/{job_id}/questionnaire", review_costing_questions, methods=["POST"]),
        Route("/api/rfq-jobs/{job_id}/lines", import_job_lines, methods=["POST"]),
        Route("/api/rfq-jobs/{job_id}/review", review_product, methods=["POST"]),
        Route("/api/rfq-jobs/{job_id}/calculate", calculate_batch, methods=["POST"]),
        Route("/api/rfq-jobs/{job_id}/download", download_job),
        Route("/api/rfq-jobs/{job_id}/items/{item_id}/retry", retry_product, methods=["POST"]),
        Route("/api/rfq-jobs/{job_id}/items/{item_id}/assignment", assign_workflow, methods=["POST"]),
        Route("/api/workflows/validate", validate_graph, methods=["POST"]),
        Route("/api/workflows", save_graph, methods=["POST"]),
        Route("/api/workflows", list_graphs),
        Route("/api/workflows/{workflow_id}", load_graph),
        Route("/api/workflows/{workflow_id}/process-plan", load_process_plan),
        Route("/api/workflows/{workflow_id}/process-plan", save_process_plan, methods=["POST"]),
        Route("/api/workflows/{workflow_id}/process-plan/propose", propose_process_plan, methods=["POST"]),
        Route("/api/analysis/rfqs/{rfq_id}/evidence", get_evidence),
        Route("/api/analysis/rfqs/{rfq_id}/worksheets", rfq_worksheets),
        Route("/api/analysis/rfqs/{rfq_id}/extractions", list_extractions),
        Route("/api/analysis/rfqs/{rfq_id}/extractions", save_extraction, methods=["POST"]),
        Route("/api/analysis/extractions/{extraction_id:int}", get_extraction),
        Route("/api/analysis/extractions/{extraction_id:int}/mappings", list_mappings),
        Route("/api/analysis/extractions/{extraction_id:int}/mappings", save_mapping, methods=["POST"]),
        Route("/api/analysis/extractions/{extraction_id:int}/mapping-batch", save_mapping_batch, methods=["POST"]),
        Route("/api/analysis/workbooks/{template_id}/coordinates", workbook_coordinates),
        Route("/api/analysis/mappings/{proposal_id:int}", get_mapping),
        Route("/api/codex/login", codex_login, methods=["GET", "POST"]),
        Route("/api/analysis/rfqs/{rfq_id}/codex", analyze_with_codex, methods=["POST"]),
        Route("/api/analysis/extractions/{extraction_id:int}/codex-mapping", map_with_codex, methods=["POST"]),
        Route("/api/analysis/supplements/{upload_id}/values", supplementary_candidates),
        Mount("/static", StaticFiles(directory=STATIC), name="static"),
    ], middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])])
    app.state.registry = registry or SourceRegistry(
        Path(os.environ.get("EXCEL_CATALOG_DB", ROOT / "data" / "catalog.db")),
        Path(os.environ.get("EXCEL_CATALOG_DIR", ROOT / "data" / "sources")),
    )
    app.state.uploads = UploadStore(app.state.registry)
    app.state.analysis_provider = CodexProvider()
    app.state.codex_login = CodexLogin()
    return app


app = create_app()
