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

## Playwright visual workflow

Install the frontend dependencies and Chromium once, then run the browser test from the repository root:

```bash
npm ci --prefix web/frontend
cd web/frontend
npx playwright install chromium
npm run test:e2e
```

The test uses the repository's Python environment and LibreOffice. It starts a temporary workspace with its own database and calculation sessions. It verifies canvas rendering, node palette alignment, validation, two real calculations using RFQ 002 and RFQ 003, side-by-side outputs, and both downloads. Screenshots and ZIP downloads are saved under `web/frontend/test-results`. Set `PLAYWRIGHT_CHROMIUM_EXECUTABLE` to test with an existing Chromium executable, or `COSTING_PYTHON` to use another configured Python environment.

## Phase 2 extraction contract

Run `python -m pytest -q test_rfq_analysis.py` to verify local citation anchors, invalid citation rejection, independent extraction storage, template revision mapping, formula protection, and exact unit conversions. The P2-02 tests submit deterministic extraction proposals. A live Codex connection is covered in P2-03.

For the opt-in live browser test of P2-03, run `COSTING_TEST_CODEX=1 npm run test:e2e --prefix web/frontend` with authenticated local Codex and Playwright Chromium available. It uses a synthetic RFQ and verifies that the live proposal is saved before a workbook is selected, then checks the workbook mapping screen.

### AI costing review and application

Run `COSTING_TEST_LIBREOFFICE=1 python -m pytest -q test_acceptance.py -k ai_costing` to exercise saved extraction and mapping drafts with synthetic RFQ evidence. The test verifies that approval is blocked until conflicting inputs are resolved, rejects an outdated approval fingerprint, and calculates separate runs using a supplementary workbook with exact cell evidence, a named manual value, and a selected RFQ citation. It also checks a manual product price, preservation of the original workbook and output formula, and the inputs recorded in each audit ZIP.

The browser test in `web/frontend/tests/codex-analysis.spec.js` uses saved synthetic proposals to verify the full-screen review prompt and visual source nodes for a Single Value and multiple supplementary uploads.

## Phase 5 shared workbook acceptance

Run the Python suite with `COSTING_TEST_LIBREOFFICE=1`. The Comau test also requires `COSTING_COMAU_RFQ` and `COSTING_COMAU_TEMPLATE` to point to the two source workbooks. `python -m pytest -q test_acceptance.py -k 'comau or shared_checkpoint'` verifies the reference unit costs, grouping and line totals, source workbook hashes, original formulas, unresolved rows and links in the export, and reporting of an unrelated Excel error.

Run `npm run test:e2e --prefix web/frontend` for browser coverage. Legacy interaction tests reveal intentionally hidden panels in their own browser sessions. The shared costing test exercises the default workspace and uses real LibreOffice. The live Codex extraction test is opt-in with `COSTING_TEST_CODEX=1` and sends a synthetic RFQ.
