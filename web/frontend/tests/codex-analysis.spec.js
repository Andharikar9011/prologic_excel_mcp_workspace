import { showLegacyPanels } from "./legacy-panels.js";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";

test("Codex saves a synthetic RFQ and proposes a mapping after workbook selection", async ({ page, request }) => {
  test.skip(process.env.COSTING_TEST_CODEX !== "1", "Requires an authenticated local Codex CLI.");
  test.setTimeout(360_000);
  const uploaded = await request.post("/api/uploads?kind=rfq&filename=synthetic-rfq.txt", {
    data: Buffer.from("Quote one slat conveyor. The required slat length is 950 mm."),
    headers: { "Content-Type": "application/octet-stream" },
  });
  expect(uploaded.status()).toBe(201);
  const rfq = await uploaded.json();

  await showLegacyPanels(page);
  await page.goto("/#ai-analysis");
  const analysis = page.locator("#ai-analysis");
  await analysis.locator("#ai-rfq").selectOption(rfq.upload_id, { timeout: 15_000 });
  const extractionResponse = page.waitForResponse((response) =>
    response.url().endsWith(`/api/analysis/rfqs/${rfq.upload_id}/codex`), {timeout: 165_000});
  await analysis.getByRole("button", { name: "Read RFQ with Codex" }).click();
  const extractionResult = await extractionResponse;
  expect(extractionResult.ok(), await extractionResult.text()).toBe(true);
  await expect(analysis.locator("#ai-status")).toContainText("Saved extraction");
  await expect(analysis.locator("#ai-extraction")).toContainText("950 mm");
  await expect(analysis.locator("#ai-extraction")).toContainText("line 1");

  const saved = await request.get(`/api/analysis/rfqs/${rfq.upload_id}/extractions`);
  const { extractions } = await saved.json();
  expect(extractions).toHaveLength(1);

  const builder = page.locator("#graph-builder");
  await builder.locator('.react-flow__node[data-id="rfq"] .graph-ball').dblclick();
  const settings = builder.getByRole("dialog", { name: "Configure RFQ" });
  await settings.getByLabel("Uploaded version").selectOption(rfq.upload_id);
  await settings.getByRole("button", { name: "Close node settings" }).click();
  await builder.getByRole("button", { name: "Finalize Workflow" }).click();
  await expect(builder.getByText("Workflow finalized and saved to the library.")).toBeVisible();
  await builder.getByRole("button", { name: "Run with Codex" }).click();
  await expect(analysis.locator("#ai-template")).toHaveValue("sample");
  await expect(analysis.locator("#ai-map-status")).toContainText("Saved mapping draft", { timeout: 300_000 });
  await expect(analysis.locator("#ai-mapping")).toContainText("Slat Conveyor_Costing_Summary!H13");
});

