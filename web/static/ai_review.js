const aiCosting = byId("ai-costing-review");
let reviewController;

function clearAiCosting() {
  reviewController?.dialog?.close();
  reviewController = null;
  aiCosting.replaceChildren();
  window.dispatchEvent(new CustomEvent("costing:resolution-sources", { detail: [] }));
}

function selectField(label, choices) {
  const group = element("label", label);
  const select = element("select");
  for (const [value, text] of choices) select.add(new Option(text, value));
  group.append(select);
  return { group, select };
}

function textField(label, value = "") {
  const group = element("label", label);
  const input = element("input");
  input.value = value;
  input.required = true;
  group.append(input);
  return { group, input };
}

function resolutionLabel(candidate) {
  if (!candidate) return "Needs a value";
  const value = [candidate.value, candidate.currency, candidate.unit].filter(Boolean).join(" ");
  if (candidate.kind === "manual") return `${value} · Single Value · ${candidate.name}`;
  if (candidate.kind === "supplement") return `${value} · ${candidate.filename} · ${candidate.sheet}!${candidate.cell}`;
  return `${value}${candidate.original_unit !== candidate.unit ? ` · from ${candidate.original_value} ${candidate.original_unit}` : ""}`
    + (candidate.citations?.length ? ` · ${candidate.citations.map((entry) => entry.location).join(", ")}` : "");
}

function showAiCosting(mapping, extraction, context) {
  clearAiCosting();
  const panel = element("section", undefined, "subsection");
  panel.append(element("h3", "Review AI costing inputs"));
  const controls = element("div", undefined, "form-grid");
  const start = element("button", "Review costing inputs");
  start.type = "button";
  controls.append(start);
  const status = element("p");
  status.setAttribute("role", "status");
  const content = element("div");
  panel.append(controls, status, content);
  aiCosting.append(panel);
  const graph = context.workflow_id ? latestAiGraph : null;
  const payload = {
    rfq_id: extraction.rfq_id, template_id: mapping.template_id, prices: {},
    ai: { proposal_id: mapping.proposal_id, resolutions: {}, destination_units: {}, supplementary_uploads: [], acknowledge_unmapped: false },
    ...(graph ? { workflow_id: graph.workflow_id, workflow: graph.plan.workflow } : {}),
  };
  const controller = { payload, panel, status, content };
  reviewController = controller;
  start.addEventListener("click", () => refreshAiCosting(controller));
}

