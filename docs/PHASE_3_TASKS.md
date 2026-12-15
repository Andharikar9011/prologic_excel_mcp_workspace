# Phase 3 — Single-page, multi-product RFQ costing

An operator uploads one RFQ, assigns each quoted product or system to its own saved workflow and costing workbook, reviews the inputs inline, then calculates the selected products together. The existing per-product approval and LibreOffice calculation paths are the starting point.

The RFQ job, product review, and batch calculation are available in the browser workspace. The partial-run policy and client export contents are recorded below for review.

| Task | Deliverable | Depends on |
| --- | --- | --- |
| P3-01 | Agree on the page flow and multi-product acceptance example | Existing costing workflow |
| P3-02 | Persist an RFQ job and its product-to-workflow assignments | P3-01 |
| P3-03 | Coordinate approval, calculation, retries, and export for an RFQ job | P3-02 |
| P3-04 | Reorder the workspace into a compact single-page workflow | P3-01 |
| P3-05 | Build the inline product assignment and costing review | P3-02, P3-04 |
| P3-06 | Connect batch controls and validate the complete workflow | P3-03, P3-05 |

## P3-01 · Agree on the page flow and demo

- Put the **Workflow Designer** at the top, followed by **Analyze RFQ**, **Review and resolve**, **Approve and calculate**, and **Download**. Put maintenance at the bottom, collapsed by default.
- Choose a demo RFQ with at least two quoteable products that have different costing workbooks and a third product with no saved workflow.
- Confirm the proposed partial-run policy. Operators can calculate selected products that are ready. A job with pending products is labeled **Partially costed**, and the export identifies which products are included and which remain pending.
- **Accept when** the operator approves the page order, demo inputs, partial-run policy, and client export contents.

## P3-02 · Persist the RFQ job and product assignments

- Save a local job tied to one uploaded RFQ revision. Reuse its extraction as the source of the product list. Preserve each product's identity, RFQ citations, and assignment to a saved workflow and its costing template.
- Track each product's review status and link it to its approved run and artifacts. A product without a workflow shows **Needs workflow**. Save assignments so users can reopen a job and resume.
- **Accept when** one RFQ upload can be assigned to two different workflow and workbook pairs, reopened with both assignments intact, and kept open while the operator creates a workflow for the third product.

**Backend foundation implemented.** `POST /api/rfq-jobs` creates or reopens a job for a saved extraction. `GET /api/rfq-jobs` lists jobs, and `GET /api/rfq-jobs/{job_id}` reopens a job with its products and citations. `POST /api/rfq-jobs/{job_id}/items/{item_id}/assignment` sets or clears the workflow using the current job revision. The assignment binds the job's RFQ to the workflow's RFQ slot and records the resolved template and checksum. The saved workflow remains reusable. The browser controls are delivered in the later tasks.

## P3-03 · Coordinate calculation and export in the backend

- Use a single RFQ job action to start the selected products through the existing approval and LibreOffice paths. Bind each approval to the product, workbook, and reviewed inputs. A source or mapping change requires that product to be reviewed again.
- Track results separately. A failed product can be retried on its own, and repeated clicks must avoid starting duplicate runs. Keep successful products and their results available while another product is blocked or fails.
- Provide an RFQ ZIP with each included product's calculated workbook and audit, plus a summary of the included and pending products. Preserve each workbook's formulas and source provenance.
- **Accept when** two selected products calculate from one RFQ, a failed product can be retried on its own, and the downloaded package reflects the actual completion status.

**Backend implemented and tested.** Under `/api/rfq-jobs/{job_id}`, send an item ID, saved AI proposal, and optional value resolutions or price approvals to `POST /review`. Submit selected products and their reviewed fingerprints to `POST /calculate`. The batch validates and saves all selected approvals before any workbook is calculated. Each product has its own run, and repeated submissions reuse that run. Use `POST /items/{item_id}/retry` for a failed product after its approved sources are verified again. `GET /download` packages completed workbooks, audits and external sources alongside an RFQ summary with all product statuses.

The LibreOffice acceptance test covers two different workbooks under one RFQ, an unassigned product, invalid approval rollback, a temporary calculation failure, independent retry, and partial ZIP exports.

## P3-04 · Create the single-page workspace

- Put the collapsible **Workflow Designer** first. Let operators upload sheets, design new workflows, and save or reopen workflows locally without leaving the page.
- Show the active RFQ steps below the designer. Move template mapping, dependency setup, file and catalog management, and run history to collapsible maintenance panels at the bottom.
- **Accept when** the costing flow stays on one page, each major section collapses to a single line, and tables stay within the available page width at desktop and narrow browser sizes.

**Implemented and tested.** The designer, RFQ analysis and review, and collapsed maintenance are arranged on one page. **Save reusable workflow** stores a design without an RFQ and the workflow library reopens it after a reload. Browser tests cover 1440-pixel and 390-pixel layouts, section collapse, and two calculated RFQ exports. A LibreOffice test verifies an RFQ job can bind and calculate a reusable workflow. Inline multi-product review and batch controls follow in P3-05 and P3-06.

## P3-05 · Add inline product assignment and review

- Show each extracted product with its RFQ citation, workflow and template selectors, and readiness status. Allow the operator to open the designer for a missing workflow and return with their assignments intact.
- Put **Product**, **Needs attention**, and **Unmapped requirements** filters beside the review table. Allow direct edits to input values and source and destination units. Keep edits when filters change or rows collapse.
- Use expandable rows for citations, catalog price selection, supplementary files, unmapped requirement acknowledgement, and external dependencies such as `Calculation sheet!E39`. Surface the action for a missing output mapping beside the blocker.
- **Accept when** an operator can assign two workflows, filter and edit a value, resolve a supplementary or external dependency, and acknowledge unmapped requirements in place.

**Implemented and tested.** Operators can create or reopen an RFQ job, assign workflows, and review each product in expandable rows. Product and input filters keep edits in place. The review handles values, units, cited evidence, supplementary workbooks, catalog selections, and external dependencies. External choices are scoped to the product, and applied edits persist across reloads in the same browser tab. Browser coverage includes two workflow assignments, editing and filtering, unmapped acknowledgement, an external override, inline output setup, and reopening the job.

## P3-06 · Connect the batch action and test end to end

- Add **Approve and calculate selected products**, with a summary of the exact products and reviewed inputs being approved. Show progress and errors per product, with workbook downloads and the RFQ ZIP on the same page.
- Verify that the job and review survive a page reload, a blocked product remains visible, and a failed product can be retried independently. Run a single-product regression to confirm the existing calculation path still works.
- **Accept when** an operator uploads an RFQ once, costs two products against different workbooks, sees the third marked **Needs workflow**, and downloads two verified cost sheets and their audits in one ZIP.


**Implemented and tested.** The job page shows the reviewed inputs before batch approval, tracks product progress, supports individual retries, and offers workbook, audit, and combined ZIP downloads. The browser acceptance test used two synthetic costing workbooks and a third product with no saved workflow. It verified an initial partial result, a product-specific retry after reload, both calculated values and original formulas, and the downloaded audits. The partial export policy remains available for operator review under P3-01.
