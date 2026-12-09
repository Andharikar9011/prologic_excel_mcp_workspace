# Phase 2 — AI-assisted RFQ review and desktop delivery

The current visual workflow connects uploaded files, reads structured RFQs, retrieves catalog prices, collects approvals, runs LibreOffice, and exports the calculated workbook and audit ZIP. Phase 2 adds help interpreting RFQs and packages the workflow for other operators.

## How we'll work

Discuss one task at a time. Record the decisions and the acceptance example before coding. After implementation, run the agreed checks and review the result together before moving on. P2-01 is agreed. Discuss each remaining task before implementing it.

| Task | Deliverable | Depends on |
| --- | --- | --- |
| P2-01 | Agree on the AI-assisted workflow and demo RFQs — **Done** | Existing visual workflow |
| P2-02 | Define the extraction contract and model interface — **Done** | P2-01 |
| P2-03 | Connect Codex to RFQ extraction and workbook matching — **Done** | P2-02 |
| P2-04 | Review and approve workbook mappings and costing inputs | P2-03 |
| P2-05 | Evaluate a smaller model | P2-04 |
| P2-06 | Package and test a Windows installer | P2-04 for AI-enabled delivery |
| P2-07 | Decide whether to add chat or remote access | Optional, after the core workflow is reviewed |
| P2-08 | Connect the costing MCP server to ChatGPT | P2-07 |

## P2-01 · Agree on the workflow and demo RFQs

- **Discuss** which file types come first, such as structured Excel, searchable PDF, scanned PDF, or Word. Pick one representative RFQ and identify the manual steps it currently requires.
- **Decide** what clicking **Run workflow** should start, what the operator reviews, and which files or excerpts an AI provider can receive. The current local catalog index and LibreOffice can continue to handle rates and calculations.
- **Accept when** we have a representative RFQ, a reference list of expected extracted fields and source locations, and a list of decisions the operator must approve.

### Agreed scope

**Status:** Done. The searchable PDF and Word RFQ are the first two reference cases for the general extractor. The older EMS workbook is approved for demo use. The user confirmed the Codex data scope, missing-value workflow, and mapping reuse policy.

- **Codex scope.** Relevant excerpts from real customer RFQs and workbook labels may be sent to hosted Codex for requirement extraction and mapping proposals. Catalog lookup, approvals, Excel calculation, and export use the existing backend.
- **Missing-value workflow.** If required data or a price is missing, open a full-screen prompt that shows the missing item. The user can upload one or more supplementary sheets or enter a single value. Add each supplementary upload to the visual workflow as its own source. Present any matching values for selection with their sheet and row citations.
- **Single Value node.** A manual entry becomes its own workflow node. Record its type (**Variable value** or **Product value**), name, and numeric value. For a product price, also record the currency and pricing unit so the amount can be applied correctly. Show where the entry will be used and retain the user's entry in the run record.
- **Mapping reuse.** Reuse approved mappings for the exact workbook version. For a new revision, propose mappings from the workbook and saved RFQ requirements, then require review before the first calculation.


An RFQ can include several quoteable systems or products. First identify each quoteable line from the scope and pricing sections. Keep its associated subassemblies, bought-out items, services, and products being handled in the right context. Extract and save the requirements before a costing workbook is available. Keep the original wording, value, unit, source reference, product or quote-line context, and any design or approval qualifiers. Save missing or conflicting values for review. The same extractor handles each product family through this shared record structure.

**Proposed input formats:** DOCX, TXT, Excel, and searchable PDF. Preserve references as document headings and paragraphs, text line ranges, worksheet and cell positions, or PDF pages and sections. Scanned pages and legacy Word formats need a separate compatibility decision.

**Reference case:** S1T D2D Finishing Line Slat Conveyor Rev002. It specifies one quoteable Single Slat Conveyor with Andon System (p. 2), with mechanical and electrical/control price lines plus design, installation and commissioning (p. 5). The seven vehicle models are products handled by the conveyor (p. 3). This example tests multi-item discovery within one quoteable system. The EMS Word RFQ provides a second family and format for template routing. A mixed-scope fixture with both families is still needed to test multiple top-level products in one RFQ.

