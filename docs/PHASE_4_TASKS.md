# Phase 4 — Process instructions and guided costing

The operator attaches a process instructions file, reviews which workbook values to keep or change, and follows a guided run through calculation and output. The Slat conveyor is the first workflow for discussion and testing.

| Task | Deliverable | Depends on |
| --- | --- | --- |
| P4-01 | Discuss each task and agree on how it should work | Existing costing workflow |
| P4-02 | Attach process instructions and turn them into approved workflow steps | P4-01 |
| P4-03 | Review which workbook values to keep, change, or supply | P4-01, P4-02 |
| P4-04 | Run the workbook according to the approved process | P4-02, P4-03 |
| P4-05 | Simplify the interface for first-time operators | P4-01 |
| P4-06 | Add a right-side step guide | P4-01, P4-05 |
| P4-07 | Verify the complete guided workflow and existing functions | P4-02 through P4-06 |

## P4-01 · Discuss the specifications first

Review each task with the operator before implementation. Use the Slat workbook and its **What it Contains 5 sheets** instructions as the first example. Record the decisions and expected results alongside the tasks.

- **Process instructions.** Agree on where to attach the file, what the app can propose from it, and which decisions or steps need confirmation. Confirm when the Slat run should calculate power, select a motor and price, and calculate the final cost.
- **Workbook values.** Agree on how the app should identify inputs in cells without formulas, when to offer the workbook’s current value, and how to handle blank cells that the operator needs to fill.
- **Interface.** Walk through the screen with a first-time operator and agree on the order and wording of the main buttons.
- **Right-side guide.** Agree on what the guide should show for the current step, a blocked step, and a completed step.

**Accept when** the operator confirms the workflow, the first workbook example, and the behavior to test. Implementation follows this discussion.

### Confirmed decisions

- Show **Process instructions** in **Workflow Designer** and again before generating the workbook. The generation screen shows the attached instruction file and the steps that will run.
- Review every writable workbook cell referenced by a formula, including cells referenced from another worksheet. Show the cell address and its current value. Offer **Keep workbook value** when it has a value and **Change value** when the operator wants a replacement. Surface referenced blanks for review.
- Skip prompts for cells that contain their own formula, even when other formulas reference them. Follow those dependencies to find their underlying input cells and show each input cell once.
- Keep the agreed plain-language page flow and right-side **Show steps** guide.

The review should distinguish an intentionally blank input from one the approved process needs before it can continue. The Slat pilot will use the confirmed process sequence to verify the review and the generation screen before implementation is called complete.

## P4-02 · Attach and review process instructions

Use the existing **Process instructions** upload and node in **Workflow Designer**. Let the operator select the file for the costing workflow and see which file version is attached. Show that file and the approved steps before workbook generation. Propose an ordered list of steps from that file, with the supporting instruction, workbook cells, and any required inputs or decisions. Let the operator correct and save those steps for the workflow.

**Accept when** an operator can attach the Slat instructions, review the proposed steps, and reopen the saved workflow with the approved steps and file version.

**Implemented and tested.** A saved workflow displays its instruction filename and version. Operators can propose steps from the file, edit and reorder them, and save an approved plan. The plan reopens from the workflow library, appears before workbook generation, and is included in the run audit. Chromium verified saving and reopening, and the Slat LibreOffice test verified the approved plan in the exported audit.

## P4-03 · Ask which workbook values to keep or change

When reviewing a run, show the existing workbook value and the proposed RFQ or catalog value where available. Present these choices for writable cells referenced by workbook formulas:

- **Keep workbook value** uses the existing value and records that choice.
- **Change value** lets the operator accept a mapped value or enter a verified replacement and its unit.
- **Enter a required value** appears when the process needs a value and the workbook cell is blank.

Identify input cells from workbook formula references, including cross-sheet references and dependencies reached through formula cells. Use the mapping and approved process steps to identify which inputs need values to proceed. Protect formula cells and skip prompts for them. Keep each decision tied to its workbook and cell in the review and audit.

