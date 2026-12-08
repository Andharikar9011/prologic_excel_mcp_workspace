from __future__ import annotations

import argparse
import json
from pathlib import Path

from product_retrieval.ingestion import inspect_excel_source


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect an Excel product source.")
    parser.add_argument("file_path", help="Path to the Excel workbook")
    parser.add_argument("--output", help="Optional JSON output path")
    args = parser.parse_args()

    result = inspect_excel_source(args.file_path)
    rendered = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        Path(args.output).write_text(rendered, encoding="utf-8")
        print(f"Inspection saved to {args.output}")
    else:
        print(rendered)


if __name__ == "__main__":
    main()
