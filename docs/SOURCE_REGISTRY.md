# Excel source registry

Put catalogs under `data/sources`. Source paths in the registry are relative to that directory. Registration reads the workbook, validates the sheet mappings and stores the metadata and SHA-256 in `data/catalog.db`.

The machine-readable schema is in `config/source_metadata.schema.json`. Omit `sheets` to detect recognized headers across all sheets. Supply `sheets` to select worksheets explicitly. For custom headers, supply the header row and canonical field-to-column mapping. Rows and columns use Excel's one-based numbering.

```json
{
  "source_id": "stock",
  "file_path": "inventory.xlsx",
  "name": "Stock",
  "description": "Local inventory catalog",
  "category": "Mechanical",
  "sheets": [
    {
      "sheet_name": "Inventory",
      "header_row": 2,
      "columns": {"model": 1, "unit_price": 2, "product_name": 3}
    }
  ]
}
```

Local Python callers can use `SourceRegistry.register(SourceMetadata.model_validate(payload))`, `list()` and `describe(source_id)`. A newly registered source has status `registered` and a null `indexed_at`.

The indexer reads product rows in batches of 1,000. Each refresh replaces one catalog in a SQLite transaction and keeps the last successful version if the file is invalid, mapped headers changed, or no product rows remain. Prices are stored as decimal strings with the original price text alongside them. Each product retains the original row values and indexing timestamp.

Catalog ingestion and refresh accept XLSX, XLSM, XLS, XLSB, XLTX, XLTM and ODS in both the browser and Codex. The original file, worksheet and Excel row stay in each product citation.
