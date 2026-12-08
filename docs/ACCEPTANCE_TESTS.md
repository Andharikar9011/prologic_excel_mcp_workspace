# Acceptance criteria and tests

## Baseline
- Ingestion reads sample electrical workbook: 8 sheets and 404 records (verify against actual source).
- Formula inspection finds `Calculation sheet!E57`; source XLSM remains byte-identical after session.

## Registry and ingestion
- Register source with category/description and sheet mapping; list/describe show it.
- Register a second differently structured Excel catalog using metadata mapping.
- Re-register same ID fails gracefully; refresh updates records without duplicates from the old version.
- Malformed refresh leaves last good catalog searchable.
- Empty/invalid prices are null, not zero; raw text preserved.

## Retrieval
- Exact model matches rank ahead of fuzzy matches.
- Typo query can find an intended product where plausible.
- Manufacturer/category/price/currency filters combine correctly.
- Same product in two files yields two results with distinct source provenance.
- Search with no results returns an empty list and explanation, not invented products.
- Pagination is bounded; response time benchmark on a generated larger dataset.

## MCP
- Codex can list tools and invoke `search_products` on local server.
- Existing Excel calculation tools still appear.
- MCP stdout contains protocol only; diagnostics go to stderr.

## Costing
- No formula cell overwritten; no original file mutated.
- Ambiguous catalog matches require human choice.
- Missing rates and `Calculation sheet!E39` external dependency are flagged.
- Final report includes calculation inputs, selected source records, output cells, warnings and exported file path.
- Two calculation sessions do not overwrite each other.

## Commands
```bash
python tests_ingestion.py
python test_engine.py
python -m pytest -q tests_ingestion.py test_registry.py test_indexer.py test_search.py test_mcp_stdio.py test_engine.py
```

Codex should add `pytest` tests as it implements new modules. `test_engine.py` may require LibreOffice.

## Automated browser-workspace acceptance

`COSTING_TEST_LIBREOFFICE=1 python -m pytest -q test_acceptance.py` runs the synthetic RFQ-to-download flow with a real LibreOffice installation. This exercises the web API used by the browser and verifies the exported totals, formulas, and audit evidence against a fixed reference. Workbook-owner acceptance uses the actual approved mapping and a human-completed costing workbook.
