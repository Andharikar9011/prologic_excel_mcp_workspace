# START HERE — Codex-ready Excel MCP workspace

This workspace contains a local stdio MCP server for multi-catalog Excel search and the existing conveyor workbook tools. Milestones 2–5 implemented the registry, SQLite indexing, retrieval and shared MCP endpoints. The staged costing workflow awaits workbook-owner review.

1. Open this folder in VS Code.
2. Read `docs/CODEX_SETUP.md` for Python, dependencies and Codex MCP connection.
3. Open Codex and paste Prompt 1 from `docs/CODEX_PROMPTS.md`.
4. Codex reads `AGENTS.md` automatically in supported setups; explicitly ask it to read it as well.
5. Follow `docs/IMPLEMENTATION_PLAN.md` milestones and `docs/ACCEPTANCE_TESTS.md` tests.

## Existing code
- `server.py`: calculation MCP tools.
- `excel/`: formula inspection, workbook sessions, recalculation.
- `product_retrieval/ingestion.py`: Excel ingestion reused by the catalog indexer.
- `data/sources/`: electrical component catalog sample.
- `workbooks/input/`: slat conveyor calculation workbook.

## Desired result
One MCP server accessible to Codex that supports combined hybrid search across manually registered Excel catalogs and human-approved calculation of conveyor variations.

Registry metadata and examples are documented in [Excel source registry](docs/SOURCE_REGISTRY.md).

The [local browser workspace](docs/BROWSER_WORKSPACE.md) supports versioned uploads, catalog mapping, and source-cited product search.
