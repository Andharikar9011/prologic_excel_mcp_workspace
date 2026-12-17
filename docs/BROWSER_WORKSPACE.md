# Local browser workspace

Install the project's Python requirements, then run `python -m web` from the repository root and open http://127.0.0.1:8765.

The browser app loads the same catalog database as the MCP server. Both use `EXCEL_CATALOG_DB` and `EXCEL_CATALOG_DIR` when set. The app binds to loopback for local use.


## Workspace layout

Start in **Workflow Designer**. Upload the supporting sheets, connect the nodes, and choose **Save reusable workflow** to keep the design in the local **Workflow library** before attaching an RFQ. To run the saved design directly, open it, pick an RFQ on its RFQ node, and click **Finalize Workflow**. Use **Run with Codex** or **Run workflow** to open the corresponding review section below the designer.

The bar below Workflow Designer shows **Upload RFQ**, **Review values**, **Approve and calculate**, and **Download workbook**. Select an available step to jump to its controls on the same page.

1. Choose **Upload RFQ** or select a file already in the workspace. Select **Read RFQ with Codex**, choose the product and costing workbook, and propose the workbook mapping. For a structured Excel RFQ, open **Spreadsheet RFQ** to upload the file and read its rows.
2. Open **Review values**. Use **Find a value** and **Needs attention** to narrow the list. Click an editable number in the table to change it, then select a source unit or enter another unit. Use the row’s source options when you need cited RFQ data, a catalog price, or a supplementary workbook. Expand **Workbook mapping and formulas** for mapping versions and additional destinations.
3. Approve the reviewed inputs and select **Calculate workbook**. Respond to any required process step on the same page.
4. Open **Download workbook** for the latest successful workbook and audit, or for the RFQ ZIP once at least one product is complete and the job is idle. Multi-product runs also keep individual download links on the product cards.

Expand **Advanced setup** for template mapping, supplementary dependencies, workspace files, catalog tools, run history, and comparison. The **Maintenance** link in the header opens that section.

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

## Visual Workflow Builder

The main canvas uses React Flow. Drop a spreadsheet on the canvas or use **Browse Files** with the correct category. Each upload becomes a circular node. The palette groups the same five upload types as **Workspace files** separately from the processing steps. Double-click a node to select its file version, view sheet names, or open the existing workbook or catalog mapping controls. Drag a handle to connect compatible nodes. The right palette can add processing nodes, and **Arrange nodes** lays them out in execution order.

**Validate workflow** checks types, connections, and current file selections. **Finalize Workflow** saves the graph and its validated plan to the **Workflow library**. **Run workflow** opens the RFQ and approval review. Workflow status and completed downloads appear in **Run & monitor**. Workbook calculation still requires explicit approval, verified inputs, and LibreOffice.

A single graph can use one RFQ, one costing template, optional process instructions, multiple indexed catalogs, and multiple supplementary files. Connect process instructions to **Template Analyzer** and select that same uploaded version in **Template mapping**. A dropped catalog must be indexed through **Catalogs** before it can supply a price. Connect each indexed catalog to **Catalog Lookup**. Supplementary file links must also be mapped to their worksheet and cell in the template dependencies. The analyzer uses the saved structured RFQ mapping. Node notes are saved with the graph.

### Two-RFQ demo

1. Upload `DEMO_RFQ-002_Conveyor_and_Motor.xlsx` and `DEMO_RFQ-003_Conveyor_and_Motor.xlsx`. Use the bundled conveyor template.
2. Expand **Template mapping and dependency setup**. Select **Load RFQ 002–003 demo mapping**, review the six input and three output cells, and save. Under dependencies, save the previously approved dimensionless demo value `2.5151312086203665` for `Calculation sheet!E39`.
3. Double-click **RFQ** and select RFQ 002. Finalize the graph, run the workflow, review and approve the inputs, then run LibreOffice. The demo retains the workbook's stored rates.
4. Return to the canvas, select RFQ 003 on the same node, and repeat. **Compare completed runs** shows the changed inputs and outputs and includes downloads for both runs.

