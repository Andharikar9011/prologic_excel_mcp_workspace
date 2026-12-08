# Excel Costing and Product Catalog MCP

One local stdio MCP server for searching registered Excel product catalogs and operating the supplied Slat Conveyor costing workbook in isolated sessions.

## What is included

- Registers and manually refreshes Excel catalogs with per-sheet mappings and atomic indexing.
- Searches across sources using exact lookup, SQLite FTS5 and bounded RapidFuzz matching.
- Returns product details and prices with original row provenance.

- Loads the supplied XLSM into an isolated XLSX working session.
- Inspects all worksheets and extracts formula counts/examples.
- Explains a formula's direct cell references.
- Reads and updates cells while protecting formula cells.
- Recalculates using LibreOffice headless.
- Reads cached outputs and exports the result workbook.

## Important workbook findings

The supplied workbook contains five worksheets and 267 formulas:

- `Slat Conveyor_Costing_Summary`
- `Slat Conveyor_Work_out`
- `Material_Rate`
- `Motor_GB`
- `Calculation sheet`

The workbook contains external workbook references, including `Calculation sheet!E39` referencing `[4]8. Technical comparison`!`L120`. The source workbook contains a cached value of approximately `2.5151312086`, but the referenced workbook is not included, so its freshness cannot be verified. Confirm this value or supply the source workbook before relying on dependent motor calculations.

The supplied XLSM does not contain a `vbaProject.bin` in its ZIP package. This POC saves an XLSX working copy and does not modify the original source. Keep the original untouched.

## Requirements

- Python 3.11+
- LibreOffice installed and available as `libreoffice` or `soffice`
- Packages in `requirements.txt`

Install:

```bash
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
python server.py
```

FastMCP starts over stdio. Configure the MCP client to launch this `server.py` with the same Python environment.

Example Codex MCP configuration (adjust absolute paths):

```toml
[mcp_servers.slat_conveyor]
command = "C:/path/to/slat_conveyor_mcp_poc/.venv/Scripts/python.exe"
args = ["C:/path/to/slat_conveyor_mcp_poc/server.py"]
```

For Claude Desktop, use the equivalent `mcpServers` JSON configuration with the Python executable and `server.py` path.

## First test

Call `load_workbook_for_calculation` with the local path to:

`workbooks/input/slat_conveyor_source.xlsm`

Then call `analyze_workbook` using the returned `session_id`.

Try formula inspection:

- Sheet: `Calculation sheet`
- Cell: `E57`

Try reading the final outputs after calculation:

- `Calculation sheet`: `E57`, `E58`, `E74`, `E75`
- `Slat Conveyor_Work_out`: `O71`
- `Slat Conveyor_Costing_Summary`: `L23`

## Current POC limitations

1. Formula dependency extraction is direct-reference analysis, not a full Excel calculation graph.
2. The tool does not yet infer business input cells from RFQs. Input-cell mapping must be reviewed and added as a workbook-specific configuration.
3. LibreOffice may handle some Excel-specific formulas or external links differently. Validate outputs against Excel before using them commercially.
4. `E39` is an unresolved external workbook input in the supplied file. Do not accept dependent power results until it is supplied.
5. Formula cells are protected from writes, but business-level validation and human approval gates are not yet implemented.
6. Multiple sessions are supported by separate working copies, but session cleanup is manual for this POC.

## AI client instructions

See `MCP_INSTRUCTIONS.md` for operating rules and starter prompts. `config/workbook_map.json` records currently confirmed workbook landmarks; it deliberately does not guess all business input cells.

## Remaining milestones

Workbook-owner review of writable cells and stage approvals is pending. See [Costing review](docs/COSTING_REVIEW.md). See [Codex setup](docs/CODEX_SETUP.md), [source registry](docs/SOURCE_REGISTRY.md) and [product search](docs/PRODUCT_SEARCH.md) for the implemented retrieval workflow.
