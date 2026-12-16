const jobStatus = byId("job-status");
const jobProducts = byId("job-products");
const jobPicker = byId("job-picker");
const jobCreate = byId("job-create");
let selectedExtraction;
let activeJob;
let jobRequest = 0;

function jobButton(label, callback) {
  const button = element("button", label, "secondary");
  button.type = "button";
  button.addEventListener("click", async () => {
    button.disabled = true;
    jobStatus.classList.remove("error");
    try { await callback(); }
    catch (failure) {
      jobStatus.classList.add("error");
      jobStatus.textContent = failure.message;
    } finally { button.disabled = false; }
  });
  return button;
}

async function refreshJobList(selected = "") {
  const { jobs } = await api("/api/rfq-jobs");
  updateOptions(jobPicker, "Choose a job", jobs.map((job) => ({
    key: job.job_id,
    label: `${job.filename || job.rfq_id} · Extraction v${job.extraction_version}`,
  })));
  if (selected) jobPicker.value = selected;
}

async function openRfqJob(load) {
  const sequence = ++jobRequest;
  const [job, library] = await Promise.all([load(), api("/api/workflows")]);
  if (sequence !== jobRequest) return;
  activeJob = job;
  openWorkspaceSection("rfq-job-review");
  renderJob(job, library.workflows);
  await refreshJobList(job.job_id);
}

window.addEventListener("costing:extraction", ({ detail }) => {
  selectedExtraction = detail;
  jobCreate.hidden = false;
  if (detail.extraction.items.length > 1) openWorkspaceSection("rfq-job-review");
});
byId("ai-rfq").addEventListener("change", () => {
  selectedExtraction = null;
  jobCreate.hidden = true;
});
jobCreate.addEventListener("click", async () => {
  if (!selectedExtraction) return;
  const extraction_id = selectedExtraction.extraction_id;
  jobCreate.disabled = true;
  jobStatus.classList.remove("error");
  try { await openRfqJob(() => postJson("/api/rfq-jobs", { extraction_id })); }
  catch (failure) { jobStatus.textContent = failure.message; jobStatus.classList.add("error"); }
  finally { jobCreate.disabled = false; }
});
const jobExtract = byId("job-rfq-extract");
let uploadedJobRfq;
bindAnalysisUpload(byId("job-rfq-file"), byId("job-rfq-upload"), byId("job-upload-status"), "rfq", (saved) => {
  uploadedJobRfq = saved;
  jobExtract.hidden = false;
});
jobExtract.addEventListener("click", async () => {
  const file = uploadedJobRfq;
  const upload = byId("job-rfq-upload");
  jobExtract.disabled = upload.disabled = true;
  jobStatus.classList.remove("error");
  jobStatus.textContent = `Extracting ${file.filename}…`;
  try {
    selectUploadedFile(aiRfq, file);
    const result = await runAiExtraction();
    if (!result) throw new Error(aiStatus.textContent || "RFQ extraction was interrupted. Try again.");
    await openRfqJob(() => postJson("/api/rfq-jobs", { extraction_id: result.extraction_id }));
    jobExtract.hidden = true;
  } catch (failure) {
    jobStatus.classList.add("error");
    jobStatus.textContent = failure.message;
  } finally {
    jobExtract.disabled = upload.disabled = false;
  }
});
byId("job-reopen").replaceWith(jobButton("Open saved job", async () => {
  if (jobPicker.value) await openRfqJob(() => api(`/api/rfq-jobs/${jobPicker.value}`));
}));
refreshJobList().catch((failure) => { jobStatus.textContent = failure.message; });