The local app serves the built frontend assets directly. After editing the React source, rebuild with:

```sh
npm ci --prefix web/frontend
npm run build --prefix web/frontend
```

### Collapse sections

Use the chevron at the right of a section heading to collapse it to one line or expand it again. Supporting workspace panels start collapsed. Sidebar links open their target panel, and starting a workflow opens RFQ review so the approval controls are visible. You can collapse the builder canvas, uploads, node palette, workflow actions, and run monitor separately.

## Phase 2 · Analyze an RFQ with Codex

Restart the local browser app after setup. Codex uses the local CLI sign-in. The app checks for `codex` on PATH and on Linux also checks the installed VS Code Codex extension. Set `EXCEL_CODEX_BIN` to a specific executable if needed. Searchable PDF extraction requires `pdftotext` (Poppler).

1. Upload an RFQ under **Workspace files** and expand **AI RFQ analysis**. Select it and click **Extract with Codex**. You can do this before uploading any costing workbook.
2. Upload a costing workbook. Choose a quote item and template in the AI panel, then select **Propose workbook mapping**. The panel shows proposed destinations, exact conversions, and requirements without a mapping.
3. On a finalized workflow, **Run with Codex** opens the same AI panel and uses the graph's RFQ and template selections. If the extraction returns one item, it also proposes its workbook mapping. For multiple items, choose which one to map.
4. The existing **Run workflow** option still uses the structured Excel path.

The Codex calls receive RFQ excerpts or workbook labels and candidate addresses. The local app checks citations and saves both proposals. Review and approval of these drafts in a costing run are handled in P2-04.

### Approve an AI costing run

1. Finalize a workflow with the RFQ and costing template, then click **Run with Codex**. If the RFQ contains several quote items, choose one before proposing a mapping. You can also start from **AI RFQ analysis** with files from the workspace.
2. In **Template mapping**, save the workbook's output cells and any rate cells that need a catalog or manually supplied price. In the AI draft, use **Edit destination** to correct a proposed cell or **Map to a workbook cell** to map an unmatched requirement. Give the worksheet, destination, and workbook label and unit evidence. Save the edits before reviewing values.
3. Click **Review costing inputs**. The first unresolved value opens in a dialog over the costing review. Choose a cited RFQ value, enter a named **Single Value**, or upload one or more supplementary `.xlsx` or `.xlsm` workbooks. For a supplementary value, select the workbook and exact numeric cell and confirm its unit. Search by row label or cell address within the first 500 rows and 30 columns of each sheet.
4. For a missing rate, pick an exact price row from the connected indexed catalogs, use a cited supplementary price, or enter the price and currency. Approve the resulting values and acknowledge any remaining unmapped requirements.
5. Click **Approve AI costing inputs**, then **Run LibreOffice calculation**. Download the workbook or the audit ZIP. The ZIP records the reviewed destinations, converted values, citations, manual entries, and supplementary file versions.

Supplementary workbook and Single Value nodes added during review belong to that run. You can see them on the canvas and in **Run & monitor**. Approval saves their evidence in the run record. The reusable workflow retains its finalized base graph.

### If Codex returns an invalid RFQ proposal

The workspace retries once with details from the validator. If the retry fails, the error identifies the analysis stage and affected schema fields. Word RFQs supply selectable document text and table rows. For requirements shown only in an embedded drawing or image, include the relevant text in the RFQ or provide a searchable document with those specifications.

### Sign in to Codex from the workspace

On the computer running the workspace, expand **Codex sign-in** under **Analyze RFQ** and click **Sign in with ChatGPT**. Codex opens its official sign-in page in your browser. Complete sign-in there and return to the costing workspace. The panel updates automatically and you can start **Run with Codex** once signed in.

If Codex proposes a destination unit the workbook cannot verify, confirm the actual workbook unit in the same review dialog. You can confirm the unit and enter or select the source value together. The approved run records the confirmation separately from the source unit.

