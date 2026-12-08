# Local browser workspace

Install the project's Python requirements, then run `python -m web` from the repository root and open http://127.0.0.1:8765.

The browser app loads the same catalog database as the MCP server. Both use `EXCEL_CATALOG_DB` and `EXCEL_CATALOG_DIR` when set. The app binds to loopback for local use.

## Task 02

The workspace displays the bundled template, indexed catalogs and the state of costing runs. Tested the home page, static assets and workspace API.

## Task 03

Use **Workspace files** to upload templates, cost centers, supplementary workbooks, RFQs and process instructions. The selected category determines the formats accepted. Costing templates and supplementary calculation workbooks accept XLSX and XLSM. Catalogs and structured RFQs also accept XLS, XLSB, XLTX, XLTM and ODS. RFQ storage also accepts PDF, DOCX, CSV, TXT and Markdown. Instructions accept PDF, DOCX, TXT and Markdown. RFQ extraction is a later task.

Upload with **New file** to create a separate file entry. Select a prior file in **Version** to add a new version of that file. The dashboard lists the older versions and uses the latest uploaded template for display. Uploads leave existing catalog indexes as they are until explicitly registered or refreshed.

## Task 04

1. In **Registered catalogs**, choose the bundled electrical workbook or an uploaded catalog.
2. Select **Preview workbook**. Review the worksheets and their suggested headers. Expand the row preview to see the first 20 rows and column numbers. Select each worksheet you want to index and enter its header row and one-based column numbers.
3. Choose a source ID and select **Register and index**. This updates the same database available to Codex.
4. In **Product search**, enter a product name or model. Use **Filters** to narrow results. Results include the source filename, sheet and Excel row. Missing prices and currencies are shown explicitly.
5. To update a catalog, upload a new version and select it in **Refresh a catalog**. A successful refresh switches the index to the new upload. If validation fails, the previous version remains searchable.

Run the browser API and MCP tests with:

```bash
python -m pytest -q tests_ingestion.py test_registry.py test_indexer.py test_search.py test_mcp_stdio.py test_engine.py test_web.py
```

The smoke test also exercised uploads, preview, registration and search in local Chromium. This dashboard handles file and catalog workflows. RFQ extraction, costing approvals, and generation of an audited result are later tasks.

## Task 05 · Template mapping review

In **Template mapping**, select a template version and click **Load draft**. The bundled template starts with two candidate input cells and two output landmarks. An uploaded copy with identical content starts with the same candidates. Other templates start with an empty draft. Select an uploaded process-instructions version to associate it with the draft. Enter the mappings from that document, including the sheet, cell, role, and unit. Use `rfq_field`, `price_source`, and `approval_rule` to record how each field is supplied and reviewed.

**Save draft version** validates the addresses and rejects formula cells mapped as inputs or rates. Draft versions are tied to the template content hash and retain the selected instructions version. Saving a draft leaves its status as draft. Workbook-owner review against the instructions and a representative completed RFQ is still required.

## Task 06 · Supplementary sheets and external links

Select a template in **Template mapping**, then click **Inspect dependencies**. The panel lists the workbook tabs, direct cross-sheet references, and detected external formulas separately. For a direct external reference, the panel shows the expected workbook filename, worksheet and cell.

Upload a source file as **Supplementary workbook** and select its exact version, or enter an owner-approved numeric override with its unit. **Save resolution** checks that the chosen source version has a cached value at the referenced cell. Choose **Unresolved** to clear a saved mapping. Formulas with more complex external references require individual review.

For the bundled conveyor demo, the external ratio is `Calculation sheet!E39`, which references `Technical Sheet_VS_02.xlsx`, sheet `8. Technical comparison`, cell `L120`. The owner previously approved the cached demo value `2.5151312086203665` as dimensionless. Enter it explicitly to record it. The mapping stays tied to the selected template version. Saving preserves the workbook formula and records the resolution for the later calculation workflow.

## Task 07 · RFQ review

Select the costing template, then choose an uploaded spreadsheet in **RFQ review** and click **Extract RFQ fields**. Use an RFQ table with `Field` and `Value` headers in the first 20 rows and a `Unit` column for dimensioned values. The app uses the latest saved mapping for the chosen template, or starter fields for the bundled template and its identical copies. Match the RFQ labels to `rfq_field` in the mapping, or to the mapping label if `rfq_field` is blank.

The review shows each value, its source cell, and the proposed template destination. Missing values, conflicting entries, and unit mismatches remain flagged. No unit conversions are performed. Unmapped rows, including the demo's requested catalog model, appear under **Other RFQ fields**. PDF, Word, and free-form RFQ extraction are outside this demo. Extraction leaves both workbooks read-only.

## Task 08 · Catalog price review

After RFQ extraction, open **Catalog price review** and select **Find catalog prices**. The demo's requested model is filled in when the RFQ has a single value. Select an exact source row to review and click **Approve selected price**. The app shows duplicate catalog entries separately and requires a source price, currency, and unit.