function renderJob(job, workflows) {
  const base = `/api/rfq-jobs/${job.job_id}`;
  jobStatus.textContent = `${job.items.length} quote item(s) · RFQ extraction v${job.extraction_version}`;
  const filter = selectField("Product", [["", "All products"], ...job.items.map((item) => [item.id, item.name])]);
  const cards = element("div", undefined, "job-cards");
  const workflowSelectors = [];
  const assignmentButtons = [];
  const formulaTargets = new Map();
  const batch = createJobBatch(job, base);
  const controls = element("div", undefined, "form-grid costing-product-picker");
  jobProducts.replaceChildren(controls, cards, batch.panel);
  const refreshWorkflows = jobButton("Refresh workflow list", async () => {
    const updated = await api("/api/workflows");
    for (const select of workflowSelectors) fillWorkflows(select, updated.workflows);
  });
  controls.append(filter.group, refreshWorkflows);
  filter.select.addEventListener("change", () => {
    for (const card of cards.children) {
      card.hidden = Boolean(filter.select.value && filter.select.value !== card.dataset.itemId);
      if (filter.select.value && !card.hidden) card.open = true;
    }
  });

  function fillWorkflows(select, entries) {
    updateOptions(select, "Needs workflow", entries.map((entry) => ({ key: entry.workflow_id, label: entry.name })));
  }

  for (const item of job.items) {
    const card = element("details", undefined, "job-product");
    card.dataset.itemId = item.id;
    card.open = true;
    const heading = element("summary", item.name);
    const state = element("p");
    const controls = element("div", undefined, "form-grid");
    const picker = selectField("Saved workflow", []);
    workflowSelectors.push(picker.select);
    fillWorkflows(picker.select, workflows);
    picker.select.value = item.assignment?.workflow_id || "";
    const costing = element("div");
    const run = batch.addProduct(item);
    const info = element("details");
    info.append(element("summary", "RFQ citations"));
    for (const citation of item.citations) info.append(element("p", `${citation.location} · ${citation.quote}`));

    const assign = jobButton("Save assignment", async () => {
      for (const button of assignmentButtons) button.disabled = true;
      try {
        const updated = await postJson(`${base}/items/${item.id}/assignment`, {
          workflow_id: picker.select.value || null, revision: job.revision,
        });
        if (activeJob !== job) return;
        job.revision = updated.revision;
        const product = updated.items.find((entry) => entry.id === item.id);
        if (JSON.stringify(product.assignment) !== JSON.stringify(item.assignment)) {
          Object.assign(item, product);
          renderAssignment();
        }
        jobStatus.textContent = `Assignment saved for ${item.name}.`;
      } finally {
        for (const button of assignmentButtons) button.disabled = false;
      }
    });
    assignmentButtons.push(assign);
    const designer = element("a", "Open Workflow Designer", "download-link");
    designer.href = "#workflow";
    controls.append(picker.group, assign, designer);
    card.append(heading, state, info, controls, costing, run.panel);
    cards.append(card);
    renderAssignment();

    function renderAssignment() {
      costing.replaceChildren();
      run.setController(null);
      formulaTargets.delete(item.id);
      const assignment = item.assignment;
      if (!assignment) {
        state.textContent = "";
        return;
      }
      const templateName = workbookDisplayName(assignment.template_id);
      state.textContent = `${assignment.workflow_name} · ${templateName}`;
      const buttons = element("div", undefined, "form-grid");
      const status = element("p");
      status.setAttribute("role", "status");
      const content = element("div");
      const mapping = element("p");
      const key = `costing:job:${job.job_id}:${item.id}:${assignment.workflow_id}:${assignment.template_sha256}`;
      const controller = {
        reviewUrl: base + "/review", itemId: item.id, requirements: item.requirements, status, content, preview: null,
        payload: { rfq_id: job.rfq_id, template_id: assignment.template_id, workflow: assignment.workflow, prices: {} },
        persist() {
          sessionStorage.setItem(key, JSON.stringify({ ai: this.payload.ai, prices: this.payload.prices, workbook_review: this.payload.workbook_review }));
        },
        async saveMapping(proposal) {
          if (!content.isConnected) return;
          const ai = this.payload.ai;
          if (this.mapping) {
            const fields = (mapping) => [...mapping.fields, ...(mapping.derived_fields || [])];
            const keyFor = (field) => `${field.sheet}!${field.cell}`;
            const destinations = new Map(fields(proposal).map((field) => [keyFor(field), field]));
            for (const old of fields(this.mapping)) {
              const target = keyFor(old);
              const current = destinations.get(target);
              if (current && current.requirement_id === old.requirement_id && current.expression === old.expression
                  && current.expected_unit === old.expected_unit) continue;
              delete ai.resolutions[target];
              delete ai.destination_units[target];
            }
            for (const calculated of proposal.derived_fields || []) delete ai.resolutions[keyFor(calculated)];
            ai.acknowledge_unmapped = false;
          }
          this.mapping = proposal;
          this.payload.ai = {
            resolutions: {}, destination_units: {}, supplementary_uploads: [], acknowledge_unmapped: false,
            ...ai, proposal_id: proposal.proposal_id,
          };
          mapping.textContent = `Mapping draft v${proposal.version}`;
          this.persist();
          await refreshAiCosting(this);
        },
        addFixes(preview) { return renderJobFixes(this, assignment, preview); },
        reviewChanged: run.reviewChanged,
        formulaContext: {
          label: `${templateName} · ${item.name}`,
          requirementsFor: (id) => job.items.find((entry) => entry.id === id)?.requirements,
          targets: () => [...formulaTargets.values()].filter((entry) => entry.controller.mapping).map((entry) => ({
            key: entry.key, label: entry.label, mapping: entry.controller.mapping,
            onSave: (result) => entry.controller.saveMapping(result),
          })),
        },
      };
      formulaTargets.set(item.id, { key: `${item.id}:${assignment.template_id}`,
        label: controller.formulaContext.label, controller });
      run.setController(controller);
      const propose = jobButton("Propose workbook mapping", async () => {
        const proposal = await postJson(`/api/analysis/extractions/${job.extraction_id}/codex-mapping`, {
          template_id: assignment.template_id, item_id: item.id,
        });
        await controller.saveMapping(proposal);
      });
      const load = jobButton("Refresh product review", async () => {
        const saved = JSON.parse(sessionStorage.getItem(key) || "null");
        if (!controller.mapping && saved) {
          const proposal = await api(`/api/analysis/mappings/${saved.ai.proposal_id}`);
          controller.payload.ai = saved.ai;
          controller.payload.prices = saved.prices;
          controller.payload.workbook_review = saved.workbook_review;
          await controller.saveMapping(proposal);
        } else if (controller.mapping) {
          await refreshAiCosting(controller);
        } else {
          status.textContent = "Propose a mapping first.";
        }
      });
      buttons.append(propose, load);
      costing.append(buttons, mapping, status, content);
      if (sessionStorage.getItem(key)) load.click();
    }
  }
  setCostingStep(2, jobProducts, batch.panel);
  batch.resume();
}

