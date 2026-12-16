# Phase 5 — Multiple products in one costing workbook

Plan only. No Phase 5 implementation has started. The operator will upload one RFQ or tool list and one costing workbook that contains calculators for several product types. The software will review the required assumptions, calculate each supported configuration in an isolated copy, and export one workbook with a new summary sheet. The uploaded workbook remains unchanged.

| Task | Deliverable | Completion check |
| --- | --- | --- |
| P5-01 | Define a representative RFQ, workbook mapping, and output contract | Complete: example and runtime review rules specified |
| P5-02 | Preserve RFQ line items and group identical configurations | Rows remain individually traceable; only matching approved inputs share a unit calculation |
| P5-03 | Register multiple calculators in one workbook version | Backend complete. Versioned mappings, formula protection, and component counts verified by API tests |
| P5-04 | Generate and save the costing questionnaire | Backend review API verified. Browser and calculation integration follow in P5-07 and P5-05 |
| P5-05 | Review retained workbook values and calculate configurations | Shared runner verified with LibreOffice. Shared process-step execution remains open |
| P5-06 | Validate results and assemble one completed workbook | Export API implemented and tested with saved synthetic calculation results |
| P5-07 | Connect the single-page UI and MCP workflow | Browser and MCP connected. Synthetic browser run passed with LibreOffice |
| P5-08 | Run regression and acceptance tests; update user documentation | Comau partial workbook accepted, Python and browser regressions passed |

## P5-01 · Agree on the example and output

- Use the Comau tool list and mechanical costing workbook as the first acceptance example. Record the exact uploaded workbook versions and source rows.
- Identify which rows have a supported calculator, which are combined products, and which must stay unresolved. Do not infer a product mapping from a similar name alone.
- Define the summary columns: source file and row, RFQ description, configuration, quantity, component unit costs, total unit cost, extended cost, calculation status, and evidence. Decide where subtotals and exclusions appear.
- Confirm that source workbook rates and options are proposed as **Keep existing value**, with the actual cell value shown and a chance to change it. A missing or ambiguous rate requires an answer.
- Confirm component counts for combined rows through the questionnaire. The reviewed turn-table example uses one PRB per turn table; VDL/PRB and transfer-car/PRB counts remain questions until answered.
- Resolve which workbook input represents the VDL stroke before claiming a dimension-adjusted VDL cost. A cached or unchanged elevator total must not be presented as recalculated for that stroke.

**Accept when** the representative row list, questionnaire rules, Codex instruction contract, and summary layout are specified. Workbook-specific answers are collected from the operator when a job runs.

### P5-01 working specification · 16 December 2026

The acceptance inputs are `Tool List_Comau (1).xlsx` (SHA-256 `2c9254d67ad85fa865f1e18ccd6c8f3ae1fbd1f2d117343b364083b75a94abfe`) and `Q-2025-099_PRB_TT_VDL_Mechanical costing_Rev_3_Dec_01_25.xlsx` (SHA-256 `c4301b5e282121c1c5f3669bb15536efeeed7dedbef6afadb29a6a7dd31f13ac`). The first file's `Tool_List` sheet is the RFQ source. Rows 5, 13, 21, 26, 33, 39, 45, and 50 are section headings with no quantity; they remain visible as context and do not enter totals.

| Source rows | RFQ item and quantity | Proposed calculator components | Review state |
| --- | --- | --- | --- |
| 7, 9, 10, 15, 19, 23, 28, 29, 31, 35, 37, 40, 42, 47, 52 | Plain PRB, quantities retained per row | `PRB`; length varies from 1.2 to 5.2 m, width is 1.3 m | Verify PRB input units and selected output |
| 8, 18, 24, 30, 43 | Turn table 90° or 180° plus 5.2 m PRB; total quantity 9 | `TT cost` plus `PRB` | One PRB per unit was used in the reviewed example; ask operator to confirm for this job |
| 11, 14, 36, 41 | Transfer car with 4.5, 5.5, 6.4, or 13.5 m stroke plus 5.2 m PRB; total quantity 5 | `TC cost` plus `PRB` | Confirm stroke input meaning and PRB count per unit |
| 6, 16, 22, 27, 34, 46, 51 | VDL with 5.5 m vertical stroke plus 5.2 m PRB; total quantity 12 | Proposed `Elevator` plus `PRB` | Confirm VDL equivalence, stroke mapping, output scope, and PRB count |
| 48, 53 | Continuous slat conveyor; quantity 1 each | Requires a reviewed slat calculator mapping and process instructions | Do not reuse PRB mapping |
| 12, 17, 20, 25, 32, 38, 44, 49, 54, 55 | Safety fence/stairs, tele fork, PRB idler, and overhead structure | No approved calculator mapping yet | Show unresolved, with quantity and reason; do not price as zero |