test("AI costing review resolves missing values and adds their source nodes", async ({ page, request }) => {
  const uploaded = await request.post("/api/uploads?kind=rfq&filename=missing-length.txt", {
    data: Buffer.from("Quote one slat conveyor."),
    headers: { "Content-Type": "application/octet-stream" },
  });
  expect(uploaded.status()).toBe(201);
  const { upload_id: rfq } = await uploaded.json();
  const extraction = await request.post(`/api/analysis/rfqs/${rfq}/extractions`, { data: {
    provider: "test", items: [{
      id: "slat", name: "Slat conveyor", proposed_family: "Slat conveyor",
      citations: [{ location: "line 1", quote: "Quote one slat conveyor." }],
      requirements: [{ id: "length", label: "Slat length", question: "What is the slat length?", candidates: [] }],
    }],
  } });
  expect(extraction.status()).toBe(201);
  const result = await extraction.json();
  const proposal = await request.post(`/api/analysis/extractions/${result.extraction_id}/mappings`, { data: {
    template_id: "sample", item_id: "slat", proposed_family: "Slat conveyor", fields: [{
      requirement_id: "length", sheet: "Slat Conveyor_Costing_Summary", cell: "H13",
      label_cell: "G13", expected_unit: "mm",
    }],
  } });
  expect(proposal.status(), await proposal.text()).toBe(201);
  const mapping = await proposal.json();
  await page.route("**/codex", (route) => route.fulfill({ json: result }));
  await page.route("**/codex-mapping", (route) => route.fulfill({ json: mapping }));
  await showLegacyPanels(page);
  await page.goto("/");
  const builder = page.locator("#graph-builder");
  const settings = builder.getByRole("dialog", { name: "Configure RFQ" });
  await expect(async () => {
    if (!await settings.isVisible()) {
      await builder.locator('.react-flow__node[data-id="rfq"] .graph-ball').dblclick({ timeout: 2000 });
    }
    await expect(settings).toBeVisible({ timeout: 1000 });
  }).toPass({ timeout: 10000 });
  await settings.getByLabel("Uploaded version").selectOption(rfq);
  await settings.getByRole("button", { name: "Close node settings" }).click();
  await builder.getByRole("button", { name: "Finalize Workflow" }).click();
  await expect(builder.getByText("Workflow finalized and saved to the library.")).toBeVisible();
  await builder.getByRole("button", { name: "Run with Codex" }).click();
  const analysis = page.locator("#ai-analysis");
  await analysis.getByRole("button", { name: "Review costing inputs" }).click();
  const dialog = page.getByRole("dialog", { name: "Resolve Slat length" });
  await expect(dialog).toBeVisible();
  const reviewUrl = page.url();
  const modal = await dialog.evaluate((node) => ({
    width: node.offsetWidth, height: node.offsetHeight, viewportWidth: window.innerWidth,
    viewportHeight: window.innerHeight, backdrop: getComputedStyle(node, "::backdrop").backgroundColor,
  }));
  expect(modal.width).toBeLessThan(modal.viewportWidth);
  expect(modal.height).toBeLessThan(modal.viewportHeight);
  expect(modal.backdrop).toBe("rgba(20, 41, 66, 0.42)");
  await dialog.getByRole("button", { name: "Enter a single value" }).click();
  await dialog.getByLabel("Variable value").fill("950");
  await dialog.getByRole("button", { name: "Add Single Value" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(analysis.getByText("Single Value · Slat length", { exact: true })).toBeVisible();
  const row = analysis.locator(".costing-values-table").getByRole("row").filter({ hasText: "Slat length" });
  await analysis.getByLabel("Find a value", { exact: true }).fill("no matching cell");
  await expect(row).toBeHidden();
  await analysis.getByLabel("Find a value", { exact: true }).fill("Slat length");
  await expect(row).toBeVisible();
  await row.getByRole("button", { name: "Edit Slat length in the table" }).click();
  const inTable = analysis.locator(".costing-cell-editor");
  await inTable.getByLabel("Value for Slat length").fill("97.5");
  const sourceUnit = inTable.getByRole("combobox", { name: "Source unit", exact: true });
  await expect(sourceUnit).toHaveValue("mm");
  await sourceUnit.selectOption({ label: "Enter another unit" });
  await inTable.getByLabel("Other source unit").fill("cm");
  await inTable.getByRole("button", { name: "Save value", exact: true }).click();
  await expect(row).toContainText(/975(?:\.0+)? mm/);
  await page.setViewportSize({ width: 390, height: 900 });
  const bounds = await analysis.locator(".costing-values-table").boundingBox();
  expect(bounds.x + bounds.width).toBeLessThanOrEqual(390);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await expect(builder.getByRole("list", { name: "Sources added during review" })).toContainText("Single Value");
  await builder.getByRole("button", { name: "Visual costing workflow" }).click();
  await expect(builder.locator('.react-flow__node[data-id^="review:"]')).toContainText("Single Value");
  await row.getByRole("button", { name: "Change value" }).click();
  await dialog.getByRole("button", { name: "Use supplementary files" }).click();
  await dialog.getByLabel("Upload supplementary workbooks").setInputFiles([
    "DEMO_RFQ-001.xlsx", "DEMO_RFQ-002_Conveyor_and_Motor.xlsx",
  ].map((name) => fileURLToPath(new URL(`../../../data/demo/${name}`, import.meta.url))));
  const picker = dialog.getByRole("combobox", { name: "Supplementary workbook", exact: true });
  await expect(picker.locator("option")).toHaveCount(3);
  await picker.selectOption({ label: "DEMO_RFQ-001.xlsx (version 1)" });
  await dialog.getByRole("button", { name: "Find values" }).click();
  await dialog.getByRole("button", { name: "Use this cell" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(row).toContainText("950 mm");
  await expect(row.getByText("DEMO_RFQ-001.xlsx · RFQ!B4")).toBeVisible();
  expect(page.url()).toBe(reviewUrl);
  await expect(builder.locator('.react-flow__node[data-id^="review:"]')).toHaveCount(2);
  const workbook = analysis.locator(".workbook-values-review");
  await workbook.getByLabel("Find sheet or cell").fill("!F6");
  const input = workbook.getByRole("row").filter({ hasText: "Slat Conveyor_Costing_Summary!F6" });
  await expect(input.getByRole("cell", { name: "1", exact: true })).toBeVisible();
  await input.getByText("Change value", { exact: true }).click();
  await input.getByLabel("New workbook value").fill("2");
  await input.getByRole("button", { name: "Apply replacement" }).click();
  await expect(input.getByText("Replace with 2", { exact: true })).toBeVisible();
  await workbook.getByRole("button", { name: "Keep remaining workbook values" }).click();
  await expect(workbook.getByRole("button", { name: "Review existing values again" })).toBeVisible();

});

test("AI analysis shows Codex sign-in status and waits for browser sign-in", async ({ page }) => {
  let started = false;
  await page.route("**/api/codex/login", (route) => {
    if (route.request().method() === "POST") {
      started = true;
      return route.fulfill({ json: { state: "pending" } });
    }
    return route.fulfill({ json: { state: started ? "signed_in" : "signed_out" } });
  });
  await page.goto("/#ai-analysis");
  const connection = page.locator(".workspace-heading #codex-connection");
  await expect(connection).toHaveAttribute("data-state", "signed_out");
  await expect(connection).toContainText("Codex: Disconnected");
  await connection.click();
  await expect(connection).toHaveAttribute("data-state", "pending");
  await expect(connection).toBeDisabled();
  await expect(connection).toHaveAttribute("data-state", "signed_in");
  await expect(connection).toContainText("Codex: Connected");
  await connection.click();
  await expect(connection).toHaveAttribute("data-state", "signed_in");
  await expect(page.locator("#codex-controls")).toHaveCount(0);
  await expect(page.locator('input[type="password"]')).toHaveCount(0);
});

test("multi-product job assigns workflows and resolves costing inputs inline", async ({ page, request }) => {
  page.setDefaultTimeout(10000);
  const upload = await request.post("/api/uploads?kind=rfq&filename=multi-inline.txt", {
    data: Buffer.from("Slat conveyor 900 mm\nEMS system 1000 mm\nWarranty 12 months"),
    headers: { "Content-Type": "application/octet-stream" },
  });
  const { upload_id: rfq } = await upload.json();
  const extraction = await request.post(`/api/analysis/rfqs/${rfq}/extractions`, { data: {
    provider: "test", items: [
      { id: "slat", name: "Slat conveyor", citations: [{ location: "line 1", quote: "Slat conveyor" }],
        requirements: [
          { id: "slat-length", label: "Slat length", candidates: [
            { number: "900", unit: "mm", citations: [{ location: "line 1", quote: "900 mm" }] },
          ] },
          { id: "warranty", label: "Warranty", candidates: [
            { text: "12 months", citations: [{ location: "line 3", quote: "12 months" }] },
          ] },
        ] },
      { id: "ems", name: "EMS system", citations: [{ location: "line 2", quote: "EMS system" }], requirements: [
        { id: "ems-length", label: "Track length", candidates: [
          { number: "1000", unit: "mm", citations: [{ location: "line 2", quote: "1000 mm" }] },
        ] },
      ] },
    ],
  } });
  expect(extraction.status(), await extraction.text()).toBe(201);
  const saved = await extraction.json();
  for (const label of ["Slat inline", "EMS inline"]) {
    const kinds = ["rfq", "template", "analyzer", "approval", "engine", "output"];
    const workflow = await request.post("/api/workflows?reusable=1", { data: {
      name: label,
      nodes: kinds.map((kind) => ({ id: kind, kind, x: 0, y: 0, ref: kind === "template" ? "sample" : "" })),
      edges: [["rfq", "analyzer"], ["template", "analyzer"], ["analyzer", "approval"], ["approval", "engine"],
        ["engine", "output"]].map(([source, target]) => ({ source, target })),
    } });
    expect(workflow.status(), await workflow.text()).toBe(201);
  }
  const proposal = await request.post(`/api/analysis/extractions/${saved.extraction_id}/mappings`, { data: {
    template_id: "sample", item_id: "slat", proposed_family: "Slat conveyor",
    fields: [{ requirement_id: "slat-length", sheet: "Slat Conveyor_Costing_Summary", cell: "H13",
      label_cell: "G13", expected_unit: "mm" }],
  } });
  expect(proposal.status(), await proposal.text()).toBe(201);
  await page.route("**/codex-mapping", async (route) => route.fulfill({ json: await proposal.json() }));
  await showLegacyPanels(page);
  await page.goto("/#ai-analysis");
  await page.locator("#ai-rfq").selectOption(rfq);
  await page.getByRole("button", { name: "Open job for this RFQ" }).click();
  const job = page.locator("#rfq-job-review");
  const slat = job.locator('[data-item-id="slat"]');
  const ems = job.locator('[data-item-id="ems"]');
  for (const [product, label] of [[slat, "Slat inline"], [ems, "EMS inline"]]) {
    await product.getByRole("combobox", { name: "Saved workflow" }).selectOption({ label });
    await product.getByRole("button", { name: "Save assignment" }).click();
    await expect(product.getByText(`${label} · Bundled conveyor template`)).toBeVisible();
  }
  await slat.getByRole("button", { name: "Propose workbook mapping" }).click();
  const row = slat.getByRole("row").filter({ hasText: "Conveyor length" });
  await row.getByRole("button", { name: "Resolve input" }).click();
  await slat.getByRole("button", { name: "Enter a single value" }).click();
  await slat.getByRole("spinbutton", { name: "Variable value" }).fill("50000");
  await slat.getByRole("textbox", { name: "Source unit" }).fill("mm");
  await job.getByRole("combobox", { name: "Product", exact: true }).selectOption("ems");
  await expect(slat).toBeHidden();
  await job.getByRole("combobox", { name: "Product", exact: true }).selectOption("slat");
  await expect(slat.getByRole("spinbutton", { name: "Variable value" })).toHaveValue("50000");
  await slat.getByRole("button", { name: "Add Single Value" }).click();
  await expect(slat.getByText("Single Value · Conveyor length", { exact: true })).toBeVisible();
  await expect(slat.locator(".costing-values-table").getByRole("row").filter({ hasText: "Conveyor length" })).toContainText("50 m");
  await slat.getByRole("combobox", { name: "Inputs to show" }).selectOption("unmapped");
  await slat.locator("summary").filter({ hasText: /^Warranty$/ }).click();
  await expect(slat.getByText("line 3 · 12 months")).toBeVisible();
  await slat.getByRole("checkbox", { name: /I reviewed these requirements/ }).check();
  await slat.getByRole("combobox", { name: "Inputs to show" }).selectOption("all");
  await slat.getByText("Resolve external link · Calculation sheet!E39", { exact: true }).click();
  const dependency = slat.locator("details").filter({ has: page.getByText("Resolve external link · Calculation sheet!E39", { exact: true }) });
  await dependency.getByRole("combobox", { name: "Resolution" }).selectOption("override");
  await dependency.getByRole("textbox", { name: "Approved value" }).fill("2.5");
  await dependency.getByRole("textbox", { name: "Unit", exact: true }).fill("dimensionless");
  await dependency.getByRole("button", { name: "Save resolution" }).click();
  await expect(slat.getByText("Resolve the external reference at Calculation sheet!E39.", { exact: true })).toHaveCount(0);
  await expect.poll(async () => {
    const report = await request.get("/api/mappings/dependencies?template_id=sample");
    return (await report.json()).external.find((item) => item.cell === "E39").resolution;
  }).toBeNull();
  await slat.getByText("Confirm workbook output and save template mapping", { exact: true }).click();
  await slat.getByRole("textbox", { name: "Output label" }).fill("Costing total");
  await slat.getByRole("textbox", { name: "Output worksheet" }).fill("Slat Conveyor_Costing_Summary");
  await slat.getByRole("textbox", { name: "Output cell" }).fill("L23");
  await slat.getByRole("button", { name: "Save template mapping" }).click();
  await slat.getByRole("button", { name: "Keep remaining workbook values", exact: true }).click();
  await expect(slat.getByText("Ready for your approval.", { exact: true })).toBeVisible();
  await page.reload();
  await job.getByRole("button", { name: "Expand Multi-product RFQ" }).click();
  await job.getByRole("combobox", { name: "Saved RFQ job" }).selectOption({ label: "multi-inline.txt · Extraction v1" });
  await job.getByRole("button", { name: "Open saved job" }).click();
  await expect(slat.getByText("Single Value · Conveyor length", { exact: true })).toBeVisible();
  await slat.getByRole("combobox", { name: "Inputs to show" }).selectOption("unmapped");
  await expect(slat.getByRole("checkbox", { name: /I reviewed these requirements/ })).toBeChecked();
  await page.setViewportSize({ width: 390, height: 900 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await expect(page.locator("dialog.resolution-dialog")).toHaveCount(0);
});

test("RFQs can be uploaded and selected directly in Analyze RFQ", async ({ page, request }) => {
  expect((await request.get("/api/rfq-jobs")).ok()).toBeTruthy();
  await page.goto("/#ai-analysis");
  const panel = page.locator("#ai-analysis");
  const chooser = page.waitForEvent("filechooser");
  await panel.locator("#ai-extract-form").getByRole("button", { name: "Upload RFQ", exact: true }).click();
  await (await chooser).setFiles({
    name: "inline-upload.txt", mimeType: "text/plain", buffer: Buffer.from("Quote one conveyor."),
  });
  await expect(panel.locator("#ai-rfq-upload-status")).toHaveText("Uploaded and selected inline-upload.txt.");
  const picker = panel.getByRole("combobox", { name: "RFQ", exact: true });
  const id = await picker.inputValue();
  expect(id).not.toBe("");
  const evidence = await request.get(`/api/analysis/rfqs/${id}/evidence`);
  expect((await evidence.json()).evidence).toEqual([{ location: "line 1", text: "Quote one conveyor." }]);
  await page.route(`**/api/analysis/rfqs/${id}/codex`, (route) => route.fulfill({
    json: { rfq_id: id, version: 1, extraction: { items: [] } },
  }));
  await panel.getByRole("button", { name: "Read RFQ with Codex" }).click();
  await expect(panel.locator("#ai-status")).toContainText("Saved extraction v1");
});

test("Multi-product RFQ uploads a file and opens its job in place", async ({ page, request }) => {
  await page.route("**/api/analysis/rfqs/*/codex", async (route) => {
    const saved = await request.post(route.request().url().replace(/\/codex$/, "/extractions"), {
      data: { provider: "test", items: [
        { id: "conveyor", name: "Conveyor", citations: [{ location: "line 1", quote: "Conveyor" }] },
      ] },
    });
    await route.fulfill({ response: saved });
  });
  await showLegacyPanels(page);
  await page.goto("/#ai-analysis");
  const job = page.locator("#rfq-job-review");
  await job.getByRole("button", { name: "Expand Multi-product RFQ" }).click();
  const chooser = page.waitForEvent("filechooser");
  await job.getByRole("button", { name: "Upload RFQ", exact: true }).click();
  await (await chooser).setFiles({
    name: "new-job-inline.txt", mimeType: "text/plain", buffer: Buffer.from("Conveyor"),
  });
  await expect(job.locator("#job-upload-status")).toHaveText("Uploaded and selected new-job-inline.txt.");
  await job.getByRole("button", { name: "Extract and open job" }).click();
  await expect(job.locator('[data-item-id="conveyor"]')).toBeVisible();
  await expect(job.locator("#job-picker option:checked")).toHaveText("new-job-inline.txt · Extraction v1");
});

test("the costing workbook can be uploaded and selected in the mapping form", async ({ page, request }) => {
  const uploaded = await request.post("/api/uploads?kind=rfq&filename=workbook-upload-rfq.txt", {
    data: Buffer.from("Conveyor"), headers: { "Content-Type": "application/octet-stream" },
  });
  expect(uploaded.status()).toBe(201);
  const { upload_id: rfq } = await uploaded.json();
  const extracted = await request.post(`/api/analysis/rfqs/${rfq}/extractions`, {
    data: { provider: "test", items: [
      { id: "conveyor", name: "Conveyor", citations: [{ location: "line 1", quote: "Conveyor" }] },
    ] },
  });
  expect(extracted.status()).toBe(201);
  await page.goto("/#ai-analysis");
  await page.locator("#ai-rfq").selectOption(rfq);
  const form = page.locator("#ai-map-form");
  const chooser = page.waitForEvent("filechooser");
  await form.getByRole("button", { name: "Upload workbook", exact: true }).click();
  await (await chooser).setFiles(fileURLToPath(new URL("../../../data/demo/DEMO_RFQ-001.xlsx", import.meta.url)));
  await expect(form.locator("#ai-workbook-upload-status")).toHaveText("Uploaded and selected DEMO_RFQ-001.xlsx.");
  const picker = form.getByRole("combobox", { name: "Costing workbook" });
  const template = await picker.inputValue();
  expect(template).not.toBe("");
  expect(template).not.toBe("sample");
  await page.route("**/codex-mapping", (route) => route.fulfill({
    status: 400, json: { error: "Synthetic mapping response." },
  }));
  const pending = page.waitForRequest("**/codex-mapping");
  await form.getByRole("button", { name: "Propose workbook mapping" }).click();
  expect((await pending).postDataJSON()).toMatchObject({ template_id: template, item_id: "conveyor" });
});

test("unmapped RFQ names can be used in a formula mapped to the workbook", async ({ page, request }) => {
  const costing = await request.post("/api/uploads?kind=template&filename=slat-test-copy.xlsm", {
    data: await readFile(fileURLToPath(new URL("../../../workbooks/input/slat_conveyor_source.xlsm", import.meta.url))),
    headers: { "Content-Type": "application/octet-stream" },
  });
  expect(costing.status()).toBe(201);
  const { upload_id: templateId } = await costing.json();
  const upload = await request.post("/api/uploads?kind=rfq&filename=formula-rfq.txt", {
    data: Buffer.from("Conveyor\nNumber of stations: 15\nPitch: 2500 mm"),
    headers: { "Content-Type": "application/octet-stream" },
  });
  expect(upload.status()).toBe(201);
  const { upload_id: rfq } = await upload.json();
  const extraction = await request.post(`/api/analysis/rfqs/${rfq}/extractions`, { data: {
    provider: "test", items: [{
      id: "slat", name: "Conveyor", citations: [{ location: "line 1", quote: "Conveyor" }],
      requirements: [
        { id: "stations", label: "Number of stations", candidates: [
          { number: 15, citations: [{ location: "line 2", quote: "Number of stations: 15" }] },
        ] },
        { id: "pitch", label: "Pitch", candidates: [
          { number: 2500, unit: "mm", citations: [{ location: "line 3", quote: "2500 mm" }] },
        ] },
      ],
    }],
  } });
  expect(extraction.status(), await extraction.text()).toBe(201);
  const { extraction_id } = await extraction.json();
  const proposal = await request.post(`/api/analysis/extractions/${extraction_id}/mappings`, { data: {
    template_id: templateId, item_id: "slat", proposed_family: "Conveyor", fields: [],
  } });
  expect(proposal.status(), await proposal.text()).toBe(201);
  await page.route("**/codex-mapping", async (route) => route.fulfill({ json: await proposal.json() }));
  await page.goto("/#ai-analysis");
  await page.locator("#ai-rfq").selectOption(rfq);
  const form = page.locator("#ai-map-form");
  await form.locator("#ai-template").selectOption(templateId);
  await form.getByRole("button", { name: "Propose workbook mapping" }).click();
  const mapping = page.locator("#ai-mapping");
  await expect(mapping.locator(".unmapped-list summary")).toHaveText(["Number of stations", "Pitch"]);
  await expect(mapping.getByText("Expand a requirement to map it to a workbook cell.")).toHaveCount(1);
  await page.getByText("Workbook mapping and formulas", { exact: true }).click();
  await mapping.getByText("Add formula mapping", { exact: true }).click();
  const formula = mapping.locator(".formula-form");
  await formula.getByLabel("Calculated input name").fill("Conveyor length");
  await formula.getByRole("combobox", { name: "RFQ variable" }).selectOption("stations");
  await formula.getByRole("button", { name: "Insert variable" }).click();
  await expect(formula.getByRole("textbox", { name: "Formula", exact: true })).toHaveValue("[Number of stations]");
  const formulaInput = formula.getByRole("textbox", { name: "Formula", exact: true });
  await formulaInput.fill("");
  await formula.getByRole("combobox", { name: "Function", exact: true }).selectOption("sqrt");
  await formula.getByRole("button", { name: "Insert function" }).click();
  await expect(formulaInput).toHaveValue("sqrt()");
  await formula.getByRole("combobox", { name: "Constant", exact: true }).selectOption("pi");
  await formula.getByRole("button", { name: "Insert constant", exact: true }).click();
  await expect(formulaInput).toHaveValue("sqrt(pi)");
  await formula.getByText("Custom or material constants", { exact: true }).click();
  await formula.getByRole("button", { name: "Add Young’s modulus" }).click();
  await expect(formula.getByLabel("Constant value")).toHaveValue("");
  await formula.getByLabel("Constant value").fill("200");
  await formulaInput.fill("multiply([Number of stations], sqrt(square([Pitch]))) * "
    + "divide([constant:Young’s modulus], [constant:Young’s modulus])");
  await formula.getByLabel("Source unit for Number of stations").fill("each");
  await formula.getByRole("group", { name: "Destination cell", exact: true })
    .getByRole("button", { name: "+ Add destination", exact: true }).click();
  const destinations = formula.locator(".formula-destination");
  await expect(destinations).toHaveCount(2);
  for (const [index, row] of [17, 9].entries()) {
    const destination = destinations.nth(index);
    await expect(destination.getByRole("combobox", { name: "Workbook", exact: true })).toHaveValue(`slat:${templateId}`);
    await destination.getByRole("combobox", { name: "Worksheet", exact: true }).selectOption("Slat Conveyor_Costing_Summary");
    await destination.getByRole("combobox", { name: "Destination cell row" }).selectOption(String(row));
    await destination.getByRole("combobox", { name: "Destination cell column" }).selectOption("H");
    await destination.getByRole("combobox", { name: "Workbook label cell row" }).selectOption(String(row));
    await destination.getByRole("combobox", { name: "Workbook label cell column" }).selectOption("G");
    await destination.getByLabel("Unit of Item used in Workbook", { exact: true }).fill("m");
  }
  await formula.getByRole("button", { name: "Save formula mapping" }).click();
  const mapped = mapping.getByRole("row").filter({ hasText: "Conveyor length" });
  await expect(mapped).toHaveCount(2);
  for (const row of [17, 9]) await expect(mapped.filter({ hasText: `H${row}` })).toContainText("37.5 m");
  await expect(mapping.locator(".unmapped-list summary")).toHaveCount(0);
  const second = mapped.filter({ hasText: "H9" });
  await second.getByText("Edit formula", { exact: true }).click();
  await second.getByRole("button", { name: "Delete saved destination" }).click();
  await expect(mapped).toHaveCount(1);
  await expect(mapped).toContainText("H17");
  await page.getByRole("button", { name: "Review costing inputs" }).click();
  const review = page.locator("#ai-costing-review");
  await expect(review.getByRole("row").filter({ hasText: "H17" })).toContainText("37.5 m");
  const dialog = page.locator("dialog.resolution-dialog");
  if (await dialog.isVisible()) await dialog.getByRole("button", { name: "Close", exact: true }).click();
  const approve = review.locator("button").filter({hasText: "Approve AI costing inputs"});
  await expect(approve).toBeDisabled();
  await expect(review.getByText("Save a template mapping draft before approving a run.")).toBeVisible();

  await review.getByRole("button", { name: "Save template draft version", exact: true }).click();
  await expect(review.getByText("RFQ mapping v3 · Template mapping v1")).toBeVisible();
  const dependency = await request.post("/api/mappings/dependencies", { data: {
    template_id: templateId, sheet: "Calculation sheet", cell: "E39", value: "2.5151312086203665", unit: "dimensionless",
  } });
  expect(dependency.ok(), await dependency.text()).toBeTruthy();
  await review.getByRole("button", { name: "Review costing inputs" }).click();
  const slatLength = review.getByRole("row").filter({ hasText: "H13" });
  await slatLength.getByRole("button", { name: "Resolve missing value" }).click();
  await dialog.getByRole("button", { name: "Enter a single value" }).click();
  await dialog.getByLabel("Variable value").fill("900");
  await dialog.getByRole("button", { name: "Add Single Value" }).click();
  await review.getByRole("button", { name: "Keep remaining workbook values", exact: true }).click();
  await expect(review.getByText("Ready for your approval.")).toBeVisible();
  await expect(review.getByRole("row").filter({ hasText: "H17" })).toContainText("37.5 m");
  await expect(approve).toBeEnabled();
  const stages = page.getByRole("navigation", {name: "Costing steps"});
  await expect(approve).toBeHidden();
  await stages.getByRole("button", {name: "Approve and calculate"}).click();
  await expect(approve).toBeVisible();
  await stages.getByRole("button", {name: "Review values"}).click();
  await mapping.getByRole("button", { name: "Save RFQ mapping as new version" }).click();
  const versions = mapping.getByRole("combobox", { name: "Saved RFQ mapping version" });
  await expect(versions.locator("option:checked")).toHaveText("Version 4 (in use)");
  await expect(review.getByText("RFQ mapping v4 · Template mapping v1")).toBeVisible();
  await expect(review.getByRole("row").filter({ hasText: "H13" })).toContainText("900 mm");
  await expect(approve).toBeEnabled();
  await versions.selectOption({ label: "Version 3" });
  await mapping.getByRole("button", { name: "Use this version" }).click();
  await expect(mapping.getByText("Using RFQ mapping draft v3.")).toBeVisible();

});