function renderJobFixes(controller, assignment, preview) {
  const controls = element("div");
  const refresh = () => refreshAiCosting(controller);
  for (const link of preview.external) {
    const external = element("details");
    external.append(element("summary", `Resolve external link · ${link.sheet}!${link.cell}`));
    const upload = element("input");
    upload.type = "file";
    upload.accept = ".xlsx,.xlsm";
    const label = element("label", "Upload the expected supplementary workbook");
    label.append(upload);
    const feedback = element("p");
    feedback.setAttribute("role", "status");
    const renderLink = () => showDependency(link, assignment.template_id, async ({ supplement_id, value, unit }) => {
      const ai = controller.payload.ai;
      ai.external_resolutions ||= {};
      ai.external_resolutions[`${link.sheet}!${link.cell}`] = { supplement_id, value, unit };
      controller.persist();
      await refresh();
      const saved = controller.preview?.external.find((entry) => entry.sheet === link.sheet && entry.cell === link.cell);
      return { resolution: saved?.resolution };
    });
    const form = element("div");
    form.append(renderLink());
    upload.addEventListener("change", async () => {
      if (!upload.files.length) return;
      upload.disabled = true;
      try {
        const file = upload.files[0];
        await api(`/api/uploads?${new URLSearchParams({ kind: "supplement", filename: file.name })}`, {
          method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file,
        });
        await refreshWorkspace();
        form.replaceChildren(renderLink());
        feedback.textContent = `${file.name} uploaded. Select it under Resolution and save.`;
      } catch (failure) { feedback.textContent = failure.message; }
      finally { upload.disabled = false; upload.value = ""; }
    });
    if (link.reference) external.append(label, feedback);
    external.append(form);
    controls.append(external);
  }
  if (!preview.mapping_version || !preview.outputs.length ||
      assignment.instructions_id && preview.instructions_id !== assignment.instructions_id) {
    controls.append(jobOutputEditor(assignment, preview.outputs, refresh));
  }
  return controls;
}

function jobOutputEditor(assignment, outputs, onSave) {
  const details = element("details");
  details.append(element("summary", "Confirm workbook output and save template mapping"));
  const form = element("form", undefined, "form-grid");
  const status = element("p");
  status.setAttribute("role", "status");
  const submit = element("button", "Save template mapping");
  submit.type = "submit";
  const output = outputs.length === 1 ? outputs[0] : {};
  const fields = [["Output label", output.label], ["Output worksheet", output.sheet],
    ["Output cell", output.cell], ["Output unit", output.unit]].map(([label, value]) => textField(label, value || ""));
  fields[3].input.required = false;
  form.append(...fields.map((field) => field.group), submit, status);
  details.append(form);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    submit.disabled = true;
    try {
      const [label, sheet, cell, unit] = fields.map((field) => field.input.value.trim());
      const current = await api(`/api/mappings/draft?${new URLSearchParams({ template_id: assignment.template_id })}`);
      const remaining = current.fields.filter((field) => !(field.role === "output" && field.sheet === sheet
        && field.cell.toUpperCase() === cell.toUpperCase()));
      await postJson("/api/mappings/draft", {
        template_id: assignment.template_id, instructions_id: assignment.instructions_id || current.instructions_id,
        fields: [...remaining, { label, sheet, cell, unit, role: "output" }],
      });
      await onSave();
    } catch (failure) { status.textContent = failure.message; }
    finally { submit.disabled = false; }
  });
  return details;
}