These groups describe candidate calculations, not approved engineering mappings. The workbook also contains `PRB_without drive`, `PRB-Roller`, `Structure`, and other sheets, but sheet names alone do not establish which RFQ rows they price. The older `Tool List` and `Offer Summary` inside the costing workbook must not be treated as the new RFQ's row alignment.

Candidate cells observed in the source workbook are `PRB!D5` (length), `PRB!D6` (width), `PRB!E16` (unit result); `TT cost!D5` (existing radius), `TT cost!D6` (angle), `TT cost!E16` (unit result); `TC cost!D5` (formula linked to `Equipment selection!D18`), `TC cost!D6` (existing width), `TC cost!E14` (unit result); and `Elevator!I63` (sum of `I5:I61`). `Elevator!I62` holds a separate 250,000 value outside that sum. The questionnaire must ask whether that value belongs in the VDL unit cost. `Elevator!D9` is a formula and must not be overwritten or assumed to represent the 5.5 m stroke.

Proposed questionnaire, generated only when a row depends on the answer:

1. **Product match:** Does this RFQ name use the selected workbook calculator? Show source text and candidate sheet. Ask specifically whether VDL means the workbook's Belt Elevator.
2. **Combined components:** How many PRBs are included with each turn table, transfer car, or VDL? Offer one as a reviewed example for turn tables only, with explicit confirmation. Permit an override for a particular row.
3. **Dimensions:** Which writable workbook input represents each RFQ dimension, especially transfer-car stroke and VDL vertical stroke? Show current workbook value and unit. Reject formula cells as destinations.
4. **Existing options and rates:** Keep each current workbook value or change it? Show value, cell, unit, and affected configurations. Require an answer for blanks or ambiguous values.
5. **Cost scope:** Is `Elevator!I62` included in the VDL unit result, excluded, or separately quoted? Do not assume inclusion based on its label.
6. **Unsupported rows:** Leave unresolved, or assign a verified calculator and inputs. Preserve the original line even if unresolved.

Proposed output sheet is **Costing Summary**. Each source row will show section, source sheet/row, original description, quantity, dimensions and units, calculator version, component names and counts, component unit costs, combined unit cost, extended cost, status, and a link or ID for its calculation record. Calculated subtotals must state which rows they include. Section headings and unresolved rows stay visible; they are excluded from calculated subtotals and never silently treated as zero. Store monetary values at source precision during calculation; the displayed rounding and currency must be confirmed from the workbook before finalizing the output contract.

Questions to present to the operator during each relevant job:

- Confirm the candidate product-to-calculator matches, especially VDL, both slat conveyor rows, and any other rows with a calculator hidden elsewhere in the workbook.
- Confirm PRB count per combined unit for turn table, transfer car, and VDL, and whether it can vary by row.
- Confirm the correct writable input for transfer-car and VDL stroke, and whether `Elevator!I62` belongs in the VDL price.
- Confirm how to handle currency, rounding, and sections in the final summary. Existing workbook rates and options will be shown as proposed retained values, with changes requiring an explicit review decision.

### Questionnaire answers and Codex instructions

The software owns the questionnaire. It builds questions from RFQ line evidence, inspected workbook cells and formulas, saved calculator mappings, and process instructions. Each question shows the affected rows, available evidence, current workbook values, units, and the effect of the answer. The operator can answer for a group and override a row. Answers are saved with the RFQ job and workbook version; a changed answer invalidates affected approvals and calculation results.

After review, the software creates a **job-specific instruction list** and includes it in the Codex prompt. Each instruction records an answer ID and source, affected RFQ rows, approved product/component mapping, workbook version, target input cells and units, retained or changed workbook values, component counts, process steps, expected output cells, and unresolved questions. The prompt tells Codex to use only cited RFQ evidence and approved answers, ask the operator about unresolved items, and explain the proposed actions. It must not direct Codex to invent missing engineering inputs, prices, or formulas.

