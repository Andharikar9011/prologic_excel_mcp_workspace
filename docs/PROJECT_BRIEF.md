# Project brief

## Goal
Build a **local Python MCP server** that Codex (and later Claude/OpenAI MCP clients) can call to (1) search product specifications and prices from multiple Excel catalogs and (2) update, recalculate and export a Slat Conveyor costing workbook through human-approved, stepwise operations.

## Included sample data
- `data/sources/Electrical_Cost_Centre_R2.xlsx`: 8 sheets (`PLC_Cost`, `Sensors_Cost`, `PB_Cost`, `Panel_JB_Cost`, `Switch_Gear_Cost`, `Cable_Cost`, `Cable_Tray_Cost`, `Class_Cost`). Existing ingestion code currently expects 404 product records; verify with tests.
- `workbooks/input/slat_conveyor_source.xlsm`: 5 sheets, costing formulas, external reference in `Calculation sheet!E39` requiring resolution.

## User decisions (locked)
- **File updates:** manually register/refresh files, no background folder watcher.
- **Search:** hybrid exact + SQLite FTS5 + fuzzy RapidFuzz, with LLM tool orchestration.
- **Multiple sources:** combined search across all registered catalogs by default, optional source filter.
- **Duplicates:** show all rows with provenance, never silently deduplicate or pick a preferred price.
- **Interface:** Codex/Claude MCP client, no separate UI.
- **Scale:** finite catalog files, total data can approach 1 million records; ingestion must stream/batch and search must be indexed. Benchmark realistically.

## Product retrieval user stories
- Register new Excel file with name, description, category, sheet descriptions and per-sheet column mappings.
- List/describe sources, preview detected headers, correct mappings, ingest records.
- Search `IFM inductive sensor 20mm`, `Siemens switchgear below 10000`, or exact model number.
- Return all matches from all files, including filename/sheet/row, price, currency, UOM, model, make, comments, last indexed date and match type.
- Compare products without asserting different models are equivalent.
- Manually refresh an updated source atomically and confirm the old index remains intact on error.

## Calculation user stories
- Load Slat Conveyor source into isolated session; analyze formulas and cross-sheet dependencies.
- Ask for configuration A–J, dimensional inputs, rates, and engineering data.
- Process six stages: selection, specs, material/motor rates, mechanical workout, mass/power, final costing.
- Retrieve candidate prices via catalog search; human approves exact row and price before any costing write.
- Recalculate spreadsheet and return output cells, unresolved references, calculation trace, exported workbook.

## Not in scope
Production auth, cloud hosting, web frontend, general-purpose autonomous Excel editing, vector database, guaranteed formula compatibility, or automatic price selection.