### Review multiple products from one RFQ

Under **Analyze RFQ**, extract the RFQ and choose **Open job for this RFQ**. Use **Open saved job** to return to a saved extraction and its product assignments. For each quote item, select a saved workflow and click **Save assignment**. The selected workflow determines the costing workbook. To create a missing workflow, open the designer, save the workflow, and click **Refresh workflow list** in the job.

Click **Propose workbook mapping** for an assigned product and review its inputs inline. Use **Product** to switch products and **Inputs to show** to focus on unresolved or unmapped requirements. Expand an input row to enter a value and its source unit, confirm an unverified destination unit, choose cited evidence, or select a price or supplementary value. The review also offers inline controls for external links and missing workbook outputs. External choices made in this review belong to the individual product.

Saved assignments live in the workspace database. Applied review edits can be reopened in the same browser tab during its session. Select the products marked **Ready for approval**, then click **Review selected products**. Check the values, units, prices, and external links in the approval summary. Click **Approve and calculate selected products** to start LibreOffice.

Each product shows its own progress and download links. If a calculation fails, use **Retry this product**. If its approved sources changed, refresh the product review and approve the updated inputs. **Download RFQ ZIP** is available as soon as one product completes. It includes completed workbooks, their audits, and a summary identifying products still pending.

### Calculate an input from RFQ requirements

Expand a requirement by its name to map it directly. To combine RFQ quantities, choose **Add formula mapping**. Pick a variable and click **Insert variable**, or type the name in square brackets. For example, `([Number of stations] * [Pitch])` computes a length when the selected pitch is a length per station. Choose a cited number if a variable has competing values. Confirm the source unit for any selected value whose RFQ citation omits it.

Select the destination **Workbook** and **Worksheet**, then choose the row and column for the input cell and its workbook label. You can also select a unit-evidence cell and enter the workbook unit. The row and column lists follow the selected worksheet's populated bounds. Large sheets use range dropdowns to keep the lists manageable.

Use **+ Add destination** to apply the expression to more cells. In a multi-product RFQ job, propose a mapping for each product first. The workbook dropdown then includes the other mapped products in that job. Select the intended product and workbook for each destination. **Save formula mapping** validates all destinations together and shows the result in each workbook's units. Use the **Function** picker for `add`, `subtract`, `multiply`, `divide`, `square`, `sqrt`, `cube`, `cbrt`, and `factorial`. Arithmetic operators and parentheses also work. The **Constant** picker includes π, τ, Euler’s number, the golden ratio, standard gravity, and the speed of light. Use **Custom or material constants → Add Young’s modulus** to enter the verified value for the chosen material in your specified unit.

Review the result before approval. The run writes the approved numeric result and records the expression, variable values, constants, units, and citations in the audit.

### Approve a workflow’s process instructions

Upload the instructions as **Process instructions** in **Workflow Designer**, attach the file to the analyzer, and save the workflow. Open **Process instructions and approved steps** below the designer. Use **Propose process steps** or **Add step**, then review the order, instructions, cited evidence, and any cell references or decisions. Select **Approve and save process plan** to keep the reviewed version with the workflow.

The saved workflow reopens with the approved plan and the attached file version. The approved steps appear before workbook generation and are included in the run audit.

When a decision depends on an intermediate result, place the step that reads and confirms that result before the step that writes the chosen input.

### Review values already in the workbook

Open **Review workbook values** in the costing review. This list shows the inputs used by workbook formulas, with their sheet, cell, and current value. Use the search and filters to find a specific address or show blank cells. Formula cells are protected and skipped as editable inputs, including when another formula references them.

Choose **Keep workbook value**, enter a replacement, or select **Keep remaining workbook values** after reviewing the list. Enter a planned blank input here or supply it when the run reaches that step. The costing audit records the workbook value decisions and the calculation applies replacements to the workbook copy. References whose destinations can only be determined during calculation appear under **Formula references to check manually**.

