function workbookValueReview(preview, update) {
  const section = element("details", undefined, "subsection workbook-values-review");
  section.append(element("summary", "Review workbook values"));
  if (!preview.workbook_values) {
    const load = element("button", "Find values used in formulas", "secondary");
    load.type = "button";
    load.addEventListener("click", () => update({ keep_remaining: false, choices: {} }));
    section.append(load);
    return section;
  }

  section.open = true;
  const state = preview.workbook_values.request;
  const rows = preview.workbook_inputs;
  const controls = element("div", undefined, "form-grid");
  const search = textField("Find sheet or cell", "");
  search.input.required = false;
  const filters = selectField("Show workbook cells", [
    ["all", "All referenced inputs"], ["pending", "Needs review"], ["blanks", "Blank cells"],
  ]);
  const keep = element("button", state.keep_remaining ? "Review existing values again" : "Keep remaining workbook values", "secondary");
  keep.type = "button";
  keep.addEventListener("click", () => update({ ...state, keep_remaining: !state.keep_remaining }));
  controls.append(search.group, filters.group, keep);
  const listing = element("div", undefined, "table-wrap");
  const navigation = element("div", undefined, "form-grid");
  const pageLabel = element("span");
  const previous = element("button", "Previous inputs", "secondary");
  const next = element("button", "Next inputs", "secondary");
  previous.type = next.type = "button";
  navigation.append(previous, next, pageLabel);
  section.append(element("p", "Keep the current value or enter a replacement. Blank cells appear here so you can check whether the process needs them."),
    controls, listing, navigation);
  const warnings = Object.entries(preview.workbook_values.warnings);
  if (warnings.length) {
    const details = element("details");
    details.append(element("summary", "Formula references to check manually"));
    for (const [key, warning] of warnings) details.append(element("p", `${key} · ${warning}`));
    section.append(details);
  }
  const pageSize = 30;
  let page = 0;
  previous.addEventListener("click", () => { page--; draw(); });
  next.addEventListener("click", () => { page++; draw(); });
  for (const field of [search.input, filters.select]) {
    field.addEventListener("input", () => { page = 0; draw(); });
  }

  function choose(key, decision) {
    const choices = { ...state.choices };
    if (decision) choices[key] = decision;
    else delete choices[key];
    update({ ...state, choices });
  }

  function draw() {
    const keyword = search.input.value.trim().toLowerCase();
    const filtered = rows.filter((row) => row.key.toLowerCase().includes(keyword)
      && (filters.select.value === "all" || filters.select.value === "blanks" && row.kind === "blank"
        || filters.select.value === "pending" && !row.decision && (row.required || row.kind !== "blank")));
    pageLabel.textContent = filtered.length ? `${page * pageSize + 1}–${Math.min((page + 1) * pageSize, filtered.length)} of ${filtered.length}` : "No matching cells";
    previous.disabled = page === 0;
    next.disabled = (page + 1) * pageSize >= filtered.length;
    listing.replaceChildren();
    if (!filtered.length) return;
    const table = element("table");
    const heading = table.createTHead().insertRow();
    for (const label of ["Workbook cell", "Current value", "Decision"]) heading.append(element("th", label));
    const body = table.createTBody();
    for (const item of filtered.slice(page * pageSize, (page + 1) * pageSize)) {
      const row = body.insertRow();
      row.insertCell().textContent = item.key;
      row.insertCell().textContent = item.value == null ? "Blank" : String(item.value);
      const actions = row.insertCell();
      const decision = state.choices[item.key];
      if (item.decision === "change") actions.append(element("p", `Replace with ${decision.value}`));
      if (item.decision === "keep") actions.append(element("p", "Keep workbook value"));
      if (item.decision === "mapped") actions.append(element("p", item.mapped_value == null ? "Managed by costing review" : `Mapped value · ${item.mapped_value}`));
      if (item.decision === "deferred_to_process") actions.append(element("p", "Choose a value now or enter it during the process."));
      if (item.locked) continue;
      if (item.value != null && item.decision !== "keep") {
        const preserve = element("button", "Keep workbook value", "secondary");
        preserve.type = "button";
        preserve.addEventListener("click", () => choose(item.key, { action: "keep" }));
        actions.append(preserve);
      }
      if (decision) {
        const undo = element("button", "Remove decision", "secondary");
        undo.type = "button";
        undo.addEventListener("click", () => choose(item.key, null));
        actions.append(undo);
      }
      const change = element("details");
      change.append(element("summary", item.value == null ? "Enter a value" : "Change value"));
      const value = textField("New workbook value", decision?.value ?? item.value ?? "");
      const kind = selectField("Value type", [["number", "Number"], ["text", "Text"], ["boolean", "True or false"]]);
      kind.select.value = decision?.kind || (item.kind === "blank" ? "number" : item.kind);
      const apply = element("button", "Apply replacement");
      apply.type = "button";
      apply.addEventListener("click", () => {
        if (value.input.reportValidity()) choose(item.key, { action: "change", value: value.input.value, kind: kind.select.value });
      });
      change.append(value.group, kind.group, apply);
      actions.append(change);
    }
    listing.append(table);
  }
  draw();
  return section;
}
