const byId = (id) => document.getElementById(id);
const element = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
};

const workspacePanels = new Map();

function installWorkspacePanels() {
  const panels = document.querySelectorAll(
    'section.panel, #price-review, #calculate-section',
  );
  panels.forEach((panel, index) => {
    const heading = panel.querySelector(":scope > h2, :scope > h3");
    if (!heading) return;
    const content = element("div", undefined, "section-content");
    content.id = `workspace-panel-${index}`;
    const header = element("div", undefined, "section-header");
    const toggle = element("button", undefined, "section-toggle secondary");
    toggle.type = "button";
    toggle.setAttribute("aria-controls", content.id);
    const setOpen = (open) => {
      content.hidden = !open;
      panel.classList.toggle("section-collapsed", !open);
      toggle.setAttribute("aria-expanded", String(open));
      toggle.setAttribute("aria-label", `${open ? "Collapse" : "Expand"} ${heading.textContent}`);
      toggle.title = toggle.getAttribute("aria-label");
    };
    const contents = [...panel.childNodes].filter((item) => item !== heading);
    header.append(heading, toggle);
    content.append(...contents);
    panel.replaceChildren(header, content);
    workspacePanels.set(panel, setOpen);
    setOpen(["workflow", "ai-analysis", "review-and-resolve", "price-review", "calculate-section"].includes(panel.id));
    toggle.addEventListener("click", () => setOpen(content.hidden));
  });
}

function openWorkspaceSection(target) {
  let panel = typeof target === "string" ? byId(target) : target;
  for (; panel; panel = panel.parentElement) {
    workspacePanels.get(panel)?.(true);
    if (panel.tagName === "DETAILS") panel.open = true;
  }
}

document.addEventListener("click", (event) => {
  const anchor = event.target.closest?.('a[href^="#"]');
  const id = anchor?.getAttribute("href").slice(1);
  if (id) {
    if (id === "ai-analysis") selectCostingView(1);
    openWorkspaceSection(id);
  }
});
window.addEventListener("hashchange", () => openWorkspaceSection(location.hash.slice(1)));

const costingStepButtons = [...document.querySelectorAll("[data-costing-step]")];
const costingResult = byId("costing-result");
const costingActions = byId("costing-result-actions");
let costingReviewTarget;
let costingApprovalTarget;
let costingProgress = 1;
const costingMain = document.querySelector("main");
const costingStageHint = byId("costing-stage-hint");

function selectCostingView(step) {
  costingMain.dataset.costingView = String(step);
  const hints = {
    2: "Upload and read or import an RFQ to start reviewing values.",
    3: "Review and resolve the required values before approving a calculation.",
    4: "Complete a calculation to download its workbook.",
  };
  const available = [true, costingReviewTarget?.isConnected, costingApprovalTarget?.isConnected, costingProgress === 4][step - 1];
  costingStageHint.hidden = Boolean(available);
  costingStageHint.textContent = available ? "" : hints[step];
  for (const button of costingStepButtons) {
    const number = Number(button.dataset.costingStep);
    button.classList.toggle("step-complete", number < costingProgress);
    if (number === step) button.setAttribute("aria-current", "step");
    else button.removeAttribute("aria-current");
  }
}

function setCostingStep(step, reviewTarget = costingReviewTarget, approvalTarget = costingApprovalTarget) {
  costingReviewTarget = step === 1 ? undefined : reviewTarget;
  costingApprovalTarget = step === 1 ? undefined : approvalTarget;
  costingProgress = step;
  costingMain.dataset.costingFlow = costingReviewTarget?.closest("#shared-costing") ? "shared"
    : costingReviewTarget?.closest("#rfq-job-review, #rfq-review") ? "legacy" : "ai";
  if (step < 4) {
    costingResult.hidden = true;
    costingActions.replaceChildren();
  }
  selectCostingView(step);
}

for (const [index, button] of costingStepButtons.entries()) {
  button.addEventListener("click", () => {
    const step = index + 1;
    selectCostingView(step);
    const target = [byId("ai-analysis"), costingReviewTarget, costingApprovalTarget,
      costingMain.dataset.costingFlow === "shared" ? byId("shared-costing") : costingResult][index];
    if (target?.isConnected) openWorkspaceSection(target);
    else openWorkspaceSection("ai-analysis");
    document.querySelector(".costing-steps").scrollIntoView({ block: "start" });
  });
}

function showCostingDownload(message, ...actions) {
  const firstResult = costingResult.hidden;
  byId("costing-result-status").textContent = message;
  costingActions.replaceChildren(...actions);
  costingResult.hidden = false;
  if (firstResult) openWorkspaceSection(costingResult);
  setCostingStep(4);
}

