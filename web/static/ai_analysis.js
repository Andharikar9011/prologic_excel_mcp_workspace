const aiRfq = byId("ai-rfq");
const aiRfqFile = byId("ai-rfq-file");
const aiRfqUpload = byId("ai-rfq-upload");
const aiRfqUploadStatus = byId("ai-rfq-upload-status");
const aiTemplate = byId("ai-template");
const aiItem = byId("ai-item");
const aiStatus = byId("ai-status");
const aiMappingStatus = byId("ai-map-status");
const aiExtraction = byId("ai-extraction");
const aiMapping = byId("ai-mapping");
const aiExtractForm = byId("ai-extract-form");
const aiMapForm = byId("ai-map-form");
let analysisAttempt = 0;
let mappingAttempt = 0;
let analysisResult;
let latestAiGraph;

function aiProgress(stage, message, context) {
  if (context?.workflow_id) window.dispatchEvent(new CustomEvent("costing:progress", { detail: { stage, message } }));
}

function showAiFiles(data) {
  if (!data) return;
  const formats = data.workflow_upload_formats?.rfq || [];
  aiRfqFile.accept = byId("job-rfq-file").accept = formats.join(",");
  updateOptions(aiRfq, "Choose an uploaded RFQ", data.uploads.filter((file) => file.kind === "rfq"
    && formats.some((suffix) => file.filename.toLowerCase().endsWith(suffix))).map(mappingFileOption));
  updateOptions(aiTemplate, "Choose a costing workbook", [
    { key: "sample", label: "Bundled conveyor template" },
    ...data.uploads.filter((file) => file.kind === "template").map(mappingFileOption),
  ]);
  aiRfqUpload.textContent = aiRfq.value ? "Change file" : "Upload RFQ";
  byId("spreadsheet-rfq-file").accept = ".ods,.xls,.xlsb,.xlsm,.xlsx,.xltm,.xltx";
}

function selectUploadedFile(select, saved) {
  if (![...select.options].some((option) => option.value === saved.upload_id)) {
    select.add(new Option(mappingFileOption(saved).label, saved.upload_id));
  }
  select.value = saved.upload_id;
  select.dispatchEvent(new Event("change"));
}

function bindAnalysisUpload(input, button, status, kind, onUploaded) {
  button.addEventListener("click", () => input.click());
  input.addEventListener("change", async () => {
    const file = input.files[0];
    if (!file) return;
    button.disabled = true;
    status.classList.remove("error");
    status.textContent = "Uploading file…";
    try {
      const formats = input.accept.split(",").filter(Boolean);
      if (formats.length && !formats.some((suffix) => file.name.toLowerCase().endsWith(suffix))) {
        throw new Error(`Choose a file in a supported format (${formats.join(", ")}).`);
      }
      const saved = await api(`/api/uploads?${new URLSearchParams({ kind, filename: file.name })}`, {
        method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file,
      });
      await refreshWorkspace();
      onUploaded(saved);
      status.textContent = `Uploaded and selected ${saved.filename}.`;
    } catch (failure) {
      status.classList.add("error");
      status.textContent = failure.message;
    } finally {
      button.disabled = false;
      input.value = "";
    }
  });
}

bindAnalysisUpload(aiRfqFile, aiRfqUpload, aiRfqUploadStatus, "rfq", (saved) => selectUploadedFile(aiRfq, saved));
bindAnalysisUpload(byId("ai-workbook-file"), byId("ai-workbook-upload"), byId("ai-workbook-upload-status"),
  "template", (saved) => selectUploadedFile(aiTemplate, saved));
bindAnalysisUpload(byId("spreadsheet-rfq-file"), byId("spreadsheet-rfq-upload"),
  byId("spreadsheet-rfq-status"), "rfq", (saved) => selectUploadedFile(byId("rfq-file"), saved));