The instruction list is also a structured execution plan, not merely prompt text. The backend validates approved answers and workbook versions before applying any input, recalculates with LibreOffice, and reads the mapped outputs. Codex may propose mappings or questions, but its prose and arithmetic are not the calculation authority. The completed workbook and audit retain the exact instruction-list version used for each result.

The P5-01 business questions above are **examples of questions the software must ask at runtime**, not prerequisites for writing Phase 5 code. An unanswered question blocks only the dependent product rows; other approved rows may proceed and appear in the same partial summary.

## P5-02 · Keep every RFQ line item

- Store description, quantity, dimensions, unit, source sheet and row, and extraction evidence for every line.
- Normalize configuration values only with approved unit conversions. Group rows when all calculator inputs and retained options are identical. Keep distinct row identities and quantities in the output.
- Show unsupported and incomplete rows with a reason. Do not assign zero cost or silently omit them from the summary.

**Accept when** repeated 5.2 m PRB rows share one unit calculation but each source row and extended amount remains visible.

The RFQ job API accepts a worksheet, row range, description and quantity columns, optional unit and dimension columns, and explicit section-heading rows at `POST /api/rfq-jobs/{job_id}/lines`. Reopening the job returns the saved import under `line_import`, including workbook identity, original row numbers and cell evidence. Dimensions embedded in descriptions remain visible in the original text for mapping and review. Incomplete rows remain unresolved with a reason.

The grouping code takes the complete approved configuration for each source row. It groups identical configurations and retains the original lines and quantities. On the Comau source, a read-only check preserved 51 rows and grouped eight 5.2 m PRB lines totaling 132 units using supplied test approvals. Calculator mapping, collecting approvals, executing each group and displaying extended amounts in the exported summary are subsequent Phase 5 tasks.


## P5-03 · Map calculators within a workbook

- Save a versioned mapping from a product type or component to its workbook sheet, writable input cells, units, unit-cost output cell, required options, and process instructions.
- Represent a combined item as an approved component expression with explicit counts, such as one turn table plus one PRB per unit. Prevent implicit component counts.
- Validate sheet names and cells against the uploaded workbook, protect formula cells, and require review when the workbook version changes.
- Keep different mappings for different workbook versions. Reuse the existing single-product mapping where applicable.

**Accept when** PRB, turn table, transfer car, and elevator mappings can be saved for the same workbook without changing the original formulas.

The mapping API is available at `/api/templates/{template_id}/calculators`. GET returns the latest set for that workbook or an empty version 0. Pass `?version=N` to retrieve an earlier set. To save, POST the workbook ID and checksum, current `base_version`, explicit `reviewed: true`, calculators, and optional product recipes. Each calculator specifies its input and rate cells, units, exactly one unit-cost output, and optional process instructions upload. Each recipe specifies a positive integer component count for each named calculator. The server checks references, rejects formula destinations, and requires common output units for combined components.

Use `use_saved_fields: true` to copy the latest saved template mapping when it meets the calculator rules. For a template draft with multiple outputs, submit the relevant fields and selected unit-cost output explicitly. A new upload revision starts with an empty mapping set and requires review. Product answers and row-specific overrides belong to P5-04.


## P5-04 · Ask and record costing questions

- Build questions from unresolved RFQ facts, combined product counts, calculator inputs, workbook options and rates, and process-instruction decisions. Show the source evidence and affected rows for each question.
- Offer a proposed answer only when supported by cited RFQ text, an existing workbook value, or an earlier approved mapping. Mark all other answers as **Needs answer**.
- Let the operator answer once for a configuration group or override an individual row. Support numeric values with units, yes/no choices, and selection from verified workbook options.
- Save the answer, source, scope, operator decision, and mapping/workbook version with the RFQ job. Reopen it for editing and invalidate affected approvals or cached results after changes.
- Generate a versioned, job-specific Codex instruction list from approved answers and unresolved questions. Show it for review before calculation and retain it in the audit.
- Block only calculations that depend on unanswered questions. Never invent prices, engineering specifications, units, or missing external references.

**Accept when** VDL/PRB and transfer-car/PRB counts, retained rates, and the VDL stroke mapping appear as reviewable questions before the related calculations start.