### Continue a paused costing run

Start the calculation after approving the costing inputs. The run applies each step’s approved values and calculates the formula cells the step reads. When it pauses, follow the displayed instruction and enter the requested values in the workbook’s units. Select **Save and resume**. If the step requires a decision, review the displayed cell values, confirm the decision, and select **Save and resume** again. Instructions that have no workbook cells or explicit decision are presented for manual confirmation.

After reloading the page, choose **Maintenance → Run history**, expand the paused run, and select **Open paused process step**. In a multi-product job, open the saved job and continue on the paused product’s card. Each product runs through its own approved steps.

When you resume, the run reapplies the recorded changes to a fresh copy of the approved template. Once final validation passes, download the workbook and audit. The audit includes the completed steps, cell values read or written, and decision notes. Catalog prices still use their separate price approval.

### Cost several products in one workbook

Open **Analyze RFQ → Cost multiple products in one workbook**. Upload the Excel tool list and costing workbook. Select the tool list worksheet from the **RFQ sheet** dropdown. The workspace suggests the populated item range and detects description, quantity, unit, dimension columns, and section rows where the layout identifies them. Check the summary, use **Edit import settings** if you need to change a suggestion, then select **Import RFQ lines**. You can reopen the saved job later.

In **Manual review and calculator setup**, select **Load workbook calculators**. Add a calculator for each reviewed set of input cells and its unit-cost output. Enter the workbook units. Use **Add combined product** when a line needs multiple components and specify the count of each component per unit. For repeat jobs, select **Keep workbook value when RFQ is silent** beside any reviewed standard input or rate. For a standardized combined product, select **Use these counts when RFQ is silent**. Save the reviewed mappings.

Select **Fill RFQ values with Codex**. Codex fills the review with source-backed input values and eligible saved standards. Open any row to check its values, change a customer-specific exception, or answer an unresolved question. **Review costing questions** also opens the manual review. Use **Keep** for a verified existing workbook value. After completing one row, open it and click **Fill answers in matching rows** to copy its saved mapping and input answers to rows with the same description and structured dimensions. Each row keeps its own quantity and any answers you already entered. Use **Change answer** on an individual row to override a copied answer. Review the filled rows and select **Approve and calculate ready rows** once. The software writes the approved inputs to isolated workbook copies for calculation.

Download the shared workbook. **Finalized Calculations** shows the reviewed inputs and outputs. **Costing Summary** links each priced line to its unit cost and multiplies it by quantity. Subtotals cover calculated rows only and stay separate by cost unit. Unresolved and blocked rows retain their reasons so you can review and retry them. **Costing Audit** includes the review revision and workbook warnings.

### Suggest a calculator for an uploaded workbook

Select the RFQ sheet and costing workbook, then click **Suggest calculator mappings**. The workspace imports the selected RFQ rows if needed and asks Codex to match their descriptions to candidate workbook cost formulas and input cells. It can suggest a single input or several inputs, including inputs referenced from a different worksheet. The editor shows nearby labels and the current workbook value. Confirm missing units, correct any suggestions, and click **Save reviewed calculators**. If a unit is missing, the editor opens the applicable calculator and focuses that field. Discovery leaves internal workbook rates in place. Remove an unnecessary mapped cell if the input should simply stay at its existing workbook value. Existing saved calculators are kept, and combined product counts still need a reviewed recipe.

On a workbook without reviewed calculators, **Fill RFQ values with Codex** opens the suggested mapping review first. After saving, use it again to prepare the RFQ values. The scan sends candidate labels and formulas to Codex, plus RFQ item descriptions. Workbook input values are shown locally. Calculation starts after approval.

Discovery groups repeated RFQ descriptions by product and sends only the selected costing worksheet's candidate outputs and relevant inputs, including linked cells from other worksheets. For unclear matches, open the product card, select a costing sheet and optionally an output, then click **Scan this product**. You can also leave the product unresolved. A failed or timed-out scan keeps the other drafts available for review and saving.
