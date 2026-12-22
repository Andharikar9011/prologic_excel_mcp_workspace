import { showLegacyPanels } from "./legacy-panels.js";
import { expect, test } from "@playwright/test";
import { open } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const demo = (suffix) => fileURLToPath(new URL(
  `../../../data/demo/DEMO_RFQ-${suffix}_Conveyor_and_Motor.xlsx`, import.meta.url,
));

test("the visual workflow calculates two RFQs and exports both results", async ({ page, request }, testInfo) => {
  await showLegacyPanels(page);
  await page.goto("/");
  const builder = page.locator("#graph-builder");
  const rfqNode = builder.locator('.react-flow__node[data-id="rfq"]');
  const templateNode = builder.locator('.react-flow__node[data-id="template"]');
  const uploadPanel = builder.locator(".builder-upload");

  await expect(builder.getByRole("heading", { name: "Workflow Builder", exact: true })).toBeVisible();
  await expect(builder.locator(".react-flow__node")).toHaveCount(6);
  await expect(templateNode).toContainText("Bundled conveyor template");
  await expect(builder.locator(".react-flow__edge")).toHaveCount(5);
  await expect(builder.getByRole("heading", { name: "Upload types" })).toBeVisible();
  await expect(builder.getByRole("heading", { name: "Processing steps" })).toBeVisible();
  await builder.getByRole("button", { name: "Collapse Upload files" }).click();
  await expect(uploadPanel.getByLabel("File category")).toBeHidden();
  await builder.getByRole("button", { name: "Expand Upload files" }).click();
  await expect(uploadPanel.getByLabel("File category")).toBeVisible();
  const rows = await builder.locator(".palette-node").evaluateAll((buttons) => buttons.map((button) => {
    const boundary = button.getBoundingClientRect();
    return [
      button.children[0].getBoundingClientRect().left - boundary.left,
      button.children[1].getBoundingClientRect().left - boundary.left,
      boundary.right - button.children[2].getBoundingClientRect().right,
    ];
  }));
  expect(rows).toHaveLength(10);
  for (const row of rows) row.forEach((offset, index) => expect(offset).toBeCloseTo(rows[0][index]));

  await builder.getByRole("button", { name: "Validate workflow" }).click();
  await expect(builder.getByRole("alert")).toContainText("Choose a current rfq file");
  await expect(builder.getByRole("button", { name: "Run workflow", exact: true })).toBeDisabled();

  // Upload the first RFQ directly in the canvas and the second into the same workspace.
  await uploadPanel.locator('input[type="file"]').setInputFiles(demo("002"));
  await expect(rfqNode).toContainText("DEMO_RFQ-002");
  await builder.getByRole("button", { name: "Close node settings" }).click();
  await expect(page.locator("#maintenance")).not.toHaveAttribute("open", "");
  await page.getByRole("link", { name: "Maintenance", exact: true }).click();
  const files = page.locator("#files");
  await files.getByRole("button", { name: "Expand Workspace files" }).click();
  await files.getByLabel("File category").selectOption("rfq");
  await files.locator('input[type="file"]').setInputFiles(demo("003"));
  await files.getByRole("button", { name: "Upload file", exact: true }).click();
  await expect(files.locator("#upload-status")).toContainText("DEMO_RFQ-003");

  await page.getByText("Template mapping and dependency setup", { exact: true }).click();
  const mapping = page.locator("#mapping");
  await mapping.getByRole("button", { name: "Expand Template mapping" }).click();
  await mapping.getByRole("button", { name: "Load RFQ 002–003 demo mapping" }).click();
  await expect(mapping.locator("#mapping-status")).toContainText("Loaded the six");
  await mapping.getByRole("button", { name: "Save draft version" }).click();
  await expect(mapping.locator("#mapping-status")).toContainText("Saved draft version");

  const dependencies = page.locator("#dependencies");
  await dependencies.getByRole("button", { name: "Expand Supplementary sheets and external links" }).click();
  await dependencies.getByRole("button", { name: "Inspect dependencies" }).click();
  await dependencies.getByLabel("Resolution").selectOption("override");
  await dependencies.getByLabel("Approved value").fill("2.5151312086203665");
  await dependencies.getByLabel("Unit", { exact: true }).fill("dimensionless");
  await dependencies.getByRole("button", { name: "Save resolution" }).click();
  await expect(dependencies.getByText("Saved for review.", { exact: true })).toBeVisible();

  const review = page.locator("#rfq-review");
  const steps = page.getByRole("navigation", { name: "Costing steps" });
  const scenarios = [
    { suffix: "002", motorPower: 23.42, total: 4836776.36 },
    { suffix: "003", motorPower: 26.09, total: 4892825.36 },
  ];
  for (const scenario of scenarios) {
    await test.step(`Finalize and calculate RFQ ${scenario.suffix}`, async () => {
      await builder.getByRole("button", { name: "Visual costing workflow", exact: true }).click();
      if (scenario.suffix !== "002") {
        await rfqNode.locator(".graph-ball").dblclick();
        const settings = builder.getByRole("dialog", { name: "Configure RFQ" });
        const source = settings.getByLabel("Uploaded version");
        const entry = source.locator("option").filter({ hasText: `DEMO_RFQ-${scenario.suffix}` });
        await source.selectOption(await entry.getAttribute("value"));
        await settings.getByRole("button", { name: "Close node settings" }).click();
      }
      await expect(rfqNode).toContainText(`DEMO_RFQ-${scenario.suffix}`);
      await builder.getByRole("button", { name: "Finalize Workflow" }).click();
      await expect(builder.getByText("Workflow finalized and saved to the library.")).toBeVisible();
      if (scenario.suffix === "002") {
        await builder.screenshot({ path: testInfo.outputPath("workflow-canvas.png") });
      }
      await builder.getByRole("button", { name: "Run workflow", exact: true }).click();
      await expect(review.locator("#rfq-status")).toContainText(`DEMO_RFQ-${scenario.suffix}`);
      await expect(steps.getByRole("button", { name: "Review values" })).toHaveAttribute("aria-current", "step");
      await review.getByRole("button", { name: "Review calculation", exact: true }).click();
      await review.getByRole("button", { name: "Keep remaining workbook values", exact: true }).click();
      await expect(review.locator("#run-status")).toContainText("Ready for approval");
      await review.getByRole("button", { name: "Approve calculation inputs" }).click();
      await expect(steps.getByRole("button", { name: "Approve and calculate" })).toHaveAttribute("aria-current", "step");
      await review.getByRole("button", { name: "Calculate workbook" }).click();
      await expect(review.getByText("calculated and validated", { exact: false })).toBeVisible({ timeout: 45_000 });
      await expect(review.getByText(`Slat Conveyor_Costing_Summary!L23: ${scenario.total}`)).toBeVisible();
      await expect(steps.getByRole("button", { name: "Download workbook" })).toHaveAttribute("aria-current", "step");
      await steps.getByRole("button", { name: "Download workbook" }).click();
      const output = page.locator("#costing-result");
      await expect(output.getByRole("link", { name: "Download workbook" })).toBeVisible();
      await expect(output.getByRole("link", { name: "Download audit JSON" })).toBeVisible();
    });
  }

  const comparison = page.locator("#workflow-compare");
  await comparison.getByRole("button", { name: "Expand Compare completed runs" }).click();
  for (const [label, suffix] of [["First run", "002"], ["Second run", "003"]]) {
    const picker = comparison.getByRole("combobox", { name: label, exact: true });
    const option = picker.locator("option").filter({ hasText: `DEMO_RFQ-${suffix}_Conveyor_and_Motor.xlsx` });
    await picker.selectOption(await option.getAttribute("value"));
  }
  await expect(comparison.getByRole("table")).toBeVisible();
  const costs = comparison.getByRole("row").filter({ hasText: "Conveyor cost" });
  for (const item of scenarios) await expect(costs).toContainText(String(item.total));
  const power = comparison.getByRole("row").filter({ hasText: "Motor power" });
  await expect(power).toHaveClass("compare-changed");
  await comparison.screenshot({ path: testInfo.outputPath("rfq-comparison.png") });

  await page.setViewportSize({ width: 390, height: 900 });
  const bounds = await comparison.getByRole("table").boundingBox();
  expect(bounds.x + bounds.width).toBeLessThanOrEqual(390);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);

  const audits = comparison.getByRole("link", { name: "Download audit JSON" });
  const bundles = comparison.getByRole("link", { name: "Download complete ZIP" });
  await expect(audits).toHaveCount(2);
  await expect(bundles).toHaveCount(2);
  for (const [index, scenario] of scenarios.entries()) {
    const response = await request.get(await audits.nth(index).getAttribute("href"));
    expect(response.ok()).toBeTruthy();
    const audit = await response.json();
    expect(audit.approved_inputs.rfq.filename).toContain(`DEMO_RFQ-${scenario.suffix}`);
    expect(audit.calculation.outputs["Calculation sheet"].E74.value).toBeCloseTo(scenario.motorPower, 2);
    expect(audit.calculation.outputs["Slat Conveyor_Costing_Summary"].L23.value).toBe(scenario.total);
    expect(audit.artifacts.workbook.sha256).toMatch(/^[a-f0-9]{64}$/);

    const pending = page.waitForEvent("download");
    await bundles.nth(index).click();
    const download = await pending;
    expect(await download.failure()).toBeNull();
    const artifact = testInfo.outputPath(`rfq-${scenario.suffix}-output.zip`);
    await download.saveAs(artifact);
    const file = await open(artifact);
    try {
      const signature = Buffer.alloc(4);
      await file.read(signature, 0, 4, 0);
      expect(signature).toEqual(Buffer.from([0x50, 0x4b, 0x03, 0x04]));
    } finally {
      await file.close();
    }
  }
});


