import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";

const python = process.env.COSTING_PYTHON || fileURLToPath(new URL("../../../.venv/bin/python", import.meta.url));

function workbook(kind) {
  return execFileSync(python, ["-c", `
from io import BytesIO
import sys
from openpyxl import Workbook
book = Workbook()
sheet = book.active
if sys.argv[1] == "rfq":
    sheet.title = "Tool list"
    sheet.append(["Product", "Quantity"])
    sheet.append(["PRB", 3])
    sheet.append([" PRB ", 5])
    sheet.append(["Unknown part", 1])
    other = book.create_sheet("Notes")
    other["B3"] = "Item description"
    other["D3"] = "Required quantity"
    other["E3"] = "UOM"
    other["F3"] = "Length (mm)"
    other["B4"] = "Sample note item"
    other["D4"] = 1
else:
    sheet.title = "Calculator"
    sheet.append([2, "=A1*10"])
out = BytesIO()
book.save(out)
sys.stdout.buffer.write(out.getvalue())
`, kind]);
}

test("shared costing imports two spreadsheets, copies matching answers, allows an override and downloads an Excel summary", async ({page}) => {
  await page.goto("/#ai-analysis");
  const flow = page.locator("#shared-costing");
  await flow.locator(":scope > summary").click();
  await flow.getByLabel("Upload spreadsheet RFQ", {exact: true}).setInputFiles({
    name: "shared-demo-rfq.xlsx", mimeType: "application/octet-stream", buffer: workbook("rfq"),
  });
  await expect(flow.getByRole("status")).toContainText("Uploaded and selected shared-demo-rfq.xlsx");
  await flow.getByLabel("Upload shared costing workbook", {exact: true}).setInputFiles({
    name: "shared-demo-cost.xlsx", mimeType: "application/octet-stream", buffer: workbook("cost"),
  });
  await expect(flow.getByRole("status")).toContainText("Uploaded and selected shared-demo-cost.xlsx");
  const fileCards = flow.locator(".shared-file-card");
  await expect(fileCards).toHaveCount(2);
  const desktopRfq = await fileCards.nth(0).boundingBox();
  const desktopWorkbook = await fileCards.nth(1).boundingBox();
  expect(desktopRfq.y).toBe(desktopWorkbook.y);
  expect(desktopWorkbook.x).toBeGreaterThanOrEqual(desktopRfq.x + desktopRfq.width);
  await page.setViewportSize({width: 390, height: 844});
  const mobileRfq = await fileCards.nth(0).boundingBox();
  const mobileWorkbook = await fileCards.nth(1).boundingBox();
  expect(mobileRfq.x).toBe(mobileWorkbook.x);
  expect(mobileWorkbook.y).toBeGreaterThanOrEqual(mobileRfq.y + mobileRfq.height);
  expect(mobileWorkbook.x + mobileWorkbook.width).toBeLessThanOrEqual(390);
  await page.setViewportSize({width: 1440, height: 1000});

  const rfqSheet = flow.getByRole("combobox", {name: "RFQ sheet", exact: true});
  await expect(rfqSheet.getByRole("option")).toHaveText(["Choose a worksheet", "Tool list", "Notes"]);
  await rfqSheet.selectOption("Notes");
  await expect(flow.getByText("Rows 4–4 · Description B · Quantity D · Unit E")).toBeVisible();
  await rfqSheet.selectOption("Tool list");
  await expect(flow.getByText("Rows 2–4 · Description A · Quantity B")).toBeVisible();
  await expect(flow.getByLabel("Last item row")).toBeHidden();
  await flow.getByText("Edit import settings", {exact: true}).click();
  await expect(flow.getByLabel("Last item row")).toHaveValue("4");
  await flow.getByLabel("Last item row").fill("3");
  await expect(flow.getByText("Rows 2–3 · Description A · Quantity B")).toBeVisible();
  await flow.getByLabel("Last item row").fill("4");
  await flow.getByText("Edit import settings", {exact: true}).click();
  await flow.getByRole("button", {name: "Continue to review values"}).click();
  await expect(flow.getByRole("status")).toContainText("3 imported rows");
  const stages = page.getByRole("navigation", {name: "Costing steps"});
  await expect(stages.getByRole("button", {name: "Review values"})).toHaveAttribute("aria-current", "step");
  await expect(flow.locator(".shared-file-grid")).toBeHidden();
  await stages.getByRole("button", {name: "Upload RFQ"}).click();
  await expect(flow.locator(".shared-file-grid")).toBeVisible();
  await expect(rfqSheet).toHaveValue("Tool list");
  const selectedJob = await flow.getByRole("combobox", {name: "Saved spreadsheet costing job"}).inputValue();
  let duplicateImport = false;
  await page.route("**/api/rfq-jobs/from-spreadsheet", (route) => {
    duplicateImport = true;
    return route.continue();
  });
  await flow.getByRole("button", {name: "Continue to review values"}).click();
  await expect(stages.getByRole("button", {name: "Review values"})).toHaveAttribute("aria-current", "step");
  expect(duplicateImport).toBe(false);
  await expect(flow.locator(".shared-saved-job select")).toHaveValue(selectedJob);

  await page.route("**/suggest-calculators", async (route) => {
    const saved = await page.request.get(route.request().url().replace("/suggest-calculators", "/calculators"));
    const {version, template_sha256} = await saved.json();
    await route.fulfill({json: {base_version: version, template_sha256, warnings: [], pending_products: [
      {row: 4, label: "Unknown part", sheets: [], selected_sheet: null, outputs: [],
        reason: "Choose the worksheet that calculates this product's cost."},
    ], calculators: [
      {id: "prb", label: "PRB", fields: [
        {label: "Length", sheet: "Calculator", cell: "A1", unit: "", role: "input"},
        {label: "Unit cost", sheet: "Calculator", cell: "B1", unit: "INR", role: "output"},
      ]},
    ]}});
  });
  await flow.getByRole("button", {name: "Suggest calculator mappings"}).click();
  await flow.getByText("Unknown part", {exact: true}).click();
  await expect(flow.getByRole("combobox", {name: "Costing sheet", exact: true})).toBeVisible();
  await flow.getByRole("button", {name: "Leave unresolved"}).click();
  await expect(flow.getByLabel("Excel cell", {exact: true}).nth(0)).toHaveValue("A1");
  await expect(flow.getByLabel("Excel cell", {exact: true}).nth(1)).toHaveValue("B1");
  await flow.getByRole("button", {name: "Save reviewed calculators"}).click();
  const unit = flow.getByRole("textbox", {name: "Unit or currency"}).first();
  await expect(unit).toBeFocused();
  await expect(unit).toHaveAttribute("aria-invalid", "true");
  await unit.fill("m");
  await flow.getByRole("button", {name: "Save reviewed calculators"}).click();
  await expect(flow.getByRole("status")).toContainText("Saved calculator mapping version 1");

  await page.route("**/codex-extraction", async (route) => {
    const input = route.request().postDataJSON();
    const review = await page.request.post(route.request().url().replace("/codex-extraction", "/questionnaire"), {data: input});
    const {context, version} = await review.json();
    await route.fulfill({json: {context, base_version: version, suggestions: [
      {question: "mapping", rows: [2], choice: "select", option: "calculator:prb", note: "Codex proposed PRB."},
      {question: "prb:Calculator:A1", rows: [2], choice: "keep", note: "Saved standard workbook value."},
    ]}});
  });
  await expect(flow.getByRole("button", {name: "Fill RFQ values with Codex"})).toBeHidden();
  await expect(flow.getByRole("button", {name: "Review costing questions"})).toBeHidden();
  await flow.getByRole("button", {name: "Continue to approval"}).click();
  await expect(flow.getByRole("button", {name: "Suggest calculator mappings"})).toBeHidden();
  await expect(flow.getByRole("button", {name: "Continue to download"})).toBeDisabled();
  await flow.getByRole("button", {name: "Review costing questions"}).click();
  await expect(flow.getByText("0 rows ready · 3 rows need answers")).toBeVisible();
  await expect(flow.getByRole("button", {name: "Approve and calculate ready rows"})).toBeDisabled();
  await flow.getByRole("button", {name: "Fill RFQ values with Codex"}).click();
  await expect(stages.getByRole("button", {name: "Approve and calculate"})).toHaveAttribute("aria-current", "step");
  await expect(flow.getByText("Review filled.")).toBeVisible();

  const row = flow.locator("details").filter({has: page.locator("summary").filter({hasText: "Row 2 · PRB"})}).last();
  await expect(flow.locator('[data-costing-stage="3"]').getByText("1 rows ready · 2 rows need answers")).toBeVisible();
  await row.locator("summary").click();
  await row.getByRole("button", {name: "Fill answers in 1 matching row"}).click();
  await expect(flow.locator('[data-costing-stage="3"]').getByText("2 rows ready · 1 rows need answers")).toBeVisible();
  await expect(row).toHaveAttribute("open", "");
  const second = flow.locator("details").filter({has: page.locator("summary").filter({hasText: /^Row 3/})}).last();
  await second.locator("summary").click();
  await expect(row).not.toHaveAttribute("open", "");
  await second.getByRole("button", {name: "Change answer"}).last().click();
  await expect(flow.locator('[data-costing-stage="3"]').getByText("1 rows ready · 2 rows need answers")).toBeVisible();
  await expect(second).toHaveAttribute("open", "");
  await second.getByRole("combobox", {name: "Answer", exact: true}).selectOption("enter");
  await expect(second).toHaveAttribute("open", "");
  await second.getByLabel("Value (m)", {exact: true}).fill("3");
  await second.getByRole("button", {name: "Save answer"}).click();
  await expect(second.locator("summary")).toContainText("Ready");
  await expect(second).not.toHaveAttribute("open", "");
  await expect(flow.locator('[data-costing-stage="3"]').getByText("2 rows ready · 1 rows need answers")).toBeVisible();
  await stages.getByRole("button", {name: "Review values"}).click();
  await expect(flow.getByRole("button", {name: "Approve and calculate ready rows"})).toBeHidden();
  await stages.getByRole("button", {name: "Approve and calculate"}).click();
  await expect(flow.locator('[data-costing-stage="3"]').getByText("2 rows ready · 1 rows need answers")).toBeVisible();
  await flow.getByRole("button", {name: "Approve and calculate ready rows"}).click();
  await expect(flow.getByRole("status")).toContainText("2 calculated · 0 blocked · 1 pending");
  await expect(stages.getByRole("button", {name: "Download workbook"})).toHaveAttribute("aria-current", "step");
  await stages.getByRole("button", {name: "Review values"}).click();
  await expect(flow.getByRole("link", {name: "Download shared costing workbook"})).toBeHidden();
  await stages.getByRole("button", {name: "Approve and calculate"}).click();
  await flow.getByRole("button", {name: "Continue to download"}).click();
  const download = page.waitForEvent("download");
  await flow.getByRole("link", {name: "Download shared costing workbook"}).click();
  const artifact = await download;
  expect(artifact.suggestedFilename()).toMatch(/^Costing-.*\.xlsx$/);
  execFileSync(python, ["-c", `
import sys
from io import BytesIO
from pathlib import Path
from openpyxl import load_workbook
book = load_workbook(BytesIO(Path(sys.argv[1]).read_bytes()))
assert book["Finalized Calculations"]["K2"].value == 20
assert book["Costing Summary"]["J2"].value == "=E2*H2"
assert book["Finalized Calculations"]["K3"].value == 30
assert book["Costing Summary"]["E2"].value == 3
assert book["Costing Summary"]["E3"].value == 5
assert book["Costing Summary"]["J3"].value == "=E3*H3"
assert book["Costing Summary"]["K4"].value == "Unresolved"
assert book["Calculator"]["B1"].value == "=A1*10"
`, await artifact.path()]);
});

