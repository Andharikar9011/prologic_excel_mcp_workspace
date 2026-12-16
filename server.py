from __future__ import annotations

from fastmcp import FastMCP
from excel.workbook_engine import (
    load_session, inspect_workbook, get_formula, read_cells,
    update_cells, recalculate, final_results, export_session,
)

from product_retrieval.mcp_tools import register_catalog_tools
from web.shared_mcp import register_shared_costing_tools

mcp = FastMCP("Excel Costing and Product Catalog")
register_catalog_tools(mcp)
register_shared_costing_tools(mcp)

@mcp.tool()
def load_workbook_for_calculation(file_path: str) -> dict:
    """Load an XLSX/XLSM file into an isolated calculation session. Pass a local path accessible to this MCP server."""
    return load_session(file_path)

@mcp.tool()
def analyze_workbook(session_id: str) -> dict:
    """Inspect workbook sheets, populated cells, formula counts and external workbook references."""
    return inspect_workbook(session_id)

@mcp.tool()
def explain_formula(session_id: str, sheet_name: str, cell_ref: str) -> dict:
    """Return the Excel formula in a cell and its direct cell dependencies."""
    return get_formula(session_id, sheet_name, cell_ref)

@mcp.tool()
def read_excel_cells(session_id: str, sheet_name: str, cell_refs: list[str], values_only: bool = False) -> dict:
    """Read selected cells. Set values_only=true to read cached calculated values."""
    return read_cells(session_id, sheet_name, cell_refs, values_only)

@mcp.tool()
def update_excel_cells(session_id: str, sheet_name: str, updates: dict[str, object]) -> dict:
    """Update input cells. Formula cells are protected and cannot be overwritten."""
    return update_cells(session_id, sheet_name, updates)

@mcp.tool()
def execute_calculation(session_id: str) -> dict:
    """Recalculate the current working workbook using LibreOffice headless."""
    return recalculate(session_id)

@mcp.tool()
def get_final_results(session_id: str, cells: dict[str, list[str]]) -> dict:
    """Read final cached values and formulas for requested cells grouped by sheet."""
    return final_results(session_id, cells)

@mcp.tool()
def export_calculated_workbook(session_id: str, destination: str = "") -> dict:
    """Copy the current session workbook to a result file."""
    return {"file_path": export_session(session_id, destination or None)}

if __name__ == "__main__":
    mcp.run(transport="stdio", show_banner=False)
