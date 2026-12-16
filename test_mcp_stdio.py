import asyncio
import os
from pathlib import Path
import sys

from fastmcp import Client
from fastmcp.client.elicitation import ElicitResult
from fastmcp.client.transports import StdioTransport
from fastmcp.exceptions import ToolError
import pytest

from test_registry import SAMPLE

ROOT = Path(__file__).resolve().parent


def test_shared_stdio_server(tmp_path):
    async def exercise():
        transport = StdioTransport(
            sys.executable, [str(ROOT / "server.py")],
            env={"PYTHONPATH": os.environ.get("PYTHONPATH", ""), "EXCEL_CATALOG_DB": str(tmp_path / "catalog.db")},
            keep_alive=False,
        )
        confirmations = []

        async def handle_confirmation(message, response_type, params, context):
            confirmations.append(message)
            if len(confirmations) == 1:
                return ElicitResult(action="decline")
            return ElicitResult(action="accept", content={"value": True})

        async with Client(transport, timeout=15, init_timeout=15,
                          elicitation_handler=handle_confirmation) as client:
            names = {tool.name for tool in await client.list_tools()}
            assert {
                "load_workbook_for_calculation", "analyze_workbook", "explain_formula",
                "read_excel_cells", "update_excel_cells", "execute_calculation", "get_final_results",
                "export_calculated_workbook", "register_data_source", "list_data_sources",
                "describe_data_source", "refresh_data_source", "search_products",
                "get_product_details", "compare_products", "get_product_price",
                "list_shared_costing_jobs", "review_shared_costing", "save_shared_costing_answers",
                "calculate_shared_costing", "get_shared_costing_status", "export_shared_costing_workbook",
            } <= names
            jobs = await client.call_tool("list_shared_costing_jobs", {})
            assert jobs.data == {"jobs": []}
            proposal = {"job_id": "fixture", "template_id": "fixture", "mapping_version": 1,
                        "review_context": "unused", "base_version": 0, "answers": []}
            with pytest.raises(ToolError, match="operator did not approve"):
                await client.call_tool("save_shared_costing_answers", proposal)
            with pytest.raises(ToolError, match="Choose an uploaded file"):
                await client.call_tool("save_shared_costing_answers", proposal)
            assert len(confirmations) == 2
            registered = await client.call_tool("register_data_source", {"metadata": {
                "source_id": "electrical", "name": "Electrical", "file_path": SAMPLE.name,
            }})
            assert registered.data["record_count"] == 404
            result = await client.call_tool("search_products", {"query": "sensor", "limit": 2})
            first = result.data["results"][0]
            price = await client.call_tool("get_product_price", {"record_id": first["record_id"]})
            assert price.data["source"]["filename"] == SAMPLE.name
            loaded = await client.call_tool("load_workbook_for_calculation", {
                "file_path": str(ROOT / "workbooks" / "input" / "slat_conveyor_source.xlsm"),
            })
            sid = loaded.data["session_id"]
            try:
                analysis = await client.call_tool("analyze_workbook", {"session_id": sid})
                assert analysis.data["sheet_count"] == 5
            finally:
                Path(loaded.data["working_file"]).unlink()

    asyncio.run(exercise())
