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

  await page.goto("/#ai-analysis");
  const analysis = page.locator("#ai-analysis");
  await analysis.locator("#ai-rfq").selectOption(rfq.upload_id, { timeout: 15_000 });
  await analysis.getByRole("button", { name: "Extract with Codex" }).click();
  await expect(analysis.locator("#ai-status")).toContainText("Saved extraction", { timeout: 165_000 });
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
  await page.goto("/");
  const builder = page.locator("#graph-builder");
  await builder.locator('.react-flow__node[data-id="rfq"] .graph-ball').dblclick();
  const settings = builder.getByRole("dialog", { name: "Configure RFQ" });
  await settings.getByLabel("Uploaded version").selectOption(rfq);
  await settings.getByRole("button", { name: "Close node settings" }).click();
  await builder.getByRole("button", { name: "Finalize Workflow" }).click();
  await expect(builder.getByText("Workflow finalized and saved to the library.")).toBeVisible();
  await builder.getByRole("button", { name: "Run with Codex" }).click();
  const analysis = page.locator("#ai-analysis");
  await analysis.getByRole("button", { name: "Review costing inputs" }).click();
  const dialog = page.locator("dialog.resolution-dialog");
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Enter a single value" }).click();
  await dialog.getByLabel("Variable value").fill("950");
  await dialog.getByRole("button", { name: "Add Single Value" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(analysis.getByText("950 mm · Single Value · Slat length")).toBeVisible();
  await expect(builder.getByRole("list", { name: "Sources added during review" })).toContainText("Single Value");
  await builder.getByRole("button", { name: "Visual costing workflow" }).click();
  await expect(builder.locator('.react-flow__node[data-id^="review:"]')).toContainText("Single Value");
  const row = analysis.getByRole("row").filter({ hasText: "950 mm · Single Value · Slat length" });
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
  await expect(analysis.getByText("950 mm · DEMO_RFQ-001.xlsx · RFQ!B4")).toBeVisible();
  await expect(builder.locator('.react-flow__node[data-id^="review:"]')).toHaveCount(2);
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
  const panel = page.locator("#ai-analysis");
  const status = panel.locator("#codex-login-status");
  await expect(status).toContainText("Sign in with ChatGPT to use Codex");
  await panel.getByRole("button", { name: "Sign in with ChatGPT" }).click();
  await expect(status).toContainText("Complete sign-in in the browser");
  await expect(status).toContainText("Codex is signed in with ChatGPT");
  await expect(panel.locator('input[type="password"]')).toHaveCount(0);
});
