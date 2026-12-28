# Phase 7 — Prompt-driven multi-workbook workflows

**Status** — P7-01 through P7-06 complete. P7-07 and P7-08 remain planned.

An operator supplies one RFQ Excel file and one or more shared costing workbooks, selects or writes a reusable **Workbook instructions** template, and asks Codex to prepare the workflow. Codex inspects the attached files and proposes which workbook operations to run, their dependencies, what passes between them, and where to stop for input or approval. Once approved, the app executes the validated plan and pauses at those checkpoints. Different jobs can use different workbook roles, order, checkpoints, and deliverables.

## Integration with the existing costing workflow

Phase 7 extends the **Cost multiple products in one workbook** panel in place. The saved spreadsheet costing job remains the entry point. Each job holds its workbook set, instructions, plan revisions, approved run, checkpoint state, and exports. The top menu and Continue buttons take the operator through the same four stages.

| Existing stage | Phase 7 behavior |
| --- | --- |
| **1 · Upload RFQ** | Keep **Spreadsheet RFQ** as a single-file Excel input. Use that one file for RFQ sheet selection and line import. Keep the saved job controls. In the separate **Shared costing workbooks** card, let operators upload or select one or more Excel costing workbooks for that RFQ using **Add workbook**, label them, and remove or replace them individually. Allow job-wide supplementary files and an optional destination workbook. The same workbook may supply calculators and contain destination sheets if explicitly mapped. Put **Workbook instructions** directly below the workbook list. Operators can upload a plain-text instruction file, type or paste a prompt into an editable text area, or start from a saved template. Show the resulting instruction text before generating the plan. Save the effective instructions and their source with the job. **Continue to review values** opens the review with the current plan draft or an action to generate it. |
| **2 · Review values** | Set up or select reviewed calculators independently for each costing workbook. Show the **Workflow plan** alongside the calculator assignments, generated questions, and Codex-proposed answers. Codex proposes workbook roles, run order, dependencies, transfers, and pauses from the attached files and instructions. The operator can answer targeted questions, correct mappings, enter a free-text **Job changes** request, and regenerate or revise the draft. The plan shows what each step reads and writes, where results go, and what triggers each checkpoint. |
| **3 · Approve and calculate** | Show the plan revision being approved. Start execution from that exact validated revision and display step status against the same plan. When a step pauses, present the question and evidence inline. Save the response and resume eligible steps. Reopening a paused job restores its active checkpoint in this stage. |
| **4 · Download workbook** | Populate the selected destination workbook with approved final values from each costing workbook’s mapped output sheets and cells, as specified in the instructions. Show the deliverables defined by the plan, with links to the run's transfers, decisions, and checkpoint history. Identify any unfinished branches when the plan permits partial results. |

### How the plan controls the job

- Load an uploaded instruction file into the editable prompt so the operator can see and adjust exactly what Codex will use. Typed edits become the effective instructions for that job. Retain the instruction filename or template version when applicable.
- The structured plan is the execution contract for Phase 7 runs. **Approve and calculate** requires a valid plan revision tied to the current instructions and workbook versions. Execution consumes that revision step by step.
- Changing instructions, attachments, or mappings after approval creates a reviewable revision. Keep completed outputs in the run history and show which steps need recalculation.
- Existing one-workbook jobs continue to open in this panel. Preserve their RFQ lines, calculator mappings, and saved reviews. When an operator chooses to use the new planner on an existing job, use its current workbook and mappings as the starting context.

## Calculator assignment, questions, and results

- **Configure calculators by workbook.** A costing workbook can have one or more versioned calculator mappings. Each mapping specifies its applicable products or scope, input cells and units, required questions, and final output sheets and cells. Reuse the existing reviewed calculator editor and discovery where possible.
- **Assign multiple calculators to an RFQ item.** Codex proposes which calculators apply to each item from the RFQ, workbook requirements, and instructions. A row can use several calculators in one workbook or across different workbooks. The plan records whether a calculator runs per item, per section, or once per job, and where its result is used. The operator reviews ambiguous assignments and cost scope.
- **Generate and fill questions.** Build questions from the selected RFQ rows, assigned calculators, and workbook requirements. Ask a shared question once where its answer and units apply to several calculators, and show the linked destinations. Codex proposes answers backed by RFQ or approved workbook evidence. The operator can review, correct, or answer unresolved questions before the affected step runs.
- **Transfer final results.** Workbook instructions identify the destination workbook and the intended source-to-target transfers. The approved plan records each source workbook, output sheet and cell, target sheet and writable cell, unit, and whether the value is a unit cost, section total, or another output. Transfer calculated values into a working copy of the destination and recalculate its existing consolidation formulas when required. Export that copy with source references for each transfer.

## Job changes and shared references

