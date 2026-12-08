# Step 1 — Excel ingestion

This step adds a reusable Excel product ingestion layer.

## What it does

- Opens `.xlsx` and `.xlsm` workbooks in read-only mode.
- Finds header rows by recognizing common product column names.
- Normalizes column names into a stable product record structure.
- Skips template filler rows that have no product name or model.
- Parses numeric prices while preserving the original price text.
- Preserves source filename, worksheet name and Excel row number.
- Provides a JSON inspection preview and per-sheet record counts.

## Run the inspection

From the project root:

```bash
python -m product_retrieval.preview_ingestion data/sources/Electrical_Cost_Centre_R2.xlsx --output electrical_preview.json
```

## Run tests

```bash
python tests_ingestion.py
```

## Current workbook validation

`Electrical_Cost_Centre_R2.xlsx` contains 8 worksheets and 404 product records:

| Worksheet | Records |
|---|---:|
| PLC_Cost | 163 |
| Sensors_Cost | 53 |
| PB_Cost | 22 |
| Panel_JB_Cost | 26 |
| Switch_Gear_Cost | 37 |
| Cable_Cost | 26 |
| Cable_Tray_Cost | 26 |
| Class_Cost | 51 |
| **Total** | **404** |

The source workbook is copied into `data/sources/`; ingestion does not modify it.

## Scope boundary

This step only reads and normalizes Excel rows. It does not yet register files, persist records to SQLite, or expose product search through MCP. Those are the next steps.
