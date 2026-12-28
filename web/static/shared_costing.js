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
  const workflowPlan = element("details", undefined, "costing-details");
  const workflowDraft = element("div");
  const workflowRun = element("div", undefined, "costing-details");
  workflowRun.dataset.costingStage = "3";
  workflowRun.hidden = true;
  const workflowCalculator = selectField("Costing workbook to configure", []);
  const workflowCalculatorEditor = element("div");
  workflowPlan.dataset.costingStage = "2";
  const advanced = element("details", undefined, "costing-details");
  const advancedButtons = element("div", undefined, "form-grid");
  const pendingDiscovery = element("div");
  const otherProductSources = element("div");
  advanced.append(element("summary", "Manual review and calculator setup"), advancedButtons, pendingDiscovery, editor);
  let addDiscoveredCalculators;
  let discoveryProducts = [];
  for (const node of [setup, ranges, savedJobs]) node.dataset.costingStage = "1";
  for (const node of [steps, advanced, otherProductSources]) node.dataset.costingStage = "2";
  for (const node of [approvalControls, reviewArea, approvalArea]) node.dataset.costingStage = "3";
  output.dataset.costingStage = "4";
  root.append(setup, ranges, savedJobs, steps, approvalControls, status, advanced, otherProductSources, workflowPlan, workflowRun, reviewArea, approvalArea, output);
  let job;
  let mapping;
  let review;
  let productSources = new Map();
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
      productSources = new Map();
      renderOtherProductSources();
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

  function applyImportLayout(layout) {
    first.input.value = layout.first_row ?? "";
    last.input.value = layout.last_row ?? "";
    description.input.value = layout.description ?? "";
    quantity.input.value = layout.quantity ?? "";
    unit.input.value = layout.unit ?? "";
    headings.input.value = layout.heading_rows.join(", ");
    dimensions.input.value = Object.entries(layout.dimensions).map(([name, column]) => `${name}=${column}`).join(", ");
    importSettings.hidden = false;
    showLayoutSummary(layout.notice ?? "");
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
      applyImportLayout(layout);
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

  const extraWorkbooks = [];
  const workbookList = element("div");
  const workbookRole = selectField("Workbook role", [
    ["costing", "Costing workbook"], ["supplement", "Supplementary workbook"], ["destination", "Destination workbook"],
  ]);
  const instructions = element("textarea");
  instructions.rows = 5;
  instructions.maxLength = 30000;
  const instructionsLabel = element("label", "Workbook instructions");
  instructionsLabel.append(instructions);
  let instructionsSource = "";

  function refreshWorkbook(entry, data) {
    updateOptions(entry.control.select, "Choose workbook", data.uploads.filter((file) =>
      file.kind === entry.kind).map(mappingFileOption));
  }

  function addWorkbook(role, saved = {}) {
    const name = workbookRole.select.querySelector(`option[value="${role}"]`).textContent;
    const group = element("div", undefined, "form-grid subsection");
    const label = field("Workbook label", "text", saved.label || name);
    label.input.maxLength = 200;
    const control = selectField(name, []);
    const kind = role === "supplement" ? "supplement" : "template";
    const entry = {role, kind, control, label};
    extraWorkbooks.push(entry);
    refreshWorkbook(entry, window.costingWorkspace || {uploads: []});
    if (saved.upload_id && ![...control.select.options].some((option) => option.value === saved.upload_id)) {
      control.select.add(new Option("Unavailable workbook — replace or remove", saved.upload_id));
    }
    control.select.value = saved.upload_id || "";
    group.append(label.group, control.group, ...uploadControl(`Upload ${name.toLowerCase()}`, kind, control.select),
      action("Remove workbook", () => {
        extraWorkbooks.splice(extraWorkbooks.indexOf(entry), 1);
        group.remove();
      }));
    workbookList.append(group);
  }

  function workbookSetup() {
    return {
      primary_workbook_id: template.select.value || null,
      workbooks: extraWorkbooks.map(({role, control, label}) => ({
        role, upload_id: control.select.value, label: label.input.value,
      })),
      instructions: instructions.value,
      instructions_source: instructionsSource,
    };
  }

  function restoreWorkbookSetup(saved) {
    if (!saved) return;
    template.select.value = saved.primary_workbook_id || "";
    mapping = null;
    editor.replaceChildren();
    addDiscoveredCalculators = null;
    extraWorkbooks.length = 0;
    workbookList.replaceChildren();
    for (const workbook of saved.workbooks) addWorkbook(workbook.role, workbook);
    instructions.value = saved.instructions;
    instructionsSource = saved.instructions_source;
  }

  function populateFiles(data) {
    for (const entry of extraWorkbooks) refreshWorkbook(entry, data);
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
    workflowRun.hidden = true;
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

  async function showJob(saved) {
    if (!saved.line_import) throw new Error("This job has no imported spreadsheet lines.");
    job = saved;
    restoreWorkbookSetup(saved.workbook_setup);
    const rfq = window.costingWorkspace?.uploads.find((item) => item.upload_id === saved.rfq_id);
    if (rfq) {
      source.select.value = rfq.upload_id;
      sheetRequest++;
      layoutRequest++;
      updateOptions(sheet.select, "Choose a worksheet", rfq.sheets.map((name) => ({key: name, label: name})));
      sheet.select.value = saved.line_import.layout.sheet;
      sheet.select.disabled = false;
      applyImportLayout(saved.line_import.layout);
    }
    productSources = new Map();
    resetReview();
    discoveryProducts = [];
    pendingDiscovery.replaceChildren();
    if (template.select.value) {
      await loadProductSources();
      if (productSources.size) {
        const coordinates = await readWorkbookCoordinates(template.select.value);
        discoveryProducts = [...productSources.keys()].map((row) => ({
          row, rows: [row], label: job.line_import.lines.find((line) => line.row === row)?.description || `Row ${row}`,
          sheets: [], outputs: [], reason: "Review the saved individual costing source.",
        }));
        showPendingDiscovery(coordinates.worksheets);
        advanced.open = true;
      }
    }
    renderOtherProductSources();
    const run = await refreshWorkflowDraft();
    status.textContent = `${saved.line_import.filename} · ${saved.line_import.lines.length} imported rows`;
    if (run?.status === "completed" || (run && !continueDownload.disabled)) {
      setCostingStep(4, steps, approvalControls);
      if (run.status !== "completed") selectCostingView(3);
    } else {
      setCostingStep(["paused", "failed", "running"].includes(run?.status) ? 3 : 2, steps, approvalControls);
    }
  }

  for (const [control, label, kind] of [
    [source, "Upload spreadsheet RFQ", "rfq"],
    [template, "Upload shared costing workbook", "template"],
  ]) {
    const card = element("div", undefined, "shared-file-card");
    card.append(control.group, ...uploadControl(label, kind, control.select));
    if (kind === "template") {
      card.append(workbookList, workbookRole.group, action("Add workbook", () => addWorkbook(workbookRole.select.value)));
    }
    setup.append(card);
  }
  const promptCard = element("div", undefined, "shared-import-card");
  promptCard.dataset.costingStage = "1";
  const promptFile = element("input");
  promptFile.type = "file";
  promptFile.accept = ".txt,.md";
  const promptFileLabel = element("label", "Upload workbook instructions");
  promptFileLabel.append(promptFile);
  promptFile.addEventListener("change", async () => {
    const file = promptFile.files[0];
    if (!file) return;
    try {
      const content = await file.text();
      if (!/\.(txt|md)$/i.test(file.name) || content.length > instructions.maxLength || content.includes("\0")) {
        throw new Error("Choose a plain-text instruction file with up to 30,000 characters.");
      }
      instructions.value = content;
      instructionsSource = file.name;
    } catch (error) {
      status.textContent = error.message;
    } finally {
      promptFile.value = "";
    }
  });
  const templateKey = "shared-costing-workbook-instructions-template";
  promptCard.append(instructionsLabel, promptFileLabel,
    action("Use saved instructions template", () => {
      const saved = localStorage.getItem(templateKey);
      if (!saved) throw new Error("Save an instructions template first.");
      instructions.value = saved;
      instructionsSource = "Saved browser template";
    }),
    action("Save instructions as template", () => {
      if (!instructions.value.trim()) throw new Error("Enter workbook instructions first.");
      localStorage.setItem(templateKey, instructions.value);
      status.textContent = "Saved instructions template in this browser.";
    }),
    action("Save workbook setup", async () => {
      await postJson(`${requireJob()}/workbook-setup`, workbookSetup());
      status.textContent = "Workbook setup saved.";
    }));
  setup.after(promptCard);
  savedJobs.append(jobs.group, action("Open spreadsheet job", async () => {
    if (!jobs.select.value) throw new Error("Choose a saved spreadsheet costing job.");
    await showJob(await api(`/api/rfq-jobs/${jobs.select.value}`));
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
    await showJob(await postJson("/api/rfq-jobs/from-spreadsheet", {
      rfq_id: source.select.value, layout: importLayout(), workbook_setup: workbookSetup(),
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
      await postJson(`${requireJob()}/workbook-setup`, workbookSetup());
      await refreshWorkflowDraft();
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

  template.select.addEventListener("change", async () => {
    mapping = null;
    productSources = new Map();
    addDiscoveredCalculators = null;
    discoveryProducts = [];
    pendingDiscovery.replaceChildren();
    editor.replaceChildren();
    renderOtherProductSources();
    resetReview();
    if (job && template.select.value) {
      try {
        await loadProductSources();
        renderOtherProductSources();
      } catch (error) { status.textContent = error.message; }
    }
  });
  const mappingPath = () => {
    if (!template.select.value) throw new Error("Choose a shared costing workbook.");
    return `/api/templates/${template.select.value}/calculators`;
  };

  function mappingForm(coordinates, suggestions = [], warnings = [], individual = null) {
    let currentMapping = individual?.mapping || mapping;
    const targetEditor = individual?.editor || editor;
    const panel = element("details", undefined, "costing-details");
    panel.open = !currentMapping.version || suggestions.length > 0 || warnings.length > 0;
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
    for (const item of currentMapping.calculators) addCalculator(item);
    for (const item of suggestions) addCalculator(item, true);
    for (const item of currentMapping.products) addRecipe(item);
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
        currentMapping = await postJson(`/api/templates/${currentMapping.template_id}/calculators`, {
          template_id: currentMapping.template_id, template_sha256: currentMapping.template_sha256, base_version: currentMapping.version,
          reviewed: true, calculators: calcCards.map((entry) => entry.read()), products: recipeCards.map((entry) => entry.read()),
        });
        if (individual) individual.onSave(currentMapping);
        else {
          mapping = currentMapping;
          resetReview();
        }
        status.textContent = `Saved calculator mapping version ${currentMapping.version}.`;
      }));
    panel.append(calculators, recipes, buttons);
    targetEditor.replaceChildren(panel);
    if (individual) { panel.open = true; return; }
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
    mapping ||= await api(mappingPath());
    await loadProductSources();
    if (!mapping.version && !productSources.size) throw new Error("Load and save reviewed workbook calculators first.");
    await submitReview();
  }));

  async function ensureSelectedJob() {
    if (!job || (source.select.value && (job.rfq_id !== source.select.value ||
          job.line_import.layout.sheet !== sheet.select.value))) {
      await importRfqLines();
    }
  }

  function sourcesPath() {
    if (!template.select.value) throw new Error("Choose a shared costing workbook.");
    return `${requireJob()}/product-sources/${template.select.value}`;
  }

  async function loadProductSources() {
    const jobId = job?.job_id;
    const templateId = template.select.value;
    const {sources} = await api(sourcesPath());
    if (job?.job_id === jobId && template.select.value === templateId) {
      productSources = new Map(sources.map((entry) => [entry.row, entry]));
    }
  }

  async function saveProductSource(row, selection, supplementIds) {
    const saved = await postJson(sourcesPath(), {row, selection, supplement_ids: supplementIds});
    if (saved.selection || saved.supplements.length) productSources.set(row, saved);
    else productSources.delete(row);
    resetReview();
    return saved;
  }

  function productFallback(product) {
    const details = element("details", undefined, "costing-details product-fallback");
    details.append(element("summary", product.fallbackTitle || "Other costing sources"));
    const rowNumbers = product.rows?.length ? product.rows : [product.row];
    const selectedRow = selectField("RFQ product row", rowNumbers.map((row) => {
      const line = job.line_import.lines.find((item) => item.row === row);
      return [String(row), `${row} · ${line?.description || product.label}`];
    }));
    const body = element("div");
    details.append(selectedRow.group, body);
    function render() {
      body.replaceChildren();
      const row = Number(selectedRow.select.value);
      let saved = productSources.get(row) || {selection: null, supplements: []};
      const current = element("p");
      function showCurrent() {
        const selection = saved.selection;
        current.textContent = selection?.kind === "calculator" ? `Assigned calculator: ${saved.calculator.label} · ${saved.workbook.filename}`
          : selection ? `Saved unit cost: ${saved.cost} ${selection.unit}` : "Choose a cost source for this RFQ row.";
        if (saved.invalid) current.textContent += ` · ${saved.invalid}`;
        current.classList.toggle("error", Boolean(saved.invalid));
      }
      const manual = element("details", undefined, "costing-details");
      const cost = field("Unit cost", "text", saved.selection?.kind === "manual" ? saved.selection.cost : "");
      const currency = field("Cost currency", "text", saved.selection?.kind === "manual" ? saved.selection.unit : "");
      const note = field("Cost reference (optional)", "text", saved.selection?.note || "");
      const manualFields = element("div", undefined, "form-grid");
      manualFields.append(cost.group, currency.group, note.group, action("Save individual cost", async () => {
        if (!cost.input.value.trim() || !currency.input.value.trim()) throw new Error("Enter the unit cost and currency.");
        saved = await saveProductSource(row, {kind: "manual", cost: cost.input.value, unit: currency.input.value, note: note.input.value},
          saved.supplements.map((item) => item.upload_id));
        showCurrent();
        manual.open = false;
        status.textContent = `Saved individual unit cost for row ${row}.`;
      }));
      manual.append(element("summary", "Enter individual item cost"), manualFields);

      const alternate = element("details", undefined, "costing-details");
      alternate.append(element("summary", "Individual product costing workbook"));
      const workbook = selectField("Product costing workbook", [["", "Choose workbook"],
        ...(window.costingWorkspace?.uploads || []).filter((file) => file.kind === "template").map((file) => [file.upload_id, mappingFileOption(file).label])]);
      alternate.addEventListener("toggle", () => {
        if (alternate.open) updateOptions(workbook.select, "Choose workbook",
          (window.costingWorkspace?.uploads || []).filter((item) => item.kind === "template").map(mappingFileOption));
      });
      const alternateSheet = selectField("Product workbook sheet", [["", "Let Codex choose"]]);
      const calculator = selectField("Saved product calculator", [["", "Choose calculator"]]);
      const alternateEditor = element("div");
      const alternateControls = element("div", undefined, "form-grid");
      let alternateMapping;
      let alternateCoordinates;
      function showCalculators() {
        updateOptions(calculator.select, "Choose calculator", (alternateMapping?.calculators || []).map((entry) => ({key: entry.id, label: entry.label})));
        if (alternateMapping?.calculators.length === 1) calculator.select.value = alternateMapping.calculators[0].id;
        if (saved.selection?.workbook_id === workbook.select.value) calculator.select.value = saved.selection.calculator_id;
      }
      async function loadAlternate() {
        alternateEditor.replaceChildren();
        alternateMapping = null;
        alternateCoordinates = null;
        if (!workbook.select.value) { showCalculators(); return; }
        const id = workbook.select.value;
        const [loaded, coordinates] = await Promise.all([api(`/api/templates/${id}/calculators`), readWorkbookCoordinates(id)]);
        if (id !== workbook.select.value) return;
        alternateMapping = loaded;
        alternateCoordinates = coordinates.worksheets;
        updateOptions(alternateSheet.select, "Let Codex choose", alternateCoordinates.map(({name}) => ({key: name, label: name})));
        if (alternateCoordinates.length === 1) alternateSheet.select.value = alternateCoordinates[0].name;
        showCalculators();
      }
      workbook.select.addEventListener("change", () => loadAlternate().catch((error) => { status.textContent = error.message; }));
      const editAlternate = (suggestions = [], warnings = []) => mappingForm(alternateCoordinates, suggestions, warnings, {
        mapping: alternateMapping, editor: alternateEditor, onSave: (result) => {
          alternateMapping = result; showCalculators();
        },
      });
      alternateControls.append(workbook.group, ...uploadControl("Upload product costing workbook", "template", workbook.select),
        alternateSheet.group, action("Scan workbook with Codex", async () => {
          if (!alternateMapping) await loadAlternate();
          if (!alternateMapping) throw new Error("Choose a product costing workbook.");
          const proposal = await postJson(`/api/templates/${workbook.select.value}/suggest-calculators`, {
            job_id: job.job_id, product_row: row, sheet: alternateSheet.select.value || null,
          });
          if (proposal.base_version !== alternateMapping.version || proposal.template_sha256 !== alternateMapping.template_sha256)
            throw new Error("The product workbook mapping changed. Reload it and scan again.");
          const warnings = [...proposal.warnings, ...(proposal.pending_products || []).map((entry) => entry.reason)];
          editAlternate(proposal.calculators, warnings);
          status.textContent = proposal.calculators.length ? "Review and save the suggested product calculator."
            : "Choose a worksheet or create the calculator manually.";
        }), action("Edit product calculators", async () => {
          if (!alternateMapping) await loadAlternate();
          if (!alternateMapping) throw new Error("Choose a product costing workbook.");
          editAlternate();
        }), calculator.group, action("Use calculator for this row", async () => {
          if (!alternateMapping?.version || !calculator.select.value) throw new Error("Save and select a reviewed product calculator.");
          saved = await saveProductSource(row, {kind: "calculator", workbook_id: workbook.select.value,
            mapping_version: alternateMapping.version, calculator_id: calculator.select.value}, saved.supplements.map((item) => item.upload_id));
          showCurrent();
          status.textContent = `Assigned the reviewed product calculator to row ${row}.`;
        }));
      alternate.append(alternateControls, alternateEditor);
      if (saved.selection?.kind === "calculator") {
        workbook.select.value = saved.selection.workbook_id;
        loadAlternate().catch((error) => { status.textContent = error.message; });
      }

      const supplement = element("details", undefined, "costing-details");
      supplement.append(element("summary", "Supplementary data or cost sheets"));
      const available = selectField("Supplementary workbook", [["", "Choose workbook"],
        ...(window.costingWorkspace?.uploads || []).filter((file) => file.kind === "supplement").map((file) => [file.upload_id, mappingFileOption(file).label])]);
      supplement.addEventListener("toggle", () => {
        if (!supplement.open) return;
        const selected = available.select.value;
        updateOptions(available.select, "Choose workbook", (window.costingWorkspace?.uploads || [])
          .filter((item) => item.kind === "supplement").map(mappingFileOption));
        if ([...available.select.options].some((option) => option.value === selected)) available.select.value = selected;
      });
      const attached = selectField("Attached cost workbook", []);
      const costSheet = selectField("Cost sheet", []);
      const costCell = field("Cost cell");
      const supplementCurrency = field("Cost currency");
      const files = element("p");
      function showSheets() {
        const item = saved.supplements.find((entry) => entry.upload_id === attached.select.value);
        updateOptions(costSheet.select, "Choose a worksheet", (item?.sheets || []).map((name) => ({key: name, label: name})));
        if (item?.sheets.length === 1) costSheet.select.value = item.sheets[0];
      }
      function showAttachments() {
        updateOptions(attached.select, "Choose attached workbook", saved.supplements.map((entry) => ({key: entry.upload_id, label: entry.filename})));
        if (saved.supplements.length === 1) attached.select.value = saved.supplements[0].upload_id;
        files.textContent = saved.supplements.map((entry) => entry.filename).join(" · ") || "No supplementary workbooks attached.";
        showSheets();
      }
      attached.select.addEventListener("change", showSheets);
      const attachControls = element("div", undefined, "form-grid");
      attachControls.append(available.group, ...uploadControl("Upload supplementary data or cost workbook", "supplement", available.select),
        action("Attach supplementary workbook", async () => {
          if (!available.select.value) throw new Error("Choose a supplementary workbook.");
          saved = await saveProductSource(row, saved.selection, [...new Set([...saved.supplements.map((item) => item.upload_id), available.select.value])]);
          showAttachments();
          status.textContent = `Attached supplementary workbook to row ${row}.`;
        }));
      const fixedControls = element("div", undefined, "form-grid");
      fixedControls.append(attached.group, costSheet.group, costCell.group, supplementCurrency.group,
        action("Use supplementary cell as unit cost", async () => {
          if (!attached.select.value || !costSheet.select.value || !costCell.input.value.trim() || !supplementCurrency.input.value.trim())
            throw new Error("Choose the attached workbook, sheet, cell and currency.");
          saved = await saveProductSource(row, {kind: "supplement", unit: supplementCurrency.input.value,
            cell_source: {upload_id: attached.select.value, sheet: costSheet.select.value, cell: costCell.input.value.trim()}},
            saved.supplements.map((item) => item.upload_id));
          showCurrent();
          status.textContent = `Saved supplementary unit cost for row ${row}.`;
        }));
      supplement.append(attachControls, files, fixedControls, action("Detach selected supplementary workbook", async () => {
        if (!attached.select.value) throw new Error("Choose an attached workbook.");
        const id = attached.select.value;
        if (saved.selection?.cell_source?.upload_id === id) throw new Error("Clear the individual cost source before detaching its cost workbook.");
        saved = await saveProductSource(row, saved.selection, saved.supplements.filter((entry) => entry.upload_id !== id).map((entry) => entry.upload_id));
        showCurrent();
        showAttachments();
        status.textContent = `Detached supplementary workbook from row ${row}.`;
      }));
      showAttachments();
      const clear = action("Clear individual cost source", async () => {
        saved = await saveProductSource(row, null, saved.supplements.map((item) => item.upload_id));
        showCurrent();
        status.textContent = `Cleared the individual cost source for row ${row}.`;
      });
      showCurrent();
      body.append(current, alternate, supplement, manual, clear);
    }
    selectedRow.select.addEventListener("change", render);
    render();
    return details;
  }

  function renderOtherProductSources() {
    otherProductSources.replaceChildren();
    if (!job || !template.select.value) return;
    const shown = new Set(discoveryProducts.flatMap((product) => product.rows || [product.row]));
    const rows = job.line_import.lines.filter((line) => line.status !== "heading" && !shown.has(line.row)).map((line) => line.row);
    if (rows.length) otherProductSources.append(productFallback({row: rows[0], rows,
      label: "Individual product", fallbackTitle: "Individual product sources"}));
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
      panel.append(element("summary", product.label), element("p", product.reason), controls, productFallback(product));
      pendingDiscovery.append(panel);
    }
    renderOtherProductSources();
  }

  async function suggestMappings(selection = {}) {
    const path = mappingPath();
    const id = template.select.value;
    await ensureSelectedJob();
    await loadProductSources();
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
    for (const row of productSources.keys()) {
      if (discoveryProducts.some((product) => (product.rows || [product.row]).includes(row))) continue;
      const line = job.line_import.lines.find((entry) => entry.row === row);
      if (line) discoveryProducts.push({row, rows: [row], label: line.description, sheets: [], outputs: [],
        reason: "Review the saved individual costing source."});
    }
    showPendingDiscovery(coordinates.worksheets);
    advanced.open = true;
    status.textContent = suggestions.calculators.length
      ? "Suggested mappings are filled below. Check the inputs, units and output, then save."
      : discoveryProducts.length
        ? "Some products need a costing sheet or output. Open their cards below."
        : "No new mappings were verified. Review the workbook or add a calculator manually.";
  }

  function showWorkflowDownloads(run, draft) {
    const completed = new Set(run.completed_steps);
    const exports = draft.plan.steps.filter((step) => completed.has(step.id) && step.operation.kind === "export"
      && (run.status === "completed" || step.operation.allow_partial));
    if (run.status !== "completed" && !exports.length) {
      output.replaceChildren();
      continueDownload.disabled = true;
      return false;
    }
    const base = `${requireJob()}/workbook-plan/run/${run.revision}`;
    const books = new Map(draft.plan.workbooks.map((workbook) => [workbook.id, workbook.label]));
    const links = element("div", undefined, "form-grid");
    for (const step of exports) {
      const link = element("a", `Download ${books.get(step.operation.workbook_id)} · ${step.title}`, "download-link");
      link.href = `${base}/export/${encodeURIComponent(step.id)}`;
      links.append(link);
    }
    const audit = element("a", "Download workflow audit", "download-link");
    audit.href = `${base}/audit`;
    links.append(audit);
    const message = run.status !== "completed"
      ? `Partial deliverables · ${run.status} · ${completed.size} of ${draft.plan.steps.length} steps completed`
      : exports.length ? "Approved workbook deliverables" : "This plan has no workbook export step.";
    output.replaceChildren(element("h3", "Workflow downloads"), element("p", message), links);
    continueDownload.disabled = false;
    return true;
  }

  function updateWorkflowRun(run, draft) {
    workflowRun.replaceChildren(showWorkflowRun(run, draft));
    if (showWorkflowDownloads(run, draft)) {
      setCostingStep(4, steps, approvalControls);
      if (run.status !== "completed") selectCostingView(3);
    }
    status.textContent = run.status === "paused" ? "Workflow paused at a checkpoint."
      : run.status === "completed" ? "Workflow calculation completed." : `Workflow ${run.status}.`;
  }

  function showWorkflowRun(run, draft) {
    const panel = element("div");
    const labels = new Map(draft.plan.workbooks.map((workbook) => [workbook.id, workbook.label]));
    panel.append(element("h3", "Workflow run"), element("p",
      `${run.status} · ${run.completed_steps.length} of ${draft.plan.steps.length} steps completed`));
    const active = draft.plan.steps.find((step) => step.id === run.current_step);
    if (active) panel.append(element("p", active.title));
    if (run.checkpoint) panel.append(element("p", run.checkpoint.prompt));
    if (run.error) panel.append(element("p", run.error, "error"));
    const evidence = element("ul");
    for (const transfer of run.transfers) {
      const describe = (cell) => `${labels.get(cell.workbook_id)} · ${cell.sheet}!${cell.cell}`;
      evidence.append(element("li", `${describe(transfer.source)} → ${describe(transfer.destination)} · ${transfer.value}`));
    }
    for (const output of run.outputs) {
      evidence.append(element("li", `${labels.get(output.workbook_id)} · ${output.sheet}!${output.cell} · ${output.value}`));
    }
    if (evidence.childElementCount) panel.append(evidence);
    async function continueRun(actionType, note = "", values = {}) {
      const result = await postJson(`${requireJob()}/workbook-plan/continue`, {
        revision: run.revision, step_id: run.current_step, action: actionType, note, values,
      });
      updateWorkflowRun(result, draft);
    }
    if (run.status === "paused") {
      const requests = run.requested_inputs || [];
      if (run.checkpoint.kind === "missing_input" && !requests.length) {
        panel.append(element("p", "Resolve the missing input in the workbook setup or calculator mapping, then generate a new plan."));
      } else {
        const controls = element("div", undefined, "form-grid");
        const fields = requests.map((request) => {
          const control = field(`${labels.get(request.workbook_id)} · ${request.sheet}!${request.cell} (${request.unit})`);
          control.input.inputMode = "decimal";
          controls.append(control.group);
          return [request.key, control.input];
        });
        const note = field(run.checkpoint.kind === "resolve_ambiguity" ? "Approved decision" : "Decision note (optional)");
        note.input.maxLength = 2000;
        controls.append(note.group, action("Confirm and resume workflow", async () => {
          if (fields.some(([, input]) => !input.value.trim())) throw new Error("Enter all requested workbook inputs.");
          await continueRun("resume", note.input.value, Object.fromEntries(fields.map(([key, input]) => [key, input.value.trim()])));
        }));
        panel.append(controls);
      }
    } else if (["failed", "running"].includes(run.status) && run.current_step) {
      panel.append(action("Retry workflow step", () => continueRun("retry")));
    }
    return panel;
  }

  function renderWorkflowDraft(draft, stale = false) {
    workflowDraft.replaceChildren();
    workflowRun.replaceChildren();
    workflowRun.hidden = true;
    if (!draft) return;
    if (!stale && draft.revision) {
      workflowRun.hidden = false;
      workflowRun.append(element("h3", "Approve workflow plan"),
        element("p", `Revision ${draft.revision.slice(0, 12)} · ${draft.plan.steps.length} steps`),
        action("Approve and run workbook plan", async () => {
          status.textContent = "Running the approved workflow…";
          const result = await postJson(`${requireJob()}/workbook-plan/run`, {revision: draft.revision});
          updateWorkflowRun(result, draft);
        }));
    }
    const labels = new Map(draft.plan.workbooks.map((workbook) => [workbook.id, workbook.label]));
    const location = (cell, id = cell.workbook_id) => `${labels.get(id)} · ${cell.sheet}!${cell.cell}`;
    const operations = element("ul");
    for (const step of draft.plan.steps) {
      const op = step.operation;
      const cells = op.kind === "transfer" ? `${location(op.source)} → ${location(op.destination)}`
        : op.kind === "resolve_reference" ? `${labels.get(op.workbook_id)} ← ${labels.get(op.reference_workbook_id)} · ${op.reference}`
        : (op.cells || op.inputs || op.outputs || []).map((cell) => location(cell, cell.workbook_id || op.workbook_id)).join(", ")
          || labels.get(op.workbook_id);
      const entry = element("li");
      entry.append(element("strong", step.title), element("p", `${op.kind} · ${cells}`));
      if (step.depends_on.length) entry.append(element("p", "After " + step.depends_on.map((id) =>
        draft.plan.steps.find((candidate) => candidate.id === id)?.title || id).join(", ")));
      if (step.checkpoint_before) entry.append(element("p", `Pause before this step · ${step.checkpoint_before.prompt}`));
      operations.append(entry);
    }
    workflowDraft.append(element("p", stale ? "Draft is outdated. Generate a new plan." : "Draft ready for review."), operations);
    for (const issue of draft.issues) workflowDraft.append(element("p", issue));
    for (const item of draft.assignments) {
      const card = element("details", undefined, "costing-details");
      card.append(element("summary", `Row ${item.row} · ${item.description} · ${labels.get(item.workbook_id)} · ${item.calculator}`));
      for (const question of item.questions) card.append(element("p",
        `${question.label} · ${question.sheet}!${question.cell} · ${question.value === null ? "Needs input" : question.value + " " + question.unit + " · RFQ “" + question.quote + "”"}`));
      workflowDraft.append(card);
    }
    workflowPlan.open = true;
  }

  async function refreshWorkflowDraft() {
    const choices = extraWorkbooks.filter((item) => item.role === "costing" && item.control.select.value)
      .map((item) => ({key: item.control.select.value, label: item.label.input.value}));
    updateOptions(workflowCalculator.select, "Choose additional costing workbook", choices);
    workflowCalculatorEditor.replaceChildren();
    workflowDraft.replaceChildren();
    if (job) {
      const {draft, stale} = await api(`${requireJob()}/workbook-plan`);
      renderWorkflowDraft(draft, stale);
      if (draft?.revision && !stale) {
        const run = await api(`${requireJob()}/workbook-plan/run/${draft.revision}`);
        if (run.status) {
          workflowRun.replaceChildren(showWorkflowRun(run, draft));
          showWorkflowDownloads(run, draft);
          return run;
        }
      }
    }
  }

  workflowPlan.append(element("summary", "Workflow plan"),
    workflowCalculator.group, action("Configure workbook calculators", async () => {
      const id = workflowCalculator.select.value;
      if (!id) throw new Error("Choose an additional costing workbook.");
      const [saved, coordinates] = await Promise.all([api(`/api/templates/${id}/calculators`), readWorkbookCoordinates(id)]);
      mappingForm(coordinates.worksheets, [], [], {
        mapping: saved, editor: workflowCalculatorEditor,
        onSave: () => { if (workflowDraft.childElementCount) workflowDraft.prepend(element("p", "Calculator mappings changed. Generate a new plan.")); },
      });
    }), workflowCalculatorEditor, action("Generate workflow plan with Codex", async () => {
      const path = requireJob();
      await postJson(`${path}/workbook-setup`, workbookSetup());
      status.textContent = "Codex is preparing the workflow plan…";
      const draft = await postJson(`${path}/workbook-plan`, {});
      renderWorkflowDraft(draft);
      status.textContent = "Workflow draft saved.";
    }), workflowDraft);

  steps.append(action("Suggest calculator mappings", suggestMappings));
  const autoFill = action("Fill RFQ values with Codex", async () => {
    const path = mappingPath();
    await ensureSelectedJob();
    await loadProductSources();
    if (!mapping?.version) {
      const saved = await api(path);
      if (!saved.version && !productSources.size) {
        await suggestMappings();
        return;
      }
      mapping = saved;
    }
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
    if (answers === undefined && review.version === 0 && review.rows.some((row) => row.status === "ready_for_review")) {
      review = await postJson(`${requireJob()}/questionnaire`, {
        ...requestData(), answers: review.answers, base_version: review.version, context: review.context,
      });
    }
    output.replaceChildren();
    continueDownload.disabled = true;
    renderQuestions();
  }

  function renderQuestions() {
    const openRow = reviewArea.querySelector("details[data-review-row][open]");
    const previousPage = reviewArea.querySelector("select[data-review-page]")?.value;
    reviewArea.replaceChildren();
    const ready = review.rows.filter((row) => row.status === "ready_for_review").length;
    reviewArea.append(element("p", `${ready} rows ready · ${review.rows.length - ready} rows need answers`));
    const rows = element("div");
    const page = selectField("RFQ rows", []);
    for (let start = 0; start < review.rows.length; start += 20) {
      page.select.add(new Option(`${start + 1}–${Math.min(start + 20, review.rows.length)}`, start));
    }
    page.select.dataset.reviewPage = "";
    if ([...page.select.options].some((option) => option.value === previousPage)) {
      page.select.value = previousPage;
    }
    function showPage(restoreRow = null) {
      const start = Number(page.select.value);
      rows.replaceChildren(...review.rows.slice(start, start + 20).map((row) => {
        const card = renderLine(row);
        card.open = restoreRow?.dataset.reviewRow === card.dataset.reviewRow &&
          (row.pending.length > 0 || restoreRow.dataset.reviewPending === "0");
        return card;
      }));
    }
    page.select.addEventListener("change", () => showPage());
    showPage(openRow);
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
      if (target.line.row === source.line.row || target.product_source?.selection || !sameItem(source.line, target.line)) return false;
      const selected = target.confirmed.find((entry) => entry.question.id === "mapping");
      return !selected || selected.value === selection.value;
    });
    return source.confirmed.flatMap((entry) => {
      if (entry.question.id === "quantity" || entry.source) return [];
      const rows = matching.filter((target) =>
        !target.confirmed.some((answer) => answer.question.id === entry.question.id)).map((target) => target.line.row);
      if (!rows.length) return [];
      return [{...review.answers[entry.answer_id - 1], rows}];
    });
  }

  function renderLine(row) {
    const line = row.line;
    const panel = element("details", undefined, "costing-details");
    panel.setAttribute("name", "shared-costing-review-rows");
    panel.dataset.reviewRow = String(line.row);
    panel.dataset.reviewPending = String(row.pending.length);
    panel.append(element("summary", `Row ${line.row} · ${line.description || "Missing description"} · ${row.pending.length ? "Needs answers" : "Ready"}`));
    if (row.product_source?.selection) {
      const source = row.product_source;
      panel.append(element("p", source.selection.kind === "calculator" ? `Individual calculator: ${source.calculator.label} · ${source.workbook.filename}`
        : `Confirmed individual unit cost: ${source.cost} ${source.selection.unit}`));
    }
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
      ...(confirmed.source ? [element("small", `${confirmed.source.filename} · ${confirmed.source.sheet}!${confirmed.source.cell}`)] : []),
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
        JSON.stringify(entry.product_source?.selection || null) === JSON.stringify(row.product_source?.selection || null) &&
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
      if (question.choices.includes("enter") && question.id !== "quantity" && row.product_source?.supplements.length) {
        const supplement = element("details", undefined, "costing-details");
        supplement.append(element("summary", "Use supplementary data"));
        const file = selectField("Supplementary source", row.product_source.supplements.map((item) => [item.upload_id, item.filename]));
        const sheetControl = selectField("Supplementary sheet", []);
        const address = field("Supplementary cell");
        function sheets() {
          const item = row.product_source.supplements.find((entry) => entry.upload_id === file.select.value);
          updateOptions(sheetControl.select, "Choose worksheet", item.sheets.map((name) => ({key: name, label: name})));
          if (item.sheets.length === 1) sheetControl.select.value = item.sheets[0];
        }
        file.select.addEventListener("change", sheets);
        sheets();
        const supplementControls = element("div", undefined, "form-grid");
        supplementControls.append(file.group, sheetControl.group, address.group, action("Find supplementary value", async () => {
          const cell = address.input.value.trim().toUpperCase();
          if (!sheetControl.select.value || !cell) throw new Error("Choose a worksheet and cell.");
          const cellSource = {upload_id: file.select.value, sheet: sheetControl.select.value, cell};
          const match = await postJson(`${sourcesPath()}/supplement-value`, {row: line.row, source: cellSource});
          value.input.value = match.value;
          decision.select.value = "enter";
          toggle();
          results.replaceChildren(element("p", `${match.value} ${question.unit} · ${match.sheet}!${match.cell}`),
            action("Use this supplementary value", async () => {
              await submitReview([...review.answers, {question: question.id, rows: [line.row], choice: "enter",
                value: match.value, unit: question.unit, source: cellSource}]);
            }));
        }));
        const results = element("div");
        supplement.append(supplementControls, results);
        group.append(supplement);
      }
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