| Detail | Expected extraction | Source |
| --- | --- | --- |
| Quoted system and quantity | Single Slat Conveyor with Andon System, 1 | p. 2 §1.1 |
| Working stations | 8 | pp. 3 and 6 |
| Stations in chain loop | 20, a separate field | p. 6 §2.3 |
| Operating speed and throughput | 2.67 m/min; 8–40 jobs per hour, separate fields | pp. 3 and 6 |
| Maximum vehicle design weight | 800 kg per vehicle, separate from model kerb weights and the 120 kg engine | pp. 3 and 6 |
| Conveyor length | Approximately 36 m sprocket-to-sprocket, pending design approval | pp. 3 and 6 |
| Station pitch and slat dimensions | 4.5 m pitch; 1,600 × 250 mm slat, pending design review | p. 6 §2.3 |
| Mechanical and electrical quote items | Chain, slats, drive/take-up, motor/gearbox, PLC, VFD, HMI and field devices; confirm overlapping motor entries before pricing | p. 5 §1.4 |

**Second reference case:** RFQ_Engine EMS_System_R0.docx. The document requests an Electrified Monorail System to transport engine assemblies from storage to the engine dress-up line. The referenced dress-up conveyor is an interface. Track, carriers, drive, busbar, loading and unloading stations, walkway, underguarding, and controls belong to the EMS scope.

| Detail | Expected extraction | Word source |
| --- | --- | --- |
| Production basis | 51 jobs/hour; 60 s sub-assembly takt; 3 shifts; minimum 98% availability | §2 Production Data |
| Track system | 210 m loop, 180 × 60 mm track section, 10 horizontal 90° bends, 3 motorized switches | §3 EMS Track System |
| Carrier quantities | 11 running, 1 spare, 12 total | §4 EMS Carrier Requirement |
| Carrier loads | Approx. 300 kg engine, approx. 200 kg fixture, 500 kg working load, minimum 750 kg design load | §4 EMS Carrier Requirement |
| Drive and electrification | SEW Eurodrive geared motor; U10 Series busbar, preferred VAHLE or Conductix-Wampfler | §§5–6 |
| Safety and access | Full-route maintenance walkway at least 800 mm wide; full-route underguarding | §§10–11 |
| Automation | Allen Bradley PLC and HMI preferred; 20% spare I/O | §12 Controls & Automation |

Keep production rate and sub-assembly takt as separate source values. If costing requires their relationship, ask the operator to confirm it. Preserve each load qualifier and keep purchased components within the EMS quote line.

**EMS demo template:** The owner approved `EMS Std costing_2025_R03.xlsm` for development and testing. This older revision includes EMS Equipment selection, EMS carrier1, UG & Walkway, and Support structure sheets. Review its writable cells and calculation compatibility before running the EMS demo.

**Workbook upload and mapping:** When the operator uploads a costing workbook, inspect its sheet names, labels, nearby units, formulas, and input layout. Use that evidence to propose a product-family match and link saved RFQ requirements to candidate workbook input cells. Bind the proposed mapping to the exact workbook version. Show strong matches for confirmation and leave ambiguous, missing, or unmatched fields open. Keep the original extraction available for a different workbook or revision.

**Run behavior:** Extract and save the RFQ on its own. Once workbooks are uploaded, show proposed quote-item assignments, candidate input mappings, and open decisions. The operator confirms workbook matches, writable inputs, and exact catalog price rows before calculation. Use existing local catalog search and LibreOffice. Use the agreed Codex scope for relevant customer RFQ excerpts and workbook labels.

**Acceptance sequence:** Extract and save both reference RFQs with zero costing workbooks selected. Upload the two demo costing workbooks later and review the proposed family and field mappings. Confirm that unmapped RFQ requirements remain searchable and visible, that formula cells stay protected, and that a different workbook revision can be mapped from the same saved extraction. Keep separate evidence for mixed-scope RFQs with multiple quote items.

## P2-02 · Define the extraction contract and model interface