function showAiExtraction(result) {
  analysisResult = result;
  window.dispatchEvent(new CustomEvent("costing:extraction", { detail: result }));
  aiExtraction.replaceChildren();
  for (const [itemIndex, item] of result.extraction.items.entries()) {
    const section = element("details", undefined, "rfq-item");
    section.open = itemIndex === 0;
    const missing = item.requirements.filter((requirement) => requirement.candidates.length !== 1).length;
    const summary = element("summary");
    summary.append(element("strong", item.name));
    summary.append(element("span", `${item.requirements.length} details${missing ? ` · ${missing} need review` : ""}`, "rfq-item-count"));
    section.append(summary);
    if (item.proposed_family) section.append(element("p", item.proposed_family, "rfq-item-family"));
    const table = element("table", undefined, "rfq-extraction-table");
    const header = table.createTHead().insertRow();
    for (const label of ["Requirement", "Extracted value", "Status"]) {
      const heading = element("th", label);
      heading.scope = "col";
      header.append(heading);
    }
    const body = table.createTBody();
    const pages = element("div", undefined, "form-grid rfq-extraction-pages");
    const previous = element("button", "Previous", "secondary");
    const next = element("button", "Next", "secondary");
    const count = element("span");
    previous.type = next.type = "button";
    pages.append(previous, count, next);
    let page = 0;
    const pageSize = 20;
    function showPage() {
      body.replaceChildren();
      for (const requirement of item.requirements.slice(page * pageSize, (page + 1) * pageSize)) {
        const row = body.insertRow();
        row.className = requirement.candidates.length === 1 ? "" : "rfq-needs-review";
        const name = row.insertCell();
        name.append(element("strong", requirement.label));
        const value = row.insertCell();
        if (!requirement.candidates.length) {
          value.textContent = "Value needed";
        }
        for (const candidate of requirement.candidates) {
          const shown = candidate.number ?? candidate.text ?? `${candidate.minimum}–${candidate.maximum}`;
          value.append(element("div", [shown, candidate.unit].filter(Boolean).join(" ")));
          const evidence = element("details");
          evidence.append(element("summary", "Source and details"));
          if (candidate.qualifier !== "unspecified") evidence.append(element("p", candidate.qualifier));
          for (const citation of candidate.citations) {
            evidence.append(element("p", `${citation.location} · ${citation.quote}`));
          }
          value.append(evidence);
        }
        const status = row.insertCell();
        status.textContent = requirement.candidates.length === 1 ? "Found" :
          requirement.candidates.length ? "Check values" : "Missing";
        if (requirement.question) {
          const question = element("details");
          question.append(element("summary", "Question"), element("p", requirement.question));
          status.append(question);
        }
      }
      previous.disabled = page === 0;
      next.disabled = (page + 1) * pageSize >= item.requirements.length;
      count.textContent = item.requirements.length
        ? `${page * pageSize + 1}–${Math.min((page + 1) * pageSize, item.requirements.length)} of ${item.requirements.length}`
        : "No requirements";
    }
    previous.addEventListener("click", () => { page--; showPage(); });
    next.addEventListener("click", () => { page++; showPage(); });
    showPage();
    const listing = element("div", undefined, "table-wrap rfq-extraction-list");
    listing.append(table);
    section.append(listing);
    if (item.requirements.length > pageSize) section.append(pages);
    const sources = element("details");
    sources.append(element("summary", "Product sources"));
    for (const citation of item.citations) sources.append(element("p", `${citation.location} · ${citation.quote}`));
    section.append(sources);
    aiExtraction.append(section);
  }
  updateOptions(aiItem, "Choose a quote item", result.extraction.items.map((item) => ({ key: item.id, label: item.name })));
  if (result.extraction.items.length === 1) aiItem.value = result.extraction.items[0].id;
  aiMapForm.hidden = false;
  byId("ai-extraction-details").hidden = false;
  setCostingStep(2, aiMapForm, null);
}

function workbookDisplayName(templateId) {
  if (templateId === "sample") return "Bundled conveyor template";
  return window.costingWorkspace?.uploads?.find((file) => file.upload_id === templateId)?.filename || templateId;
}