test("workspace keeps design, review, and maintenance in order on one page", async ({ page }) => {
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await showLegacyPanels(page);
    await page.goto("/");
    const sections = await page.locator("main > #workflow, main > #ai-analysis, main > #rfq-review, main > #maintenance")
      .evaluateAll((items) => items.map((item) => item.id));
    expect(sections).toEqual(["workflow", "ai-analysis", "rfq-review", "maintenance"]);
    const maintenance = page.locator("#maintenance");
    await expect(maintenance).not.toHaveAttribute("open", "");
    await expect(maintenance.locator(":scope > summary")).toHaveText("Advanced setup");
    const steps = page.getByRole("navigation", { name: "Costing steps" });
    await expect(steps.getByRole("button")).toHaveText([
      "1Upload RFQ", "2Review values", "3Approve and calculate", "4Download workbook",
    ]);
    await steps.getByRole("button", { name: "Download workbook" }).click();
    await expect(page.locator("#costing-stage-hint")).toHaveText("Complete a calculation to download its workbook.");
    await steps.getByRole("button", { name: "Upload RFQ" }).click();
    await page.getByRole("button", { name: "Collapse Workflow Designer", exact: true }).click();
    await expect(page.locator("#graph-builder")).toBeHidden();
    await page.getByRole("button", { name: "Expand Workflow Designer", exact: true }).click();
    await expect(page.locator("#graph-builder")).toBeVisible();
    await page.getByRole("button", { name: "Collapse Analyze RFQ", exact: true }).click();
    await expect(page.locator("#ai-extract-form")).toBeHidden();
    await steps.getByRole("button", { name: "Upload RFQ" }).click();
    await expect(page.locator("#ai-extract-form")).toBeVisible();
    const overflow = await page.evaluate(() => {
      if (document.documentElement.scrollWidth <= window.innerWidth) return null;
      return [...document.querySelectorAll("main *")].filter((item) =>
        !item.closest(".react-flow") && item.getBoundingClientRect().right > window.innerWidth)
        .slice(0, 12).map((item) => [item.tagName, item.className, Math.round(item.getBoundingClientRect().right)]);
    });
    expect(overflow).toBeNull();
  }
});


