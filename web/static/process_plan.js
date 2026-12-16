function processPlanSummary(plan) {
  const details = element("details");
  details.open = true;
  details.append(element("summary", `Process instructions · plan v${plan.version}`));
  details.append(element("p", `${plan.instructions.filename} · file v${plan.instructions.version}`));
  const list = element("ol");
  for (const step of plan.steps) {
    const item = element("li");
    item.append(element("strong", step.title), element("p", step.action));
    if (step.decision) item.append(element("p", step.decision));
    list.append(item);
  }
  details.append(list);
  return details;
}

const processEditor = byId("process-plan-editor");
window.addEventListener("costing:design-saved", ({ detail }) => {
  processEditor.replaceChildren();
  processEditor.hidden = !detail?.plan.instructions_id;
  if (processEditor.hidden) return;

  const details = element("details");
  details.append(element("summary", "Process instructions and approved steps"));
  const status = element("p");
  status.setAttribute("role", "status");
  const content = element("div");
  details.append(status, content);
  processEditor.append(details);
  const endpoint = `/api/workflows/${encodeURIComponent(detail.workflow_id)}/process-plan`;

  details.addEventListener("toggle", async () => {
    if (!details.open || content.hasChildNodes()) return;
    status.textContent = "Loading process instructions…";
    try {
      const data = await api(endpoint);
      if (details.isConnected) editProcessPlan(endpoint, data, content, status);
    } catch (failure) {
      status.textContent = failure.message;
    }
  });
});

function editProcessPlan(endpoint, data, container, status) {
  const file = element("p", `${data.instructions.filename} · file v${data.instructions.version}`);
  const form = element("form");
  const steps = element("ol");
  const actions = element("div", undefined, "form-grid");
  const propose = element("button", "Propose process steps", "secondary");
  const add = element("button", "Add step", "secondary");
  const save = element("button", "Approve and save process plan");
  propose.type = add.type = "button";
  save.type = "submit";
  actions.append(propose, add, save);
  form.append(steps, actions);
  container.append(file, form);
  status.textContent = data.approved ? `Using process plan v${data.approved.version}.` : "No process plan has been approved.";
  let version = data.latest_version;
  const values = new Map();

  function addStep(step = {}) {
    const row = element("li", undefined, "subsection");
    const controls = element("div", undefined, "form-grid");
    const title = textField("Step title", step.title);
    const action = textField("Action", step.action);
    const decision = textField("Decision or required input", step.decision);
    decision.input.required = false;
    const addresses = (items) => (items || []).map((item) => `${item.sheet}!${item.cell}`).join(", ");
    const reads = textField("Read cells (sheet!cell, comma separated)", addresses(step.reads));
    const writes = textField("Write cells (sheet!cell, comma separated)", addresses(step.writes));
    reads.input.required = writes.input.required = false;
    controls.append(title.group, action.group, decision.group, reads.group, writes.group);
    const evidence = element("div", undefined, "form-grid");
    const citations = [];
    for (const citation of step.citations?.length ? step.citations : [{}]) {
      const location = selectField("Instruction location", data.evidence.map((entry) => [entry.location, entry.location]));
      if (citation.location) location.select.value = citation.location;
      const quote = textField("Quote from instructions", citation.quote);
      const source = element("details");
      source.append(element("summary", "Read source excerpt"));
      const excerpt = element("p");
      source.append(excerpt);
      const update = () => { excerpt.textContent = data.evidence.find((entry) => entry.location === location.select.value)?.text || ""; };
      location.select.addEventListener("change", update);
      update();
      citations.push({ location, quote });
      evidence.append(location.group, quote.group, source);
    }
    const move = (left) => {
      const button = element("button", left ? "Move step up" : "Move step down", "secondary");
      button.type = "button";
      button.addEventListener("click", () => {
        const neighbor = left ? row.previousElementSibling : row.nextElementSibling;
        if (neighbor) steps.insertBefore(left ? row : neighbor, left ? neighbor : row);
      });
      return button;
    };
    const remove = element("button", "Remove step", "secondary");
    remove.type = "button";
    remove.addEventListener("click", () => { values.delete(row); row.remove(); });
    row.append(controls, evidence, move(true), move(false), remove);
    steps.append(row);
    values.set(row, () => ({
      title: title.input.value, action: action.input.value, decision: decision.input.value,
      reads: parseProcessCells(reads.input.value), writes: parseProcessCells(writes.input.value),
      citations: citations.map(({ location, quote }) => ({ location: location.select.value, quote: quote.input.value })),
    }));
  }
  for (const step of data.approved?.steps || []) addStep(step);
  add.addEventListener("click", () => addStep());
  propose.addEventListener("click", async () => {
    propose.disabled = save.disabled = true;
    status.textContent = "Drafting process steps from the instructions…";
    try {
      const draft = await postJson(endpoint + "/propose", {});
      steps.replaceChildren();
      values.clear();
      draft.steps.forEach(addStep);
      status.textContent = "Review the draft steps, then approve and save.";
    } catch (failure) {
      status.textContent = failure.message;
    } finally { propose.disabled = save.disabled = false; }
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    save.disabled = propose.disabled = true;
    try {
      if (!steps.children.length) throw new Error("Add at least one process step.");
      const saved = await postJson(endpoint, {
        expected_version: version, instructions_sha256: data.instructions.sha256, template_sha256: data.template_sha256,
        steps: [...steps.children].map((row) => values.get(row)()),
      });
      version = saved.version;
      status.textContent = `Approved and saved process plan v${version}.`;
    } catch (failure) {
      status.textContent = failure.message;
    } finally { save.disabled = propose.disabled = false; }
  });
}

function parseProcessCells(text) {
  if (!text.trim()) return [];
  return text.split(/[,\n]/).map((reference) => {
    const match = /^(.+)!(\$?[A-Za-z]{1,3}\$?[1-9][0-9]*)$/.exec(reference.trim());
    if (!match) throw new Error("Use a workbook address such as Calculation sheet!E13.");
    return { sheet: match[1], cell: match[2].replaceAll("$", "").toUpperCase() };
  });
}