function showAiMapping(result, context) {
  const formulaContext = { requirementsFor: (id) => analysisResult.extraction.items.find((item) => item.id === id)?.requirements };
  const table = element("table");
  const header = table.createTHead().insertRow();
  for (const text of ["Requirement", "Proposed workbook cell", "Value in the unit used in the workbook", "Review"]) {
    const heading = element("th", text);
    heading.scope = "col";
    header.append(heading);
  }
  const body = table.createTBody();
  const item = analysisResult.extraction.items.find((item) => item.id === result.item_id);
  for (const field of result.fields) {
    const row = body.insertRow();
    row.insertCell().textContent = item.requirements.find((line) => line.id === field.requirement_id)?.label || field.requirement_id;
    row.insertCell().textContent = `${field.sheet}!${field.cell} · ${field.workbook_label}`;
    row.insertCell().textContent = field.value == null ? "—" : [field.value, field.expected_unit].filter(Boolean).join(" ");
    const review = row.insertCell();
    review.append(element("p", field.reason || (field.automatic_conversion
      ? `Converted from ${field.original_value} ${field.original_unit}` : "Proposed")));
    review.append(mappingEditor(result, context, field.requirement_id, field));
  }
  const derived = result.derived_fields || [];
  const saveMapping = (edited) => {
    showAiMapping(edited, context);
    showAiCosting(edited, analysisResult, context);
    aiMappingStatus.textContent = `Saved mapping draft v${edited.version}. Review costing inputs again.`;
  };
  for (const field of derived) {
    const row = body.insertRow();
    row.insertCell().textContent = field.label;
    row.insertCell().textContent = `${field.sheet}!${field.cell} · ${field.workbook_label}`;
    row.insertCell().textContent = `${field.value} ${field.expected_unit}`;
    row.insertCell().append(element("p", field.expression), formulaEditor(result, item.requirements, saveMapping, field, formulaContext));
  }
  const matched = new Set([
    ...result.fields.map((field) => field.requirement_id),
    ...derived.flatMap((field) => field.operands.map((operand) => operand.requirement_id)),
  ]);
  const unmatched = item.requirements.filter((field) => !matched.has(field.id));
  aiMapping.replaceChildren();
  byId("ai-mapping-details").hidden = false;
  aiMapping.append(mappingVersions(result, saveMapping), templateDraftControls(result, context));
  if (result.fields.length || derived.length) aiMapping.append(table);
  if (unmatched.length) {
    const list = element("ul", undefined, "unmapped-list");
    for (const field of unmatched) {
      const entry = element("li");
      entry.append(mappingEditor(result, context, field.id, undefined, saveMapping, field.label));
      list.append(entry);
    }
    aiMapping.append(element("h3", "Unmapped requirements"), unmappedMappingInstruction(), list);
  }
  if (item.requirements.some((field) => field.candidates.some((candidate) => candidate.number != null))) {
    aiMapping.append(formulaEditor(result, item.requirements, saveMapping, undefined, formulaContext));
  }
}

function resetAiReview() {
  aiExtraction.replaceChildren();
  aiMapping.replaceChildren();
  const extraction = byId("ai-extraction-details");
  const mapping = byId("ai-mapping-details");
  extraction.hidden = mapping.hidden = true;
  extraction.open = mapping.open = false;
  clearAiCosting();
  aiMapForm.hidden = true;
  setCostingStep(1);
}

