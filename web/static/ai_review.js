const aiCosting = byId("ai-costing-review");
let reviewController;

function clearAiCosting() {
  reviewController?.dialog?.close();
  reviewController = null;
  aiCosting.replaceChildren();
  byId("review-and-resolve").hidden = true;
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
  if (candidate.kind === "workbook") return [candidate.value, candidate.unit, "Workbook value review"].join(" ");
  if (candidate.kind === "formula") return `${candidate.value} ${candidate.unit} · ${candidate.expression}`;
  const value = [candidate.value, candidate.currency, candidate.unit].filter(Boolean).join(" ");
  if (candidate.kind === "manual") return `${value} · Single Value · ${candidate.name}`;
  if (candidate.kind === "supplement") return `${value} · ${candidate.filename} · ${candidate.sheet}!${candidate.cell}`;
  return `${value}${candidate.original_unit !== candidate.unit ? ` · from ${candidate.original_value} ${candidate.original_unit}` : ""}`
    + (candidate.citations?.length ? ` · ${candidate.citations.map((entry) => entry.location).join(", ")}` : "");
}

function reviewSource(candidate) {
  if (!candidate) return "";
  switch (candidate.kind) {
    case "formula": return "Formula";
    case "manual": return `Single Value · ${candidate.name}`;
    case "supplement": return `${candidate.filename} · ${candidate.sheet}!${candidate.cell}`;
    case "workbook": return "Workbook value review";
    default: return ["RFQ", ...(candidate.citations || []).map((entry) => entry.location)].join(" · ");
  }
}

function retainedReview(previous, mapping, extraction) {
  if (!previous || previous.mapping.item_id !== mapping.item_id ||
      previous.mapping.template_id !== mapping.template_id ||
      previous.payload.rfq_id !== extraction.rfq_id || previous.mapping.extraction_id !== mapping.extraction_id) return {};
  const addresses = (draft) => new Map([...draft.fields, ...(draft.derived_fields || [])].map((field) =>
    [`${field.sheet}!${field.cell}`, JSON.stringify([field.requirement_id, field.expression, field.expected_unit])]));
  const before = addresses(previous.mapping);
  const after = addresses(mapping);
  const preserve = (entries) => Object.fromEntries(Object.entries(entries).filter(([key]) => before.get(key) === after.get(key)));
  const used = (draft) => JSON.stringify([...new Set([
    ...draft.fields.map((field) => field.requirement_id),
    ...(draft.derived_fields || []).flatMap((field) => field.operands.map((entry) => entry.requirement_id)),
  ])].sort());
  const ai = previous.payload.ai;
  return {
    resolutions: preserve(ai.resolutions),
    destination_units: preserve(ai.destination_units),
    supplementary_uploads: [...ai.supplementary_uploads],
    acknowledge_unmapped: ai.acknowledge_unmapped && used(previous.mapping) === used(mapping),
  };
}

function showAiCosting(mapping, extraction, context) {
  const previous = reviewController;
  const retained = retainedReview(previous, mapping, extraction);
  clearAiCosting();
  const panel = element("section", undefined, "costing-review-content");
  byId("review-and-resolve").hidden = false;
  openWorkspaceSection("review-and-resolve");
  setCostingStep(2, byId("review-and-resolve"), null);
  const controls = element("div", undefined, "form-grid");
  const start = element("button", "Review costing inputs");
  start.type = "button";
  controls.append(start);
  const status = element("p");
  status.setAttribute("role", "status");
  const content = element("div", undefined, "ai-review-stage-content");
  controls.dataset.costingStage = "2";
  panel.append(controls, status, content);
  aiCosting.append(panel);
  const graph = context.workflow_id ? latestAiGraph : null;
  const payload = {
    rfq_id: extraction.rfq_id, template_id: mapping.template_id, prices: {},
    ai: { proposal_id: mapping.proposal_id, resolutions: {}, destination_units: {}, supplementary_uploads: [], acknowledge_unmapped: false, ...retained },
    ...(graph ? { workflow_id: graph.workflow_id, workflow: graph.plan.workflow } : {}),
    ...(Object.keys(retained).length && previous.payload.workbook_review ? { workbook_review: previous.payload.workbook_review } : {}),
  };
  const requirements = extraction.extraction.items.find((item) => item.id === mapping.item_id)?.requirements || [];
  const controller = { payload, panel, status, content, mapping, context, requirements,
    ...(Object.keys(retained).length ? { search: previous.search, filter: previous.filter } : {}),
    saveMapping(edited) {
      showAiMapping(edited, context);
      showAiCosting(edited, extraction, context);
      aiMappingStatus.textContent = `Saved mapping draft v${edited.version}.`;
    },
  };
  reviewController = controller;
  start.addEventListener("click", () => refreshAiCosting(controller));
  if (previous?.revision && Object.keys(retained).length) refreshAiCosting(controller);
}

