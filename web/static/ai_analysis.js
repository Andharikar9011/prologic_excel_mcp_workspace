const aiRfq = byId("ai-rfq");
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
  updateOptions(aiRfq, "Choose an uploaded RFQ", data.uploads.filter((file) => file.kind === "rfq"
    && formats.some((suffix) => file.filename.toLowerCase().endsWith(suffix))).map(mappingFileOption));
  updateOptions(aiTemplate, "Choose a costing workbook", [
    { key: "sample", label: "Bundled conveyor template" },
    ...data.uploads.filter((file) => file.kind === "template").map(mappingFileOption),
  ]);
}

function showAiExtraction(result) {
  analysisResult = result;
  aiExtraction.replaceChildren();
  for (const item of result.extraction.items) {
    const section = element("details");
    section.open = result.extraction.items.length === 1;
    section.append(element("summary", item.name + (item.proposed_family ? ` · ${item.proposed_family}` : "")));
    const requirements = element("ul");
    for (const requirement of item.requirements) {
      const group = element("li");
      group.append(element("strong", requirement.label));
      for (const candidate of requirement.candidates) {
        const value = candidate.number ?? candidate.text ?? [candidate.minimum, candidate.maximum].join("–");
        group.append(element("p", [value, candidate.unit, candidate.qualifier === "unspecified" ? "" : candidate.qualifier]
          .filter(Boolean).join(" ")));
        for (const citation of candidate.citations) {
          group.append(element("small", `${citation.location} · ${citation.quote}`), element("br"));
        }
      }
      if (requirement.question) group.append(element("p", requirement.question));
      requirements.append(group);
    }
    for (const citation of item.citations) section.append(element("p", `${citation.location} · ${citation.quote}`));
    section.append(requirements);
    aiExtraction.append(section);
  }
  updateOptions(aiItem, "Choose a quote item", result.extraction.items.map((item) => ({ key: item.id, label: item.name })));
  if (result.extraction.items.length === 1) aiItem.value = result.extraction.items[0].id;
  aiMapForm.hidden = false;
}

function showAiMapping(result, context) {
  const table = element("table");
  const header = table.createTHead().insertRow();
  for (const text of ["Requirement", "Proposed workbook cell", "Value in workbook units", "Review"]) {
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
  const matched = new Set(result.fields.map((field) => field.requirement_id));
  const unmatched = item.requirements.filter((field) => !matched.has(field.id));
  aiMapping.replaceChildren();
  clearAiCosting();
  if (result.fields.length) aiMapping.append(table);
  if (unmatched.length) {
    const list = element("ul");
    for (const field of unmatched) {
      const entry = element("li", field.label);
      entry.append(mappingEditor(result, context, field.id));
      list.append(entry);
    }
    aiMapping.append(element("h3", "Unmapped requirements"), list);
  }
}

function mappingEditor(result, context, requirement, existing) {
  const details = element("details");
  details.append(element("summary", existing ? "Edit destination" : "Map to a workbook cell"));
  const form = element("form", undefined, "form-grid");
  const controls = {};
  for (const [key, label, optional] of [
    ["sheet", "Worksheet"], ["cell", "Destination cell"], ["label_cell", "Workbook label cell"],
    ["unit_cell", "Workbook unit cell (optional)", true], ["expected_unit", "Workbook unit (if numeric)", true],
  ]) {
    const field = textField(label, existing?.[key] || "");
    field.input.required = !optional;
    controls[key] = field.input;
    form.append(field.group);
  }
  const save = element("button", "Save destination");
  save.type = "submit";
  const status = element("p");
  status.setAttribute("role", "status");
  form.append(save, status);
  details.append(form);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const keys = Object.keys(controls);
    const fields = result.fields.filter((field) => field !== existing).map((field) => ({
      requirement_id: field.requirement_id, ...Object.fromEntries(keys.map((key) => [key, field[key]])),
    }));
    const values = Object.fromEntries(keys.map((key) => [key, controls[key].value.trim()]));
    fields.push({ requirement_id: requirement, ...values, unit_cell: values.unit_cell || null });
    save.disabled = true;
    try {
      const edited = await postJson(`/api/analysis/extractions/${result.extraction_id}/mappings`, {
        item_id: result.item_id, template_id: result.template_id, proposed_family: result.proposed_family, fields,
      });
      if (!details.isConnected) return;
      showAiMapping(edited, context);
      showAiCosting(edited, analysisResult, context);
      aiMappingStatus.textContent = `Saved mapping draft v${edited.version}. Review costing inputs again.`;
    } catch (failure) {
      status.classList.add("error");
      status.textContent = failure.message;
    } finally {
      save.disabled = false;
    }
  });
  return details;
}

