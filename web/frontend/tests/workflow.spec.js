import { expect, test } from "@playwright/test";
import { open } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const demo = (suffix) => fileURLToPath(new URL(
  `../../../data/demo/DEMO_RFQ-${suffix}_Conveyor_and_Motor.xlsx`, import.meta.url,
));

test("the visual workflow calculates two RFQs and exports both results", async ({ page, request }, testInfo) => {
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
      await review.getByRole("button", { name: "Review calculation", exact: true }).click();
      await expect(review.locator("#run-status")).toContainText("Ready for approval");
      await review.getByRole("button", { name: "Approve calculation inputs" }).click();
      await review.getByRole("button", { name: "Run LibreOffice calculation" }).click();
      await expect(review.getByText("calculated and validated", { exact: false })).toBeVisible({ timeout: 45_000 });
      await expect(review.getByText(`Slat Conveyor_Costing_Summary!L23: ${scenario.total}`)).toBeVisible();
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
    await page.goto("/");
    const sections = await page.locator("main > #workflow, main > #ai-analysis, main > #rfq-review, main > #maintenance")
      .evaluateAll((items) => items.map((item) => item.id));
    expect(sections).toEqual(["workflow", "ai-analysis", "rfq-review", "maintenance"]);
    const maintenance = page.locator("#maintenance");
    await expect(maintenance).not.toHaveAttribute("open", "");
    await page.getByRole("button", { name: "Collapse Workflow Designer", exact: true }).click();
    await expect(page.locator("#graph-builder")).toBeHidden();
    await page.getByRole("button", { name: "Expand Workflow Designer", exact: true }).click();
    await expect(page.locator("#graph-builder")).toBeVisible();
    await page.getByRole("button", { name: "Collapse Analyze RFQ", exact: true }).click();
    await expect(page.locator("#ai-extract-form")).toBeHidden();
    await page.getByRole("link", { name: "Analyze RFQ", exact: true }).click();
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