async function refreshAiCosting(controller) {
  const inline = Boolean(controller.reviewUrl);
  const active = () => inline ? controller.content.isConnected : reviewController === controller;
  if (!active()) return;
  const { payload, status, content } = controller;
  const revision = controller.revision = (controller.revision || 0) + 1;
  content.replaceChildren();
  controller.preview = null;
  controller.reviewChanged?.();
  status.classList.remove("error");
  status.textContent = "Checking saved RFQ values, rates, and workbook dependencies…";
  try {
    const preview = await postJson(controller.reviewUrl || "/api/runs/review",
      inline ? { item_id: controller.itemId, ai: payload.ai, prices: payload.prices, workbook_review: payload.workbook_review } : payload);
    if (!active() || revision !== controller.revision) return;
    if (!payload.workbook_review) {
      payload.workbook_review = { keep_remaining: false, choices: {} };
      return refreshAiCosting(controller);
    }
    controller.preview = preview;
    if (!inline) {
      content.append(element("p", `RFQ mapping v${controller.mapping.version} · ${preview.mapping_version
        ? `Template mapping v${preview.mapping_version}` : "Template mapping not saved"}`));
    }
    const manualSources = [
      ...preview.fields.map((field) => [`${field.target_sheet}!${field.target_cell}`, field.candidates[0]]),
      ...preview.catalog_rates.map((rate) => [rate.target, rate.resolution]),
    ].filter(([, source]) => source?.kind === "manual");
    if (!inline) window.dispatchEvent(new CustomEvent("costing:resolution-sources", { detail: [
      ...preview.ai_review.supplementary_sources.map((source) => ({ kind: "supplement", id: source.upload_id, label: source.filename })),
      ...manualSources.map(([id, entry]) => ({
        kind: "manual", id, label: [entry.name + " ·", entry.original_value, entry.currency, entry.original_unit].filter(Boolean).join(" "),
      })),
    ] }));
    status.textContent = preview.blockers.length ? "Resolve the items below before approval." : "Ready for your approval.";
    if (!inline && payload.workflow_id) workflowEvent("approval", status.textContent);
    const table = element("table", undefined, "costing-values-table");
    const header = table.createTHead().insertRow();
    for (const name of ["Input", "Value", "Unit", "Source and actions"]) {
      const heading = element("th", name);
      heading.scope = "col";
      header.append(heading);
    }
    const body = table.createTBody();
    let missing;
    const filterableRows = [];
    for (const field of preview.fields) {
      const destination = `${field.target_sheet}!${field.target_cell}`;
      if (field.status === "deferred_to_process") {
        const row = body.insertRow();
        row.insertCell().append(element("strong", field.label), element("small", destination));
        row.insertCell().textContent = "Enter during calculation";
        row.insertCell().textContent = field.expected_unit;
        row.insertCell().append(element("p", "Process step"), element("small", field.reason));
        filterableRows.push({ row, needsAttention: false });
        continue;
      }
      draw(field.label, destination, field.expected_unit, field.candidates[0], field.reason, field.alternatives, false, "", field.requires_destination_unit, field.confirmed_destination_unit, field.formula);
    }
    for (const rate of preview.catalog_rates) {
      const label = rate.product && (rate.resolution ? resolutionLabel(rate.resolution)
        : `${priceLabel(rate.product)} · ${priceCitation(rate.product)}`);
      draw(rate.field.label, rate.target, rate.field.unit, rate.resolution, "", [], true, label);
    }
    function draw(label, destination, unit, source, reason, alternatives, rate = false, display = "", requiresDestinationUnit = false, confirmedDestinationUnit = "", formula = false) {
      const row = body.insertRow();
      row.insertCell().append(element("strong", label), element("small", destination));
      const value = row.insertCell();
      value.textContent = rate ? display || "Needs a price" : source?.value ?? "Needs a value";
      row.insertCell().textContent = unit ? ` ${unit}` : "—";
      const actions = row.insertCell();
      if (!rate && source) actions.append(element("p", reviewSource(source)));
      if (reason) actions.append(element("small", reason));
      const hasQuickEdit = !inline && !rate && !formula && !requiresDestinationUnit && !reason && unit
        && source?.value != null && ["rfq", "manual"].includes(source.kind) && Number.isFinite(Number(source.value));
      if (hasQuickEdit) {
        const edit = element("button", source.value, "secondary costing-cell-value");
        edit.type = "button";
        edit.setAttribute("aria-label", `Edit ${label} in the table`);
        edit.setAttribute("aria-expanded", "false");
        const editorRow = body.insertRow();
        editorRow.hidden = true;
        const cell = editorRow.insertCell();
        cell.colSpan = 4;
        const form = element("form", undefined, "form-grid costing-cell-editor");
        const number = textField(`Value for ${label}`, source.value);
        number.input.type = "number";
        number.input.step = "any";
        const unitOptions = [...new Set([unit, source.original_unit, ...alternatives.map((item) => item.unit)].filter(Boolean))];
        const sourceUnit = selectField("Source unit", [...unitOptions.map((option) => [option, option]), ["", "Enter another unit"]]);
        const customUnit = textField("Other source unit");
        const updateCustomUnit = () => {
          customUnit.group.hidden = Boolean(sourceUnit.select.value);
          customUnit.input.required = !customUnit.group.hidden;
        };
        sourceUnit.select.addEventListener("change", updateCustomUnit);
        updateCustomUnit();
        const save = element("button", "Save value");
        save.type = "submit";
        const cancel = element("button", "Cancel", "secondary");
        cancel.type = "button";
        form.append(number.group, sourceUnit.group, customUnit.group, save, cancel);
        cell.append(form);
        value.replaceChildren(edit);
        edit.addEventListener("click", () => {
          editorRow.hidden = !editorRow.hidden;
          edit.setAttribute("aria-expanded", String(!editorRow.hidden));
          if (!editorRow.hidden) number.input.focus();
        });
        cancel.addEventListener("click", () => {
          form.reset();
          number.input.value = source.value;
          updateCustomUnit();
          if (!editorRow.hidden) edit.click();
          edit.focus();
        });
        form.addEventListener("submit", (event) => {
          event.preventDefault();
          const enteredUnit = (sourceUnit.select.value || customUnit.input.value).trim();
          if (!enteredUnit) return;
          payload.ai.resolutions[destination] = {
            kind: "manual", name: source.name || label, value: number.input.value, unit: enteredUnit, currency: "",
          };
          refreshAiCosting(controller);
        });
        filterableRows.push({ row, editorRow, button: edit, needsAttention: false });
      }
      const button = element("button", formula && !requiresDestinationUnit ? "Edit formula" :
        source || display ? "Change value" : "Resolve missing value", "secondary");
      button.type = "button";
      const field = { label, destination, unit, alternatives, rate, requiresDestinationUnit, confirmedDestinationUnit, source, formula };
      const needsAttention = !source && !display || Boolean(reason);
      if (inline || formula && !requiresDestinationUnit) {
        const editorRow = body.insertRow();
        editorRow.hidden = true;
        const holder = editorRow.insertCell();
        holder.colSpan = 4;
        if (inline && !(formula && !requiresDestinationUnit)) button.textContent = source || display ? "Edit value" : "Resolve input";
        button.setAttribute("aria-expanded", "false");
        button.addEventListener("click", () => {
          editorRow.hidden = !editorRow.hidden;
          button.setAttribute("aria-expanded", String(!editorRow.hidden));
          if (!editorRow.hidden && !holder.hasChildNodes()) openResolution(controller, preview, field, holder);
        });
        filterableRows.push({ row, editorRow, button, needsAttention });
        actions.append(button);
        return;
      }
      if (!source && !display && (!formula || requiresDestinationUnit)) missing ||= field;
      button.addEventListener("click", () => openResolution(controller, preview, field));
      actions.append(button);
      if (!hasQuickEdit) filterableRows.push({ row, needsAttention });
    }
    const wrap = element("div", undefined, "table-wrap");
    wrap.append(table);
    content.append(wrap, workbookValueReview(preview, (decision) => {
      payload.workbook_review = decision;
      controller.persist?.();
      refreshAiCosting(controller);
    }));
    let unmapped;
    if (preview.ai_review.unmapped_requirements.length) {
      const details = unmapped = element("details");
      details.append(element("summary", "Unmapped RFQ requirements"));
      const list = element("ul", undefined, "unmapped-list");
      for (const requirement of preview.ai_review.unmapped_evidence) {
        const item = element("li");
        const editor = mappingEditor(controller.mapping, {}, requirement.id, undefined,
          (edited) => controller.saveMapping(edited), requirement.label);
        for (const candidate of requirement.candidates) {
          for (const citation of candidate.citations) editor.append(element("p", `${citation.location} · ${citation.quote}`));
        }
        item.append(editor);
        list.append(item);
      }
      details.append(unmappedMappingInstruction());
      details.append(list);
      const label = element("label", "I reviewed these requirements and will keep them in the audit without writing them to this workbook.");
      const checkbox = element("input");
      checkbox.type = "checkbox";
      checkbox.checked = payload.ai.acknowledge_unmapped;
      if (!inline && !checkbox.checked) details.open = true;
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
    const filter = selectField("Inputs to show", [["all", "All"], ["attention", "Needs attention"],
      ...(unmapped ? [["unmapped", "Unmapped requirements"]] : [])]);
    filter.select.value = controller.filter || "all";
    if (!filter.select.value) filter.select.value = "all";
    const search = textField("Find a value", controller.search || "");
    search.input.type = "search";
    search.input.required = false;
    const filters = element("div", undefined, "form-grid costing-review-filters");
    filters.append(search.group, filter.group);
    const empty = element("p", "No matching inputs.");
    content.insertBefore(filters, wrap);
    wrap.after(empty);
    function filterRows() {
      const selection = controller.filter = filter.select.value;
      controller.search = search.input.value;
      const query = controller.search.trim().toLowerCase();
      for (const entry of filterableRows) {
        entry.row.hidden = selection === "unmapped" || (selection === "attention" && !entry.needsAttention)
          || !entry.row.textContent.toLowerCase().includes(query);
        if (entry.editorRow) entry.editorRow.hidden = entry.row.hidden || entry.button.getAttribute("aria-expanded") === "false";
      }
      wrap.hidden = !filterableRows.some((entry) => !entry.row.hidden);
      empty.hidden = !wrap.hidden || selection === "unmapped";
      if (unmapped) {
        unmapped.hidden = selection === "attention" && payload.ai.acknowledge_unmapped;
        if (selection === "unmapped") unmapped.open = true;
      }
    }
    search.input.addEventListener("input", filterRows);
    filter.select.addEventListener("change", filterRows);
    filterRows();
    if (controller.requirements.some((item) => item.candidates.some((candidate) => candidate.number != null))) {
      content.append(formulaEditor(controller.mapping, controller.requirements, (edited) => controller.saveMapping(edited),
        undefined, controller.formulaContext));
    }
    if (inline) {
      content.append(controller.addFixes(preview));
      controller.persist();
      controller.reviewChanged?.();
      return;
    }
    if (!preview.mapping_version || !preview.outputs.length) {
      content.append(templateDraftControls(controller.mapping, controller.context, true));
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
        showCalculationAction(run.run_id, content, report, preview.process_plan, false, byId("review-and-resolve"));
        loadRunHistory(0);
      } catch (failure) {
        status.textContent = failure.message;
        status.classList.add("error");
        approve.disabled = false;
      }
    });
    const footer = element("div", undefined, "costing-review-actions");
    footer.dataset.costingStage = "3";
    footer.append(approve);
    const next = element("button", "Continue to approval");
    next.type = "button";
    next.disabled = approve.disabled;
    next.dataset.costingStage = "2";
    next.addEventListener("click", () => selectCostingView(3));
    content.append(next, footer);
    setCostingStep(2, byId("review-and-resolve"), preview.blockers.length ? null : footer);
    if (missing && !controller.prompted) {
      controller.prompted = true;
      openResolution(controller, preview, missing);
    }
  } catch (failure) {
    if (!active() || revision !== controller.revision) return;
    status.classList.add("error");
    status.textContent = failure.message;
  }
}