test("designer saves and reopens a reusable workflow before attaching an RFQ", async ({ page }) => {
  await showLegacyPanels(page);
  await page.goto("/");
  const builder = page.locator("#graph-builder");
  await builder.getByLabel("Workflow name").fill("Reusable conveyor design");
  await builder.getByRole("button", { name: "Save reusable workflow" }).click();
  await expect(builder.getByText("Reusable workflow saved to the library.")).toBeVisible();
  await page.reload();
  await builder.getByRole("button", { name: "Workflow library" }).click();
  await builder.locator(".entry").filter({ hasText: "Reusable conveyor design" }).getByRole("button", { name: "Load" }).click();
  await expect(builder.getByText("Saved workflow loaded.")).toBeVisible();
  await expect(builder.getByRole("button", { name: "Run workflow", exact: true })).toBeDisabled();
});

test("workflow designer saves and reopens a process plan with its instructions", async ({ page, request }) => {
  const upload = await request.post("/api/uploads?kind=instructions&filename=slat-process.txt", {
    data: Buffer.from("Confirm the conveyor length before costing."),
    headers: { "Content-Type": "application/octet-stream" },
  });
  expect(upload.status()).toBe(201);
  const { upload_id: instructions } = await upload.json();
  const kinds = ["rfq", "template", "instructions", "analyzer", "approval", "engine", "output"];
  const refs = { template: "sample", instructions };
  const response = await request.post("/api/workflows?reusable=1", { data: {
    name: "Slat with instructions",
    nodes: kinds.map((kind) => ({ id: kind, kind, x: 0, y: 0, ref: refs[kind] || "" })),
    edges: [["rfq", "analyzer"], ["template", "analyzer"], ["instructions", "analyzer"], ["analyzer", "approval"],
      ["approval", "engine"], ["engine", "output"]].map(([source, target]) => ({ source, target })),
  } });
  expect(response.status()).toBe(201);
  const { workflow_id: id } = await response.json();
  await showLegacyPanels(page);
  await page.goto("/");
  const builder = page.locator("#graph-builder");
  const editor = page.locator("#process-plan-editor");
  async function openPlan() {
    await builder.getByRole("button", { name: "Workflow library" }).click();
    await builder.locator(".entry").filter({ hasText: "Slat with instructions" }).getByRole("button", { name: "Load" }).click();
    await editor.getByText("Process instructions and approved steps", { exact: true }).click();
  }
  await openPlan();
  await expect(editor.getByText("slat-process.txt · file v1")).toBeVisible();
  await editor.getByRole("button", { name: "Add step" }).click();
  await editor.getByLabel("Step title", { exact: true }).fill("Confirm length");
  await editor.getByLabel("Action", { exact: true }).fill("Check the conveyor length before costing.");
  await editor.getByLabel("Quote from instructions").fill("Confirm the conveyor length");
  await editor.getByRole("button", { name: "Approve and save process plan" }).click();
  await expect(editor.getByRole("status")).toHaveText("Approved and saved process plan v1.");
  await page.reload();
  await openPlan();
  await expect(editor.getByRole("status")).toHaveText("Using process plan v1.");
  await expect(editor.getByLabel("Step title", { exact: true })).toHaveValue("Confirm length");
  const plan = await request.get(`/api/workflows/${id}/process-plan`);
  expect((await plan.json()).approved.instructions.version).toBe(1);
});