- **Job changes.** Keep one-off prompts with the job and preserve the reusable template. A request like “switch the in-scope Mitsubishi PLC equipment to Siemens for this Tata Motors job” produces a reviewable proposal with current and replacement parts, affected workbook locations, quantities, catalog rates, and compatibility or missing-price questions. Apply only approved substitutions to working copies, then rerun affected steps and refresh the destination. Offer any related heading change for review. Saving a customer preset remains an optional follow-up.
- **Shared supplementary workbooks.** Attach a rate catalog or reference workbook once per job and reuse it across costing workbooks. Suggest external reference matches from the attached versions, confirm ambiguous matches, and check missing, conflicting, or incompatible rates and units before calculating dependent steps.
- **Existing capabilities.** Carry forward the shared flow’s individual product workbook, supplementary cell, and manual-cost options. Reuse relevant components of the older single-item flow. Confirm separately whether to hide that entry from the main UI.

## Plan and execution rules

- Represent the proposed workflow as steps with IDs, dependencies, attached workbook versions, typed operations, declared inputs and outputs, and optional checkpoint conditions. Start with inspection, resolving references, reading values, writing approved inputs, recalculating, transferring outputs, and exporting. Reuse the existing process-plan and checkpoint components where they fit.
- Codex interprets the prompt and workbook evidence. The app validates and executes the result. Treat workbook text as evidence. The selected prompt template and approved operator responses supply instructions.
- Validate file and cell references, units, destination writability, required dependencies, and cycles before executing. Surface unsupported operations or ambiguous mappings for review. Apply changes only to isolated working copies and preserve source formulas.
- Infer pauses from the prompt and from unresolved facts. Require an operator decision for missing rates, ambiguous products or destinations, unverified unit conversions, or conflicting scopes. Show which steps are waiting and why.
- Pin each run to the approved plan, prompt version, file versions, and operator decisions. Persist completed steps and checkpoint state. On resume or retry, reuse valid outputs and invalidate affected downstream work when an input or decision changes. Keep an audit trail of transfers and their workbook, sheet, and cell references.

## Tasks in implementation order

| Task | Deliverable | Completion check |
| --- | --- | --- |
| P7-01 | Define the workflow plan contract and sample prompt templates | Complete — both sample workflows have validated plan fixtures with different dependencies and pauses. |
| P7-02 | Extend Upload RFQ in the existing costing panel | The Spreadsheet RFQ input accepts one Excel file per job. The separate Shared costing workbooks input accepts multiple Excel files for that RFQ. The operator can upload or type instructions, reuse a template, and reopen the job with the same RFQ, workbook set, and effective prompt. Complete — three shared costing browser tests passed. |
| P7-03 | Add Codex plan generation inside Review values | Each workbook has reviewed calculator mappings. An RFQ row can run multiple calculators, and the plan generates questions and shows Codex-proposed answers with evidence. Ambiguous assignments and unsupported operations surface during draft review. Complete — API and browser checks passed with a simulated Codex response. |
| P7-04 | Run the approved workflow plan from Approve and calculate | The run is tied to the approved plan revision. Values and approved dependencies pass between workbook copies, Excel performs the recalculation, and transfers retain their source evidence. Complete — verified with LibreOffice and browser coverage. |
| P7-05 | Implement durable pause, resume, and retry | A job can pause for approval or a missing value, reopen at that checkpoint, and resume without repeating completed independent steps. Complete — verified with LibreOffice and browser coverage. |
| P7-06 | Assemble approved exports and audit evidence | The destination workbook contains approved values from the mapped output cells of the source workbooks. Its own formulas are preserved, transfers are traceable, and unfinished work has a clear status. Complete — verified exported values, formulas, and audit evidence with LibreOffice and browser coverage. |
| P7-07 | Verify two distinct workflows in the existing costing panel | A Comau-style job and a different workbook sequence both go from setup to download inside the same four stages. Opening a paused saved job returns to its checkpoint. Existing one-workbook jobs still open and run. |
| P7-08 | Review and apply one-off job changes | A manufacturer substitution prompt produces traceable proposed changes, pauses for unresolved parts or rates, and recalculates only affected work after approval. |

## Acceptance examples

- **Comau-style costing.** Read the RFQ tool list. Run the mechanical calculators for mapped equipment rows and the electrical calculators at their approved item or section scope. Verify at least one RFQ item uses multiple calculators and that questions come from their combined requirements. Resolve the shared electrical rate catalog, then transfer approved results to the main sheet using reviewed source and destination cells. Confirm cost scope and markup treatment before transfer, with section-wide costs counted once unless an allocation is explicitly approved. Verify the exact source and destination cells and support for the legacy .xls destination, including any required conversion on a copy, before treating the sample as runnable. Verify section totals and the consolidated result.
- **Different workbook sequence.** Calculate capacities in a sizing workbook, pause for an operator to choose a configuration, then use the approved sizing result and a separate price workbook to generate the quote. Verify that the pricing step waits for the decision and resumes correctly after the job is reopened.

