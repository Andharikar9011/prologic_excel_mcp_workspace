# Open in VS Code and connect Codex

## Setup
1. Open the workspace folder in VS Code.
2. Install Python 3.11+ and LibreOffice (for costing recalculation).
3. Create a virtual environment and install requirements:

Windows PowerShell:
```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python tests_ingestion.py
```

Linux:
```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python tests_ingestion.py
```

## Codex MCP connection
Use **absolute paths**. Edit `~/.codex/config.toml` (Windows `%USERPROFILE%\.codex\config.toml`) and add:

Windows:
```toml
[mcp_servers.slat_conveyor]
command = "C:/ABSOLUTE/PATH/slat_conveyor_codex_workspace/.venv/Scripts/python.exe"
args = ["C:/ABSOLUTE/PATH/slat_conveyor_codex_workspace/server.py"]
```

Linux:
```toml
[mcp_servers.slat_conveyor]
command = "/ABSOLUTE/PATH/slat_conveyor_codex_workspace/.venv/bin/python"
args = ["/ABSOLUTE/PATH/slat_conveyor_codex_workspace/server.py"]
```

Restart the Codex client after saving the configuration. Verify that `list_data_sources`, `search_products` and `analyze_workbook` appear. Register the bundled catalog by calling `register_data_source` with `{"metadata":{"source_id":"electrical","name":"Electrical Cost Centre","file_path":"Electrical_Cost_Centre_R2.xlsx"}}`, then search for `sensor`.

Defaults are `data/sources` for Excel files and `data/catalog.db` for the index. Set the server environment variables `EXCEL_CATALOG_DIR` and `EXCEL_CATALOG_DB` to use alternate local paths. Keep the server on local stdio with a trusted client. Legacy costing tools accept local workbook paths and require the operator to confirm inputs.

Run `python -m pytest -q tests_ingestion.py test_registry.py test_indexer.py test_search.py test_mcp_stdio.py test_engine.py` for the full suite, including the sample ingestion checks and the subprocess stdio client test.

## Start coding
Paste `docs/CODEX_PROMPTS.md` Prompt 1 into Codex.

## Troubleshooting
- `ModuleNotFoundError`: verify the selected interpreter and virtual environment.
- `libreoffice` not found: install LibreOffice and ensure `soffice` is on PATH or configure its absolute path.
- MCP tool not listed: check TOML syntax, absolute paths, restart Codex, run `python server.py` to inspect startup errors.
- Do not use the existing sample workbook as a production price authority; confirm source dates and values.

A local Codex App Server smoke test discovered 17 tools and called catalog registration and search over stdio. See the [Codex MCP guide](https://learn.chatgpt.com/docs/extend/mcp?surface=cli) for client configuration.