test("individual product costing supports manual prices, supplementary cells and a separate Codex calculator", async ({page}) => {
  page.setDefaultTimeout(10000);
  await page.goto("/#ai-analysis");
  const flow = page.locator("#shared-costing");
  await flow.locator(":scope > summary").click();
  const upload = (name, kind) => ({name, mimeType: "application/octet-stream", buffer: workbook(kind)});
  await flow.getByLabel("Upload spreadsheet RFQ", {exact: true}).setInputFiles(upload("individual-rfq.xlsx", "rfq"));
  await flow.getByLabel("Upload shared costing workbook", {exact: true}).setInputFiles(upload("individual-main.xlsx", "cost"));
  await expect(flow.getByRole("status")).toContainText("Uploaded and selected individual-main.xlsx");
  await flow.getByRole("combobox", {name: "RFQ sheet", exact: true}).selectOption("Tool list");
  await expect(flow.getByText("Rows 2–4 · Description A · Quantity B")).toBeVisible();
  await flow.getByRole("button", {name: "Continue to review values"}).click();
  await expect(flow.getByRole("status")).toContainText("3 imported rows");
  await page.route("**/suggest-calculators", async (route) => {
    const current = await page.request.get(route.request().url().replace("suggest-calculators", "calculators"));
    const {version, template_sha256} = await current.json();
    const individual = Boolean(route.request().postDataJSON().product_row);
    const calculators = individual ? [{id: "individual", label: "Individual calculator", fields: [
      {label: "Length", sheet: "Calculator", cell: "A1", unit: "m", role: "input"},
      {label: "Unit cost", sheet: "Calculator", cell: "B1", unit: "INR", role: "output"},
    ]}] : [];
    const pending_products = individual ? [] : [
      {row: 2, rows: [2, 3], label: "PRB fallback", sheets: [], selected_sheet: null, outputs: [], reason: "Choose a worksheet."},
      {row: 4, rows: [4], label: "Unknown fallback", sheets: [], selected_sheet: null, outputs: [], reason: "Choose a worksheet."},
    ];
    await route.fulfill({json: {base_version: version, template_sha256, calculators, pending_products, warnings: []}});
  });
  await flow.getByRole("button", {name: "Suggest calculator mappings"}).click();
  const prb = flow.locator("details").filter({has: page.locator("summary").filter({hasText: /^PRB fallback$/})}).last();
  await prb.locator(":scope > summary").click();
  await prb.getByText("Other costing sources", {exact: true}).click();
  await prb.getByText("Enter individual item cost", {exact: true}).click();
  await prb.getByLabel("Unit cost", {exact: true}).fill("100");
  await prb.getByRole("textbox", {name: "Cost currency", exact: true}).fill("INR");
  await prb.getByRole("button", {name: "Save individual cost"}).click();
  await expect(prb.getByText("Saved unit cost: 100 INR")).toBeVisible();
  await prb.getByLabel("RFQ product row").selectOption("3");
  await prb.getByText("Individual product costing workbook", {exact: true}).click();
  await prb.getByLabel("Upload product costing workbook", {exact: true}).setInputFiles(upload("individual-calculator.xlsx", "cost"));
  await expect(prb.getByLabel("Product workbook sheet")).toHaveValue("Calculator");
  await prb.getByRole("button", {name: "Scan workbook with Codex"}).click();
  await prb.getByRole("button", {name: "Save reviewed calculators"}).click();
  await expect(prb.getByLabel("Saved product calculator")).toHaveValue("individual");
  await prb.getByRole("button", {name: "Use calculator for this row"}).click();
  await expect(prb.getByText("Assigned calculator: Individual calculator")).toBeVisible();

  await prb.getByText("Supplementary data or cost sheets", {exact: true}).click();
  await prb.getByLabel("Upload supplementary data or cost workbook", {exact: true}).setInputFiles(upload("individual-data.xlsx", "cost"));
  await expect(flow.getByRole("status")).toContainText("Uploaded and selected individual-data.xlsx");
  await prb.getByRole("button", {name: "Attach supplementary workbook"}).click();
  await expect(prb.getByRole("paragraph").filter({hasText: /^individual-data.xlsx$/})).toBeVisible();

  const unknown = flow.locator("details").filter({has: page.locator("summary").filter({hasText: /^Unknown fallback$/})}).last();
  await unknown.locator(":scope > summary").click();
  await unknown.getByText("Other costing sources", {exact: true}).click();
  await unknown.getByText("Supplementary data or cost sheets", {exact: true}).click();
  await unknown.getByRole("combobox", {name: "Supplementary workbook", exact: true}).selectOption({label: "individual-data.xlsx (version 1)"});
  await unknown.getByRole("button", {name: "Attach supplementary workbook"}).click();
  await unknown.getByLabel("Cost cell", {exact: true}).fill("A1");
  await unknown.getByRole("textbox", {name: "Cost currency", exact: true}).fill("INR");
  await unknown.getByRole("button", {name: "Use supplementary cell as unit cost"}).click();
  await expect(unknown.getByText("Saved unit cost: 2 INR")).toBeVisible();

  await flow.getByRole("button", {name: "Continue to approval"}).click();
  await flow.getByRole("button", {name: "Review costing questions"}).click();
  await expect(flow.getByText("2 rows ready · 1 rows need answers")).toBeVisible();
  const row = flow.locator("details").filter({has: page.locator("summary").filter({hasText: /^Row 3 ·/})}).last();
  await row.locator(":scope > summary").click();
  await row.getByText("Use supplementary data", {exact: true}).click();
  await row.getByLabel("Supplementary cell", {exact: true}).fill("A1");
  await row.getByRole("button", {name: "Find supplementary value"}).click();
  await row.getByRole("button", {name: "Use this supplementary value"}).click();
  await expect(flow.getByText("3 rows ready · 0 rows need answers")).toBeVisible();
  await flow.getByRole("button", {name: "Approve and calculate ready rows"}).click();
  await expect(flow.getByRole("status")).toContainText("3 calculated · 0 blocked · 0 pending");
  const downloaded = page.waitForEvent("download");
  await flow.getByRole("link", {name: "Download shared costing workbook"}).click();
  const artifact = await downloaded;
  execFileSync(python, ["-c", `
import sys
from io import BytesIO
from pathlib import Path
from openpyxl import load_workbook
book = load_workbook(BytesIO(Path(sys.argv[1]).read_bytes()))
final = book["Finalized Calculations"]
assert [final.cell(row, 11).value for row in range(2, 5)] == [100, 20, 2]
assert "individual-data.xlsx" in final["E3"].value
assert "individual-calculator.xlsx" in final["E3"].value
assert "individual-data.xlsx" in final["E4"].value
assert book["Calculator"]["B1"].value == "=A1*10"
`, await artifact.path()]);
  await page.getByRole("navigation", {name: "Costing steps"}).getByRole("button", {name: "Upload RFQ"}).click();
  await flow.getByRole("button", {name: "Open spreadsheet job"}).click();
  await expect(flow.getByText("Review the saved individual costing source.", {exact: true})).toHaveCount(3);
  await flow.getByRole("button", {name: "Continue to approval"}).click();
  await flow.getByRole("button", {name: "Review costing questions"}).click();
  await expect(flow.getByText("3 rows ready · 0 rows need answers")).toBeVisible();
});