One prompt template can describe the mechanical and electrical job. Another can describe sizing and pricing. Both use the same planner, validation, execution, and checkpoint interfaces.

## P7-01 · Contract and sample prompts

The versioned proposal model is `WorkbookWorkflowPlan` in `rfq_analysis/workflow_contracts.py`. Each job proposal pins the effective instructions and workbook revisions by checksum. Steps carry typed operations, dependencies, and optional checkpoints that run before the operation. The model rejects duplicate IDs, unknown references, and dependency cycles. File, cell, unit, and write validation against actual workbook contents belongs to plan review and execution.

### Sample prompt · Mechanical and electrical costing

> Use the RFQ tool list for quantities and sections. Run the mechanical costing workbook for mapped items. Resolve the electrical workbook’s rate reference against the attached catalog and pause for confirmation if any critical rate is missing. Calculate electrical costs by approved section. When both branches finish, pause for approval of the mapped transfers, including whether the amounts are before markup, then populate and recalculate the final workbook and export it.

### Sample prompt · Sizing and quotation

> Calculate the supported capacity options in the sizing workbook. Before transferring a capacity to the quote workbook, pause for the operator to select a configuration. Transfer the approved capacity, recalculate the quote against its approved rates, and export the quote.

## P7-02 · Saved job setup

The existing Upload RFQ stage saves the primary workbook, additional labelled workbook uploads and roles, effective instructions, and instruction source on the spreadsheet costing job. The reusable instructions template is stored in the current browser. The existing shared calculator continues to use the primary workbook until Phase 7 planning and execution are connected. Browser coverage verifies saving and reopening the workbook list and edited instructions after a page reload.

## P7-03 · Workflow draft review

Review values can configure additional costing workbook calculators and generate a saved draft from the job’s instructions, workbook evidence, reviewed mappings, and imported RFQ rows. The draft shows operation dependencies and checkpoint prompts, allows multiple calculator assignments per RFQ row, and presents input questions with verified numeric RFQ citations where available. The server rejects invalid workbook and cell references, formula writes, and invalid assignments. Reopening a job restores its draft and detects changes to the saved setup, RFQ lines, workbook revisions, or calculator sets. The draft is for review. Running the approved workflow and resolving live checkpoints are subsequent tasks.

## P7-04 · Approved workflow execution

Approve and calculate can run the exact reviewed draft revision. The server checks its saved context, executes steps in dependency order against isolated copies, and records approved RFQ inputs, calculated outputs, and cell transfers. Duplicate approval requests for a revision return the existing run. Verified direct external cell links can use a workbook attached to the job. Formula reads require a preceding recalculation that declares the output as a checkpoint cell. Unresolved values and unsupported references stop affected execution.

The runner stops before a requested checkpoint and records the paused state. Resuming or retrying from that state is P7-05. Export operations record the requested deliverable for P7-06. External range lookups such as the Comau catalog VLOOKUP remain to be verified and are not supported by the direct-link execution path.

Verification covered a real LibreOffice calculation with an RFQ input and a transfer between two workbook copies, an approved direct external cell link, stale revision rejection, source preservation, duplicate approval, and the browser approval and pause display.

## P7-05 · Durable workflow checkpoints

The runner persists completed steps, workbook mutations, verified outputs, and operator decisions for the approved revision. Approve and calculate reopens a paused job at its checkpoint. An operator can confirm a decision, supply missing numeric inputs in mapped units, or retry a failed or interrupted step. The server validates the current step, plan revision, and source versions and serializes execution for each job revision.

Resume reconstructs isolated working copies from the recorded writes and transfers and reuses previously verified outputs. Completed calculation steps do not run again. Partial results from a failed step are discarded before retry. Changes to the workbook setup or calculator mappings require a fresh plan review. Workbook downloads remain P7-06.

Verified missing-value entry, approval after recalculation, stale response rejection, failure and retry without repeating the earlier recalculation, and reopening a paused job in the browser.

## P7-06 · Workbook downloads and audit

Download workbook lists the completed export steps and a JSON audit for the approved revision. Each Excel file is assembled on demand from its pinned source workbook and the committed inputs and transfers through that export step. The file preserves formulas, includes the verified numeric formula results, and adds a Workflow Audit sheet with workbook checksums, cell references, checkpoint decisions, and step status. The source revision must remain available to assemble its download.

Completed export steps are available on an unfinished run only when their plan explicitly permits partial delivery. The workbook and download view identify the run status and the audit distinguishes steps that were unfinished from steps that completed after the export snapshot. Workbook formats follow the existing .xlsx and .xlsm template support. External range lookups and the legacy Comau .xls case still require validation.

Verification checked a real LibreOffice transfer and recalculation, the destination formulas and cached values in the downloaded Excel file, audit evidence, partial export gating, and the links in Download workbook.
