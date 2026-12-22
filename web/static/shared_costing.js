(() => {
  const root = byId("shared-costing-controls");
  if (!root) return;
  const status = element("p");
  status.setAttribute("role", "status");
  const setup = element("div", undefined, "shared-file-grid");
  const ranges = element("div", undefined, "shared-import-card");
  const savedJobs = element("div", undefined, "shared-saved-job");
  const editor = element("div");
  const reviewArea = element("div");
  const approvalControls = element("div", undefined, "form-grid");
  const approvalArea = element("div");
  const output = element("div");
  const steps = element("div", undefined, "form-grid");
  const advanced = element("details", undefined, "costing-details");
  const advancedButtons = element("div", undefined, "form-grid");
  const pendingDiscovery = element("div");
  advanced.append(element("summary", "Manual review and calculator setup"), advancedButtons, pendingDiscovery, editor);
  let addDiscoveredCalculators;
  let discoveryProducts = [];
  for (const node of [setup, ranges, savedJobs]) node.dataset.costingStage = "1";
  for (const node of [steps, advanced]) node.dataset.costingStage = "2";
  for (const node of [approvalControls, reviewArea, approvalArea]) node.dataset.costingStage = "3";
  output.dataset.costingStage = "4";
  root.append(setup, ranges, savedJobs, steps, approvalControls, status, advanced, reviewArea, approvalArea, output);
  let job;
  let mapping;
  let review;
  let busy = false;

  function field(label, type = "text", value = "") {
    const group = element("label", label);
    const input = element("input");
    input.type = type;
    input.value = value;
    if (type === "number") input.min = "1";
    group.append(input);
    return { group, input };
  }

  function checkbox(label, checked = false) {
    const group = element("label", label + " ");
    const input = element("input");
    input.type = "checkbox";
    input.checked = checked;
    group.append(input);
    return { group, input };
  }

  function action(label, fn) {
    const button = element("button", label, "secondary");
    button.type = "button";
    button.addEventListener("click", async () => {
      if (busy) return;
      busy = button.disabled = true;
      root.setAttribute("aria-busy", "true");
      status.classList.remove("error");
      status.textContent = "";
      try { await fn(); }
      catch (error) {
        status.textContent = error.message;
        status.classList.add("error");
      } finally {
        busy = button.disabled = false;
        root.removeAttribute("aria-busy");
      }
    });
    return button;
  }

  const source = selectField("Spreadsheet RFQ", []);
  const template = selectField("Shared costing workbook", []);
  const jobs = selectField("Saved spreadsheet costing job", []);
  const sheet = selectField("RFQ sheet", [["", "Choose an RFQ workbook first"]]);
  sheet.select.disabled = true;
  let sheetRequest = 0;
  let layoutRequest = 0;

  source.select.addEventListener("change", async () => {
    const request = ++sheetRequest;
    const rfq = source.select.value;
    if (job && job.rfq_id !== rfq) {
      job = null;
      resetReview();
      if (costingMain.dataset.costingFlow === "shared") setCostingStep(1);
    }
    sheet.select.disabled = true;
    clearImportLayout();
    sheet.select.replaceChildren(new Option(rfq ? "Loading sheets…" : "Choose an RFQ workbook first", ""));
    if (!rfq) return;
    try {
      const { worksheets } = await api(`/api/analysis/rfqs/${encodeURIComponent(rfq)}/worksheets`);
      if (request !== sheetRequest) return;
      updateOptions(sheet.select, worksheets.length ? "Choose a worksheet" : "No worksheets found",
        worksheets.map((name) => ({key: name, label: name})));
      sheet.select.disabled = !worksheets.length;
      if (worksheets.length === 1) {
        sheet.select.value = worksheets[0];
        await loadImportLayout();
      }
    } catch (error) {
      if (request !== sheetRequest) return;
      sheet.select.replaceChildren(new Option(error.message, ""));
    }
  });
  const first = field("First item row", "number");
  const last = field("Last item row", "number");
  const description = field("Description column");
  const quantity = field("Quantity column");
  const unit = field("Quantity unit column (optional)");
  const headings = field("Section heading rows (optional, comma separated)");
  const dimensions = field("Dimension columns (optional, e.g. Length=F, Width=G)");

  const importFields = [first, last, description, quantity, unit, headings, dimensions];
  const importSettings = element("details", undefined, "costing-details");
  const layoutSummary = element("p", "Choose an RFQ sheet to detect its import settings.");
  layoutSummary.setAttribute("aria-live", "polite");
  const settingsFields = element("div", undefined, "form-grid");
  settingsFields.append(...importFields.map(({group}) => group));
  importSettings.append(element("summary", "Edit import settings"), settingsFields);
  importSettings.hidden = true;

  function clearImportLayout(message = "Choose an RFQ sheet to detect its import settings.") {
    layoutRequest++;
    for (const { input } of importFields) input.value = "";
    importSettings.hidden = true;
    importSettings.open = false;
    importButton.disabled = true;
    layoutSummary.textContent = message;
  }

  function showLayoutSummary(notice = "") {
    const start = Number(first.input.value);
    const end = Number(last.input.value);
    const valid = start > 0 && end >= start && /^[a-z]{1,3}$/i.test(description.input.value.trim()) &&
      /^[a-z]{1,3}$/i.test(quantity.input.value.trim());
    importButton.disabled = !valid;
    const details = valid ? `Rows ${start}–${end} · Description ${description.input.value.toUpperCase()} · Quantity ${quantity.input.value.toUpperCase()}`
      : "Check the row range and columns in Edit import settings.";
    const sectionCount = headings.input.value.split(",").filter((value) => value.trim()).length;
    layoutSummary.textContent = [details, sectionCount ? `${sectionCount} section headings` : "",
      unit.input.value ? `Unit ${unit.input.value.toUpperCase()}` : "", notice].filter(Boolean).join(" · ");
  }

  async function loadImportLayout() {
    const selected = sheet.select.value;
    clearImportLayout(selected ? "Detecting rows and columns…" : undefined);
    if (!selected) return;
    const request = layoutRequest;
    try {
      const params = new URLSearchParams({sheet: selected});
      const { layout } = await api(`/api/analysis/rfqs/${encodeURIComponent(source.select.value)}/worksheets?${params}`);
      if (request !== layoutRequest) return;
      first.input.value = layout.first_row ?? "";
      last.input.value = layout.last_row ?? "";
      description.input.value = layout.description ?? "";
      quantity.input.value = layout.quantity ?? "";
      unit.input.value = layout.unit ?? "";
      headings.input.value = layout.heading_rows.join(", ");
      dimensions.input.value = Object.entries(layout.dimensions).map(([name, column]) => `${name}=${column}`).join(", ");
      importSettings.hidden = false;
      showLayoutSummary(layout.notice ?? "");
      importSettings.open = importButton.disabled;
    } catch (error) {
      if (request !== layoutRequest) return;
      importSettings.hidden = false;
      importSettings.open = true;
      layoutSummary.textContent = `${error.message} Enter import settings to continue.`;
    }
  }

  sheet.select.addEventListener("change", () => {
    if (job && job.line_import.layout.sheet !== sheet.select.value) resetReview();
    loadImportLayout();
  });
  for (const { input } of importFields) input.addEventListener("input", () => showLayoutSummary());

  function uploadControl(label, kind, select) {
    const input = element("input");
    input.type = "file";
    input.accept = ".xlsx,.xlsm";
    input.hidden = true;
    input.setAttribute("aria-label", label);
    const button = element("button", label, "secondary");
    button.type = "button";
    bindAnalysisUpload(input, button, status, kind, (saved) => selectUploadedFile(select, saved));
    return [input, button];
  }

  function populateFiles(data) {
    for (const [control, kind, label] of [[source, "rfq", "Choose RFQ"], [template, "template", "Choose workbook"]]) {
      const previous = control.select.value;
      updateOptions(control.select, label, data.uploads.filter((file) =>
        file.kind === kind && /\.xls[xm]$/i.test(file.filename)).map(mappingFileOption));
      if ([...control.select.options].some((option) => option.value === previous)) control.select.value = previous;
    }
  }

  async function refreshJobs() {
    const { jobs: entries } = await api("/api/rfq-jobs");
    updateOptions(jobs.select, "Choose saved job", entries.map((item) => ({
      key: item.job_id, label: `${item.filename || item.rfq_id} · Extraction v${item.extraction_version}`,
    })));
    if (job) jobs.select.value = job.job_id;
  }

  function resetReview() {
    review = null;
    reviewArea.replaceChildren();
    approvalArea.replaceChildren();
    output.replaceChildren();
    continueDownload.disabled = true;
    if (job && costingMain.dataset.costingFlow === "shared") {
      const view = Number(costingMain.dataset.costingView);
      setCostingStep(2, steps, approvalControls);
      if (view === 1) selectCostingView(1);
    }
  }

  function requireJob() {
    if (!job) throw new Error("Import RFQ lines or open a saved job.");
    return `/api/rfq-jobs/${job.job_id}`;
  }

  function showJob(saved) {
    if (!saved.line_import) throw new Error("This job has no imported spreadsheet lines.");
    job = saved;
    resetReview();
    status.textContent = `${saved.line_import.filename} · ${saved.line_import.lines.length} imported rows`;
    setCostingStep(2, steps, approvalControls);
  }

  for (const [control, label, kind] of [
    [source, "Upload spreadsheet RFQ", "rfq"],
    [template, "Upload shared costing workbook", "template"],
  ]) {
    const card = element("div", undefined, "shared-file-card");
    card.append(control.group, ...uploadControl(label, kind, control.select));
    setup.append(card);
  }
  savedJobs.append(jobs.group, action("Open spreadsheet job", async () => {
    if (!jobs.select.value) throw new Error("Choose a saved spreadsheet costing job.");
    showJob(await api(`/api/rfq-jobs/${jobs.select.value}`));
  }));
  function importLayout() {
    const dimensionEntries = dimensions.input.value.split(",").map((value) => value.trim()).filter(Boolean);
    const mapped = Object.fromEntries(dimensionEntries.map((entry) => {
      const parts = entry.split("=").map((value) => value.trim());
      if (parts.length !== 2 || !parts[0] || !parts[1]) throw new Error("Enter dimensions as Name=Column.");
      return [parts[0], parts[1].toUpperCase()];
    }));
    return { sheet: sheet.select.value, first_row: Number(first.input.value),
      last_row: Number(last.input.value), description: description.input.value.trim().toUpperCase(),
      quantity: quantity.input.value.trim().toUpperCase(), unit: unit.input.value.trim().toUpperCase() || null,
      dimensions: mapped, heading_rows: headings.input.value.split(",").filter((value) => value.trim()).map(Number) };
  }

  async function importRfqLines() {
    if (!source.select.value) throw new Error("Choose a spreadsheet RFQ.");
    if (!sheet.select.value) throw new Error("Choose the RFQ worksheet that contains the items.");
    showJob(await postJson("/api/rfq-jobs/from-spreadsheet", {
      rfq_id: source.select.value, layout: importLayout(),
    }));
    await refreshJobs();
  }

  function sameImportLayout(left, right) {
    return ["sheet", "first_row", "last_row", "description", "quantity", "unit"].every((key) => left[key] === right[key])
      && JSON.stringify(Object.entries(left.dimensions).sort()) === JSON.stringify(Object.entries(right.dimensions).sort())
      && JSON.stringify([...new Set(left.heading_rows)].sort()) === JSON.stringify([...new Set(right.heading_rows)].sort());
  }

  const importButton = action("Import RFQ lines", importRfqLines);
  importButton.disabled = true;
  importButton.classList.remove("secondary");
  const importRow = element("div", undefined, "shared-import-row");
  importRow.append(sheet.group, importButton);
  layoutSummary.classList.add("shared-layout-summary");
  ranges.append(importRow, layoutSummary, importSettings);

  const continueUpload = action("Continue to review values", async () => {
    if (!template.select.value) throw new Error("Choose a shared costing workbook.");
    const currentJob = job && (!source.select.value ||
      (job.rfq_id === source.select.value && sameImportLayout(importLayout(), job.line_import.layout)));
    if (currentJob) {
      if (costingMain.dataset.costingFlow !== "shared") setCostingStep(2, steps, approvalControls);
      status.textContent = `${job.line_import.filename} · ${job.line_import.lines.length} imported rows`;
    } else {
      if (importButton.disabled) throw new Error("Choose an RFQ sheet and check its import settings.");
      await importRfqLines();
    }
    costingStepButtons[1].click();
  });
  continueUpload.classList.remove("secondary");
  const continueReview = element("button", "Continue to approval");
  continueReview.type = "button";
  continueReview.addEventListener("click", () => costingStepButtons[2].click());
  const continueDownload = element("button", "Continue to download");
  continueDownload.type = "button";
  continueDownload.disabled = true;
  continueDownload.addEventListener("click", () => costingStepButtons[3].click());
  for (const [stage, button] of [[1, continueUpload], [2, continueReview], [3, continueDownload]]) {
    const footer = element("div", undefined, "shared-stage-footer");
    footer.dataset.costingStage = String(stage);
    footer.append(button);
    root.append(footer);
  }

  template.select.addEventListener("change", () => {
    mapping = null;
    addDiscoveredCalculators = null;
    discoveryProducts = [];
    pendingDiscovery.replaceChildren();
    editor.replaceChildren();
    resetReview();
  });
  const mappingPath = () => {
    if (!template.select.value) throw new Error("Choose a shared costing workbook.");
    return `/api/templates/${template.select.value}/calculators`;
  };

  function mappingForm(coordinates, suggestions = [], warnings = []) {
    const panel = element("details", undefined, "costing-details");
    panel.open = !mapping.version || suggestions.length > 0 || warnings.length > 0;
    panel.append(element("summary", "Review calculator mappings"));
    for (const warning of warnings) panel.append(element("p", warning));
    const calculators = element("div");
    const recipes = element("div");
    const calcCards = [];
    const recipeCards = [];

    function removeCard(container, cards, card) {
      cards.splice(cards.indexOf(card), 1);
      container.removeChild(card.node);
    }

    function addCalculator(saved = {}, suggested = false) {
      const node = element("details", undefined, "costing-details");
      node.open = !saved.id || suggested;
      node.append(element("summary", saved.label || "New calculator"));
      const id = field("Calculator ID", "text", saved.id);
      const label = field("Calculator name", "text", saved.label);
      const instructions = selectField("Process instructions", [["", "None"],
        ...(window.costingWorkspace?.uploads || []).filter((item) => item.kind === "instructions")
          .map((item) => [item.upload_id, item.filename])]);
      instructions.select.value = saved.instructions_id || "";
      const fields = [];
      const standards = new Set(saved.standard_cells || []);
      const rows = element("div");
      function addField(initial = {}) {
        const line = element("div", undefined, "form-grid");
        const kind = selectField("Cell role", [["input", "Input"], ["rate", "Rate"], ["output", "Unit cost output"]]);
        kind.select.value = initial.role || "input";
        const sheetName = selectField("Worksheet", coordinates.map(({name}) => [name, name]));
        if (initial.sheet) sheetName.select.value = initial.sheet;
        const title = field("Value name", "text", initial.label);
        const cell = field("Excel cell", "text", initial.cell);
        const unitControl = field("Unit or currency", "text", initial.unit);
        const rfqField = field("Matching RFQ dimension (optional)", "text", initial.rfq_field);
        const standard = checkbox("Keep workbook value when RFQ is silent",
          standards.has(initial.sheet + "!" + initial.cell?.toUpperCase()));
        const showStandard = () => { standard.group.hidden = kind.select.value === "output"; };
        kind.select.addEventListener("change", showStandard);
        showStandard();
        const entry = { node: line, unitInput: unitControl.input,
          standard: () => !standard.group.hidden && standard.input.checked,
          read: () => ({ label: title.input.value, sheet: sheetName.select.value,
          cell: cell.input.value.trim().toUpperCase(), unit: unitControl.input.value,
          rfq_field: rfqField.input.value, role: kind.select.value }) };
        line.append(kind.group, title.group, sheetName.group, cell.group, unitControl.group, rfqField.group, standard.group,
          action("Remove cell", () => removeCard(rows, fields, entry)));
        const unitHelp = element("small", "Enter the verified unit or remove this cell if its workbook value should stay in place.");
        unitHelp.hidden = Boolean(unitControl.input.value.trim());
        unitControl.input.addEventListener("input", () => {
          unitHelp.hidden = Boolean(unitControl.input.value.trim());
          unitControl.input.removeAttribute("aria-invalid");
        });
        line.append(unitHelp);
        if (initial.evidence) {
          const evidence = initial.evidence;
          const parts = [...evidence.nearby_labels];
          if (evidence.source_value) parts.push("Workbook value: " + evidence.source_value);
          if (initial.role !== "output") parts.push("Feeds " + evidence.output_cell);
          line.append(element("small", parts.join(" · ")));
        }
        fields.push(entry);
        rows.append(line);
      }
      const card = { node, fields, read: () => ({id: id.input.value, label: label.input.value,
        instructions_id: instructions.select.value || null, fields: fields.map((entry) => entry.read()),
        standard_cells: fields.filter((entry) => entry.standard()).map((entry) => {
          const value = entry.read();
          return value.sheet + "!" + value.cell;
        }) }) };
      const controls = element("div", undefined, "form-grid");
      controls.append(id.group, label.group, instructions.group,
        action("Add mapped cell", () => addField()), action("Remove calculator", () => removeCard(calculators, calcCards, card)));
      node.append(controls, rows);
      for (const entry of saved.fields || [{role: "input"}, {role: "output"}]) addField(entry);
      calcCards.push(card);
      calculators.append(node);
    }

    function addRecipe(saved = {}) {
      const node = element("details", undefined, "costing-details");
      node.open = !saved.id;
      node.append(element("summary", saved.label || "New combined product"));
      const id = field("Product ID", "text", saved.id);
      const label = field("Product name", "text", saved.label);
      const standardCounts = checkbox("Use these counts when RFQ is silent", saved.standard_counts);
      const componentArea = element("div");
      const components = [];
      function component(initial = {}) {
        const line = element("div", undefined, "form-grid");
        const calculator = field("Component calculator ID", "text", initial.calculator_id);
        const count = field("Count per product", "number", initial.count);
        const entry = { node: line, read: () => ({calculator_id: calculator.input.value,
          count: Number(count.input.value)}) };
        line.append(calculator.group, count.group,
          action("Remove component", () => removeCard(componentArea, components, entry)));
        components.push(entry);
        componentArea.append(line);
      }
      const card = { node, read: () => ({ id: id.input.value, label: label.input.value,
        components: components.map((entry) => entry.read()), standard_counts: standardCounts.input.checked }) };
      const controls = element("div", undefined, "form-grid");
      controls.append(id.group, label.group, standardCounts.group, action("Add component", () => component()),
        action("Remove product", () => removeCard(recipes, recipeCards, card)));
      node.append(controls, componentArea);
      for (const entry of saved.components || [{}]) component(entry);
      recipes.append(node);
      recipeCards.push(card);
    }
    for (const item of mapping.calculators) addCalculator(item);
    for (const item of suggestions) addCalculator(item, true);
    for (const item of mapping.products) addRecipe(item);
    const buttons = element("div", undefined, "form-grid");
    buttons.append(action("Add calculator", () => addCalculator()), action("Add combined product", () => addRecipe()),
      action("Save reviewed calculators", async () => {
        const missing = calcCards.flatMap((card) => card.fields.filter((entry) => !entry.unitInput.value.trim())
          .map((entry) => ({card, entry})));
        if (missing.length) {
          const {card, entry} = missing[0];
          panel.open = card.node.open = true;
          for (const item of missing) item.entry.unitInput.setAttribute("aria-invalid", "true");
          entry.unitInput.focus();
          const value = entry.read();
          throw new Error("Confirm the unit for " + value.sheet + "!" + (value.cell || "the mapped cell") +
            (missing.length > 1 ? " and " + (missing.length - 1) + " other mapped cells." : "."));
        }
        mapping = await postJson(mappingPath(), {
          template_id: mapping.template_id, template_sha256: mapping.template_sha256, base_version: mapping.version,
          reviewed: true, calculators: calcCards.map((entry) => entry.read()), products: recipeCards.map((entry) => entry.read()),
        });
        resetReview();
        status.textContent = `Saved calculator mapping version ${mapping.version}.`;
      }));
    panel.append(calculators, recipes, buttons);
    editor.replaceChildren(panel);
    addDiscoveredCalculators = (entries, issues) => {
      const ids = new Set(calcCards.map((card) => card.read().id));
      for (const entry of entries) {
        if (!ids.has(entry.id)) {
          addCalculator(entry, true);
          ids.add(entry.id);
        }
      }
      for (const issue of issues) panel.prepend(element("p", issue));
      panel.open = true;
    };
  }

  advancedButtons.append(action("Load workbook calculators", async () => {
    const [saved, coordinates] = await Promise.all([api(mappingPath()), readWorkbookCoordinates(template.select.value)]);
    mapping = saved;
    mappingForm(coordinates.worksheets);
    resetReview();
    status.textContent = mapping.version ? `Calculator mapping version ${mapping.version}.` : "Add the calculators used by this workbook.";
  }));
  approvalControls.append(action("Review costing questions", async () => {
    requireJob();
    if (!mapping?.version) throw new Error("Load and save reviewed workbook calculators first.");
    await submitReview();
  }));

  async function ensureSelectedJob() {
    if (!job || (source.select.value && (job.rfq_id !== source.select.value ||
          job.line_import.layout.sheet !== sheet.select.value))) {
      await importRfqLines();
    }
  }

  function showPendingDiscovery(worksheets) {
    pendingDiscovery.replaceChildren();
    for (const product of discoveryProducts) {
      const panel = element("details", undefined, "costing-details");
      const picker = selectField("Costing sheet", [["", "Choose a worksheet"], ...worksheets.map(({name}) =>
        [name, product.sheets.includes(name) ? name + " (suggested)" : name])]);
      picker.select.value = product.selected_sheet || "";
      const output = selectField("Cost output", [["", "Let Codex suggest an output"], ...product.outputs.map((item) =>
        [item.cell, item.cell + (item.labels.length ? " · " + item.labels.join(" / ") : "")])]);
      output.group.hidden = !product.outputs.length;
      picker.select.addEventListener("change", () => {
        output.select.value = "";
        output.group.hidden = picker.select.value !== product.selected_sheet || !product.outputs.length;
      });
      const controls = element("div", undefined, "form-grid");
      controls.append(picker.group, output.group, action("Scan this product", async () => {
        if (!picker.select.value) throw new Error("Choose the costing worksheet for this product.");
        await suggestMappings({product_row: product.row, sheet: picker.select.value,
          output: output.select.value || null});
      }), action("Leave unresolved", () => {
        discoveryProducts = discoveryProducts.filter((item) => item.row !== product.row);
        showPendingDiscovery(worksheets);
      }));
      panel.append(element("summary", product.label), element("p", product.reason), controls);
      pendingDiscovery.append(panel);
    }
  }

  async function suggestMappings(selection = {}) {
    const path = mappingPath();
    const id = template.select.value;
    await ensureSelectedJob();
    status.textContent = "Codex is matching RFQ products to workbook worksheets and formulas…";
    const [saved, coordinates, suggestions] = await Promise.all([
      api(path),
      readWorkbookCoordinates(id),
      postJson("/api/templates/" + encodeURIComponent(id) + "/suggest-calculators", {job_id: job.job_id, ...selection}),
    ]);
    if (id !== template.select.value || suggestions.base_version !== saved.version ||
        suggestions.template_sha256 !== saved.template_sha256) {
      throw new Error("The workbook mappings changed. Scan the current workbook again.");
    }
    if (selection.product_row && addDiscoveredCalculators && mapping?.version === saved.version) {
      addDiscoveredCalculators(suggestions.calculators, suggestions.warnings);
      discoveryProducts = discoveryProducts.filter((item) => item.row !== selection.product_row);
    } else {
      mapping = saved;
      resetReview();
      mappingForm(coordinates.worksheets, suggestions.calculators, suggestions.warnings);
      discoveryProducts = [];
    }
    discoveryProducts.push(...(suggestions.pending_products || []));
    showPendingDiscovery(coordinates.worksheets);
    advanced.open = true;
    status.textContent = suggestions.calculators.length
      ? "Suggested mappings are filled below. Check the inputs, units and output, then save."
      : discoveryProducts.length
        ? "Some products need a costing sheet or output. Open their cards below."
        : "No new mappings were verified. Review the workbook or add a calculator manually.";
  }

  steps.append(action("Suggest calculator mappings", suggestMappings));
  const autoFill = action("Fill RFQ values with Codex", async () => {
    const path = mappingPath();
    if (!mapping?.version) {
      const saved = await api(path);
      if (!saved.version) {
        await suggestMappings();
        return;
      }
      mapping = saved;
    }
    await ensureSelectedJob();
    await submitReview();
    status.textContent = "Codex is reading the RFQ and preparing costing suggestions…";
    const proposed = await postJson(`${requireJob()}/codex-extraction`, requestData());
    if (proposed.context !== review.context || proposed.base_version !== review.version) {
      throw new Error("The review changed. Reload the costing questions before extracting again.");
    }
    if (!proposed.suggestions.length) {
      status.textContent = "Codex found no verified suggestions for the open questions. You can answer them below.";
      return;
    }
    await submitReview([...review.answers, ...proposed.suggestions]);
    status.textContent = "Review filled. Open any row to make changes or answer missing questions.";
  });
  autoFill.classList.remove("secondary");
  approvalControls.prepend(autoFill);

  function requestData() {
    return { template_id: mapping.template_id, mapping_version: mapping.version };
  }

  async function submitReview(answers) {
    review = await postJson(`${requireJob()}/questionnaire`, {
      ...requestData(), ...(answers ? {answers, base_version: review.version, context: review.context} : {}),
    });
    output.replaceChildren();
    continueDownload.disabled = true;
    renderQuestions();
  }

  function renderQuestions() {
    reviewArea.replaceChildren();
    const ready = review.rows.filter((row) => row.status === "ready_for_review").length;
    reviewArea.append(element("p", `${ready} rows ready · ${review.rows.length - ready} rows need answers`));
    const rows = element("div");
    const page = selectField("RFQ rows", []);
    for (let start = 0; start < review.rows.length; start += 20) {
      page.select.add(new Option(`${start + 1}–${Math.min(start + 20, review.rows.length)}`, start));
    }
    function showPage() {
      const start = Number(page.select.value);
      rows.replaceChildren(...review.rows.slice(start, start + 20).map(renderLine));
    }
    page.select.addEventListener("change", showPage);
    showPage();
    const prompt = element("details", undefined, "costing-details");
    const text = element("textarea");
    text.value = review.codex_prompt;
    text.readOnly = true;
    text.rows = 6;
    text.setAttribute("aria-label", "Codex instructions");
    prompt.append(element("summary", "Review Codex instructions"), text);
    const approve = action("Approve and calculate ready rows", async () => {
      if (!review.version || !ready) throw new Error("Complete the review for at least one row.");
      status.textContent = "Calculating approved rows…";
      const base = requireJob();
      const result = await postJson(`${base}/shared-calculation`, {
        ...requestData(), version: review.version, context: review.context, approved: true,
      });
      const count = (groups) => groups.reduce((sum, group) => sum + group.lines.length, 0);
      const issues = element("ul");
      for (const group of result.blocked) {
        const message = group.components.filter((item) => item.status !== "completed")
          .map((item) => item.error || item.status).join(" · ");
        issues.append(element("li", `Rows ${group.lines.map((line) => line.row).join(", ")}: ${message}`));
      }
      const download = element("a", "Download shared costing workbook");
      download.href = `${base}/shared-calculation/${result.result_id}/download`;
      status.textContent = `${count(result.completed)} calculated · ${count(result.blocked)} blocked · ${result.pending.length} pending`;
      download.className = "download-link";
      output.replaceChildren(element("h3", "Download workbook"), download, issues);
      continueDownload.disabled = false;
      setCostingStep(4, steps, approvalControls);
    });
    approve.classList.remove("secondary");
    approve.disabled = !ready || !review.version;
    reviewArea.append(page.group, rows, prompt);
    approvalArea.replaceChildren(approve);
    setCostingStep(3, steps, approvalControls);
  }

  function comparableText(value) {
    return String(value ?? "").trim().replace(/\s+/g, " ");
  }

  function sameItem(left, right) {
    return comparableText(left.description) !== "" &&
      comparableText(left.description) === comparableText(right.description) &&
      Object.keys({...left.dimensions, ...right.dimensions}).every((name) =>
        comparableText(left.dimensions[name]) === comparableText(right.dimensions[name]));
  }

  function matchingAnswerCopies(source) {
    const selection = source.confirmed.find((entry) => entry.question.id === "mapping");
    if (!selection) return [];
    const matching = review.rows.filter((target) => {
      if (target.line.row === source.line.row || !sameItem(source.line, target.line)) return false;
      const selected = target.confirmed.find((entry) => entry.question.id === "mapping");
      return !selected || selected.value === selection.value;
    });
    return source.confirmed.flatMap((entry) => {
      if (entry.question.id === "quantity") return [];
      const rows = matching.filter((target) =>
        !target.confirmed.some((answer) => answer.question.id === entry.question.id)).map((target) => target.line.row);
      if (!rows.length) return [];
      return [{...review.answers[entry.answer_id - 1], rows}];
    });
  }

  function renderLine(row) {
    const line = row.line;
    const panel = element("details", undefined, "costing-details");
    panel.append(element("summary", `Row ${line.row} · ${line.description || "Missing description"} · ${row.pending.length ? "Needs answers" : "Ready"}`));
    const copies = matchingAnswerCopies(row);
    if (copies.length) {
      const count = new Set(copies.flatMap((entry) => entry.rows)).size;
      panel.append(action(`Fill answers in ${count} matching ${count === 1 ? "row" : "rows"}`, async () => {
        await submitReview([...review.answers, ...copies]);
        status.textContent = `Filled answers in ${count} matching ${count === 1 ? "row" : "rows"}. Review or change them before approval.`;
      }));
    }
    for (const confirmed of row.confirmed) {
      const group = element("div", undefined, "form-grid");
      group.append(element("span", `${confirmed.question.prompt} ${confirmed.decision}: ${confirmed.question.id === "mapping" ?
        confirmed.question.proposed.find(([key]) => key === confirmed.value)?.[1] || confirmed.value : confirmed.value}`),
      ...(confirmed.note ? [element("small", confirmed.note)] : []),
      action("Change answer", async () => {
        await submitReview(review.answers.map((entry) => {
          if (entry.question !== confirmed.question.id && confirmed.question.id !== "mapping") return entry;
          return {...entry, rows: entry.rows.filter((number) => number !== line.row)};
        }).filter((entry) => entry.rows.length));
      }));
      panel.append(group);
    }
    for (const question of row.pending) {
      const group = element("div", undefined, "form-grid");
      group.append(element("span", question.prompt));
      if (!question.choices.length) {
        panel.append(group);
        continue;
      }
      const choices = question.choices.map((choice) => [choice, {
        select: "Choose mapping", enter: "Enter value", keep: `Keep ${question.proposed ?? ""}`,
        confirm: `Confirm ${question.proposed ?? ""}`,
      }[choice]]);
      const decision = selectField("Answer", choices);
      const options = selectField("Calculator or product", [["", "Choose mapping"], ...(question.id === "mapping" ? question.proposed : [])]);
      const value = field(`Value (${question.unit || "unit"})`);
      const sourceEvidence = row.components?.flatMap((component) => component.inputs).find((input) =>
        question.id.endsWith(`:${input.field.sheet}:${input.field.cell.toUpperCase()}`))?.rfq_evidence;
      if (sourceEvidence) group.append(element("small", `RFQ value: ${sourceEvidence}`));
      const matching = review.rows.filter((entry) =>
        (question.id !== "quantity" || entry.line.row === line.row) && sameItem(line, entry.line) &&
        entry.pending.some((pending) => pending.id === question.id && pending.unit === question.unit &&
          JSON.stringify(pending.proposed) === JSON.stringify(question.proposed))).map((entry) => entry.line.row);
      const scope = selectField("Apply answer to", [["row", "This row"],
        ...(matching.length > 1 ? [["matching", `${matching.length} matching rows`]] : [])]);
      function toggle() {
        options.group.hidden = decision.select.value !== "select";
        value.group.hidden = decision.select.value !== "enter";
      }
      decision.select.addEventListener("change", toggle);
      toggle();
      group.append(decision.group, options.group, value.group, scope.group, action("Save answer", async () => {
        const targets = scope.select.value === "row" ? [line.row] : matching;
        const answer = {question: question.id, rows: targets, choice: decision.select.value};
        if (answer.choice === "select") answer.option = options.select.value;
        if (answer.choice === "enter") Object.assign(answer, {value: value.input.value.trim(), unit: question.unit});
        await submitReview([...review.answers, answer]);
      }));
      panel.append(group);
    }
    return panel;
  }

  window.addEventListener("costing:workspace", ({detail}) => populateFiles(detail));
  if (window.costingWorkspace) populateFiles(window.costingWorkspace);
  byId("shared-costing").addEventListener("toggle", () => {
    if (byId("shared-costing").open) refreshJobs().catch((error) => { status.textContent = error.message; });
  });
})();
