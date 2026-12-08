# Technical architecture

```text
Codex / Claude (MCP client)
         |
         v
     server.py (FastMCP stdio)
      /                 \
excel/ workbook      product_retrieval/
engine + sessions    registry / ingestion / SQLite / FTS5 / RapidFuzz
      |                   |
LibreOffice calc       data/catalog.db
      |                   |
working XLSX        registered source XLSX files (read-only)
```

## Existing baseline
- `server.py`: eight existing calculation MCP tools; do not rename them without migration.
- `excel/workbook_engine.py`: session management, read/write/formula inspection/recalculation.
- `product_retrieval/ingestion.py`: Excel catalog parsing and price normalization.
- `tests_ingestion.py`, `test_engine.py`: initial checks.

## New modules to implement
- `product_retrieval/registry.py`: source registration, metadata validation, file hashes, unique IDs, status.
- `product_retrieval/database.py`: SQLite migrations, connection handling, transactions.
- `product_retrieval/indexer.py`: batched import and atomic source refresh.
- `product_retrieval/search.py`: exact match, FTS5, fuzzy fallback, filters, deterministic ranking.
- `product_retrieval/service.py`: stable DTOs, product details, comparisons, provenance.
- `product_retrieval/mcp_tools.py` or additions in `server.py`: retrieval MCP endpoints.
- `workflow/`: optional lightweight stage state and approvals for costing; do not add LangGraph unless required.

## Minimal database schema
`data_sources(source_id PK, name, description, category, file_path, sha256, indexed_at, metadata_json)`
`sheet_metadata(source_id, sheet_name, header_row, column_map_json, description)`
`products(record_id PK, source_id, sheet_name, excel_row, product_name, model, manufacturer, category, unit, currency, price_numeric, price_raw, description, raw_json, indexed_at)`
`products_fts` FTS5 virtual table synchronized with `products` via triggers or explicit transaction-safe rebuild.

Use SQLite indexes on source_id, normalized model, normalized manufacturer, category, price_numeric. Preserve prices with Decimal-safe parsing; SQLite storage can use decimal strings or scaled integers to avoid binary-float surprises. Store original price string as well.

## Search behavior
1. Exact case-normalized model/product identifiers.
2. Tokenized FTS5 product names/models/makes/descriptions.
3. RapidFuzz on a bounded candidate set (never fuzzy scan 1M rows for each request).
4. Merge and rank hits; keep duplicate rows, indicate match_type and score.
5. Filters for source, sheet, manufacturer, category, currency, price range; paginate results.
6. If price missing/ambiguous, return null and raw price, not zero.

## Safety and correctness
- Do not permit SQL text from LLM clients.
- Validate local source paths against configured allowed directories.
- Atomic refresh: stage new rows in a transaction; commit only when import validated.
- Restrict returned row count and truncate huge descriptions.
- No auto-write to costing workbook from a search result without user confirmation.
- Never silently resolve workbook external links using cached values.