The review API is available at `POST /api/rfq-jobs/{job_id}/questionnaire`. Send `template_id` and `mapping_version` to preview or reopen the review. First select a reviewed calculator or recipe for each relevant row. The next preview includes component counts, mapped inputs and rates, missing quantities, and confirmation of attached instructions. If a calculator or writable target is missing, the operator resolves it in the calculator mapping before restarting the review. Embedded dimensions remain in the source evidence until the operator confirms a value in the mapped unit.

To save, include the returned `context`, current `version` as `base_version`, and the full `answers` list. An answer can cover several rows. Put a row-specific answer after the group answer to override it. A stale save is rejected. Each saved revision records the confirmed decisions, pending questions, and Codex prompt. Calculation and export must bind to that context and revision when wired in P5-05 and P5-06. The browser will display the questions and prompt preview in P5-07.

## P5-05 · Calculate distinct configurations

- Create a fresh isolated workbook copy for each distinct approved input set. Apply approved dimensions, component choices, rates, and process steps.
- Recalculate with LibreOffice and read the mapped unit-cost outputs. Record the exact cells, inputs, workbook version, and formula status for every result.
- Keep an existing non-formula input only after the value-review policy is applied. Do not overwrite formula cells or use an LLM to calculate costs.
- Allow a failed or blocked configuration to be retried without discarding completed ones.

**Accept when** different PRB dimensions produce independent unit costs and the uploaded workbook hash stays unchanged.

Use `POST /api/rfq-jobs/{job_id}/shared-calculation` with the saved questionnaire context and version, template ID, mapping version, and explicit approval. The runner checks the current RFQ import and workbook revision, executes identical approved component inputs once, and reports unit costs, line totals, failed components, and rows awaiting answers. Repeat the request to retry failed components while reusing successful results. The XLSX export belongs to P5-06.

Output checks reject broken or unresolved references on the selected formula's dependency path. Excel errors elsewhere are recorded for the eventual export. Calculators with attached process instructions wait until those steps can execute through the shared runner. The existing single-product process runner still handles its approved workflows.

API tests used a controlled calculation response to verify an isolated write, formula preservation, quantity multiplication, partial results, and retry. Live LibreOffice verification passed in P5-08 for the synthetic workflow and the reviewed Comau configurations.

## P5-06 · Create one completed workbook

- Add a **Costing Summary** sheet to an isolated copy of the uploaded workbook. Include every RFQ row and its status, even when a cost cannot be calculated.
- Multiply approved component unit costs by approved component counts and line quantities using deterministic calculations. Store a trace for each amount. Use explicit precision and rounding rules agreed in P5-01.
- Always add a **Finalized Calculations** worksheet to the exported workbook. Include every finalized RFQ calculation for that workbook, with one record per distinct approved configuration. Record approved inputs and units, the source calculator sheet and output cells, and the verified component and unit costs. Link every priced RFQ row in **Costing Summary** to its calculation record.
- Put the new quantity × unit cost formulas and calculated subtotals on **Costing Summary**. Use the approved source calculator formulas in isolated copies to obtain unit costs. Preserve the original calculator sheets and formulas in the export.
- Report existing `#REF!` or external-link errors. Block a result when an error affects its required output; identify unrelated errors as warnings. Preserve the original workbook formulas.
- Include subtotals for calculated rows and identify excluded or unresolved rows. Do not label an incomplete subtotal as the full RFQ total.

**Accept when** one downloadable workbook contains the new **Finalized Calculations** and **Costing Summary** sheets alongside the original calculator sheets. Every priced row links to a finalized calculation, and unresolved rows retain their status and reason.

The shared calculation response includes a `result_id`. Download it with `GET /api/rfq-jobs/{job_id}/shared-calculation/{result_id}/download`. Export checks the saved review and workbook revision again and rejects a result if the review has changed. The **Costing Audit** sheet records source checksums, version details, the Codex prompt used for review, and workbook warnings. Subtotals are calculated separately for each approved cost unit. Excel evaluates the summary formulas when the workbook opens.

Export is implemented in the API. P5-07 adds the browser download action. The API test opens the generated workbook, checks retained source formulas, the new sheets and their formulas, unresolved rows, and stale review rejection. Real Comau costing still depends on the live calculation and mappings in P5-05 and P5-08.


