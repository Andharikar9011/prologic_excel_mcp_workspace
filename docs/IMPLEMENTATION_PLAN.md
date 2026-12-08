# Sequential implementation plan for Codex

## M1 — Baseline (already present, verify)
- [x] Run ingestion tests; inspect 404 records across 8 sheets.
- [x] Run calculation test; document LibreOffice requirement and external reference behavior.
- [x] Confirm source files remain unchanged.

## M2 — Metadata registry
- [x] Define JSON schema for source and sheet mappings; provide examples.
- [x] Implement register/list/describe and file hash.
- [x] Support automatic header suggestions plus manual overrides.
- [x] Reject duplicate source IDs and missing paths with clear errors.
- [x] Tests for registration and schema differences.

## M3 — SQLite persistence
- [x] Implement migrations and SQLite schema.
- [x] Batch insert records; preserve source, sheet, row and raw values.
- [x] Create FTS5 index and structured indexes.
- [x] Manual atomic refresh with failure rollback.
- [x] Tests for count, provenance, refresh and missing price.

## M4 — Hybrid retrieval
- [x] Exact model lookup.
- [x] FTS5 multi-term search.
- [x] RapidFuzz bounded fallback.
- [x] Filters, ranking, pagination and combined sources.
- [x] Duplicate retention and clear match explanations.
- [x] Test misspellings, multiple makes, currencies and price ranges.

## M5 — MCP retrieval tools
- [x] `register_data_source`
- [x] `list_data_sources`
- [x] `describe_data_source`
- [x] `refresh_data_source`
- [x] `search_products`
- [x] `get_product_details`
- [x] `compare_products`
- [x] `get_product_price`
- [x] Verify existing costing tools remain callable.
- [x] Test stdio registration, search, price and costing inspection with a FastMCP client.
- [x] Verify tool discovery, catalog registration and search through the Codex App Server.

## M6 — Costing integration (demo only)

Pending owner review of writable cells, stage approvals, approved rates and the external input at `Calculation sheet!E39`. See `COSTING_REVIEW.md`.
- [ ] Review workbook-specific cell map with human; do not guess writable inputs.
- [ ] Add stage state, missing input checks and approval gates.
- [ ] Retrieve candidate product prices; user chooses exact record.
- [ ] Write approved values into session workbook; recalculate and validate.
- [ ] Report mass, motor power, mechanical cost, final costing with source cells.
- [ ] Export workbook and audit JSON.

## M7 — Final demo and documentation
- [ ] End-to-end: register electrical catalog, search, approve selection, cost a conveyor variation.
- [ ] Test second catalog with different headers, duplicate matches, refresh.
- [ ] Add installation, troubleshooting, security notes and sample Codex prompts.
- [ ] Record what is implemented vs deferred in README.

**Execution instruction:** Complete one milestone at a time, run tests, summarize changes and failures, then continue to the next. Stop for user input only on business ambiguity or blocking external references.