async function api(path, options) {
  const response = await fetch(path, options);
  const json = response.headers.get("content-type")?.includes("application/json");
  if (!json) {
    if (response.status === 404) throw new Error("This workspace action is unavailable. Restart the local server and reload.");
    throw new Error(`The workspace returned an unexpected response (${response.status}).`);
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The request failed.");
  return data;
}

async function loadWorkspace() {
  const error = byId("workspace-error");
  error.hidden = true;
  try {
    const data = await api("/api/workspace");
    byId("template-name").textContent = data.template.filename;
    byId("template-origin").textContent = data.template.origin;
    byId("catalog-count").textContent = data.catalogs.filter((catalog) => catalog.indexed_at).length;
    const list = byId("catalog-list");
    list.replaceChildren();
    for (const catalog of data.catalogs) {
      const row = element("div", undefined, "entry");
      const label = element("div");
      label.append(element("strong", catalog.name), element("p", catalog.file_name));
      row.append(label, element("small", catalog.status === "indexed" ? "Indexed" : "Registered"));
      list.append(row);
    }
    if (!data.catalogs.length) list.append(element("p", "No catalogs registered yet."));
    renderUploads(data.uploads);
    updateOptions(byId("rfq-file"), "Choose an Excel RFQ", data.uploads
      .filter((file) => file.kind === "rfq" && /\.(?:xlsx|xlsm|xls|xlsb|xltx|xltm|ods)$/i.test(file.filename)).map(mappingFileOption));
    updateOptions(byId("mapping-template"), "Bundled conveyor template", data.uploads
      .filter((file) => file.kind === "template").map(mappingFileOption));
    updateOptions(byId("mapping-instructions"), "Choose process instructions", data.uploads
      .filter((file) => file.kind === "instructions").map(mappingFileOption));
    updateOptions(byId("refresh-source"), "Choose a catalog", data.catalogs.map((source) => ({
      key: source.source_id, label: source.name,
    })));
    updateOptions(byId("search-source"), "All catalogs", data.catalogs.map((source) => ({
      key: source.source_id, label: source.name,
    })));
    window.costingWorkspace = data;
    window.dispatchEvent(new CustomEvent("costing:workspace", { detail: data }));
    return data;
  } catch (failure) {
    error.textContent = failure.message;
    error.hidden = false;
  }
}

const categories = {
  template: "Costing template", instructions: "Process instructions", rfq: "RFQ",
  catalog: "Catalog", supplement: "Supplementary workbook",
};
let uploads = [];

function updateReplacementOptions() {
  const select = byId("upload-replaces");
  const selected = select.value;
  select.replaceChildren(new Option("New file", ""));
  for (const file of uploads) {
    if (file.kind === byId("upload-kind").value && file.is_latest) {
      select.add(new Option(`Replace ${file.filename} (v${file.version})`, file.upload_id));
    }
  }
  if ([...select.options].some((option) => option.value === selected)) select.value = selected;
}

function renderUploads(files) {
  uploads = files;
  const list = byId("upload-list");
  list.replaceChildren();
  updateReplacementOptions();
  for (const file of files) {
    const row = element("div", undefined, "entry");
    const details = element("div");
    details.append(element("strong", file.filename), element("p", categories[file.kind]));
    const actions = element("div", undefined, "upload-actions");
    const remove = element("button", "Delete", "secondary delete-upload");
    remove.type = "button";
    remove.setAttribute("aria-label", `Delete ${file.filename}, version ${file.version}`);
    remove.addEventListener("click", async () => {
      const hint = file.kind === "catalog" ? "\nAn existing catalog index stays searchable." : "";
      if (!window.confirm(`Delete ${file.filename} (v${file.version}) from Workspace files?${hint}`)) return;
      const status = byId("upload-status");
      status.classList.remove("error");
      remove.disabled = true;
      try {
        await api(`/api/uploads/${encodeURIComponent(file.upload_id)}`, { method: "DELETE" });
        status.textContent = `Deleted ${file.filename}, version ${file.version}.`;
        await refreshWorkspace();
      } catch (failure) {
        status.textContent = failure.message;
        status.classList.add("error");
      } finally {
        remove.disabled = false;
      }
    });
    actions.append(element("small", `v${file.version} · ${file.is_latest ? "Latest" : "Previous version"}`), remove);
    row.append(details, actions);
    list.append(row);
  }
  if (!files.length) list.append(element("p", "No files uploaded yet."));
}

byId("upload-kind").addEventListener("change", updateReplacementOptions);
byId("upload-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const fields = new FormData(form);
  const file = fields.get("file");
  const query = new URLSearchParams({
    kind: fields.get("kind"), filename: file.name, replaces: fields.get("replaces"),
  });
  const button = form.querySelector("button");
  const status = byId("upload-status");
  button.disabled = true;
  status.classList.remove("error");
  status.textContent = "Uploading and validating…";
  try {
    const saved = await api(`/api/uploads?${query}`, {
      method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file,
    });
    form.elements.file.value = "";
    byId("upload-replaces").value = "";
    status.textContent = `Uploaded ${saved.filename}, version ${saved.version}.`;
    await refreshWorkspace();
  } catch (failure) {
    status.textContent = failure.message;
    status.classList.add("error");
  } finally {
    button.disabled = false;
  }
});

function updateOptions(select, placeholder, items) {
  const previous = select.value;
  select.replaceChildren(new Option(placeholder, ""));
  for (const item of items) select.add(new Option(item.label, item.key));
  if (items.some((item) => item.key === previous)) select.value = previous;
  else if (previous) select.dispatchEvent(new Event("change"));
}

async function refreshWorkspace() {
  await loadWorkspace();
  try {
    const { files } = await api("/api/catalogs/files");
    updateOptions(byId("catalog-file"), "Choose a workbook", files);
    updateOptions(byId("refresh-file"), "Use the current file", files);
  } catch (failure) {
    byId("catalog-status").textContent = failure.message;
  }
}

const postJson = (path, data) => api(path, {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
});

async function submit(form, status, pending, action) {
  const button = form.querySelector('button[type="submit"]');
  button.disabled = true;
  status.textContent = pending;
  status.classList.remove("error");
  try {
    await action();
  } catch (failure) {
    status.textContent = failure.message;
    status.classList.add("error");
  } finally {
    button.disabled = false;
  }
}

function numberField(label, value, max) {
  const wrapper = element("label", label);
  const input = element("input");
  input.type = "number";
  input.min = 1;
  input.max = max;
  input.value = value ?? "";
  wrapper.append(input);
  return { wrapper, input };
}

let previewedCatalog;
let selectedMappings = [];
const registration = byId("catalog-register-form");
const catalogStatus = byId("catalog-status");

function showPreview(file, preview) {
  previewedCatalog = file;
  const name = preview.filename.replace(/\.[^.]+$/, "");
  registration.elements.namedItem("name").value = name;
  registration.elements.namedItem("source_id").value = name.toLowerCase()
    .replace(/[^a-z0-9_-]+/g, "-").replace(/^[^a-z0-9]+/, "").slice(0, 64);
  registration.elements.namedItem("category").value = "";
  const container = byId("sheet-mappings");
  container.replaceChildren();
  selectedMappings = preview.sheets.map((sheet) => {
    const block = element("fieldset");
    block.append(element("legend", sheet.name));
    const use = element("input");
    use.type = "checkbox";
    use.checked = Boolean(sheet.header_row);
    const useLabel = element("label", undefined, "sheet-select");
    useLabel.append(use, document.createTextNode("Index this worksheet"));
    block.append(useLabel);
    const previewRows = element("details");
    previewRows.append(element("summary", "Preview rows and column numbers"));
    const rowList = element("div", undefined, "table-wrap");
    for (const row of sheet.rows) {
      const cells = row.cells.map((value, index) => value ? `${index + 1}: ${value}` : "").filter(Boolean);
      rowList.append(element("p", `Row ${row.row} · ${cells.join(" · ")}`));
    }
    previewRows.append(rowList);
    block.append(previewRows);
    const inputs = element("div", undefined, "mapping-inputs");
    const header = numberField("Header row", sheet.header_row, 1048575);
    inputs.append(header.wrapper);
    const fields = Object.fromEntries(preview.fields.map((field) => {
      const number = numberField(field.replaceAll("_", " "), sheet.columns[field], 16384);
      inputs.append(number.wrapper);
      return [field, number.input];
    }));
    const toggleFields = () => { inputs.hidden = !use.checked; };
    toggleFields();
    use.addEventListener("change", toggleFields);
    block.append(inputs);
    container.append(block);
    return { sheet_name: sheet.name, use, header: header.input, fields };
  });
  registration.hidden = false;
}

