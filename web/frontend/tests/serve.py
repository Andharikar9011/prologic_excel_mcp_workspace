"""Run the workspace for Playwright without touching local workspace data."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import uvicorn

from excel import workbook_engine
from product_retrieval.registry import SourceRegistry
from web.app import create_app

if __name__ == "__main__":
    with TemporaryDirectory(prefix="costing-playwright-") as directory:
        root = Path(directory)
        workbook_engine.SESSION_DIR = root / "sessions"
        workbook_engine.SESSION_DIR.mkdir()
        app = create_app(SourceRegistry(root / "catalog.db", root / "sources"))
        uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
