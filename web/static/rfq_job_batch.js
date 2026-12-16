function createJobBatch(job, base) {
  const panel = element("section", undefined, "subsection");
  const status = element("p");
  status.setAttribute("role", "status");
  const confirmation = element("div");
  const actions = element("div", undefined, "form-grid");
  const download = element("a", "Download RFQ ZIP", "download-link");
  download.href = base + "/download";
  const products = new Map();
  const active = new Set(["queued", "preparing", "recalculating", "validating"]);
  let busy = false;
  let pollTimer;
  let refreshing = false;

  const review = jobButton("Review selected products", showConfirmation);
  const refresh = jobButton("Refresh calculation status", refreshStatus);
  actions.append(review, refresh, download);
  panel.append(element("h3", "Approve and calculate"), actions, status, confirmation);

  function ready(product) {
    return product.controller?.preview?.blockers.length === 0
      && !active.has(product.item.status) && product.item.status !== "completed"
      && product.controller.preview.fingerprint !== product.item.approved_fingerprint;
  }

  function renderProduct(product) {
    const { item, selected, caption, links } = product;
    selected.disabled = busy || !ready(product);
    if (!ready(product) && product.controller?.preview) selected.checked = false;
    if (active.has(item.status) || item.status === "completed") selected.checked = false;
    const stage = {
      needs_workflow: "Needs workflow", needs_review: ready(product) ? "Ready for approval" : "Needs review",
      queued: "Queued", preparing: "Preparing workbook", recalculating: "Recalculating in LibreOffice",
      validating: "Validating outputs", completed: "Completed", failed: "Failed", paused: "Waiting for your response",
      approved_for_calculation: "Approved",
    };
    const step = item.result?.process_step;
    caption.textContent = step ? `${stage[item.status]} · Step ${step.step} of ${step.total}` : stage[item.status] || item.status;
    const checkpoint = item.status === "paused" ? JSON.stringify(item.result) : undefined;
    if (checkpoint && checkpoint === product.checkpoint) return;
    product.checkpoint = checkpoint;
    links.replaceChildren();
    if (checkpoint) {
      links.append(processCheckpointForm(item.run_id, item.result, () => {
        item.status = "queued";
        item.result = null;
        update();
        refreshStatus().catch((failure) => { status.textContent = failure.message; });
      }));
    }
    if (item.status === "completed") {
      for (const [label, artifact] of [["Download product workbook", "workbook"], ["Download product audit", "audit"]]) {
        const link = element("a", label, "download-link");
        link.href = `/api/runs/${item.run_id}/download/${artifact}`;
        links.append(link);
      }
      const outputs = Object.entries(item.result?.outputs || {});
      if (outputs.length) {
        const details = element("details");
        details.append(element("summary", "Calculated outputs"));
        const list = element("ul");
        for (const [sheet, cells] of outputs) {
          for (const [cell, output] of Object.entries(cells)) {
            list.append(element("li", `${sheet}!${cell} · ${output.value}`));
          }
        }
        details.append(list);
        links.append(details);
      }
    }
    if (item.status === "failed") {
      if (item.result?.error) links.append(element("p", item.result.error, "error"));
      const retry = jobButton("Retry this product", async () => {
        const result = await postJson(`${base}/items/${item.id}/retry`, {});
        item.status = result.status;
        confirmation.replaceChildren();
        update();
        await refreshStatus();
      });
      retry.disabled = busy;
      links.append(retry);
    }
  }

  function update() {
    for (const product of products.values()) renderProduct(product);
    review.disabled = busy || ![...products.values()].some((product) => ready(product) && product.selected.checked);
    download.hidden = !job.items.some((item) => item.status === "completed");
    const completed = job.items.filter((item) => item.status === "completed").length;
    status.textContent = completed === job.items.length ? "All products costed."
      : completed ? `Partially costed · ${completed} of ${job.items.length} products complete.`
        : job.items.some((item) => active.has(item.status)) ? "Calculation in progress."
          : job.items.some((item) => item.status === "paused") ? "Respond to the paused product step to continue."
            : "Select reviewed products to calculate.";
    if (costingApprovalTarget === panel) {
      if (job.items.some((item) => active.has(item.status) || item.status === "paused")) {
        setCostingStep(3);
      } else if (completed && !busy) {
        const message = completed === 1 ? "1 product workbook is ready." : `${completed} product workbooks are ready.`;
        showCostingDownload(message, download.cloneNode(true));
      }
    }
  }

  async function refreshStatus() {
    if (refreshing || !panel.isConnected) return;
    refreshing = true;
    clearTimeout(pollTimer);
    try {
      const current = await api(base);
      if (!panel.isConnected) return;
      for (const incoming of current.items) {
        const product = products.get(incoming.id);
        if (product && JSON.stringify(incoming.assignment) === JSON.stringify(product.item.assignment)) {
          Object.assign(product.item, {
            status: incoming.status, run_id: incoming.run_id, result: incoming.result,
            approved_fingerprint: incoming.approved_fingerprint,
          });
        }
      }
      update();
    } finally {
      refreshing = false;
      if (panel.isConnected && job.items.some((item) => active.has(item.status))) {
        pollTimer = setTimeout(() => refreshStatus().catch((failure) => {
          status.textContent = failure.message;
        }), 1200);
      }
    }
  }

  async function showConfirmation() {
    const selection = [...products.values()].filter((product) => ready(product) && product.selected.checked);
    if (!selection.length) return;
    const approved = selection.map(({ controller }) => ({
      item_id: controller.itemId, ai: structuredClone(controller.payload.ai),
      prices: structuredClone(controller.payload.prices), workbook_review: structuredClone(controller.payload.workbook_review), fingerprint: controller.preview.fingerprint,
    }));
    confirmation.replaceChildren(element("h4", "Confirm reviewed inputs"));
    for (const { item, controller } of selection) {
      const preview = controller.preview;
      const details = element("details");
      details.open = true;
      details.append(element("summary", `${item.name} · ${item.assignment.workflow_name}`));
      const inputs = element("ul");
      for (const field of preview.fields) {
        inputs.append(element("li", `${field.label} · ${field.target_sheet}!${field.target_cell} · ${resolutionLabel(field.candidates[0])}`));
      }
      for (const rate of preview.catalog_rates) {
        const source = rate.resolution ? resolutionLabel(rate.resolution)
          : `${priceLabel(rate.product)} · ${priceCitation(rate.product)}`;
        inputs.append(element("li", `${rate.field.label} · ${rate.target} · ${source}`));
      }
      for (const link of preview.external) {
        const resolution = link.resolution;
        const value = resolution.kind === "override" ? `${resolution.value} ${resolution.unit}`
          : `${resolution.filename} · ${link.reference.sheet}!${link.reference.cell}`;
        inputs.append(element("li", `${link.sheet}!${link.cell} · ${value}`));
      }
      details.append(inputs);
      for (const change of preview.workbook_values?.decisions || []) {
        inputs.append(element("li", `${change.key} · ${change.action === "keep" ? "Keep" : "Replace with"} ${change.value}`));
      }
      if (preview.workbook_values?.request.keep_remaining) {
        details.append(element("p", `Keep remaining reviewed workbook values · ${preview.workbook_values.kept_count} kept`));
      }
      if (preview.process_plan) details.append(processPlanSummary(preview.process_plan));
      confirmation.append(details);
    }
    const start = jobButton("Approve and calculate selected products", async () => {
      if (selection.some((product, index) => !ready(product) ||
          product.controller.preview.fingerprint !== approved[index].fingerprint)) {
        confirmation.replaceChildren();
        throw new Error("The reviewed inputs changed. Review the selected products again.");
      }
      busy = true;
      setCostingStep(3, jobProducts, panel);
      update();
      try {
        const result = await postJson(base + "/calculate", { products: approved });
        for (const entry of result.products) {
          const product = products.get(entry.item_id);
          Object.assign(product.item, {
            status: entry.status, run_id: entry.run_id,
            approved_fingerprint: approved.find((input) => input.item_id === entry.item_id).fingerprint,
          });
          product.selected.checked = false;
        }
        confirmation.replaceChildren();
        await refreshStatus();
      } finally {
        busy = false;
        update();
      }
    });
    const cancel = jobButton("Cancel approval", () => confirmation.replaceChildren());
    confirmation.append(start, cancel);
  }

  return {
    panel,
    addProduct(item) {
      const row = element("div", undefined, "subsection");
      const selected = element("input");
      selected.type = "checkbox";
      const label = element("label", `Select ${item.name} for calculation`);
      label.className = "job-select";
      label.prepend(selected);
      const caption = element("p");
      caption.setAttribute("role", "status");
      const links = element("div", undefined, "form-grid");
      row.append(label, caption, links);
      const product = { item, selected, caption, links };
      products.set(item.id, product);
      const reviewChanged = () => {
        confirmation.replaceChildren();
        update();
      };
      selected.addEventListener("change", reviewChanged);
      return {
        panel: row, reviewChanged,
        setController(controller) {
          product.controller = controller;
          selected.checked = false;
          reviewChanged();
        },
      };
    },
    resume() {
      update();
      if (job.items.some((item) => active.has(item.status))) {
        refreshStatus().catch((failure) => { status.textContent = failure.message; });
      }
    },
  };
}