byId("catalog-file").addEventListener("change", () => { registration.hidden = true; });
byId("catalog-preview-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const file = byId("catalog-file").value;
  registration.hidden = true;
  await submit(event.currentTarget, catalogStatus, "Reading workbook headers…", async () => {
    const preview = await postJson("/api/catalogs/preview", { file });
    if (byId("catalog-file").value !== file) return;
    showPreview(file, preview);
    catalogStatus.textContent = `Found ${preview.sheets.length} worksheet(s) in ${preview.filename}.`;
  });
});

registration.addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = new FormData(registration);
  await submit(registration, catalogStatus, "Indexing workbook…", async () => {
    const sheets = selectedMappings.filter((sheet) => sheet.use.checked).map((sheet) => {
      const columns = Object.fromEntries(Object.entries(sheet.fields)
        .filter(([, input]) => input.value).map(([name, input]) => [name, Number(input.value)]));
      if (!sheet.header.value || (!columns.product_name && !columns.model)) {
        throw new Error(`Choose a header row and a product name or model column for ${sheet.sheet_name}.`);
      }
      return { sheet_name: sheet.sheet_name, header_row: Number(sheet.header.value), columns };
    });
    if (!sheets.length) throw new Error("Select at least one worksheet to index.");
    const result = await postJson("/api/catalogs/register", {
      file: previewedCatalog, name: values.get("name"), source_id: values.get("source_id"),
      category: values.get("category") || null, sheets,
    });
    registration.hidden = true;
    catalogStatus.textContent = `Indexed ${result.record_count} records from ${result.name}.`;
    await refreshWorkspace();
  });
});

byId("catalog-refresh-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const values = new FormData(form);
  await submit(form, catalogStatus, "Refreshing catalog…", async () => {
    const result = await postJson("/api/catalogs/refresh", {
      source_id: values.get("source_id"), file: values.get("file") || null,
    });
    catalogStatus.textContent = `Refreshed ${result.name} with ${result.record_count} records.`;
    await refreshWorkspace();
  });
});

function renderResults(results) {
  const container = byId("search-results");
  container.replaceChildren();
  if (!results.length) return;
  const table = element("table");
  const header = table.createTHead().insertRow();
  for (const label of ["Product / model", "Manufacturer", "Price", "Source", "Match"]) {
    const cell = element("th", label);
    cell.scope = "col";
    header.append(cell);
  }
  const body = table.createTBody();
  for (const item of results) {
    const row = body.insertRow();
    row.insertCell().append(element("strong", item.product_name || item.model || "Unnamed product"),
      element("small", item.model || ""));
    row.insertCell().textContent = item.manufacturer || "—";
    const price = row.insertCell();
    price.textContent = item.price === null ? "Unavailable" :
      [item.price, item.currency || "(currency missing)", item.unit ? `/ ${item.unit}` : ""].filter(Boolean).join(" ");
    if (item.price_raw && item.price_raw !== item.price) price.append(element("small", `Raw: ${item.price_raw}`));
    const source = row.insertCell();
    source.textContent = item.source.filename;
    source.append(element("small", `${item.source.sheet_name} · row ${item.source.excel_row}`));
    const match = row.insertCell();
    match.textContent = item.match_type;
    match.title = item.match_explanation;
  }
  container.append(table);
}

const search = byId("product-search");
let currentQuery;
let currentOffset = 0;

async function runSearch(query, offset) {
  const status = byId("search-status");
  const paging = byId("search-pagination");
  paging.hidden = true;
  renderResults([]);
  await submit(search, status, "Searching catalogs…", async () => {
    const params = new URLSearchParams(query);
    params.set("offset", offset);
    const page = await api(`/api/catalogs/search?${params}`);
    renderResults(page.results);
    status.textContent = page.explanation || `Results ${offset + 1}–${offset + page.results.length}`;
    currentOffset = offset;
    byId("previous-results").disabled = offset === 0;
    byId("next-results").disabled = !page.has_more;
    paging.hidden = offset === 0 && !page.has_more;
  });
}

search.addEventListener("submit", (event) => {
  event.preventDefault();
  currentQuery = new URLSearchParams(new FormData(search));
  runSearch(currentQuery, 0);
});
byId("previous-results").addEventListener("click", () => runSearch(currentQuery, Math.max(0, currentOffset - 20)));
byId("next-results").addEventListener("click", () => runSearch(currentQuery, currentOffset + 20));

const mappingFileOption = (file) => ({
  key: file.upload_id, label: `${file.filename} (version ${file.version})`,
});
const mappingTemplate = byId("mapping-template");
const mappingFields = byId("mapping-fields");
const mappingStatus = byId("mapping-status");
const mappingSave = byId("mapping-save");

mappingTemplate.addEventListener("change", () => {
  mappingFields.disabled = true;
  mappingSave.disabled = true;
  mappingStatus.textContent = "Load the draft for this template.";
});
byId("mapping-load").addEventListener("click", async () => {
  const selected = mappingTemplate.value;
  mappingFields.disabled = true;
  mappingSave.disabled = true;
  mappingStatus.classList.remove("error");
  try {
    const query = new URLSearchParams({ template_id: selected || "sample" });
    const draft = await api(`/api/mappings/draft?${query}`);
    if (mappingTemplate.value !== selected) return;
    if (draft.version) byId("mapping-instructions").value = draft.instructions_id || "";
    mappingFields.value = JSON.stringify(draft.fields, null, 2);
    mappingFields.disabled = false;
    mappingSave.disabled = false;
    mappingStatus.textContent = draft.version
      ? `Loaded draft version ${draft.version}.`
      : "Review the candidate fields and add the cells from your process instructions.";
  } catch (failure) {
    mappingStatus.classList.add("error");
    mappingStatus.textContent = failure.message;
  }
});
byId("mapping-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  await submit(event.currentTarget, mappingStatus, "Validating the draft…", async () => {
    const fields = JSON.parse(mappingFields.value);
    if (Array.isArray(fields) && !fields.length) {
      throw new Error("Add a workbook output or input before saving. In Analyze RFQ, use Template mapping and costing outputs to add an output.");
    }
    const result = await postJson("/api/mappings/draft", {
      template_id: mappingTemplate.value || "sample",
      instructions_id: byId("mapping-instructions").value || null,
      fields,
    });
    mappingStatus.textContent = `Saved draft version ${result.version} for review.`;
    window.dispatchEvent(new CustomEvent("costing:template-draft", { detail: result }));
  });
});
const dependencyList = byId("dependency-list");
const dependencyStatus = byId("dependency-status");

mappingTemplate.addEventListener("change", () => {
  dependencyList.replaceChildren();
  dependencyStatus.textContent = "";
});