async function refreshAiCosting(controller) {
  if (reviewController !== controller) return;
  const { payload, status, content } = controller;
  const revision = controller.revision = (controller.revision || 0) + 1;
  content.replaceChildren();
  status.classList.remove("error");
  status.textContent = "Checking saved RFQ values, rates, and workbook dependencies…";
  try {
    const preview = await postJson("/api/runs/review", payload);
    if (reviewController !== controller || revision !== controller.revision) return;
    const manualSources = [
      ...preview.fields.map((field) => [`${field.target_sheet}!${field.target_cell}`, field.candidates[0]]),
      ...preview.catalog_rates.map((rate) => [rate.target, rate.resolution]),
    ].filter(([, source]) => source?.kind === "manual");
    window.dispatchEvent(new CustomEvent("costing:resolution-sources", { detail: [
      ...preview.ai_review.supplementary_sources.map((source) => ({ kind: "supplement", id: source.upload_id, label: source.filename })),
      ...manualSources.map(([id, entry]) => ({
        kind: "manual", id, label: [entry.name + " ·", entry.original_value, entry.currency, entry.original_unit].filter(Boolean).join(" "),
      })),
    ] }));
    status.textContent = preview.blockers.length ? "Resolve the items below before approval." : "Ready for your approval.";
    if (payload.workflow_id) workflowEvent("approval", status.textContent);
    const table = element("table");
    const header = table.createTHead().insertRow();
    for (const name of ["Workbook input", "Value and source", "Review"]) {
      const heading = element("th", name);
      heading.scope = "col";
      header.append(heading);
    }
    const body = table.createTBody();
    let missing;
    for (const field of preview.fields) {
      const destination = `${field.target_sheet}!${field.target_cell}`;
      draw(field.label, destination, field.expected_unit, field.candidates[0], field.reason, field.alternatives, false, "", field.requires_destination_unit, field.confirmed_destination_unit);
    }
    for (const rate of preview.catalog_rates) {
      const label = rate.product && (rate.resolution ? resolutionLabel(rate.resolution)
        : `${priceLabel(rate.product)} · ${priceCitation(rate.product)}`);
      draw(rate.field.label, rate.target, rate.field.unit, rate.resolution, "", [], true, label);
    }
    function draw(label, destination, unit, source, reason, alternatives, rate = false, display = "", requiresDestinationUnit = false, confirmedDestinationUnit = "") {
      const row = body.insertRow();
      row.insertCell().append(element("strong", label), element("small", destination));
      row.insertCell().append(element("p", display || resolutionLabel(source)), element("small", reason));
      const button = element("button", source || display ? "Change value" : "Resolve missing value", "secondary");
      button.type = "button";
      const field = { label, destination, unit, alternatives, rate, requiresDestinationUnit, confirmedDestinationUnit };
      if (!source && !display) missing ||= field;
      button.addEventListener("click", () => openResolution(controller, preview, field));
      row.insertCell().append(button);
    }
    const wrap = element("div", undefined, "table-wrap");
    wrap.append(table);
    content.append(wrap);
    if (preview.ai_review.unmapped_requirements.length) {
      const details = element("details");
      details.append(element("summary", "Unmapped RFQ requirements"));
      const list = element("ul");
      for (const requirement of preview.ai_review.unmapped_requirements) list.append(element("li", requirement));
      details.append(list);
      const label = element("label", "I reviewed these requirements and will keep them in the audit without writing them to this workbook.");
      const checkbox = element("input");
      checkbox.type = "checkbox";
      checkbox.checked = payload.ai.acknowledge_unmapped;
      checkbox.addEventListener("change", () => {
        payload.ai.acknowledge_unmapped = checkbox.checked;
        refreshAiCosting(controller);
      });
      label.prepend(checkbox);
      details.append(label);
      content.append(details);
    }
    if (preview.blockers.length) {
      const blockers = element("ul");
      for (const reason of preview.blockers) blockers.append(element("li", reason));
      content.append(blockers);
    }
    const approve = element("button", "Approve AI costing inputs");
    approve.type = "button";
    approve.disabled = !!preview.blockers.length;
    approve.addEventListener("click", async () => {
      approve.disabled = true;
      try {
        const run = await postJson("/api/runs/approve", { ...payload, fingerprint: preview.fingerprint });
        status.textContent = `Run ${run.run_id} approved. You can now calculate and export.`;
        if (reviewController !== controller || revision !== controller.revision) return;
        const report = (stage, message) => {
          if (payload.workflow_id) workflowEvent(stage, message, {runId: run.run_id});
          if (stage === "output") loadRunHistory(0);
        };
        report("engine", "Approved. Run the LibreOffice calculation in AI costing review.");
        content.replaceChildren();
        showCalculationAction(run.run_id, content, report);
        loadRunHistory(0);
      } catch (failure) {
        status.textContent = failure.message;
        status.classList.add("error");
        approve.disabled = false;
      }
    });
    content.append(approve);
    if (missing && !controller.prompted) {
      controller.prompted = true;
      openResolution(controller, preview, missing);
    }
  } catch (failure) {
    if (reviewController !== controller || revision !== controller.revision) return;
    status.classList.add("error");
    status.textContent = failure.message;
  }
}