async function proposeAiMapping(context = {}) {
  if (!analysisResult || !aiItem.value || !aiTemplate.value) return;
  const current = ++mappingAttempt;
  const extraction = analysisResult;
  const payload = { item_id: aiItem.value, template_id: aiTemplate.value, ...context };
  const button = aiMapForm.querySelector("button");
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

async function runAiExtraction(context = {}) {
  const rfq = aiRfq.value;
  if (!rfq) return;
  const current = ++analysisAttempt;
  mappingAttempt++;
  analysisResult = null;
  aiExtraction.replaceChildren();
  aiMapping.replaceChildren();
  clearAiCosting();
  aiMapForm.hidden = true;
  aiMappingStatus.textContent = "";
  const button = aiExtractForm.querySelector("button");
  button.disabled = true;
  aiStatus.classList.remove("error");
  aiStatus.textContent = "Codex is extracting requirements from the selected RFQ…";
  aiProgress("analyzer", aiStatus.textContent, context);
  try {
    const result = await postJson(`/api/analysis/rfqs/${encodeURIComponent(rfq)}/codex`, context);
    if (current !== analysisAttempt) return;
    showAiExtraction(result);
    aiStatus.textContent = `Saved extraction v${result.version} · ${result.extraction.items.length} quote item(s)`;
    if (context.workflow_id && aiItem.value && aiTemplate.value) await proposeAiMapping(context);
    else aiProgress("approval", "Codex extraction saved. Choose a quote item to propose a mapping.", context);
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
  runAiExtraction({ workflow_id: detail.workflow_id });
});
window.addEventListener("costing:invalidate", () => {
  if (!latestAiGraph) return;
  latestAiGraph = null;
  analysisAttempt++;
  mappingAttempt++;
  aiMapping.replaceChildren();
  aiMappingStatus.textContent = "Finalize the updated workflow before reviewing it.";
  clearAiCosting();
});
aiRfq.addEventListener("change", async () => {
  latestAiGraph = null;
  const current = ++analysisAttempt;
  mappingAttempt++;
  analysisResult = null;
  aiExtraction.replaceChildren();
  aiMapping.replaceChildren();
  clearAiCosting();
  aiMapForm.hidden = true;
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
  clearAiCosting();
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

const codexSignIn = byId("codex-sign-in");
const codexCheckLogin = byId("codex-check-login");
const codexLoginStatus = byId("codex-login-status");
let codexLoginTimer;

async function updateCodexLogin(start = false) {
  clearTimeout(codexLoginTimer);
  codexSignIn.disabled = true;
  codexCheckLogin.disabled = true;
  try {
    const { state } = start ? await postJson("/api/codex/login", {}) : await api("/api/codex/login");
    const labels = {
      signed_in: "Codex is signed in with ChatGPT.",
      signed_out: "Sign in with ChatGPT to use Codex for RFQ analysis.",
      other_login: "Codex is signed in using another method. Choose ChatGPT to use your subscription.",
      pending: "Complete sign-in in the browser opened by Codex. This page will update automatically.",
      expired: "Sign-in expired. Click Sign in with ChatGPT to try again.",
      failed: "Codex could not complete sign-in. Try again from this computer.",
      unavailable: "Codex is unavailable. Install Codex or set EXCEL_CODEX_BIN, then check again.",
    };
    codexLoginStatus.textContent = labels[state];
    codexSignIn.disabled = ["signed_in", "pending", "unavailable"].includes(state);
    if (state === "pending") codexLoginTimer = setTimeout(updateCodexLogin, 2000);
  } catch (failure) {
    codexLoginStatus.textContent = failure.message;
  } finally {
    codexCheckLogin.disabled = false;
  }
}
codexSignIn.addEventListener("click", () => updateCodexLogin(true));
codexCheckLogin.addEventListener("click", () => updateCodexLogin());
updateCodexLogin();