With the two demo cost centers indexed, `DEMO-SEN-20` shows INR 1,250 and INR 1,490 per item, each cited to its own Excel row. `DEMO-SEN-30` has an unavailable price and cannot be approved. An approval records the RFQ and mapping context, product row, raw and normalized price, unit, currency, timestamp, and catalog checksum. A superseded product row requires a fresh search and review. The approval history retains the previous snapshot. These approvals are available to the later costing workflow.

## Task 09 · Calculate review

After extracting the RFQ and reviewing the catalog prices, click **Review calculation**. The panel combines RFQ inputs, catalog rate destinations, and external dependency resolutions. Any missing or conflicting RFQ input, unresolved link, stale source version, or unassigned rate appears under **Decisions needed**. For a mapped catalog rate, select the recorded approval and click **Update price selections**.

**Approve calculation inputs** saves the reviewed snapshot and returns a run ID for the calculation stage. The snapshot pins the RFQ, template, mapping, catalog row and version, and dependency resolutions. A later change to the underlying review requires a new approval. The demo RFQ requests a catalog model and will show a rate-mapping decision until the workbook owner supplies the writable destination and unit. The calculation and workbook export are separate tasks.

## Task 10 · Run the approved calculation

After **Approve calculation inputs** gives you a run ID, choose **Run LibreOffice calculation**. The screen shows workbook preparation, recalculation, validation, and then the mapped outputs or error cells. Install LibreOffice on the machine running the app. A failed attempt can be retried from the run's Calculate controls.

The app rechecks the approved snapshot, writes the reviewed inputs and rates into an isolated working copy, and binds approved external references to local workbook snapshots. It verifies that LibreOffice returns the approved external values and that the mapped outputs have values. The source files stay read-only. The supplied demo still requires an approved catalog rate destination before it can start a real costing run. Workbook and audit downloads are part of Task 11.

## Task 11 · Review and download a run

Open **Run history** to see approved, in-progress, failed, and completed runs. Expand an entry to view its status, mapped outputs, or Excel errors. After a successful calculation, the same downloads are available from the calculation panel and run history.

- **Download Excel** returns the validated calculated workbook with cached results.
- **Download audit JSON** records the approved RFQ inputs, template mapping, price sources, dependency resolutions, calculation results, timestamps, and workbook checksum.
- **Download complete ZIP** includes both files and any approved supplementary workbook snapshots. Extract the ZIP before opening Excel and keep the workbook beside the `approved-sources` folder so it can refresh linked values.

Downloads are available after successful validation. The full owner-reviewed demo and comparison with a human-completed costing workbook are Task 12.

## Task 12 · Acceptance review

The automated acceptance test creates a disposable Excel template and RFQ, registers two differently structured catalogs, and approves one exact price. LibreOffice calculates the workbook, then the test checks the saved results, portable ZIP, source citations, checksums, and formula preservation. The synthetic test expects INR 7,450 from two units at INR 1,490 with a test multiplier of 2.5. These values exercise the workflow.

```bash
COSTING_TEST_LIBREOFFICE=1 .venv/bin/python -m pytest -q test_acceptance.py
```

For the owner review, upload your real process instructions, an RFQ, and the matching human-completed workbook. Confirm the template mapping, including the rate destination and unit. Run the same scenario through **RFQ review → Catalog price review → Calculate → Run history**. Compare the exported totals and source rows against the human-completed workbook.

## Read-only spreadsheet compatibility

Catalog preview, registration, refresh and structured RFQ extraction support XLSX, XLSM, XLS, XLSB, XLTX, XLTM and ODS. Worksheet names and original row and column coordinates are retained. Formatting is outside data extraction. Formula cells are read from available cached values. Macro execution and formula recalculation for these ingestion formats are outside this workflow. The separate calculation path accepts XLSX and XLSM.

Install updated dependencies and restart the browser app and Codex after changing the reader.

## Delete an upload

In **Workspace files**, click **Delete** at the right of a file row and confirm. The selected version disappears from the file list and pickers. If an earlier version remains, it becomes the latest available upload. The app retains archived bytes and completed run records for traceability. Deleting an upload leaves any registered catalog index searchable. To change its contents, refresh the source explicitly.

## Edit and save RFQ fields

In **RFQ review**, select an XLSX or XLSM file, click **Extract RFQ fields**, and open **Edit RFQ fields**. Edit the field name, value, or unit in place. Fill a missing mapped field or select **Add field** to add another row. **Apply and save RFQ changes** creates a new version of the Excel file and re-extracts it for review. **Download this RFQ version** returns the selected workbook. Use the new version for price and calculation approval.

Formula cells are protected. If the edited RFQ contains formula-derived values, recalculate that RFQ in Excel and save it before relying on refreshed formula outputs. Legacy and binary spreadsheet formats are readable. Upload an XLSX copy when an RFQ in one of those formats needs editing.
