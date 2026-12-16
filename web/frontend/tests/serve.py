"""Run the workspace for Playwright without touching local workspace data."""

from contextlib import closing
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from openpyxl import load_workbook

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
        recalculate = workbook_engine.recalculate
        injected_failures = set()

        def fail_batch_fixture_once(session_id, *, checkpoint_cells=None, dependency_cells=None):
            path = workbook_engine._session_path(session_id)
            with closing(load_workbook(path, read_only=True)) as workbook:
                marked = "Batch retry fixture" in workbook.sheetnames
            if marked and checkpoint_cells is None and not injected_failures:
                injected_failures.add("batch-retry")
                return {"success": False, "error": "Synthetic temporary LibreOffice failure."}
            return recalculate(session_id, checkpoint_cells=checkpoint_cells, dependency_cells=dependency_cells)

        with patch.object(workbook_engine, "recalculate", fail_batch_fixture_once):
            uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