function showDependency(item, templateId, save = (payload) => postJson("/api/mappings/dependencies", payload)) {
  const form = element("form", undefined, "subsection");
  form.append(element("h3", `${item.sheet}!${item.cell}`), element("p", item.formula));
  if (!item.reference) {
    form.append(element("p", "Unresolved. This formula needs review of its external references."));
    return form;
  }
  const { filename, sheet, cell } = item.reference;
  form.append(element("p", `Expected source: ${filename || "external workbook"} · ${sheet}!${cell}`));
  const controls = element("div", undefined, "form-grid");
  const choice = element("select");
  choice.add(new Option("Unresolved", ""));
  choice.add(new Option("Approved numeric override", "override"));
  for (const file of uploads.filter((item) => item.kind === "supplement")) {
    choice.add(new Option(mappingFileOption(file).label, file.upload_id));
  }
  const choiceLabel = element("label", "Resolution");
  choiceLabel.append(choice);
  const amountLabel = element("label", "Approved value");
  const amount = element("input");
  amount.inputMode = "decimal";
  amountLabel.append(amount);
  const unitLabel = element("label", "Unit");
  const unit = element("input");
  unit.placeholder = "e.g. dimensionless";
  unitLabel.append(unit);
  const button = element("button", "Save resolution");
  button.type = "submit";
  const status = element("p", item.resolution ? "Mapped for review." : "Unresolved.");
  status.setAttribute("role", "status");
  if (item.resolution?.kind === "override") {
    choice.value = "override";
    amount.value = item.resolution.value;
    unit.value = item.resolution.unit;
  } else if (item.resolution?.kind === "supplement") {
    choice.value = item.resolution.upload_id;
  }
  const updateMode = () => {
    const isOverride = choice.value === "override";
    amountLabel.hidden = unitLabel.hidden = !isOverride;
    amount.required = unit.required = isOverride;
  };
  choice.addEventListener("change", updateMode);
  updateMode();
  controls.append(choiceLabel, amountLabel, unitLabel, button);
  form.append(controls, status);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    await submit(form, status, "Validating resolution…", async () => {
      const isOverride = choice.value === "override";
      const result = await save({
        template_id: templateId, sheet: item.sheet, cell: item.cell,
        supplement_id: isOverride ? null : choice.value || null,
        value: isOverride ? amount.value : null, unit: isOverride ? unit.value : "",
      });
      status.textContent = result.resolution ? "Saved for review." : "Unresolved.";

    });
  });
  return form;
}

byId("dependency-load").addEventListener("click", async () => {
  const selected = mappingTemplate.value;
  const templateId = selected || "sample";
  dependencyStatus.classList.remove("error");
  dependencyStatus.textContent = "Inspecting template…";
  dependencyList.replaceChildren();
  try {
    const query = new URLSearchParams({ template_id: templateId });
    const data = await api(`/api/mappings/dependencies?${query}`);
    if (mappingTemplate.value !== selected) return;
    dependencyStatus.textContent = `${data.tabs.length} workbook tabs · ${data.external.length} external formula(s)`;
    const tabs = element("details");
    tabs.append(element("summary", "Workbook tabs and cross-sheet references"));
    for (const name of data.tabs) {
      const sources = data.internal.filter((link) => link.sheet === name).map((link) => link.from_sheet);
      tabs.append(element("p", sources.length ? `${name} (used by ${sources.join(", ")})` : name));
    }
    dependencyList.append(tabs, ...data.external.map((item) => showDependency(item, templateId)));
  } catch (failure) {
    dependencyStatus.classList.add("error");
    dependencyStatus.textContent = failure.message;
  }
});

const rfqForm = byId("rfq-extract-form");
const rfqStatus = byId("rfq-status");
const rfqResults = byId("rfq-results");
const rfqEditor = byId("rfq-editor");

function renderRfq(report) {
  const table = element("table");
  const labels = table.createTHead().insertRow();
  for (const label of ["Template field", "RFQ value and source", "Review status"]) {
    const heading = element("th", label);
    heading.scope = "col";
    labels.append(heading);
  }
  const statuses = {
    ready_for_review: "Ready for review", missing: "Missing value",
    conflict: "Conflicting entries", unit_mismatch: "Check unit",
  };
  const body = table.createTBody();
  for (const item of report.fields) {
    const row = body.insertRow();
    const name = row.insertCell();
    name.append(element("strong", item.label),
      element("small", `${item.target_sheet}!${item.target_cell}`));
    const details = row.insertCell();
    for (const source of item.candidates) {
      details.append(element("p", `${source.value ?? "Unavailable"} ${source.unit}`.trim()),
        element("small", `${report.rfq.filename} · ${source.sheet}!${source.cell}`));
    }
    if (!item.candidates.length) details.textContent = "—";
    const state = row.insertCell();
    state.append(element("strong", statuses[item.status]));
    if (item.expected_unit) state.append(element("small", `Expected unit: ${item.expected_unit}`));
  }
  rfqResults.replaceChildren(table);
  if (report.other_fields.length) {
    const details = element("details");
    details.append(element("summary", "Other RFQ fields"));
    for (const source of report.other_fields) {
      details.append(element("p", `${source.label}: ${source.value ?? "Unavailable"} ${source.unit} · ${source.sheet}!${source.cell}`.trim()));
    }
    rfqResults.append(details);
  }
}

for (const picker of [mappingTemplate, byId("rfq-file")]) {
  picker.addEventListener("change", () => {
    rfqResults.replaceChildren();
    rfqEditor.replaceChildren();
    rfqStatus.textContent = "";
    clearPriceReview();
    if (picker.id === "rfq-file") setCostingStep(1);
  });
}
rfqForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const templateId = mappingTemplate.value || "sample";
  const rfqId = byId("rfq-file").value;
  rfqResults.replaceChildren();
  rfqEditor.replaceChildren();
  clearPriceReview();
  await submit(rfqForm, rfqStatus, "Reading RFQ workbook…", async () => {
    const report = await postJson("/api/rfq/extract", { template_id: templateId, rfq_id: rfqId }).catch((failure) => {
      if (graphExecution) workflowEvent("error", failure.message);
      throw failure;
    });
    if (templateId !== (mappingTemplate.value || "sample") || rfqId !== byId("rfq-file").value) return;
    renderRfq(report);
    if (graphExecution) workflowEvent("approval", "RFQ extracted. Review field values and any catalog prices below.");
    renderRfqEditor(report, templateId);
    openPriceReview(report, templateId);
    setCostingStep(2, byId("rfq-results"), byId("calculate-section"));
    const flagged = report.fields.filter((field) => field.status !== "ready_for_review").length;
    const mapping = report.mapping_version ? `Mapping v${report.mapping_version}` : "Template starter mapping";
    rfqStatus.textContent = `${report.rfq.filename} v${report.rfq.version} · ${mapping} · ${flagged} flagged field(s)`;
  });
});