function mappingVersions(mapping, onSave) {
  const section = element("div", undefined, "subsection");
  const controls = element("div", undefined, "form-grid");
  const versions = selectField("Saved RFQ mapping version", [
    [mapping.proposal_id, `Version ${mapping.version} (in use)`],
  ]);
  const status = element("p", `Using RFQ mapping draft v${mapping.version}.`);
  status.setAttribute("role", "status");
  const load = element("button", "Use this version", "secondary");
  const save = element("button", "Save RFQ mapping as new version", "secondary");
  load.type = save.type = "button";
  const base = `/api/analysis/extractions/${mapping.extraction_id}/mappings?`;
  api(base + new URLSearchParams({ template_id: mapping.template_id, item_id: mapping.item_id }))
    .then(({ mappings }) => {
      if (!section.isConnected || !mappings.length) return;
      versions.select.replaceChildren(...mappings.map((draft) => new Option(
        `Version ${draft.version}${draft.proposal_id === mapping.proposal_id ? " (in use)" : ""}`, draft.proposal_id)));
      versions.select.value = mapping.proposal_id;
    }).catch((failure) => { if (section.isConnected) status.textContent = failure.message; });
  async function change(action) {
    load.disabled = save.disabled = true;
    status.classList.remove("error");
    try {
      const next = await action();
      if (section.isConnected) onSave(next);
    } catch (failure) {
      status.classList.add("error");
      status.textContent = failure.message;
    } finally { load.disabled = save.disabled = false; }
  }
  load.addEventListener("click", () => change(() => api(`/api/analysis/mappings/${versions.select.value}`)));
  save.addEventListener("click", () => change(() => saveWorkbookMapping(mapping, mappingFieldsForSave(mapping))));
  controls.append(versions.group, load, save);
  section.append(controls, status);
  return section;
}

function templateDraftControls(mapping, context, open = false) {
  const section = element("details");
  section.append(element("summary", "Template mapping and costing outputs"));
  const inner = element("div");
  const status = element("p");
  status.setAttribute("role", "status");
  section.append(status, inner);
  const instructions = context.workflow_id ? latestAiGraph?.plan.instructions_id : null;
  const assignment = { template_id: mapping.template_id, instructions_id: instructions };
  const url = `/api/mappings/draft?${new URLSearchParams({ template_id: mapping.template_id })}`;
  async function render() {
    const draft = await api(url);
    if (!section.isConnected) return;
    status.classList.remove("error");
    status.textContent = draft.version ? `Using template mapping v${draft.version}.` : "Template mapping has no saved version yet.";
    inner.replaceChildren();
    const outputs = draft.fields.filter((field) => field.role === "output");
    const inputList = element("ul");
    for (const field of draft.fields) inputList.append(element("li", `${field.label} · ${field.sheet}!${field.cell} · ${field.role}`));
    inner.append(inputList);
    if (outputs.length) {
      const form = element("form", undefined, "form-grid");
      const selection = selectField("Process instructions", [
        ["", "None"], ...(window.costingWorkspace?.uploads || []).filter((file) => file.kind === "instructions" && file.is_latest)
          .map((file) => [file.upload_id, mappingFileOption(file).label]),
      ]);
      selection.select.value = instructions || draft.instructions_id || "";
      selection.select.disabled = Boolean(instructions);
      const save = element("button", "Save template draft version");
      save.type = "submit";
      form.append(selection.group, save);
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        save.disabled = true;
        try {
          const current = await api(url);
          if (current.version !== draft.version) {
            await render();
            throw new Error("The template mapping changed. Review the updated draft and save again.");
          }
          await postJson("/api/mappings/draft", {
            template_id: mapping.template_id, instructions_id: instructions || selection.select.value || null,
            fields: current.fields,
          });
          await render();
          if (reviewController?.payload.ai.proposal_id === mapping.proposal_id) await refreshAiCosting(reviewController);
        } catch (failure) {
          status.classList.add("error");
          status.textContent = failure.message;
        } finally { save.disabled = false; }
      });
      inner.append(form);
    }
    inner.append(jobOutputEditor(assignment, outputs, async () => {
      await render();
      if (reviewController?.payload.ai.proposal_id === mapping.proposal_id) await refreshAiCosting(reviewController);
    }));
  }
  section.addEventListener("toggle", () => {
    if (section.open) render().catch((failure) => { status.textContent = failure.message; status.classList.add("error"); });
  });
  if (open) section.open = true;
  return section;
}

