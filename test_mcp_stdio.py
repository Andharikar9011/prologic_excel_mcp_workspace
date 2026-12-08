import asyncio
import os
from pathlib import Path
import sys

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from test_registry import SAMPLE

ROOT = Path(__file__).resolve().parent


def test_shared_stdio_server(tmp_path):
    async def exercise():
        transport = StdioTransport(
            sys.executable, [str(ROOT / "server.py")],
            env={"PYTHONPATH": os.environ.get("PYTHONPATH", ""), "EXCEL_CATALOG_DB": str(tmp_path / "catalog.db")},
            keep_alive=False,
        )
        async with Client(transport, timeout=15, init_timeout=15) as client:
            names = {tool.name for tool in await client.list_tools()}
            assert {
                "load_workbook_for_calculation", "analyze_workbook", "explain_formula",
                "read_excel_cells", "update_excel_cells", "execute_calculation", "get_final_results",
                "export_calculated_workbook", "register_data_source", "list_data_sources",
                "describe_data_source", "refresh_data_source", "search_products",
                "get_product_details", "compare_products", "get_product_price",
            } <= names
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