const pricePanel = byId("price-review");
const priceStatus = byId("price-status");
const priceCandidates = byId("price-candidates");
const priceApprovals = byId("price-approvals");
let priceContext;

function clearPriceReview() {
  priceContext = null;
  pricePanel.hidden = true;
  priceCandidates.replaceChildren();
  priceApprovals.replaceChildren();
  priceStatus.textContent = "";
  byId("run-details").replaceChildren();
  byId("run-status").textContent = "";
}

function priceLabel(product) {
  if (product.price === null) return "Price unavailable";
  return [product.price, product.currency || "(currency missing)", product.unit || "(unit missing)"].join(" · ");
}

function priceCitation(product) {
  const source = product.source;
  return `${source.filename} · ${source.sheet_name} · row ${source.excel_row} · ${source.source_id}`;
}

async function showPriceApprovals(context) {
  const query = new URLSearchParams({ rfq_id: context.rfq.upload_id, template_id: context.templateId });
  const { approvals } = await api(`/api/rfq/prices?${query}`);
  if (priceContext !== context) return;
  priceApprovals.replaceChildren();
  if (!approvals.length) return;
  priceApprovals.append(element("h3", "Recorded approvals"));
  for (const approval of approvals) {
    const product = approval.product;
    const row = element("div", undefined, "entry");
    const summary = element("div");
    summary.append(element("strong", `${product.model || product.product_name} · ${priceLabel(product)}`),
      element("p", priceCitation(product)));
    row.append(summary, element("small", new Date(approval.approved_at).toLocaleString()));
    priceApprovals.append(row);
  }
}

function openPriceReview(report, templateId) {
  const context = { ...report, templateId };
  priceContext = context;
  const models = new Set(report.other_fields
    .filter((item) => item.label.trim().toLowerCase() === "requested catalog model" && item.value)
    .map((item) => item.value));
  byId("price-query").value = models.size === 1 ? [...models][0] : "";
  pricePanel.hidden = false;
  openWorkspaceSection("price-review");
  showPriceApprovals(context).catch((failure) => {
    if (priceContext === context) priceStatus.textContent = failure.message;
  });
}

function renderPriceCandidates(products, query, context) {
  const form = element("form");
  const table = element("table");
  const header = table.createTHead().insertRow();
  for (const label of ["Select", "Product and model", "Price, currency, unit", "Source row", "Match"]) {
    const heading = element("th", label);
    heading.scope = "col";
    header.append(heading);
  }
  const body = table.createTBody();
  const approve = element("button", "Approve selected price");
  approve.type = "submit";
  approve.disabled = true;
  let chosen;
  for (const item of products) {
    const row = body.insertRow();
    const radio = element("input");
    radio.type = "radio";
    radio.name = "price-candidate";
    radio.disabled = item.price === null || !item.currency || !item.unit;
    radio.setAttribute("aria-label", `${item.model || item.product_name} · ${priceCitation(item)}`);
    radio.addEventListener("change", () => { chosen = item; approve.disabled = false; });
    row.insertCell().append(radio);
    row.insertCell().textContent = [item.product_name, item.model, item.manufacturer].filter(Boolean).join(" · ");
    row.insertCell().textContent = priceLabel(item);
    const source = row.insertCell();
    source.textContent = priceCitation(item);
    source.append(element("small", `Catalog version ${item.source.sha256.slice(0, 12)}`));
    row.insertCell().textContent = item.match_type;
  }
  const message = element("p");
  message.setAttribute("role", "status");
  form.append(table, message, approve);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!chosen || priceContext !== context) return;
    await submit(form, message, "Recording approval…", async () => {
      await postJson("/api/rfq/prices", {
        rfq_id: context.rfq.upload_id, template_id: context.templateId,
        mapping_version: context.mapping_version, query,
        record_id: chosen.record_id, catalog_sha256: chosen.source.sha256,
      });
      message.textContent = "Price approval saved.";
      await showPriceApprovals(context);
    });
  });
  priceCandidates.replaceChildren(form);
}

byId("price-find").addEventListener("submit", async (event) => {
  event.preventDefault();
  const context = priceContext;
  const query = byId("price-query").value.trim();
  if (!context) return;
  priceCandidates.replaceChildren();
  await submit(event.currentTarget, priceStatus, "Finding catalog prices…", async () => {
    const scope = workflowRevision;
    if (graphExecution) workflowEvent("lookup", "Searching the connected catalogs.");
    const results = await workflowPriceSearch(query);
    if (priceContext !== context || scope !== workflowRevision) return;
    if (results.results.length) renderPriceCandidates(results.results, query, context);
    if (graphExecution) workflowEvent("approval", "Review the catalog results below.");
    priceStatus.textContent = results.results.length
      ? "Choose the exact source row to approve. Rows need a price, currency, and unit."
      : "No catalog prices matched.";
  });
});

const runDetails = byId("run-details");
const runStatus = byId("run-status");

function addRunSection(title, entries) {
  if (!entries.length) return;
  const section = element("section", undefined, "subsection");
  section.append(element("h3", title));
  const list = element("ul");
  for (const text of entries) list.append(element("li", text));
  section.append(list);
  runDetails.append(section);
}

function renderRunReview(review, payload, approvals) {
  runDetails.replaceChildren();
  addRunSection("RFQ inputs", review.fields.map((field) => {
    const candidate = field.candidates[0];
    const value = field.status === "ready_for_review" ? `${candidate.value} ${candidate.unit}`.trim() :
      field.status === "deferred_to_process" ? "Enter during the process" : "Needs review";
    return `${field.label}: ${value} · ${field.target_sheet}!${field.target_cell}`;
  }));
  addRunSection("External dependencies", review.external.map((item) => {
    const resolution = item.resolution;
    const source = resolution?.kind === "override" ? `${resolution.value} ${resolution.unit}` :
      resolution ? `${resolution.filename} v${resolution.version}` : "Unresolved";
    return `${item.sheet}!${item.cell}: ${source}`;
  }));

  const form = element("form", undefined, "subsection");
  const controls = element("div", undefined, "form-grid");
  const selections = [];
  const approve = element("button", "Approve calculation inputs");
  approve.type = "submit";
  approve.disabled = Boolean(review.blockers.length);
  for (const rate of review.catalog_rates) {
    const select = element("select");
    select.add(new Option("Choose an approved source row", ""));
    for (const approval of approvals.filter((item) => item.mapping_version === review.mapping_version
      && (!payload.workflow || payload.workflow.catalogs.includes(item.product.source.source_id)))) {
      const product = approval.product;
      select.add(new Option(`${priceLabel(product)} · ${priceCitation(product)}`, approval.approval_id));
    }
    select.value = rate.approval_id || "";
    select.addEventListener("change", () => { approve.disabled = true; });
    const label = element("label", `${rate.field.label} · ${rate.target}`);
    label.append(select);
    controls.append(label);
    selections.push([rate.target, select]);
  }
  if (selections.length) {
    const reviewPrices = element("button", "Update price selections", "secondary");
    reviewPrices.type = "button";
    reviewPrices.addEventListener("click", () => {
      const prices = Object.fromEntries(selections.filter(([, select]) => select.value)
        .map(([cell, select]) => [cell, Number(select.value)]));
      loadRunReview({ ...payload, prices });
    });
    controls.append(reviewPrices);
    form.append(controls);
  }
  addRunSection("Decisions needed", review.blockers);
  form.append(approve);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    await submit(form, runStatus, "Saving calculation approval…", async () => {
      const result = await postJson("/api/runs/approve", { ...payload, fingerprint: review.fingerprint });
      runStatus.textContent = `Run ${result.run_id} approved and ready for calculation.`;
      if (graphExecution) workflowEvent("engine", "Approved. Run the LibreOffice calculation below.", {runId: result.run_id});
      showCalculationAction(result.run_id, runDetails, undefined, review.process_plan, false, byId("rfq-results"));
      loadRunHistory(0);
    });
  });
  runDetails.append(workbookValueReview(review, (workbook_review) => loadRunReview({ ...payload, workbook_review })), form);
}

