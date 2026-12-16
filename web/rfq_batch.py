"""Approve selected RFQ products and export their validated costing workbooks."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from pydantic import Field
from starlette.background import BackgroundTask, BackgroundTasks
from starlette.responses import FileResponse, JSONResponse

from rfq_analysis.contracts import Record, RecordId

from .ai_review import AiReview
from .calculation import ACTIVE, calculate, create_schema, queue_calculation
from .catalogs import catalog_action
from .exports import export_row, write_run_artifacts
from .rfq_jobs import assigned_product, ensure_jobs, job_details, job_record
from .workbook_values import WorkbookReview
from .runs import JobProduct, RunReview, build_review, current_snapshot, ensure_runs_table, save_approval


class ProductReview(Record):
    item_id: RecordId
    ai: AiReview
    workbook_review: WorkbookReview | None = None
    prices: dict[str, int] = Field(default_factory=dict, max_length=100)


class ProductApproval(ProductReview):
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


class BatchApproval(Record):
    products: list[ProductApproval] = Field(min_length=1, max_length=100)


def product_review(request, data):
    context = JobProduct(job_id=request.path_params["job_id"], item_id=data.item_id)
    job, assigned = assigned_product(request, context.job_id, context.item_id)
    review = RunReview(rfq_id=job["rfq_id"], template_id=assigned["template_id"],
                       workflow_id=assigned["workflow_id"], workflow=assigned["workflow"],
                       ai=data.ai, prices=data.prices, job_product=context, workbook_review=data.workbook_review)
    return build_review(request, review)


async def review_product(request):
    return await catalog_action(request, ProductReview, lambda data: product_review(request, data))


async def calculate_batch(request):
    background = BackgroundTasks()

    def save(data):
        job_id = request.path_params["job_id"]
        ids = [product.item_id for product in data.products]
        if len(set(ids)) != len(ids):
            raise ValueError("Select each product once.")
        for product in data.products:
            product_review(request, product)
        results = []
        with request.app.state.registry.connect() as connection:
            ensure_jobs(connection)
            ensure_runs_table(connection)
            create_schema(connection)
            connection.execute("BEGIN IMMEDIATE")
            for product in data.products:
                review = product_review(request, product)
                approved = save_approval(connection, review, product.fingerprint)
                run_id = approved["run_id"]
                previous = connection.execute("""
                    SELECT j.run_id, c.status FROM rfq_job_runs j
                    LEFT JOIN run_calculations c USING (run_id)
                    WHERE j.job_id = ? AND j.item_id = ?
                """, (job_id, product.item_id)).fetchone()
                if previous and previous["run_id"] != run_id and previous["status"] in ACTIVE:
                    raise ValueError("Wait for the previous calculation for this product to finish.")
                connection.execute("""
                    INSERT INTO rfq_job_runs (job_id, item_id, run_id) VALUES (?, ?, ?)
                    ON CONFLICT(job_id, item_id) DO UPDATE SET run_id = excluded.run_id
                """, (job_id, product.item_id, run_id))
                status, attempt = queue_calculation(connection, run_id, retry_failed=False)
                if attempt:
                    run = connection.execute("SELECT * FROM costing_runs WHERE run_id = ?", (run_id,)).fetchone()
                    background.add_task(calculate, request, run, attempt)
                results.append({"item_id": product.item_id, "run_id": run_id, "status": status})
        return {"job_id": job_id, "products": results}

    response = await catalog_action(request, BatchApproval, save, 202)
    if response.status_code == 202 and background.tasks:
        response.background = background
    return response


def retry_product(request):
    job_id, item_id = (request.path_params[key] for key in ("job_id", "item_id"))
    if request.headers.get("content-type") != "application/json":
        return JSONResponse({"error": "Send a JSON request."}, status_code=415)
    try:
        with request.app.state.registry.connect() as connection:
            ensure_jobs(connection)
            ensure_runs_table(connection)
            create_schema(connection)
            connection.execute("BEGIN IMMEDIATE")
            run = connection.execute("""
                SELECT r.* FROM rfq_job_runs j JOIN costing_runs r USING (run_id)
                JOIN run_calculations c USING (run_id)
                WHERE j.job_id = ? AND j.item_id = ? AND c.status = 'failed'
            """, (job_id, item_id)).fetchone()
            if run is None:
                raise ValueError("Only a failed product calculation can be retried.")
            current_snapshot(request, run)
            status, attempt = queue_calculation(connection, run["run_id"])
        return JSONResponse({"run_id": run["run_id"], "status": status}, status_code=202,
                            background=BackgroundTask(calculate, request, run, attempt))
    except (OSError, ValueError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)


def download_job(request):
    job_id = request.path_params["job_id"]
    with request.app.state.registry.connect() as connection:
        ensure_jobs(connection)
        ensure_runs_table(connection)
        create_schema(connection)
        connection.execute("BEGIN")
        row = job_record(connection, job_id, allowed=False)
        if row is None:
            return JSONResponse({"error": "Unknown RFQ job."}, status_code=404)
        job = job_details(connection, row)
        completed = {item["id"]: export_row(connection, item["run_id"])
                     for item in job["items"] if item["status"] == "completed"}
    if not completed:
        return JSONResponse({"error": "Calculate at least one product before exporting."}, status_code=409)
    temp = TemporaryDirectory(prefix="rfq-job-export-")
    try:
        folder = Path(temp.name)
        bundle = folder / f"rfq-job-{job_id}.zip"
        summary = {key: job[key] for key in ("job_id", "rfq_id", "extraction_id", "source_sha256", "status")}
        summary["products"] = []
        with ZipFile(bundle, "w", compression=ZIP_DEFLATED) as archive:
            for item in job["items"]:
                descriptor = {key: item[key] for key in ("id", "name", "status")}
                summary["products"].append(descriptor)
                if item["id"] not in completed:
                    continue
                directory = folder / item["id"]
                directory.mkdir()
                run_id = item["run_id"]
                workbook, audit, sources = write_run_artifacts(run_id, completed[item["id"]], directory)
                descriptor.update(run_id=run_id, workbook=f"{item['id']}/{workbook.name}",
                                  audit=f"{item['id']}/{audit.name}")
                archive.write(workbook, descriptor["workbook"])
                archive.write(audit, descriptor["audit"])
                for name, path in sources.items():
                    archive.write(path, f"{item['id']}/{name}")
            archive.writestr("rfq-job-summary.json", json.dumps(summary, indent=2, ensure_ascii=False))
        return FileResponse(bundle, filename=bundle.name, media_type="application/zip",
                            headers={"Cache-Control": "no-store"}, background=BackgroundTask(temp.cleanup))
    except (OSError, ValueError, BadZipFile, ElementTree.ParseError) as exc:
        temp.cleanup()
        return JSONResponse({"error": str(exc)}, status_code=409)
    except Exception:
        temp.cleanup()
        raise
