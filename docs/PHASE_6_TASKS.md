# Phase 6 — Workspace feature changes

Tasks are added and implemented individually as requested.

| Task | Deliverable | Status |
| --- | --- | --- |
| P6-01 | Compact Codex connection toggle | Complete — focused browser test passed |
| P6-02 | Simplify shared costing setup UI | Complete — desktop, mobile layout and shared costing browser test passed |
| P6-03 | Clickable workflow sections | Complete — 14 browser tests passed (including targeted reruns); live Codex test skipped |
| P6-04 | Move RFQ value fill and costing questions to approval | Complete — shared costing browser workflow passed |
| P6-05 | Continue buttons between shared costing stages | Complete — shared costing browser workflow passed |
| P6-06 | Individual product costing sources | Complete — existing and individual-source browser workflows and six backend regressions passed |
| P6-07 | Keep approval rows open while answering | Complete — both shared costing browser tests passed |

## P6-01 · Codex connection toggle

- Remove the Codex sign-in panel and separate sign-in/check buttons.
- Place a small red/green connection toggle at the right of the workspace heading beneath the header.
- Check actual Codex sign-in status on page load. Red means disconnected, green means connected.
- Clicking while disconnected checks authentication and starts ChatGPT browser sign-in if needed. Poll pending sign-in and update the toggle on completion. Clicking while connected refreshes the status.

**Accept when** the old panel is removed and the toggle automatically shows the verified connection state and supports reconnecting.

## P6-02 · Simplify shared costing setup

- Group the two source file selectors and their upload buttons into aligned cards.
- Present the RFQ sheet, detected import settings and primary import action together.
- Give saved jobs a separate row and adapt the layout to narrow screens.
- Preserve upload, import, saved-job and calculation workflows.

**Accept when** the file controls are grouped, the import action is easy to find, and the shared costing browser workflow succeeds.

## P6-03 · Clickable workflow sections

- Make all four stage menu buttons directly navigable, with prerequisite guidance for incomplete stages.
- Move uploads and import to Upload RFQ, mappings and questions to Review values, approval to Approve and calculate, and the finished workbook to Download workbook.
- Preserve entered values and completed results when switching views; keep calculation approvals gated by the existing review rules.

**Accept when** the stage menu switches content, highlights the selected stage, and supports the complete costing flow.

## P6-04 · Approval-stage costing questions

- Move **Fill RFQ values with Codex** and **Review costing questions** to Approve and calculate.
- Keep generated questions, answer editing and final approval together in this stage.
- Keep calculator mapping and workbook calculator setup in Review values. If automatic filling needs mappings first, return to Review values.

**Accept when** both actions are available in stage 3, the questionnaire stays in stage 3, and the completed workbook remains downloadable.

## P6-05 · Continue buttons

- Add a right-aligned Continue button to Upload RFQ, Review values and Approve and calculate.
- Upload continuation imports the selected RFQ if necessary and reuses the existing job when its import settings match.
- Approval continuation opens the download stage once a workbook is ready.

**Accept when** the buttons advance the stage menu, preserve the selected job, and respect calculation readiness.

## P6-06 · Individual product costing sources

- Keep shared workbook sheet discovery as the first option.
- For each RFQ product row, including successfully mapped rows, offer a separately uploaded workbook, a reviewed calculator created with Codex, supplementary data/cost workbooks, or a directly entered unit cost and currency.
- Save source choices per RFQ row, resolve supplementary values from explicit cells, and include the reviewed source and calculated or supplied cost in the exported workbook.
- Preserve the review and approval gate before computing extended costs.

**Accept when** shared and individual sources can be processed together and exported with their evidence.

Verification: The browser test assigns a manual cost, creates and reviews a calculator from an individual workbook using a simulated Codex draft, attaches supplementary data for a calculator input, takes a unit cost from a supplementary cell, calculates, verifies the exported costs and evidence, and reopens the saved job. Live Codex discovery was not exercised.

## P6-07 · Keep approval rows open while answering

Keep the current row and RFQ page when answers refresh. Collapse the row when its final answer is saved or another row is opened.