function openResolution(controller, preview, field) {
  const dialog = element("dialog", undefined, "resolution-dialog");
  const { payload } = controller;
  const heading = element("h2", `Resolve ${field.label}`);
  const content = element("div");
  const status = element("p");
  status.setAttribute("role", "status");
  const close = element("button", "Close", "secondary");
  close.type = "button";
  close.addEventListener("click", () => dialog.close());
  const actions = element("div", undefined, "form-grid");
  dialog.append(heading, element("p", `${field.destination} · ${field.unit || "Unit needs review"}`), actions, content, status, close);
  controller.dialog = dialog;
  dialog.addEventListener("close", () => {
    if (controller.dialog === dialog) controller.dialog = null;
    dialog.remove();
  });
  document.body.append(dialog);
  dialog.showModal();

  const destinationUnit = field.requiresDestinationUnit || field.confirmedDestinationUnit
    ? textField("Confirmed workbook unit", field.confirmedDestinationUnit) : null;
  if (destinationUnit) {
    const unitForm = element("form", undefined, "form-grid");
    unitForm.append(element("p", `Check the unit in the workbook before confirming.${field.unit ? ` Proposed unit: ${field.unit}.` : ""}`),
      destinationUnit.group);
    const confirm = element("button", "Confirm workbook unit");
    confirm.type = "submit";
    unitForm.append(confirm);
    dialog.insertBefore(unitForm, actions);
    unitForm.addEventListener("submit", (event) => {
      event.preventDefault();
      if (!saveDestinationUnit()) return;
      dialog.close();
      refreshAiCosting(controller);
    });
  }

  function saveDestinationUnit() {
    if (!destinationUnit) return true;
    const unit = destinationUnit.input.value.trim();
    if (!unit) {
      error(new Error("Enter the unit used by the workbook destination cell."));
      destinationUnit.input.focus();
      return false;
    }
    payload.ai.destination_units[field.destination] = unit;
    return true;
  }

  function error(failure) { status.textContent = failure.message; status.classList.add("error"); }
  function apply(resolution) {
    if (!saveDestinationUnit()) return;
    delete payload.prices[field.destination];
    payload.ai.resolutions[field.destination] = resolution;
    if (resolution.kind === "supplement" && !payload.ai.supplementary_uploads.includes(resolution.upload_id)) {
      payload.ai.supplementary_uploads.push(resolution.upload_id);
    }
    dialog.close();
    refreshAiCosting(controller);
  }
  function mode(name, render) {
    const button = element("button", name, "secondary");
    button.type = "button";
    button.addEventListener("click", () => {
      content.replaceChildren();
      status.textContent = "";
      status.classList.remove("error");
      render();
    });
    actions.append(button);
  }
  function addUnits(form) {
    const unit = textField("Source unit", field.unit);
    form.append(unit.group);
    const currency = field.rate ? textField("Currency code") : null;
    if (currency) {
      currency.input.pattern = "[A-Za-z]{3}";
      form.append(currency.group);
    }
    return () => ({ unit: unit.input.value.trim(), currency: currency?.input.value.toUpperCase() || "" });
  }
  function addSubmit(form, label) {
    const button = element("button", label);
    button.type = "submit";
    form.append(button);
    return button;
  }
  if (field.alternatives.length) mode("Choose an RFQ value", () => {
    for (const [index, item] of field.alternatives.entries()) {
      const button = element("button", `${item.number ?? item.text ?? "Range"} ${item.unit} · ${item.citations[0].location}`, "secondary");
      button.type = "button";
      button.disabled = item.number == null && item.text == null;
      button.addEventListener("click", () => apply({ kind: "rfq", candidate: index }));
      content.append(button);
    }
  });
  mode("Enter a single value", () => {
    const form = element("form", undefined, "form-grid");
    const name = textField("Name", field.label);
    const number = textField(field.rate ? "Product price" : "Variable value");
    number.input.type = "number";
    number.input.step = "any";
    form.append(name.group, number.group);
    const units = addUnits(form);
    addSubmit(form, "Add Single Value");
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      apply({ kind: "manual", name: name.input.value, value: number.input.value, ...units() });
    });
    content.append(form);
  });
  mode("Use supplementary files", () => {
    const upload = element("input");
    upload.type = "file";
    upload.accept = ".xlsx,.xlsm";
    upload.multiple = true;
    const uploadLabel = element("label", "Upload supplementary workbooks");
    uploadLabel.append(upload);
    const added = element("p");
    const picker = selectField("Supplementary workbook", []);
    const search = textField("Find a value by label or cell", field.label);
    search.input.required = false;
    const form = element("form", undefined, "form-grid");
    form.append(picker.group, search.group);
    addSubmit(form, "Find values");
    const results = element("div");
    content.append(uploadLabel, added, form, results);
    function options(selected = "") {
      const files = (window.costingWorkspace?.uploads || []).filter((item) => item.kind === "supplement" && item.is_latest);
      updateOptions(picker.select, "Choose a workbook", files.filter((file) => /\.xls[mx]$/i.test(file.filename)).map(mappingFileOption));
      if (selected) picker.select.value = selected;
    }
    options();
    upload.addEventListener("change", async () => {
      upload.disabled = true;
      let selected = "";
      try {
        for (const file of upload.files) {
          const saved = await api(`/api/uploads?${new URLSearchParams({ kind: "supplement", filename: file.name })}`,
            { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
          if (!payload.ai.supplementary_uploads.includes(saved.upload_id)) payload.ai.supplementary_uploads.push(saved.upload_id);
          selected = saved.upload_id;
          added.textContent = `${payload.ai.supplementary_uploads.length} supplementary upload(s) added to the review.`;
        }
      } catch (failure) { error(failure); }
      finally {
        upload.disabled = false;
        await refreshWorkspace();
        options(selected);
        await refreshAiCosting(controller);
      }
    });
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      try {
        const uploadId = picker.select.value;
        if (!uploadId) throw new Error("Choose a supplementary workbook.");
        const found = await api(`/api/analysis/supplements/${uploadId}/values?${new URLSearchParams({ query: search.input.value })}`);
        results.replaceChildren();
        if (!found.values.length) {
          results.append(element("p", "No values matched. Search by cell, or clear the filter to browse."));
          return;
        }
        const selection = selectField("Cited cell value", found.values.map((item, index) =>
          [index, `${item.sheet}!${item.cell} · ${item.value} · ${item.labels}`]));
        const choice = element("form", undefined, "form-grid");
        choice.append(selection.group);
        const unit = addUnits(choice);
        addSubmit(choice, "Use this cell");
        choice.addEventListener("submit", (event) => {
          event.preventDefault();
          const item = found.values[Number(selection.select.value)];
          apply({ kind: "supplement", upload_id: uploadId, sheet: item.sheet, cell: item.cell, ...unit() });
        });
        results.append(choice);
      } catch (failure) { error(failure); }
    });
  });
  if (field.rate) mode("Search catalog prices", () => {
    const search = textField("Product or model", field.label);
    const form = element("form", undefined, "form-grid");
    form.append(search.group);
    addSubmit(form, "Find catalog rows");
    const results = element("div");
    content.append(form, results);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      try {
        const query = search.input.value.trim();
        const scopes = payload.workflow?.catalogs;
        const searches = scopes === undefined ? [null] : scopes;
        const pages = await Promise.all(searches.map((source) => api(
          `/api/catalogs/search?${new URLSearchParams({ query, ...(source ? { source_id: source } : {}) })}`,
        )));
        results.replaceChildren();
        const usable = pages.flatMap((page) => page.results).filter((item) =>
          item.price !== null && item.currency && item.unit?.toLowerCase() === field.unit.toLowerCase());
        if (!usable.length) {
          results.append(element("p", "No priced matching source row with the required unit. Enter a price or use a supplementary workbook."));
          return;
        }
        for (const item of usable) {
          const button = element("button", `Approve ${priceLabel(item)} · ${priceCitation(item)}`, "secondary");
          button.type = "button";
          button.addEventListener("click", async () => {
            button.disabled = true;
            try {
              const approved = await postJson("/api/rfq/prices", {
                rfq_id: payload.rfq_id, template_id: payload.template_id, mapping_version: preview.mapping_version,
                query, record_id: item.record_id, catalog_sha256: item.source.sha256,
              });
              delete payload.ai.resolutions[field.destination];
              payload.prices[field.destination] = approved.approval_id;
              dialog.close();
              refreshAiCosting(controller);
            } catch (failure) { error(failure); button.disabled = false; }
          });
          results.append(button);
        }
      } catch (failure) { error(failure); }
    });
  });
}
