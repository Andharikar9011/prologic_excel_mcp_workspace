function processCheckpointForm(runId, result, onResumed) {
  const form = element("form", undefined, "subsection process-checkpoint");
  const { step, total, title, action } = result.process_step;
  form.append(element("h4", `Step ${step} of ${total} · ${title}`), element("p", action));
  if (result.reads.length) {
    const readings = element("ul");
    for (const { cell, value } of result.reads) readings.append(element("li", `${cell} · ${value}`));
    form.append(readings);
  }
  const inputs = new Map();
  for (const cell of result.missing_values) {
    const fields = element("div", undefined, "form-grid");
    const unit = result.input_units?.[cell];
    const value = textField(unit ? `Value for ${cell} (${unit})` : `Value for ${cell}`);
    const numeric = result.required_kinds?.[cell] === "number";
    const kind = selectField(`Value type for ${cell}`, numeric
      ? [["number", "Number"]]
      : [["number", "Number"], ["text", "Text"], ["boolean", "True or false"]]);
    inputs.set(cell, { value: value.input, kind: kind.select });
    fields.append(value.group, kind.group);
    form.append(fields);
  }
  const confirmed = element("input");
  confirmed.type = "checkbox";
  const note = textField("Decision note (optional)");
  note.input.required = false;
  note.input.maxLength = 1000;
  if (result.decision) {
    const label = element("label", undefined, "checkbox-label");
    confirmed.required = true;
    label.append(confirmed, document.createTextNode(result.decision));
    form.append(label, note.group);
  }
  const save = element("button", "Save and resume");
  save.type = "submit";
  const status = element("p");
  status.setAttribute("role", "status");
  form.append(save, status);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    save.disabled = true;
    status.classList.remove("error");
    status.textContent = "Saving response…";
    try {
      const values = Object.fromEntries([...inputs].map(([cell, { value, kind }]) =>
        [cell, { action: "change", value: value.value, kind: kind.value }]));
      await postJson(`/api/runs/${runId}/resume`, { step, values, confirmed: confirmed.checked, note: note.input.value });
    } catch (failure) {
      status.textContent = failure.message;
      status.classList.add("error");
      save.disabled = false;
      return;
    }
    onResumed();
  });
  return form;
}
