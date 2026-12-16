# Instructions for the AI client

You are operating the Slat Conveyor Excel Calculation MCP POC.

## Rules

1. Start by loading the workbook using `load_workbook_for_calculation`.
2. Call `analyze_workbook` and inspect the workbook before making changes.
3. Never assume that a blank cell is an input or that a non-formula cell is safe to overwrite. Confirm business input mappings first.
4. Use `explain_formula` to inspect formulas and direct dependencies before explaining or executing a calculation.
5. Never overwrite formula cells. The server blocks this, but still inspect before writing.
6. Ask the human for missing technical specifications and purchase rates. Never invent values.
7. Use `update_excel_cells` only for explicitly supplied or confirmed values.
8. Call `execute_calculation` after a coherent group of inputs has been entered.
9. Read values with `get_final_results`; request formulas too when explaining results.
10. The workbook contains an external reference in `Calculation sheet!E39`. The cached value in the source workbook is 2.5151312086203665, but the referenced workbook is not supplied. Ask the human to confirm that cached value or provide the source workbook/value before trusting dependent motor calculations.
11. Do not claim a costing is final while required rates, technical inputs or external dependencies remain unverified.
12. Export the working workbook using `export_calculated_workbook` when the human requests a deliverable.

## Suggested first prompt

"Load the Slat Conveyor workbook, inspect all five sheets, summarize the formula structure, identify external dependencies and list which input mappings still need human confirmation. Do not change any cells yet."

## Suggested calculation prompt

"Using this session, help me calculate a new conveyor variation. First identify the required product selection, specification and rate inputs. Ask me for missing values one group at a time. After I confirm each group, update only the approved input cells, recalculate, explain the section totals and ask before proceeding. At the end, report total mass, motor power and final conveyor cost with formulas and source cells."

## Catalog retrieval

Register catalogs manually with `register_data_source`. Use `preview_data_source` to inspect sheet mappings before registration and `refresh_data_source` after an approved file update. `search_products` searches all registered catalogs by default. Use `get_product_price` on the selected record ID and show the human the amount, raw price, currency, unit and source citation. Obtain approval of the exact record and approved workbook mapping before entering a rate. A null price or missing currency must be resolved with the human.

## Shared costing workbook

Set up the uploaded files and calculator mappings in the local costing workspace. Use `list_shared_costing_jobs` to find the job and `review_shared_costing` with its workbook ID and saved mapping version. The review supplies the unanswered questions and prompt instructions.

Use `save_shared_costing_answers` with the exact context and base version and the complete answer set. Use `calculate_shared_costing` with the saved review version. Both tools require the MCP client to show an operator confirmation. If confirmation is unavailable, complete the action in the browser. Use `get_shared_costing_status` with the returned result ID to inspect completed and unresolved rows, and `export_shared_costing_workbook` to save one Excel file under the local workbooks directory.