## P5-07 · Make the flow usable in the UI and MCP

- Show the questionnaire in the existing review flow before approval, with simple labels, evidence on demand, and affected line items.
- Present a compact preview of rows, grouped configurations, changed inputs, retained values, unresolved questions, and expected outputs.
- Add one action to approve and calculate the ready configurations and one download for the completed workbook. Preserve existing single-product and multiple-workbook flows.
- Expose the same review, approval, execution, and artifact status through the MCP server so Codex can guide the operator without bypassing human decisions.

**Accept when** the operator can complete the Comau example from upload to one workbook without using the command line or losing unresolved rows.

Open **Cost multiple products in one workbook** under **Analyze RFQ**. Upload the Excel RFQ and shared costing workbook. Identify the RFQ sheet, row range, and description and quantity columns, then import. Load the workbook calculators, save reviewed mappings, and answer the questions for the relevant rows. Review the generated Codex instructions, approve the ready rows, and download the workbook. Saved spreadsheet jobs can be reopened. Spreadsheet line import uses the selected source cells directly.

The MCP server lists saved jobs, loads questions, saves operator-confirmed answers, calculates approved rows, reads result status, and exports a saved result locally. It uses MCP client confirmation for writes and calculation, with the browser as the approval path if the client cannot show that confirmation. See [MCP instructions](../MCP_INSTRUCTIONS.md).

Playwright verified spreadsheet upload, calculator setup, questions, approval, a real LibreOffice calculation, and download with an unresolved row. The stdio regression verified discovery of the new tools and reading jobs through MCP. P5-08 verified the approved Comau subset and the MCP confirmation handshake using a test client. Confirmation inside the Codex UI remains unverified.


## P5-08 · Verify and document

- Test grouping, quantities, combined component counts, unit conversion, workbook version changes, unanswered questions, formula protection, `#REF!` handling, partial results, retry, and source-file immutability with synthetic workbooks.
- Run the Comau example with LibreOffice and compare supported outputs against the reviewed manual calculations. Verify the summary quantities and trace, not only its grand total.
- Run existing single-product, multi-workbook, MCP, and browser regression tests after the affected tasks. Fix failures before marking Phase 5 complete.
- Update the operator guide with questionnaire answers, preserved workbook values, partial totals, and downloading the single completed workbook.

**Accept when** test evidence and documentation match the implemented behavior. Record unsupported product rows and unresolved business mappings explicitly.

### P5-08 verification

The Comau acceptance run preserved all 51 source rows. It priced 20 item lines across seven configurations (five PRB dimensions and two turn-table/PRB angles), retained eight section rows, and showed 23 item lines as unresolved. The calculated subtotal was 43,278,873.458996 in workbook cost units. All seven configuration costs matched the manual reference. Eight identical 5.2 m PRB lines kept their own quantities, totaling 132 units. Both uploaded source files retained their original checksums.

LibreOffice rewrote formulas elsewhere in its temporary copy of the Comau workbook. The shared runner now verifies the formulas and errors on each selected output's dependency path, captures the validated values, and discards the converted copy. The acceptance test confirmed that the export retained the PRB formula and linked it through the finalized record. The Comau file contains external links and Excel errors outside those paths. These are reported in the audit. The Excel writer reported an unsupported extended data validation feature when opening the Comau workbook. The source file is preserved, and this extension can be lost in a generated export.

The transfer-car 4.5 m component matched its standalone reference of 588,735.973196182. The combined transfer-car/PRB lines still need the component count and confirmed stroke mapping. VDL/PRB needs a writable vertical-stroke mapping, component count, and a decision on the separate safety cost. Slat conveyor, fence/stairs, tele fork, PRB idler, and overhead structure need reviewed mappings for this workbook. Shared calculators with attached process instructions still need shared step execution.

The real LibreOffice Python suite passed 43 tests. The browser suite passed 14 tests. The opt-in live Codex extraction and mapping test passed separately with `EXCEL_CODEX_BIN` set to the signed-in executable. MCP stdio verified both accepted and declined confirmation responses using a test client. The operator flow is documented in [Browser workspace](BROWSER_WORKSPACE.md), and test commands are in [Acceptance tests](ACCEPTANCE_TESTS.md).