- **Discuss** a shared record structure for quote items, requirements, raw wording, normalized values and units, source references, qualifiers, conflicts, and unresolved questions. Decide how to store an extraction independently of workbook mappings.
- **Build after approval** a shared interface for Codex and future models. Each provider extracts and cites requirements without needing a costing workbook. Save the result against the RFQ version. Keep later workbook-family and cell-mapping proposals as separate versioned records.
- **Accept when** the backend saves valid extraction results without a workbook and flags malformed values or unsupported citations. Attaching a workbook later should reuse the saved requirements.

### Extraction and mapping records

| Record | What the app saves | When |
| --- | --- | --- |
| RFQ extraction | RFQ version, extraction version, and quote items with proposed product names or families | As soon as the RFQ is processed |
| Requirement | Owning quote item, field label, wording from the RFQ, parsed value or range, unit, qualifiers, source location, and unresolved questions or competing values | With the RFQ extraction, before a workbook is selected |
| Workbook mapping | Saved requirement, workbook version, proposed product family, sheet and cell, expected unit, and review status | After a costing workbook is uploaded |
| Supplementary value | Uploaded file version, worksheet and row or cell, label, value, unit, and currency for a price | When the operator selects a match from one of the supplementary uploads |
| Single Value | Workflow node ID, type (Variable value or Product value), name, numeric value, relevant unit or currency, and the requirement or rate it resolves | When the operator supplies a missing value |
| Approved run input | The exact chosen value, its source, any conversion, approved destination, and approval record | When the operator approves the run |

**Example.** Save the EMS loop length as **210 m**, with the wording and citation from §3 of the Word RFQ. If an uploaded workbook has a candidate input labeled *Track length* in millimetres, show the matching evidence and propose **210,000 mm**. Preserve **210 m** in the extraction. Apply the exact conversion automatically and show both values in the review. Record the converted value in the run after the operator approves the destination and costing inputs.

**Storage and validation.** Store the records in the existing workspace database and link them to immutable file versions. Keep alternate readings of a requirement visible until the operator resolves them. When no workbook has been uploaded, the app can flag a conflict or an explicit gap in the RFQ. Check for missing workbook inputs once the workbook and its proposed mappings are available. Codex proposes the extraction and mapping. The app validates references, protects formula cells, and automatically performs exact unit conversions using defined rules. Keep approved instructions and catalog sources traceable through the existing workflow.

**Agreed conversion rule.** Automatically approve an exact conversion when both units are explicit and a supported conversion rule applies, such as 210 m to 210,000 mm. Show the original value, converted value, and units in the review and audit. Ask the operator when a unit is missing, incompatible, or ambiguous, or the conversion depends on an engineering assumption. Approval of the workbook mapping and final costing inputs still applies.

**Status:** Implemented and tested. The provider contract, local evidence reader, and workspace API can save and reopen a validated extraction independently of a costing workbook, then persist draft mappings against specific workbook versions. Exact conversions are included in those drafts. Codex invocation is P2-03. Operator approval, manual and supplementary value nodes, and run integration are P2-04.

The local reader uses `pdftotext` (Poppler) for searchable PDFs. The Word RFQ and slat conveyor PDF were checked locally for addressable source text. Use the existing upload flow, then call `GET /api/analysis/rfqs/{rfq_id}/evidence` for available citation anchors, `POST /api/analysis/rfqs/{rfq_id}/extractions` to validate and store a provider proposal, and `POST /api/analysis/extractions/{extraction_id}/mappings` to validate and store a workbook mapping draft.

## P2-03 · Connect Codex to RFQ extraction and workbook matching

- **Discuss** local Codex sign-in, the documents it may read, the data allowed to leave the machine, and how the UI should behave if Codex is unavailable.
- **Build after approval** a backend connection that starts general RFQ extraction and saves the result. When an uploaded workbook is available, use relevant workbook metadata and labels to propose a family match and map saved requirements. Look up catalog prices through the existing backend.
- **Accept when** an operator can extract a structured, source-cited RFQ in the browser before uploading a template, then review matching proposals after upload. If Codex fails, the structured Excel workflow remains usable.

