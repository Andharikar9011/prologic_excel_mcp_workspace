# Copy/paste prompts for Codex

## Prompt 1 — Implement the entire project incrementally
Read AGENTS.md and every file in docs/, then inspect the existing Python code and sample workbooks. Implement milestones M2 through M7 sequentially. After each milestone run tests and fix failures. Preserve the current costing tools. Do not guess engineering input mappings or product prices. If a business decision is necessary, explain it and ask me. Make the MCP server usable directly from Codex via stdio and update README and configuration examples. Start by reporting baseline test results.

## Prompt 2 — Register and search electrical catalog
Use the MCP tools to register `data/sources/Electrical_Cost_Centre_R2.xlsx` with appropriate sheet metadata. Search all sources for inductive sensors, show model, make, price, currency, source sheet and Excel row. Do not infer a missing price.

## Prompt 3 — Test costing with catalog lookup
Load `workbooks/input/slat_conveyor_source.xlsm` into a session. Inspect formula dependencies and approved input mapping. Ask me for missing conveyor specifications and prices. Search the product catalog when relevant, but show matches and ask me to approve an exact source record before using its price. Recalculate the working copy and report unresolved external links and final output cells.

## Prompt 4 — Add a second catalog
Create a small synthetic test workbook with different headers and a duplicate product. Register it with metadata. Confirm combined search returns both records, then refresh it and ensure the index updates atomically.