async function loadRunReview(payload) {
  const context = priceContext;
  const scope = workflowRevision;
  runDetails.replaceChildren();
  runStatus.classList.remove("error");
  runStatus.textContent = "Checking inputs and source versions…";
  try {
    const query = new URLSearchParams({ rfq_id: payload.rfq_id, template_id: payload.template_id });
    const [review, { approvals }] = await Promise.all([
      postJson("/api/runs/review", payload),
      api(`/api/rfq/prices?${query}`),
    ]);
    if (priceContext !== context || scope !== workflowRevision) return;
    if (!payload.workbook_review) {
      return loadRunReview({ ...payload, workbook_review: { keep_remaining: false, choices: {} } });
    }
    renderRunReview(review, payload, approvals);
    if (graphExecution) workflowEvent("approval", review.blockers.length ? "Resolve the decisions listed in the review." : "Calculation inputs are ready for approval.");
    runStatus.textContent = review.blockers.length
      ? `${review.blockers.length} decision(s) needed before approval.`
      : `RFQ v${review.rfq.version} · Mapping v${review.mapping_version} · Ready for approval.`;
  } catch (failure) {
    if (priceContext !== context) return;
    runStatus.classList.add("error");
    runStatus.textContent = failure.message;
  }
}

byId("run-review").addEventListener("click", () => {
  if (!priceContext) return;
  loadRunReview({
    rfq_id: priceContext.rfq.upload_id, template_id: priceContext.templateId, prices: {},
    ...(graphExecution ? { workflow: graphExecution.plan.workflow, workflow_id: graphExecution.workflow_id } : {}),
  });
});

function showCalculationAction(runId, container = runDetails, report = (stage, message) => {
  if (container === runDetails && graphExecution) workflowEvent(stage, message, {runId});
}, processPlan, paused = false, reviewTarget) {
  const panel = element("section", undefined, "subsection");
  if (reviewTarget?.id === "review-and-resolve") panel.dataset.costingStage = "3";
  const calculateLabel = reviewTarget ? "Calculate workbook" : "Run LibreOffice calculation";
  const button = element("button", paused ? "Open paused process step" : calculateLabel);
  button.type = "button";
  const status = element("p");
  status.setAttribute("role", "status");
  const diagnostics = element("ul");
  const path = `/api/runs/${runId}/calculate`;
  if (processPlan) panel.append(processPlanSummary(processPlan));
  panel.append(button, status, diagnostics);
  container.append(panel);
  if (reviewTarget) setCostingStep(3, reviewTarget, panel);
  button.addEventListener("click", () => monitor(!paused));

  async function monitor(start) {
    button.disabled = true;
    status.classList.remove("error");
    status.textContent = "Starting calculation…";
    diagnostics.replaceChildren();
    try {
      if (start) await postJson(path, {});
      while (panel.isConnected) {
        const state = await api(path);
        const captions = {
          queued: "Calculation queued…", preparing: "Preparing the isolated workbook…",
          recalculating: "LibreOffice is recalculating…", validating: "Checking formulas and outputs…",
        };
        if (state.status === "completed") {
          status.textContent = `Run ${runId} calculated and validated.`;
          report("output", "Calculation completed. Your files are ready.");
          panel.append(downloadActions(runId));
          if (reviewTarget && costingApprovalTarget === panel) {
            showCostingDownload(`Run ${runId} is ready.`, ...downloadActions(runId, "Download workbook").children);
          }
          if (container === runDetails) loadRunHistory(0);
          for (const [sheet, cells] of Object.entries(state.result.outputs)) {
            for (const [cell, result] of Object.entries(cells)) {
              diagnostics.append(element("li", `${sheet}!${cell}: ${result.value}`));
            }
          }
          return;
        }
        if (state.status === "failed") {
          for (const item of state.result?.formula_errors || []) {
            diagnostics.append(element("li", `${item.sheet}!${item.cell}: ${item.error}`));
          }
          throw new Error(state.result?.error || "Calculation failed.");
        }
        if (state.status === "paused") {
          status.textContent = "Waiting for your response.";
          const checkpoint = processCheckpointForm(runId, state.result, () => {
            checkpoint.remove();
            monitor(false);
          });
          panel.append(checkpoint);
          report("engine", status.textContent);
          return;
        }
        const step = state.result?.process_step;
        status.textContent = step ? `Step ${step.step} of ${step.total} · ${step.title}` : captions[state.status] || state.status;
        report("engine", status.textContent);
        await new Promise((resolve) => setTimeout(resolve, 1000));
      }
    } catch (failure) {
      status.textContent = failure.message;
      status.classList.add("error");
      report("error", failure.message);
      paused = false;
      button.textContent = calculateLabel;
      button.disabled = false;
    }
  }
}

function downloadActions(runId, workbookLabel = "Download Excel") {
  const actions = element("div", undefined, "form-grid");
  for (const [kind, label] of [
    ["workbook", workbookLabel], ["audit", "Download audit JSON"], ["bundle", "Download complete ZIP"],
  ]) {
    const link = element("a", label, "download-link");
    link.href = `/api/runs/${runId}/download/${kind}`;
    actions.append(link);
  }
  return actions;
}

const historyContainer = byId("history-runs");
const historyStatus = byId("history-status");
const historyPrevious = byId("history-previous");
const historyNext = byId("history-next");
let historyOffset = 0;
let historyRequest = 0;