function unmappedMappingInstruction() {
  return element("p", "Expand a requirement to map it to a workbook cell.");
}

const destinationFields = [
  ["sheet", "Worksheet"], ["cell", "Destination cell"], ["label_cell", "Workbook label cell"],
  ["unit_cell", "Unit of Item used in Workbook cell (optional)", true], ["expected_unit", "Unit of Item used in Workbook"],
];

function mappingDestination(form, existing, needsUnit = false) {
  const controls = {};
  for (const [key, label, optional] of destinationFields) {
    const field = textField(label, existing?.[key] || "");
    field.input.required = !optional && (key !== "expected_unit" || needsUnit);
    controls[key] = field.input;
    form.append(field.group);
  }
  return () => {
    const values = Object.fromEntries(Object.entries(controls).map(([key, input]) => [key, input.value.trim()]));
    return { ...values, unit_cell: values.unit_cell || null };
  };
}

function mappingFieldsForSave(result) {
  const destination = (field) => Object.fromEntries(destinationFields.map(([key]) => [key, field[key]]));
  return {
    fields: result.fields.map((field) => ({ ...destination(field), requirement_id: field.requirement_id })),
    derived_fields: (result.derived_fields || []).map((field) => ({
      ...destination(field), label: field.label, expression: field.expression, choices: field.choices, operand_units: field.operand_units || {}, constants: field.constants || {}, source_item_id: field.source_item_id || null,
    })),
  };
}

function saveWorkbookMapping(result, fields) {
  return postJson(`/api/analysis/extractions/${result.extraction_id}/mappings`, {
    item_id: result.item_id, template_id: result.template_id, proposed_family: result.proposed_family, ...fields,
  });
}

function mappingEditor(result, context, requirement, existing, onSave = (edited) => {
  showAiMapping(edited, context);
  showAiCosting(edited, analysisResult, context);
  aiMappingStatus.textContent = `Saved mapping draft v${edited.version}. Review costing inputs again.`;
}, title) {
  const details = element("details");
  details.append(element("summary", title || "Edit destination"));
  const form = element("form", undefined, "form-grid");
  const destination = mappingDestination(form, existing);
  const save = element("button", "Save destination");
  save.type = "submit";
  const status = element("p");
  status.setAttribute("role", "status");
  form.append(save, status);
  details.append(form);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const next = mappingFieldsForSave(result);
    if (existing) next.fields.splice(result.fields.indexOf(existing), 1);
    next.fields.push({ requirement_id: requirement, ...destination() });
    save.disabled = true;
    try {
      const edited = await saveWorkbookMapping(result, next);
      if (!details.isConnected) return;
      await onSave(edited);
    } catch (failure) {
      status.classList.add("error");
      status.textContent = failure.message;
    } finally {
      save.disabled = false;
    }
  });
  return details;
}

byId("ai-load-mapping").addEventListener("click", async () => {
  if (!analysisResult || !aiItem.value || !aiTemplate.value) {
    aiMappingStatus.textContent = "Choose a quote item and costing workbook first.";
    return;
  }
  const attempt = ++mappingAttempt;
  const extraction = analysisResult;
  const query = new URLSearchParams({ template_id: aiTemplate.value, item_id: aiItem.value });
  const graph = latestAiGraph;
  const context = graph?.plan.rfq_id === extraction.rfq_id && graph.plan.template_id === aiTemplate.value
    ? { workflow_id: graph.workflow_id } : {};
  aiMappingStatus.classList.remove("error");
  try {
    const { mappings } = await api(`/api/analysis/extractions/${extraction.extraction_id}/mappings?${query}`);
    if (!mappings.length) throw new Error("There are no saved mappings for this quote item and workbook.");
    const mapping = await api(`/api/analysis/mappings/${mappings[0].proposal_id}`);
    if (attempt !== mappingAttempt) return;
    showAiMapping(mapping, context);
    showAiCosting(mapping, extraction, context);
    aiMappingStatus.textContent = `Loaded RFQ mapping draft v${mapping.version}.`;
  } catch (failure) {
    if (attempt !== mappingAttempt) return;
    aiMappingStatus.classList.add("error");
    aiMappingStatus.textContent = failure.message;
  }
});

