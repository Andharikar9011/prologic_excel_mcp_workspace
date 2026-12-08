# Codex agent instructions — Excel Costing + Product Retrieval MCP

Read `docs/PROJECT_BRIEF.md`, `docs/ARCHITECTURE.md`, `docs/IMPLEMENTATION_PLAN.md`, `docs/ACCEPTANCE_TESTS.md`, and `MCP_INSTRUCTIONS.md` **before modifying code**.

## Mission
Complete the existing Python MCP demo into one Codex-accessible MCP server with two independent modules: (A) Excel costing/calculation and (B) metadata-driven retrieval across manually registered Excel product catalogs. Implement in milestones; run tests after each. Do not replace the working baseline blindly.

## Non-negotiable rules
- Original uploaded `.xlsm` and `.xlsx` files are read-only. Copy calculation workbooks into isolated sessions.
- Preserve original cell formulas, never use LLM arithmetic as a source of truth, never invent product prices, currency, engineering inputs or missing external references.
- `openpyxl` does not recalculate formulas. Recalculate via LibreOffice only after verifying compatibility; detect formula errors and warn about unresolved external links.
- Excel source records retain filename, sheet, row, raw values and indexed timestamp. Refresh is manual and atomic. Do not silently merge duplicates.
- Search all registered sources by default. Exact identifiers first, FTS5 next, RapidFuzz fallback; return confidence/relevance and source citations.
- Limit SQL injection risk: parameterized SQL, allowlisted filter columns, bounded result sizes. Do not expose arbitrary file-system paths to untrusted remote clients.
- AI should ask human to confirm ambiguous product matches, engineering inputs, rates and stage approvals before writing costing inputs.
- MCP stdio server must not print diagnostics to stdout; use stderr/log files.
- Build tests with synthetic records as well as provided sample files. Never claim tests passed without running them.

## Workflow
1. Inspect repository, run baseline tests, report failures.
2. Implement Milestone 2 registry; tests.
3. Implement Milestone 3 SQLite and indexing; tests.
4. Implement Milestone 4 search; tests.
5. Implement Milestone 5 MCP retrieval tools; test with MCP client.
6. Implement Milestone 6 costing integration and reviewed cell mapping; tests.
7. Document installation and Codex connection. Stop and ask when a business mapping or source data is ambiguous.

## First action
Run `python tests_ingestion.py` and `python test_engine.py` (second may need LibreOffice). Inspect the workbook and current code, then start Milestone 2 in `docs/IMPLEMENTATION_PLAN.md`.