test("a paused process reopens in run history and resumes to a workbook download", async ({ page, request }) => {
  const instructionsText = "Review the calculated motor power before exporting.";
  const headers = { "Content-Type": "application/octet-stream" };
  const instructions = await request.post("/api/uploads?kind=instructions&filename=resume-process.txt", {
    data: Buffer.from(instructionsText), headers,
  });
  const file = await open(demo("002"));
  let upload;
  try {
    upload = await request.post("/api/uploads?kind=rfq&filename=resume-rfq.xlsx", { headers, data: await file.readFile() });
  } finally {
    await file.close();
  }
  expect(upload.status()).toBe(201);
  expect(instructions.status()).toBe(201);
  const refs = { template: "sample", rfq: (await upload.json()).upload_id, instructions: (await instructions.json()).upload_id };
  const preset = await request.get("/api/mappings/draft?preset=conveyor-demo");
  const { fields } = await preset.json();
  expect((await request.post("/api/mappings/draft", { data: {
    template_id: "sample", fields, instructions_id: refs.instructions,
  } })).status()).toBe(201);
  expect((await request.post("/api/mappings/dependencies", { data: {
    template_id: "sample", sheet: "Calculation sheet", cell: "E39", value: "2.5151312086203665", unit: "dimensionless",
  } })).ok()).toBeTruthy();
  const workflow = await request.post("/api/workflows", { data: {
    name: "Motor power checkpoint",
    nodes: ["rfq", "template", "instructions", "analyzer", "approval", "engine", "output"]
      .map((kind, index) => ({ id: kind, kind, x: index * 100, y: 0, ref: refs[kind] || "" })),
    edges: [["rfq", "analyzer"], ["template", "analyzer"], ["instructions", "analyzer"], ["analyzer", "approval"],
      ["approval", "engine"], ["engine", "output"]].map(([source, target]) => ({ source, target })),
  } });
  expect(workflow.status()).toBe(201);
  const { workflow_id: workflowId } = await workflow.json();
  const processPath = `/api/workflows/${workflowId}/process-plan`;
  const source = await (await request.get(processPath)).json();
  expect((await request.post(processPath, { data: {
    expected_version: 0, instructions_sha256: source.instructions.sha256, template_sha256: source.template_sha256,
    steps: [{
      title: "Review motor power", action: instructionsText, decision: "I reviewed the demo motor power.",
      reads: [{ sheet: "Calculation sheet", cell: "E74" }], citations: [{ location: "line 1", quote: instructionsText }],
    }],
  } })).status()).toBe(201);
  await showLegacyPanels(page);
  await page.goto("/");
  const builder = page.locator("#graph-builder");
  await builder.getByRole("button", { name: "Workflow library" }).click();
  await builder.locator(".entry").filter({ hasText: "Motor power checkpoint" }).getByRole("button", { name: "Load" }).click();
  await builder.getByRole("button", { name: "Run workflow", exact: true }).click();
  const review = page.locator("#rfq-review");
  await review.getByRole("button", { name: "Review calculation" }).click();
  const values = review.locator(".workbook-values-review");
  await values.getByLabel("Find sheet or cell").fill("!F6");
  const row = values.getByRole("row").filter({ hasText: "Slat Conveyor_Costing_Summary!F6" });
  await row.getByText("Change value", { exact: true }).click();
  await row.getByLabel("New workbook value").fill("2");
  await row.getByRole("button", { name: "Apply replacement" }).click();
  await expect(row.getByText("Replace with 2")).toBeVisible();
  await values.getByRole("button", { name: "Keep remaining workbook values" }).click();
  const approved = page.waitForResponse((response) => response.url().endsWith("/api/runs/approve"));
  await review.getByRole("button", { name: "Approve calculation inputs" }).click();
  const approval = await approved;
  expect(approval.status()).toBe(201);
  const { run_id: runId } = await approval.json();
  await expect(review.getByText("resume-process.txt", { exact: false })).toBeVisible();
  await review.getByRole("button", { name: "Calculate workbook" }).click();
  await expect.poll(async () =>
    (await (await request.get(`/api/runs/${runId}/calculate`)).json()).status).toBe("paused");

  await showLegacyPanels(page);
  await page.goto("/");
  await page.getByRole("link", { name: "Maintenance", exact: true }).click();
  const history = page.locator("#run-history");
  await expect(history).toBeVisible();
  await history.getByRole("button", { name: "Expand Run history" }).click();
  const run = history.locator("details").filter({ hasText: `Run ${runId} · resume-rfq.xlsx` });
  await run.locator("summary").click();
  await run.getByRole("button", { name: "Open paused process step" }).click();
  await expect(run.getByRole("heading", { name: "Step 1 of 1 · Review motor power" })).toBeVisible();
  await expect(run.getByText("Calculation sheet!E74 ·", { exact: false })).toBeVisible();
  await expect(run.getByRole("link", { name: "Download Excel" })).toHaveCount(0);
  await run.getByRole("checkbox", { name: "I reviewed the demo motor power." }).check();
  await run.getByLabel("Decision note (optional)").fill("Reviewed in the browser.");
  await run.getByRole("button", { name: "Save and resume" }).click();
  const download = run.getByRole("link", { name: "Download Excel" });
  await expect(download).toBeVisible({ timeout: 45_000 });
  expect((await request.get(await download.getAttribute("href"))).status()).toBe(200);
  const response = await request.get(`/api/runs/${runId}/download/audit`);
  expect(response.status()).toBe(200);
  const audit = await response.json();
  expect(audit.approved_inputs.workbook_values.kept.length).toBeGreaterThan(0);
  expect(audit.approved_inputs.workbook_values.decisions).toEqual(expect.arrayContaining([
    expect.objectContaining({ key: "Slat Conveyor_Costing_Summary!F6", action: "change", value: "2" }),
  ]));
  expect(audit.calculation.process_steps[0]).toMatchObject({ confirmed: true, note: "Reviewed in the browser." });
});
