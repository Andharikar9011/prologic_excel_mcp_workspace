# Manual changes on 15 December 2026

| Status | Task | Completed change |
| --- | --- | --- |
| Done | Upload an RFQ in Analyze RFQ | Added an inline upload that automatically selects the uploaded file for extraction. |
| Done | Upload an RFQ in Multi-product RFQ | Added **Upload RFQ** and **Extract and open job** to create a saved job without leaving the panel. |
| Done | Upload a costing workbook during mapping | Added **Upload workbook** beside the workbook selector. The uploaded workbook is selected automatically. |
| Done | Keep value resolution on the review page | Replaced the full-screen dialog with a centered modal and semi-transparent backdrop. |
| Done | Simplify unmapped requirement rows | Made each requirement name expandable and displayed the mapping instruction once. |
| Done | Map a calculated value from RFQ inputs | Added formula mappings with named RFQ variables, source selection, unit checks, and audit evidence. |
| Done | Add formula functions and constants | Added arithmetic functions, powers and roots, factorial, and standard constants. Material properties such as Young’s modulus use an operator-supplied value and unit. |
| Done | Select one or more formula destinations | Added workbook, worksheet, row, and column selectors. One formula can target several cells on the same sheet, across sheets, or in mapped workbooks for the same RFQ job. |
| Done | Add or delete individual destinations | Moved **+ Add destination** beside the cell selectors. Added removal of draft rows and deletion of individual saved destinations. |
| Done | Clarify the workbook unit label | Renamed the field to **Unit of Item used in Workbook**. |
| Done | Recognize metre labels and uploaded Slat layouts | Recognized labels such as `mtr` and used verified Slat layout anchors to offer starter input and output mappings for matching uploads. |
| Done | Save and switch mappings from RFQ Analysis | Added template draft saving, RFQ mapping version creation and selection, and labels for the active versions. |
| Done | Keep entered values while progressing to approval | Added template draft saving directly in **Review and resolve**. Refreshes after saving now retain compatible values and unit confirmations when changing RFQ mapping versions. Approval becomes available once the blockers are cleared. |

## Reference checks

- For conveyor length, `[Number of stations] * [Pitch]` can feed `Calculation sheet!E13` and `Slat Conveyor_Costing_Summary!H17` with output unit `m`. Confirm the destination unit if the workbook label omits it.
- Browser tests verified the upload controls, modal, formula mapping, destination deletion, mapping version selection, and approval readiness. The cross-workbook LibreOffice test verified calculated outputs in two workbooks.
- To start with empty history, use a fresh workspace database and source directory. A private browser window also starts without the previous tab’s review drafts.