function renderHistoryRun(run) {
  const panel = element("details", undefined, "subsection");
  const label = run.status === "completed" ? "Completed" :
    run.status === "approved" ? "Approved" : run.status[0].toUpperCase() + run.status.slice(1);
  panel.append(element("summary", `Run ${run.run_id} · ${run.rfq.filename} v${run.rfq.version} · ${label}`));
  panel.append(element("p", `Mapping v${run.mapping_version} · Approved ${new Date(run.approved_at).toLocaleString()}`));
  if (run.result?.error) panel.append(element("p", run.result.error, "error"));
  const details = element("ul");
  for (const output of run.outputs || []) {
    const cell = output.cell.toUpperCase();
    const value = run.result?.outputs?.[output.sheet]?.[cell]?.value;
    if (value == null) continue;
    details.append(element("li", `${output.label}: ${value} ${output.unit} · ${output.sheet}!${cell}`.trim()));
  }
  for (const fault of run.result?.formula_errors || []) {
    details.append(element("li", `${fault.sheet}!${fault.cell}: ${fault.error}`));
  }
  if (details.children.length) panel.append(details);
  if (run.status === "completed") {
    panel.append(downloadActions(run.run_id));
  } else {
    showCalculationAction(run.run_id, panel, undefined, undefined, run.status === "paused");
  }
  return panel;
}

async function loadRunHistory(offset) {
  const request = ++historyRequest;
  historyStatus.classList.remove("error");
  historyStatus.textContent = "Loading runs…";
  try {
    const result = await api(`/api/runs?${new URLSearchParams({ offset })}`);
    if (request !== historyRequest) return;
    historyOffset = result.offset;
    historyContainer.replaceChildren(...result.runs.map(renderHistoryRun));
    if (result.offset === 0) renderComparisonChoices(result.runs);
    historyPrevious.hidden = historyOffset === 0;
    historyNext.hidden = !result.has_more;
    historyStatus.textContent = result.runs.length ? "" : "No approved runs yet.";
    if (historyOffset === 0) {
      byId("run-overview").textContent = result.runs.length
        ? `Latest run: #${result.runs[0].run_id} · ${result.runs[0].status}`
        : "No approved runs yet.";
    }
  } catch (failure) {
    if (request !== historyRequest) return;
    historyStatus.textContent = failure.message;
    historyStatus.classList.add("error");
  }
}

byId("history-refresh").addEventListener("click", () => loadRunHistory(historyOffset));
historyPrevious.addEventListener("click", () => loadRunHistory(Math.max(0, historyOffset - 25)));
historyNext.addEventListener("click", () => loadRunHistory(historyOffset + 25));


function renderRfqEditor(report, templateId) {
  rfqEditor.replaceChildren();
  const download = element("a", "Download this RFQ version", "download-link");
  download.href = `/api/rfq/${encodeURIComponent(report.rfq.upload_id)}/download`;
  if (!/\.(xlsx|xlsm)$/i.test(report.rfq.filename)) {
    rfqEditor.append(element("p", "Upload an XLSX copy to edit this RFQ in the workspace."), download);
    return;
  }

  const panel = element("details", undefined, "subsection");
  panel.append(element("summary", "Edit RFQ fields"));
  panel.append(element("p", "Changes are saved to a new RFQ version. Review the new version before calculating."));
  const form = element("form");
  const table = element("table");
  const headings = table.createTHead().insertRow();
  for (const text of ["Field", "Value", "Unit", "Source"]) {
    const heading = element("th", text);
    heading.scope = "col";
    headings.append(heading);
  }
  const body = table.createTBody();
  const rows = [];
  const add = element("button", "Add field", "secondary");
  add.type = "button";
  const save = element("button", "Apply and save RFQ changes");
  save.type = "submit";
  const status = element("p");
  status.setAttribute("role", "status");

  function addRow(initial, source, isNew = false) {
    const row = body.insertRow();
    const inputs = {};
    for (const [key, limit] of [["label", 180], ["value", 10000], ["unit", 80]]) {
      const input = element("input");
      input.type = "text";
      input.maxLength = limit;
      input.value = initial[key];
      input.setAttribute("aria-label", `${key === "label" ? "Field" : key} for ${initial.label || "new row"}`);
      row.insertCell().append(input);
      inputs[key] = input;
    }
    row.insertCell().textContent = source.cell ? `${source.sheet}!${source.cell}` : "New row";
    rows.push({ inputs, initial, source, isNew });
    return inputs.label;
  }

  const seen = new Set();
  const candidates = [...report.fields.flatMap((field) => field.candidates), ...report.other_fields];
  for (const entry of candidates) {
    const key = `${entry.sheet}!${entry.cell}`;
    if (seen.has(key)) continue;
    seen.add(key);
    addRow({ label: entry.label, value: entry.value ?? "", unit: entry.unit }, entry);
  }
  for (const field of report.fields.filter((item) => !item.candidates.length)) {
    addRow({ label: field.rfq_field, value: "", unit: field.expected_unit }, {});
  }
  add.addEventListener("click", () => addRow({ label: "", value: "", unit: "" }, {}, true).focus());

  const wrapper = element("div", undefined, "table-wrap");
  wrapper.append(table);
  const actions = element("div", undefined, "form-grid");
  actions.append(add, save, download);
  form.append(wrapper, actions, status);
  panel.append(form);
  rfqEditor.append(panel);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    await submit(form, status, "Saving the new RFQ version…", async () => {
      const changes = [];
      for (const { inputs, initial, source, isNew } of rows) {
        const edited = Object.fromEntries(Object.entries(inputs).map(([key, input]) => [key, input.value.trim()]));
        if (!Object.keys(edited).some((key) => edited[key] !== initial[key].trim())) continue;
        if (!edited.label) throw new Error("Enter a field name for each changed row.");
        if (!source.cell && !isNew && !edited.value) continue;
        changes.push({ ...edited, sheet: source.sheet ?? null, cell: source.cell ?? null });
      }
      if (!changes.length) throw new Error("Edit a field or add a row before saving.");
      const saved = await postJson("/api/rfq/edit", { rfq_id: report.rfq.upload_id, rows: changes });
      await refreshWorkspace();
      if (!panel.isConnected || templateId !== (mappingTemplate.value || "sample")) return;
      byId("rfq-file").value = saved.upload_id;
      rfqForm.requestSubmit();
    });
  });
}

let graphExecution = null;
let workflowRevision = 0;

function workflowEvent(stage, message, extra = {}) {
  window.dispatchEvent(new CustomEvent("costing:progress", { detail: { stage, message, ...extra } }));
}