async function proposeAiMapping(context = {}) {
  if (!analysisResult || !aiItem.value || !aiTemplate.value) return;
  const current = ++mappingAttempt;
  const extraction = analysisResult;
  const payload = { item_id: aiItem.value, template_id: aiTemplate.value, ...context };
  const button = aiMapForm.querySelector('button[type="submit"]');
  button.disabled = true;
  aiMappingStatus.classList.remove("error");
  aiMappingStatus.textContent = "Codex is matching the saved requirements to workbook labels…";
  aiProgress("analyzer", "Codex is proposing workbook mappings.", context);
  try {
    const result = await postJson(`/api/analysis/extractions/${extraction.extraction_id}/codex-mapping`, payload);
    if (current !== mappingAttempt) return;
    showAiMapping(result, context);
    showAiCosting(result, extraction, context);
    aiMappingStatus.textContent = `Saved mapping draft v${result.version} · ${result.proposed_family}`;
    aiProgress("approval", "Codex mapping draft saved. Open AI analysis to review.", context);
  } catch (failure) {
    if (current !== mappingAttempt) return;
    aiMappingStatus.classList.add("error");
    aiMappingStatus.textContent = failure.message;
    aiProgress("error", failure.message, context);
  } finally {
    button.disabled = false;
  }
}

async function runAiExtraction(context = {}, reuseSaved = false) {
  const rfq = aiRfq.value;
  if (!rfq) return;
  const current = ++analysisAttempt;
  mappingAttempt++;
  analysisResult = null;
  resetAiReview();
  aiMappingStatus.textContent = "";
  const button = aiExtractForm.querySelector('button[type="submit"]');
  button.disabled = true;
  aiStatus.classList.remove("error");
  aiStatus.textContent = "Codex is extracting requirements from the selected RFQ…";
  aiProgress("analyzer", aiStatus.textContent, context);
  try {
    const result = await postJson(`/api/analysis/rfqs/${encodeURIComponent(rfq)}/codex`, { ...context, ...(reuseSaved ? { reuse_saved: true } : {}) });
    if (current !== analysisAttempt) return;
    showAiExtraction(result);
    aiStatus.textContent = `${result.reused ? "Reused saved extraction" : "Saved extraction"} v${result.version} · ${result.extraction.items.length} quote item(s)`;
    if (context.workflow_id && aiItem.value && aiTemplate.value) await proposeAiMapping(context);
    else aiProgress("approval", "Codex extraction saved. Choose a quote item to propose a mapping.", context);
    return result;
  } catch (failure) {
    if (current !== analysisAttempt) return;
    aiStatus.classList.add("error");
    const filename = window.costingWorkspace?.uploads.find((file) => file.upload_id === rfq)?.filename || "";
    const hint = /\.(xlsx|xlsm|xls|xlsb|ods|xltx|xltm)$/i.test(filename)
      ? " You can also use structured RFQ review."
      : /\.docx$/i.test(filename) ? " If specifications are in a drawing, include them as selectable text." : "";
    aiStatus.textContent = failure.message + hint;
    aiProgress("error", failure.message, context);
  } finally {
    button.disabled = false;
  }
}

