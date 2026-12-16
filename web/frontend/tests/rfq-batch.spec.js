import { showLegacyPanels } from "./legacy-panels.js";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";

const python = process.env.COSTING_PYTHON || fileURLToPath(new URL("../../../.venv/bin/python", import.meta.url));

function workbook(multiplier, retry) {
  return execFileSync(python, ["-c", `
import sys
from openpyxl import Workbook
book = Workbook()
sheet = book.active
sheet.title = "Costing"
sheet.append(["Length", "m", None])
sheet["C2"] = "=C1*" + sys.argv[1]
if sys.argv[2] == "true":
    book.create_sheet("Batch retry fixture")
from io import BytesIO
out = BytesIO()
book.save(out)
sys.stdout.buffer.write(out.getvalue())
`, String(multiplier), String(retry)]);
}

test("one RFQ calculates two workbooks, retries one product, and downloads the RFQ ZIP", async ({ page, request }, testInfo) => {
  async function post(path, data, status = 201) {
    const response = await request.post(path, { data });
    expect(response.status(), await response.text()).toBe(status);
    return response.json();
  }
  async function upload(kind, name, bytes) {
    const response = await request.post(`/api/uploads?${new URLSearchParams({ kind, filename: name })}`, {
      data: bytes, headers: { "Content-Type": "application/octet-stream" },
    });
    expect(response.status(), await response.text()).toBe(201);
    return (await response.json()).upload_id;
  }

  const rfq = await upload("rfq", "batch-demo.txt", Buffer.from("Slat conveyor: 2 m\nEMS: 3 m\nTransfer car"));
  const scenarios = [
    { id: "slat", name: "Slat conveyor", length: 2, multiplier: 10, workflow: "Slat batch workflow" },
    { id: "ems", name: "EMS", length: 3, multiplier: 100, workflow: "EMS batch workflow" },
    { id: "transfer", name: "Transfer car" },
  ];
  const extraction = await post(`/api/analysis/rfqs/${rfq}/extractions`, {
    provider: "test",
    items: scenarios.map((item, index) => {
      const location = `line ${index + 1}`;
      return { id: item.id, name: item.name, citations: [{ location, quote: item.name }],
        requirements: item.length ? [{ id: `${item.id}-length`, label: "Length", candidates: [
          { number: String(item.length), unit: "m", citations: [{ location, quote: `${item.length} m` }] },
        ] }] : [] };
    }),
  });
  const proposals = new Map();
  for (const item of scenarios.slice(0, 2)) {
    const template_id = await upload("template", `${item.id}-batch.xlsx`, workbook(item.multiplier, item.id === "ems"));
    await post("/api/mappings/draft", { template_id, fields: [
      { label: "Cost", sheet: "Costing", cell: "C2", role: "output" },
    ] });
    const kinds = ["rfq", "template", "analyzer", "approval", "engine", "output"];
    await post("/api/workflows?reusable=1", { name: item.workflow, nodes: kinds.map((kind) =>
      ({ id: kind, kind, x: 0, y: 0, ref: kind === "template" ? template_id : "" })),
    edges: [["rfq", "analyzer"], ["template", "analyzer"], ["analyzer", "approval"], ["approval", "engine"],
      ["engine", "output"]].map(([source, target]) => ({ source, target })) });
    proposals.set(item.id, await post(`/api/analysis/extractions/${extraction.extraction_id}/mappings`, {
      template_id, item_id: item.id, proposed_family: item.name, fields: [
        { requirement_id: `${item.id}-length`, sheet: "Costing", cell: "C1", label_cell: "A1",
          unit_cell: "B1", expected_unit: "m" },
      ],
    }));
  }

  await page.route("**/codex-mapping", (route) => route.fulfill({ json: proposals.get(route.request().postDataJSON().item_id) }));
  await showLegacyPanels(page);
  await page.goto("/#ai-analysis");
  await page.locator("#ai-rfq").selectOption(rfq);
  await page.getByRole("button", { name: "Open job for this RFQ" }).click();
  const job = page.locator("#rfq-job-review");
  const card = (id) => job.locator(`[data-item-id="${id}"]`);
  for (const item of scenarios.slice(0, 2)) {
    const product = card(item.id);
    await product.getByRole("combobox", { name: "Saved workflow" }).selectOption({ label: item.workflow });
    await product.getByRole("button", { name: "Save assignment" }).click();
    await product.getByRole("button", { name: "Propose workbook mapping" }).click();
    await product.getByRole("checkbox", { name: `Select ${item.name} for calculation` }).check();
  }
  await expect(card("transfer").getByRole("status").filter({ hasText: "Needs workflow" })).toBeVisible();
  await expect(card("transfer").getByRole("checkbox")).toBeDisabled();
  await job.getByRole("button", { name: "Review selected products" }).click();
  await expect(job.getByText("Length · Costing!C1 · 2 m · line 1")).toBeVisible();
  await expect(job.getByText("Length · Costing!C1 · 3 m · line 2")).toBeVisible();
  await job.getByRole("button", { name: "Approve and calculate selected products" }).click();
  await expect(card("slat").getByRole("link", { name: "Download product workbook" })).toBeVisible({ timeout: 45000 });
  await expect(card("ems").getByText("Synthetic temporary LibreOffice failure.", { exact: true })).toBeVisible();
  await expect(job.getByText("Partially costed · 1 of 3 products complete.")).toBeVisible();
  await expect(job.getByRole("link", { name: "Download RFQ ZIP" })).toBeVisible();
  const steps = page.getByRole("navigation", { name: "Costing steps" });
  await expect(steps.getByRole("button", { name: "Download workbook" })).toHaveAttribute("aria-current", "step");
  await expect(page.locator("#costing-result").getByRole("link", { name: "Download RFQ ZIP" })).toBeVisible();
  const slatOutput = await card("slat").getByRole("link", { name: "Download product workbook" }).getAttribute("href");

  await page.reload();
  await job.getByRole("button", { name: "Expand Multi-product RFQ" }).click();
  await job.getByRole("combobox", { name: "Saved RFQ job" }).selectOption({ label: "batch-demo.txt · Extraction v1" });
  await job.getByRole("button", { name: "Open saved job" }).click();
  await card("ems").getByRole("button", { name: "Retry this product" }).click();
  await expect(job.getByText("Partially costed · 2 of 3 products complete.")).toBeVisible({ timeout: 45000 });
  await expect(card("slat").getByRole("link", { name: "Download product workbook" })).toHaveAttribute("href", slatOutput);
  await card("ems").getByText("Calculated outputs", { exact: true }).click();
  await expect(card("ems").getByText("Costing!C2 · 300", { exact: true })).toBeVisible();
  const pending = page.waitForEvent("download");
  await job.getByRole("link", { name: "Download RFQ ZIP" }).click();
  const download = await pending;
  const file = testInfo.outputPath("rfq-job.zip");
  await download.saveAs(file);
  const contents = JSON.parse(execFileSync(python, ["-c", `
import json, sys
from io import BytesIO
from zipfile import ZipFile
from openpyxl import load_workbook
with ZipFile(sys.argv[1]) as package:
    summary = json.loads(package.read("rfq-job-summary.json"))
    outputs = []
    for item in summary["products"]:
        if "workbook" in item:
            data = package.read(item["workbook"])
            values = load_workbook(BytesIO(data), data_only=True)
            formulas = load_workbook(BytesIO(data))
            audit = json.loads(package.read(item["audit"]))
            outputs.append([item["id"], values["Costing"]["C2"].value,
                            formulas["Costing"]["C2"].value, audit["approved_inputs"]["job_product"]["item_id"]])
            values.close()
            formulas.close()
    print(json.dumps([summary["status"], [item["status"] for item in summary["products"]], outputs]))
`, file], { encoding: "utf8" }));
  expect(contents).toEqual([
    "partially_costed", ["completed", "completed", "needs_workflow"],
    [["slat", 20, "=C1*10", "slat"], ["ems", 300, "=C1*100", "ems"]],
  ]);
});