**Accept when** the operator can keep one existing value, replace another, and supply a required blank value, with those decisions reflected in the calculated workbook and audit.

**Implemented and tested.** The costing review lists the workbook’s referenced input cells once and shows current values, including blanks. Operators can keep an existing value, enter a replacement, or keep the remaining values together. Formula-linked cells with their own formulas stay protected. The Slat template yielded 208 input cells. Calculation tests verified the original formulas, the kept and replaced values, and the audit. Reference patterns the workbook reader cannot resolve are shown for manual checking.

## P4-04 · Run the approved process in order

Use the existing LibreOffice calculation engine on an isolated workbook copy. Run the approved steps in sequence, apply approved inputs at their steps, and recalculate where the process needs intermediate results. Pause at the specific missing input or decision and resume after it is resolved. Validate the agreed output cells and export the resulting workbook with a record of the completed steps.

**Accept when** the Slat example can pause at a required decision, resume with the approved value, and produce the expected workbook output and audit.

**Implemented and tested.** The runner saves completed steps and resumes a paused run from its current step. It recalculates intermediate formula cells with LibreOffice, asks for missing inputs in the workbook’s units, and shows intermediate values before requesting a decision. The Slat demo verified both pauses, the exported workbook formulas and totals, and the audit’s recorded reads, writes, and decisions. Playwright verified reopening a paused run from Run history, confirming the step, and downloading the workbook.

## P4-05 · Simplify the single-page interface

Use plain-language buttons that show the action to take, such as **Upload RFQ**, **Review values**, **Approve and calculate**, and **Download workbook**. Put everyday actions in order and group advanced controls so the current step is easy to find. Check the existing workflow designer, manual and formula mappings, catalog review, multi-product runs, and downloads as part of the UI work.

**Accept when** a first-time operator can follow the on-screen commands from RFQ upload to the result, and existing workflows pass regression checks.

**Implemented and tested.** The existing Workflow Designer stays at the top. Below it, the costing step bar links to RFQ upload, value review, approval and calculation, and downloads. The review table includes search, a filter for inputs that need attention, and inline numeric and source-unit edits. Workbook mapping controls and Advanced setup are collapsible. Playwright verified desktop and narrow layouts, formula mappings, multi-product review and ZIP downloads, single-product calculations, and resuming a paused run. The Python regression suite passed with LibreOffice enabled.

## P4-06 · Add a right-side step guide

**Deferred.** P4-07 uses the step bar and on-page controls from P4-05. Revisit the side guide if operators need more help finding the next action.

Add a **Show steps** button that opens a right-side panel on the same page. Show the ordered steps, highlight the current one, and explain in plain language what to click or enter. If the run is blocked, identify the missing item and link to the relevant control. Let the operator close and reopen the guide during the run.

**Accept when** the guide helps an operator find the next action, resolve a blocker, and return to the correct step.

## P4-07 · Verify the complete guided workflow

Test the Slat workflow from attaching instructions through keeping or changing values, completing an intermediate calculation, resolving a blocked step, and downloading the workbook. Verify the original formulas and the audit record. Run the existing single-product and multi-product regression tests.

**Accept when** the approved instructions drive the expected sequence and the operator can complete the run from the guided interface.

**Automated verification complete.** Playwright loaded the Slat workflow with its saved instructions, changed one workbook value, kept the remaining values, and approved the calculation in the browser. The run paused for the motor-power decision, reopened from Run history, resumed, and produced an Excel workbook and audit. The audit recorded the value choices and the decision note. The LibreOffice acceptance tests also checked a missing-input pause, preserved formulas and the source workbook, and compared final values for two demo RFQs. The multi-product browser test checked partial output, retry, and the combined ZIP. The live Codex test is opt-in, and first-time operator usability has not been assessed.