window.addEventListener("costing:execute", ({ detail }) => {
  if (detail.analyzeWithCodex) return;
  const { plan } = detail;
  const template = plan.template_id === "sample" ? "" : plan.template_id;
  if (![...mappingTemplate.options].some((item) => item.value === template)
      || ![...byId("rfq-file").options].some((item) => item.value === plan.rfq_id)) {
    const rfq = window.costingWorkspace?.uploads.find((item) => item.upload_id === plan.rfq_id);
    workflowEvent("error", rfq && !/\.(?:xlsx|xlsm|xls|xlsb|xltx|xltm|ods)$/i.test(rfq.filename)
      ? "Choose Run with Codex for Word, text, or PDF RFQs."
      : "Reconnect your template or RFQ and finalize the graph again.");
    return;
  }
  mappingTemplate.value = template;
  mappingTemplate.dispatchEvent(new Event("change"));
  byId("rfq-file").value = plan.rfq_id;
  byId("rfq-file").dispatchEvent(new Event("change"));
  graphExecution = detail;
  workflowRevision++;
  workflowEvent("analyzer", "Extracting mapped RFQ fields.");
  openWorkspaceSection("rfq-review");
  rfqForm.requestSubmit();
});

for (const picker of [mappingTemplate, byId("rfq-file")]) {
  picker.addEventListener("change", () => {
    graphExecution = null;
    workflowRevision++;
  });
}
window.addEventListener("costing:invalidate", () => {
  if (!graphExecution) return;
  graphExecution = null;
  workflowRevision++;
  clearPriceReview();
});
window.refreshCostingWorkspace = refreshWorkspace;

async function workflowPriceSearch(query) {
  if (!graphExecution) return api(`/api/catalogs/search?${new URLSearchParams({ query })}`);
  const catalogs = graphExecution.plan.workflow.catalogs;
  if (!catalogs.length) throw new Error("Connect an indexed catalog before searching for workflow prices.");
  const pages = await Promise.all(catalogs.map((source_id) => api(
    `/api/catalogs/search?${new URLSearchParams({ query, source_id })}`,
  )));
  const rank = { exact: 0, fts: 1, fuzzy: 2 };
  return { results: pages.flatMap((page) => page.results).sort((a, b) =>
    rank[a.match_type] - rank[b.match_type] || (b.relevance ?? 0) - (a.relevance ?? 0)).slice(0, 50) };
}

byId("mapping-demo").addEventListener("click", async () => {
  const selected = mappingTemplate.value;
  mappingStatus.classList.remove("error");
  try {
    const query = new URLSearchParams({ template_id: selected || "sample", preset: "conveyor-demo" });
    const draft = await api(`/api/mappings/draft?${query}`);
    if (mappingTemplate.value !== selected) return;
    mappingFields.value = JSON.stringify(draft.fields, null, 2);
    mappingFields.disabled = mappingSave.disabled = false;
    mappingStatus.textContent = "Loaded the six RFQ 002–003 inputs and three outputs. Review and save this draft.";
  } catch (failure) {
    mappingStatus.classList.add("error");
    mappingStatus.textContent = failure.message;
  }
});

const compareFirst = byId("compare-first");
const compareSecond = byId("compare-second");
let comparisonRuns = [];

function renderComparisonChoices(runs) {
  comparisonRuns = runs.filter((run) => run.status === "completed");
  const options = comparisonRuns.map((run) => ({
    key: String(run.run_id), label: `#${run.run_id} · ${run.rfq.filename} v${run.rfq.version}`,
  }));
  updateOptions(compareFirst, "Choose first run", options);
  updateOptions(compareSecond, "Choose second run", options);
  if (options.length > 1 && !compareFirst.value && !compareSecond.value) {
    compareFirst.value = options[1].key;
    compareSecond.value = options[0].key;
  }
  renderComparison();
}

function comparisonCells(run) {
  const reported = (run.inputs || []).map((item) => ({ ...item, group: "RFQ input" }));
  for (const [sheet, cells] of Object.entries(run.result.outputs || {})) {
    for (const [cell, result] of Object.entries(cells)) {
      const field = run.outputs.find((item) => item.sheet === sheet && item.cell.toUpperCase() === cell);
      reported.push({ group: "Output", sheet, cell, value: result.value, label: field?.label || cell,
        unit: field?.unit || "" });
    }
  }
  return new Map(reported.map((field) => [`${field.group}:${field.sheet}!${field.cell.toUpperCase()}`, field]));
}

function renderComparison() {
  const status = byId("compare-status");
  const output = byId("compare-results");
  output.replaceChildren();
  const first = comparisonRuns.find((run) => String(run.run_id) === compareFirst.value);
  const second = comparisonRuns.find((run) => String(run.run_id) === compareSecond.value);
  if (!first || !second || first === second) {
    status.textContent = comparisonRuns.length < 2 ? "Complete two calculations to compare them."
      : "Choose two different completed runs.";
    return;
  }
  const table = element("table");
  const heading = table.createTHead().insertRow();
  for (const title of ["Field", `Run #${first.run_id}`, `Run #${second.run_id}`, "Change"]) {
    const cell = element("th", title);
    cell.scope = "col";
    heading.append(cell);
  }
  const left = comparisonCells(first), right = comparisonCells(second);
  const body = table.createTBody();
  let changed = 0;
  const display = (field) => field?.value == null ? "—" : `${field.value} ${field.unit}`.trim();
  for (const key of new Set([...left.keys(), ...right.keys()])) {
    const a = left.get(key), b = right.get(key), field = a || b;
    const row = body.insertRow();
    row.insertCell().append(element("strong", field.label),
      element("small", `${field.group} · ${field.sheet}!${field.cell}`));
    row.insertCell().textContent = display(a);
    row.insertCell().textContent = display(b);
    const change = row.insertCell();
    if (a?.value == null || b?.value == null || a.unit !== b.unit) {
      change.textContent = "—";
    } else if (String(a.value) === String(b.value)) {
      change.textContent = "Same";
    } else {
      changed++;
      row.className = "compare-changed";
      const delta = Number(b.value) - Number(a.value);
      change.textContent = Number.isFinite(delta) && String(a.value).trim() && String(b.value).trim()
        ? new Intl.NumberFormat(undefined, { signDisplay: "exceptZero", maximumFractionDigits: 4 }).format(delta)
        : "Changed";
    }
  }
  status.textContent = `${changed} changed field(s) across the matched Excel cells.`;
  output.append(table);
  for (const run of [first, second]) {
    output.append(element("h3", `Downloads for run #${run.run_id}`), downloadActions(run.run_id));
  }
}

byId("compare-refresh").addEventListener("click", () => loadRunHistory(0));
compareFirst.addEventListener("change", renderComparison);
compareSecond.addEventListener("change", renderComparison);

installWorkspacePanels();
openWorkspaceSection(location.hash.slice(1));
refreshWorkspace();
loadRunHistory(0);