window.addEventListener("costing:workspace", (event) => showAiFiles(event.detail));
window.addEventListener("costing:execute", ({ detail }) => {
  latestAiGraph = null;
  clearAiCosting();
  if (!detail.analyzeWithCodex) return;
  latestAiGraph = detail;
  showAiFiles(window.costingWorkspace);
  aiRfq.value = detail.plan.rfq_id;
  aiTemplate.value = detail.plan.template_id;
  openWorkspaceSection("ai-analysis");
  runAiExtraction({ workflow_id: detail.workflow_id }, true);
});
window.addEventListener("costing:invalidate", () => {
  if (!latestAiGraph) return;
  latestAiGraph = null;
  analysisAttempt++;
  mappingAttempt++;
  aiMapping.replaceChildren();
  byId("ai-mapping-details").hidden = true;
  aiMappingStatus.textContent = "Finalize the updated workflow before reviewing it.";
  clearAiCosting();
  setCostingStep(1);
});
aiRfq.addEventListener("change", async () => {
  latestAiGraph = null;
  const current = ++analysisAttempt;
  mappingAttempt++;
  analysisResult = null;
  resetAiReview();
  aiRfqUpload.textContent = aiRfq.value ? "Change file" : "Upload RFQ";
  aiStatus.textContent = "";
  aiMappingStatus.textContent = "";
  if (!aiRfq.value) return;
  try {
    const history = await api(`/api/analysis/rfqs/${encodeURIComponent(aiRfq.value)}/extractions`);
    if (current !== analysisAttempt || !history.extractions.length) return;
    const latest = await api(`/api/analysis/extractions/${history.extractions[0].extraction_id}`);
    if (current !== analysisAttempt) return;
    showAiExtraction(latest);
    aiStatus.textContent = `Loaded saved extraction v${latest.version}.`;
  } catch (failure) {
    if (current === analysisAttempt) aiStatus.textContent = failure.message;
  }
});
for (const picker of [aiItem, aiTemplate]) picker.addEventListener("change", () => {
  mappingAttempt++;
  aiMapping.replaceChildren();
  byId("ai-mapping-details").hidden = true;
  clearAiCosting();
  if (!aiMapForm.hidden) setCostingStep(2, aiMapForm, null);
  aiMappingStatus.textContent = "";
});
aiExtractForm.addEventListener("submit", (event) => { event.preventDefault(); runAiExtraction(); });
aiMapForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const graph = latestAiGraph;
  const matches = graph && graph.plan.rfq_id === aiRfq.value && graph.plan.template_id === aiTemplate.value;
  proposeAiMapping(matches ? { workflow_id: graph.workflow_id } : {});
});
showAiFiles(window.costingWorkspace);

const codexConnection = byId("codex-connection");
const codexLoginStatus = byId("codex-login-status");
let codexLoginTimer;

async function updateCodexLogin(start = false) {
  clearTimeout(codexLoginTimer);
  codexConnection.disabled = true;
  codexConnection.dataset.state = "checking";
  codexLoginStatus.textContent = "Codex: Checking…";
  try {
    const { state } = start ? await postJson("/api/codex/login", {}) : await api("/api/codex/login");
    const descriptions = {
      signed_in: "Codex is signed in with ChatGPT. Click to refresh the connection status.",
      signed_out: "Click to check sign-in and connect with ChatGPT.",
      other_login: "Click to connect with ChatGPT using your subscription.",
      pending: "Complete sign-in in the browser opened by Codex. This page will update automatically.",
      expired: "Sign-in expired. Click to try again.",
      failed: "Codex could not complete sign-in. Click to try again.",
      unavailable: "Codex is unavailable. Install Codex or set EXCEL_CODEX_BIN, then click to check again.",
    };
    codexConnection.dataset.state = state;
    codexConnection.title = descriptions[state];
    codexLoginStatus.textContent = state === "signed_in" ? "Codex: Connected"
      : state === "pending" ? "Codex: Signing in…" : "Codex: Disconnected";
    if (state === "pending") codexLoginTimer = setTimeout(updateCodexLogin, 2000);
  } catch (failure) {
    codexConnection.dataset.state = "failed";
    codexConnection.title = failure.message;
    codexLoginStatus.textContent = "Codex: Disconnected";
  } finally {
    codexConnection.disabled = codexConnection.dataset.state === "pending";
  }
}
codexConnection.addEventListener("click", () => {
  updateCodexLogin(codexConnection.dataset.state !== "signed_in");
});
updateCodexLogin();