**Status:** Implemented. **AI RFQ analysis** accepts an uploaded RFQ before a costing workbook is available. After a workbook is selected, the app proposes input destinations for a selected quote item using local workbook labels. **Run with Codex** uses the RFQ and costing template attached to a finalized graph. The original **Run workflow** action still serves structured Excel. P2-04 adds approval, missing-value nodes, and application of the AI draft to a costing run.

The local adapter uses Codex CLI structured output with the existing sign-in. It sends selected RFQ excerpts and workbook labels or addresses as needed, with RFQ contact lines omitted. Catalog files, rates, and calculation remain in the workspace. Live tests use synthetic RFQs. See [browser setup](BROWSER_WORKSPACE.md#phase-2--analyze-an-rfq-with-codex).

## P2-04 · Review and approve workbook mappings and costing inputs

- **Discuss** how the operator reviews each proposed workbook destination and how the full-screen missing-value prompt handles multiple unresolved items, supplementary uploads, and manual entries.
- **Build after approval** a review step where the operator adjusts proposals, confirms writable input cells and catalog rate choices, and approves the final inputs. Add uploaded sheets as supplementary workflow nodes and each manual entry as a Single Value node. Tie approvals to the RFQ and workbook versions. Record approved mappings, supplementary citations, and manual entries in the audit.
- **Accept when** the operator can resolve an ambiguous mapping, approve the inputs and rates, run LibreOffice, and download a verifiable workbook and audit ZIP. Test both missing-value paths by supplying one or more supplementary sheets in one run and a manual value in another. Verify that the workflow and audit retain the source used in each run.

**Status** · Implemented and tested. Operators can edit or add workbook destinations and choose cited RFQ values. The full-screen review accepts supplementary workbooks and named Single Values. Each source appears on the canvas for the active review and is recorded in the approved run. Catalog prices require an operator-selected source row. LibreOffice recalculates the approved inputs on an isolated copy, and the workbook and audit ZIP are available for download.

Synthetic acceptance cases verified exact unit conversion, the choice between competing RFQ values, supplementary source citations, manual inputs and prices, preserved formulas, and different calculated results. See [browser workflow](BROWSER_WORKSPACE.md#approve-an-ai-costing-run).

## P2-05 · Evaluate a smaller model

- **Discuss** whether the goal is lower cost, lower latency, offline use, or a combination. Choose candidate providers and agree on an acceptable accuracy threshold before testing.
- **Build after approval** a second provider using the same extraction interface. Measure field accuracy, citation accuracy, missing-field detection, unit handling, latency, and cost against Codex on the same RFQs.
- **Accept when** we have a documented comparison and can switch providers without changing the visual workflow, approval screens, or calculation engine.

## P2-06 · Package for Windows

- **Discuss** the target Windows versions, whether the app should open in a browser or desktop window, how LibreOffice will be installed, and how model sign-in or offline operation should work.
- **Build after approval** a Windows installer or launcher that starts the app from a desktop shortcut. Put uploads, catalogs, logs, and run history in a per-user data folder. Detect LibreOffice and display useful setup errors.
- **Accept when** a clean Windows machine can install the app and run both demo RFQs through calculation and export without a terminal or VS Code. Test the agreed AI mode and the structured Excel fallback. Keep any release or distribution decisions separate from local testing.

## P2-07 · Optional chat and remote access

- **Discuss separately** whether operators need a chat panel inside the app, a ChatGPT connection that takes uploads and returns a download, or shared browser access for teammates. Each has a different sign-in and file handoff.
- **Accept when** the chosen interface can retrieve the right files and downloads while enforcing workspace permissions and the same costing approvals. Decide on a private tunnel or hosting only if remote access is needed.

## P2-08 · ChatGPT MCP server integration

- Connect the costing MCP server to ChatGPT using a transport supported by the target account and workspace. Confirm permissions and secure access before connecting.
- Let operators start in ChatGPT by supplying an RFQ and selecting the costing workbook and catalog sources. Keep the existing review and approval requirements for workbook destinations, values, and prices.
- Accept when ChatGPT can start a session, present the proposed inputs for review, invoke the costing workflow after approval, and return the calculated workbook and audit for download.

Next discussion is **P2-05**. Decide whether a smaller model should prioritize cost, latency, or offline use.