test("saved spreadsheet job restores multiple workbooks and edited instructions", async ({page}) => {
  await page.goto("/#ai-analysis");
  const flow = page.locator("#shared-costing");
  await flow.locator(":scope > summary").click();
  const upload = (name, kind) => ({name, mimeType: "application/octet-stream", buffer: workbook(kind)});
  await flow.getByLabel("Upload spreadsheet RFQ", {exact: true}).setInputFiles(upload("setup-rfq.xlsx", "rfq"));
  await flow.getByLabel("Upload shared costing workbook", {exact: true}).setInputFiles(upload("setup-mechanical.xlsx", "cost"));
  await expect(flow.getByRole("status")).toContainText("setup-mechanical.xlsx");
  await flow.getByRole("button", {name: "Add workbook", exact: true}).click();
  await flow.getByLabel("Workbook label", {exact: true}).fill("Electrical");
  await flow.getByLabel("Upload costing workbook", {exact: true}).setInputFiles(upload("setup-electrical.xlsx", "cost"));
  await expect(flow.getByRole("status")).toContainText("setup-electrical.xlsx");
  await flow.getByLabel("Upload workbook instructions").setInputFiles({
    name: "instructions.txt", mimeType: "text/plain", buffer: Buffer.from("Review the electrical costs."),
  });
  const prompt = flow.getByRole("textbox", {name: "Workbook instructions", exact: true});
  await expect(prompt).toHaveValue("Review the electrical costs.");
  await prompt.fill("Review both workbook outputs before transferring values.");
  await flow.getByRole("combobox", {name: "RFQ sheet", exact: true}).selectOption("Tool list");
  await expect(flow.getByText("Rows 2–4 · Description A · Quantity B")).toBeVisible();
  await flow.getByRole("button", {name: "Continue to review values"}).click();
  await expect(flow.getByRole("status")).toContainText("3 imported rows");
  await page.reload();
  await flow.locator(":scope > summary").click();
  await flow.getByRole("combobox", {name: "Saved spreadsheet costing job"}).selectOption({label: "setup-rfq.xlsx · Extraction v1"});
  await flow.getByRole("button", {name: "Open spreadsheet job"}).click();
  await expect(flow.getByRole("status")).toContainText("3 imported rows");
  const revision = "a".repeat(64);
  const workflowDraft = {
    revision,
    plan: {workbooks: [{id: "electrical", label: "Electrical"}], steps: [
      {id: "check", title: "Check electrical inputs", depends_on: [],
        operation: {kind: "inspect", workbook_id: "electrical"},
        checkpoint_before: {kind: "approval", prompt: "Confirm the electrical scope."}},
      {id: "deliver", title: "Final costing", depends_on: ["check"],
        operation: {kind: "export", workbook_id: "electrical"}},
    ]}, assignments: [], issues: ["Confirm the destination mapping."],
  };
  await page.route("**/workbook-plan", (route) => route.fulfill({
    json: route.request().method() === "GET" ? {draft: workflowDraft, stale: false} : workflowDraft,
  }));
  await flow.getByText("Workflow plan", {exact: true}).click();
  await flow.getByRole("button", {name: "Generate workflow plan with Codex"}).click();
  await expect(flow.getByText("Check electrical inputs", {exact: true})).toBeVisible();
  await expect(flow.getByText("Pause before this step · Confirm the electrical scope.")).toBeVisible();
  const paused = {revision, status: "paused", current_step: "check", completed_steps: [],
    checkpoint: {kind: "approval", prompt: "Confirm the electrical scope."}, outputs: [], transfers: []};
  await page.route("**/workbook-plan/run", (route) => {
    expect(route.request().postDataJSON()).toEqual({revision});
    return route.fulfill({json: paused});
  });
  await flow.getByRole("button", {name: "Continue to approval"}).click();
  await flow.getByRole("button", {name: "Approve and run workbook plan"}).click();
  await expect(flow.getByRole("status")).toContainText("Workflow paused at a checkpoint.");
  await page.route("**/workbook-plan/continue", (route) => {
    expect(route.request().postDataJSON()).toEqual({
      revision, step_id: "check", action: "resume", note: "Scope confirmed", values: {},
    });
    return route.fulfill({json: {revision, status: "completed", current_step: null,
      completed_steps: ["check", "deliver"], outputs: [], transfers: []}});
  });
  await page.route(`**/workbook-plan/run/${revision}`, (route) => route.fulfill({json: paused}));
  await page.reload();
  await flow.locator(":scope > summary").click();
  await flow.getByRole("combobox", {name: "Saved spreadsheet costing job"}).selectOption({label: "setup-rfq.xlsx · Extraction v1"});
  await flow.getByRole("button", {name: "Open spreadsheet job"}).click();
  await expect(page.getByRole("navigation", {name: "Costing steps"})
    .getByRole("button", {name: "Approve and calculate"})).toHaveAttribute("aria-current", "step");
  await expect(flow.getByText("Confirm the electrical scope.", {exact: true})).toBeVisible();
  await flow.getByRole("textbox", {name: "Decision note (optional)"}).fill("Scope confirmed");
  await flow.getByRole("button", {name: "Confirm and resume workflow"}).click();
  await expect(flow.getByRole("status")).toContainText("Workflow calculation completed.");
  await expect(page.getByRole("navigation", {name: "Costing steps"})
    .getByRole("button", {name: "Download workbook"})).toHaveAttribute("aria-current", "step");
  await expect(flow.getByRole("link", {name: "Download Electrical · Final costing"}))
    .toHaveAttribute("href", /\/export\/deliver$/);
  await expect(flow.getByRole("link", {name: "Download workflow audit"})).toBeVisible();
  await page.getByRole("navigation", {name: "Costing steps"}).getByRole("button", {name: "Upload RFQ"}).click();
  await expect(prompt).toHaveValue("Review both workbook outputs before transferring values.");
  await expect(flow.getByLabel("Workbook label", {exact: true})).toHaveValue("Electrical");
  await expect(flow.getByRole("combobox", {name: "Costing workbook", exact: true}).locator("option:checked")).toHaveText("setup-electrical.xlsx (version 1)");
  await expect(flow.getByRole("combobox", {name: "Shared costing workbook", exact: true}).locator("option:checked")).toHaveText("setup-mechanical.xlsx (version 1)");
});