window.addEventListener("costing:template-draft", ({ detail }) => {
  if (reviewController?.revision && reviewController.payload.template_id === detail.template_id) {
    refreshAiCosting(reviewController);
  }
});

function openResolution(controller, preview, field, holder) {
  const dialog = holder ? element("section", undefined, "inline-resolution") : element("dialog", undefined, "resolution-dialog");
  const dismiss = () => { if (!holder) dialog.close(); };
  const { payload } = controller;
  const heading = element("h2", `Resolve ${field.label}`);
  const content = element("div");
  const status = element("p");
  status.setAttribute("role", "status");
  const close = element("button", "Close", "secondary");
  close.type = "button";
  close.addEventListener("click", dismiss);
  const actions = element("div", undefined, "form-grid");
  dialog.append(heading, element("p", `${field.destination} · ${field.unit || "Unit needs review"}`), actions, content, status);
  if (holder) {
    holder.append(dialog);
    for (const citation of field.source?.citations || []) {
      dialog.insertBefore(element("p", `${citation.location} · ${citation.quote}`), actions);
    }
    const destination = controller.mapping.fields.find((entry) => `${entry.sheet}!${entry.cell}` === field.destination);
    if (destination) dialog.append(mappingEditor(controller.mapping, {}, destination.requirement_id, destination,
      (edited) => controller.saveMapping(edited)));
  } else {
    heading.id = "resolution-dialog-title";
    dialog.setAttribute("aria-labelledby", heading.id);
    dialog.append(close);
    controller.dialog = dialog;
    dialog.addEventListener("close", () => {
      if (controller.dialog === dialog) controller.dialog = null;
      dialog.remove();
    });
    document.body.append(dialog);
    dialog.showModal();
  }

  const destinationUnit = field.requiresDestinationUnit || field.confirmedDestinationUnit
    ? textField("Unit of Item used in Workbook", field.confirmedDestinationUnit) : null;
  if (destinationUnit) {
    const unitForm = element("form", undefined, "form-grid");
    unitForm.append(element("p", `Check the unit in the workbook before confirming.${field.unit ? ` Proposed unit: ${field.unit}.` : ""}`),
      destinationUnit.group);
    const confirm = element("button", "Confirm Unit of Item used in Workbook");
    confirm.type = "submit";
    unitForm.append(confirm);
    dialog.insertBefore(unitForm, actions);
    unitForm.addEventListener("submit", (event) => {
      event.preventDefault();
      if (!saveDestinationUnit()) return;
      dismiss();
      refreshAiCosting(controller);
    });
  }

  if (field.formula) {
    if (field.source) content.append(element("p", resolutionLabel(field.source)));
    const calculated = controller.mapping?.derived_fields?.find((entry) => `${entry.sheet}!${entry.cell}` === field.destination);
    if (holder && calculated) content.append(formulaEditor(controller.mapping, controller.requirements,
      (edited) => controller.saveMapping(edited), calculated, controller.formulaContext));
    else content.append(element("p", "To change this calculated value, edit its formula in the workbook mapping draft."));
    return;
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
    dismiss();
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
  function addUnits(form, existing) {
    const unit = textField("Source unit", existing?.original_unit || field.unit);
    form.append(unit.group);
    const currency = field.rate ? textField("Currency code", existing?.currency || "") : null;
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
      if (holder) button.title = item.citations.map((citation) => citation.quote).join(" · ");
      button.disabled = item.number == null && item.text == null;
      button.addEventListener("click", () => apply({ kind: "rfq", candidate: index }));
      content.append(button);
    }
  });
  mode("Enter a single value", () => {
    const existing = holder ? field.source : null;
    const form = element("form", undefined, "form-grid");
    const name = textField("Name", existing?.name || field.label);
    const number = textField(field.rate ? "Product price" : "Variable value", existing?.original_value || "");
    number.input.type = "number";
    number.input.step = "any";
    form.append(name.group, number.group);
    const units = addUnits(form, existing);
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
        if (holder) controller.persist();
        else await refreshAiCosting(controller);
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
              dismiss();
              refreshAiCosting(controller);
            } catch (failure) { error(failure); button.disabled = false; }
          });
          results.append(button);
        }
      } catch (failure) { error(failure); }
    });
  });
}
