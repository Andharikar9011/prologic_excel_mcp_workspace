"""MCP entry points for jobs stored in the local browser workspace."""

from pathlib import Path
from uuid import uuid4

from fastmcp import Context
from fastmcp.exceptions import ToolError
import httpx

from excel.workbook_engine import ROOT
from rfq_analysis.contracts import RecordId

from .costing_questions import Answer


def register_shared_costing_tools(mcp):
    async def call(method, path, payload=None):
        from .app import create_app

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()),
                                     base_url="http://127.0.0.1") as client:
            response = await client.request(method, path, json=payload)
        if not response.is_success:
            raise ToolError(response.json().get("error", "The local costing request failed."))
        return response

    async def confirm(ctx, message):
        try:
            answer = await ctx.elicit(message, response_type=bool)
        except Exception as exc:
            raise ToolError("This MCP client could not open human confirmation. Use the costing workspace to approve.") from exc
        if answer.action != "accept" or answer.data is not True:
            raise ToolError("The operator did not approve the request.")

    @mcp.tool()
    async def list_shared_costing_jobs() -> dict:
        """List saved local RFQ jobs and their IDs. Configure uploaded files in the workspace."""
        return (await call("GET", "/api/rfq-jobs")).json()

    @mcp.tool()
    async def review_shared_costing(job_id: RecordId, template_id: RecordId, mapping_version: int) -> dict:
        """Read open questions, confirmed answers and Codex instructions for a saved shared workbook job."""
        return (await call("POST", f"/api/rfq-jobs/{job_id}/questionnaire", {
            "template_id": template_id, "mapping_version": mapping_version,
        })).json()

    @mcp.tool()
    async def save_shared_costing_answers(job_id: RecordId, template_id: RecordId, mapping_version: int,
                                          review_context: str, base_version: int, answers: list[Answer],
                                          ctx: Context) -> dict:
        """Save a full answer set after the operator explicitly confirms it through the MCP client."""
        items = [answer.model_dump(mode="json") for answer in answers]
        lines = [
            f"{item['question']} · rows {', '.join(map(str, item['rows']))} · "
            f"{item['choice']} {item['option'] or item['value'] or ''} {item['unit'] or ''}".strip()
            for item in items
        ]
        message = f"Save these answers for job {job_id}, workbook {template_id}, mapping {mapping_version}?\n"
        message += "\n".join(lines) if lines else "Clear all saved answers."
        if len(message) > 12000:
            raise ToolError("Review this answer set in the costing workspace.")
        await confirm(ctx, message)
        return (await call("POST", f"/api/rfq-jobs/{job_id}/questionnaire", {
            "template_id": template_id, "mapping_version": mapping_version,
            "context": review_context, "base_version": base_version, "answers": items,
        })).json()

    @mcp.tool()
    async def calculate_shared_costing(job_id: RecordId, template_id: RecordId, mapping_version: int,
                                       review_context: str, version: int, ctx: Context) -> dict:
        """Ask the operator to approve a saved review, then calculate its ready rows."""
        endpoint = f"/api/rfq-jobs/{job_id}"
        current = (await call("POST", f"{endpoint}/questionnaire", {
            "template_id": template_id, "mapping_version": mapping_version,
        })).json()
        if (current["context"], current["version"]) != (review_context, version) or version < 1:
            raise ToolError("Review the latest saved instructions before approval.")
        ready = [row for row in current["rows"] if row["status"] == "ready_for_review"]
        if not ready:
            raise ToolError("No RFQ rows are ready to calculate.")
        message = (f"Calculate {len(ready)} ready rows for job {job_id}, workbook {template_id}, "
                   f"mapping {mapping_version}, using saved review revision {version}?")
        for row in ready:
            line = row["line"]
            message += f'\n{line["sheet"]}!{line["row"]} {line["description"]} · quantity {row["quantity"]}'
            for component in row["components"]:
                message += f'\n  {component["count"]} × {component["calculator_id"]}'
                if "fixed_cost" in component:
                    message += f' · {component["fixed_cost"]} {component["outputs"][0]["unit"]} per unit'
                if component.get("workbook"):
                    message += f' · {component["workbook"]["filename"]}'
                for item in component["inputs"]:
                    field = item["field"]
                    message += f' · {field["sheet"]}!{field["cell"]} {item["decision"]} {item["value"]} {field["unit"]}'
            if len(message) > 12000:
                raise ToolError("Review and approve this larger job in the costing workspace.")
        await confirm(ctx, message)
        return (await call("POST", f"{endpoint}/shared-calculation", {
            "template_id": template_id, "mapping_version": mapping_version,
            "context": review_context, "version": version, "approved": True,
        })).json()

    @mcp.tool()
    async def get_shared_costing_status(job_id: RecordId, result_id: RecordId) -> dict:
        """Read completed, blocked and unresolved rows for a saved result before downloading."""
        return (await call("GET", f"/api/rfq-jobs/{job_id}/shared-calculation/{result_id}")).json()

    @mcp.tool()
    async def export_shared_costing_workbook(job_id: RecordId, result_id: RecordId) -> dict:
        """Export the approved result into a new workbook under the local workbooks directory."""
        path = f"/api/rfq-jobs/{job_id}/shared-calculation/{result_id}/download"
        response = await call("GET", path)
        suffix = ".xlsm" if '.xlsm' in response.headers.get("content-disposition", "") else ".xlsx"
        destination: Path = ROOT / "workbooks" / f"shared_costing_{uuid4().hex[:12]}{suffix}"
        with destination.open("xb") as stream:
            stream.write(response.content)
        return {"file_path": str(destination), "result_id": result_id}
