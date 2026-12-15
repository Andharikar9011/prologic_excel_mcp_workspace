function formulaEditor(mapping, requirements, onSave, existing, context = {}) {
  const sourceItemId = existing?.source_item_id || mapping.item_id;
  const operands = context.requirementsFor?.(sourceItemId) || requirements;
  const currentKey = `${mapping.item_id}:${mapping.template_id}`;
  const current = { key: currentKey, label: context.label || workbookDisplayName(mapping.template_id), mapping, onSave };
  const getTargets = () => [current, ...(context.targets?.() || []).filter((entry) => entry.key !== currentKey)];
  const details = element("details");
  details.append(element("summary", existing ? "Edit formula" : "Add formula mapping"));
  const form = element("form", undefined, "formula-form");
  const controls = element("div", undefined, "form-grid");
  const label = textField("Calculated input name", existing?.label || "");
  const expression = textField("Formula", existing?.expression || "");
  expression.input.maxLength = 400;
  expression.input.placeholder = "[Number of stations] * [Pitch]";
  const numeric = operands.filter((entry) => entry.candidates.some((candidate) => candidate.number != null));
  const variable = selectField("RFQ variable", [["", "Choose a variable"], ...numeric.map((entry) => [entry.id, entry.label])]);
  function variableToken(entry) {
    const unique = operands.filter((other) => other.label.toLowerCase() === entry.label.toLowerCase()).length === 1;
    return unique && !/[\[\]]|^id:/.test(entry.label) ? entry.label : `id:${entry.id}`;
  }
  const insert = element("button", "Insert variable", "secondary");
  insert.type = "button";
  insert.disabled = true;
  const selections = element("div", undefined, "form-grid");
  const choices = { ...existing?.choices };
  const units = { ...existing?.operand_units };
  let selectedIds = [];
  function updateChoices() {
    selections.replaceChildren();
    const names = [...expression.input.value.matchAll(/\[([^\[\]]+)\]/g)].map((match) => match[1].trim().toLowerCase());
    const referenced = numeric.filter((entry) => names.includes(variableToken(entry).toLowerCase())
      || names.includes(`id:${entry.id}`.toLowerCase()));
    selectedIds = referenced.map((entry) => entry.id);
    for (const entry of referenced) {
      const values = entry.candidates.map((candidate, index) => ({ candidate, index }))
        .filter(({ candidate }) => candidate.number != null);
      const only = values[0]?.candidate;
      const explicit = entry.candidates.length !== 1 || entry.question || ["minimum", "maximum"].includes(only?.qualifier);
      if (explicit) {
        const select = selectField(`Value for ${entry.label}`, [["", "Choose a cited value"],
          ...values.map(({ candidate, index }) => [index, `${candidate.number} ${candidate.unit} · ${candidate.qualifier} · ${candidate.citations[0].location}`])]);
        select.select.required = true;
        select.select.value = choices[entry.id] ?? "";
        select.select.addEventListener("change", () => {
          if (select.select.value === "") delete choices[entry.id];
          else choices[entry.id] = Number(select.select.value);
          updateChoices();
        });
        selections.append(select.group);
      }
      const chosen = entry.candidates[explicit ? choices[entry.id] : 0];
      if (chosen && !chosen.unit) {
        const input = textField(`Source unit for ${entry.label}`, units[entry.id] || "");
        input.input.placeholder = "e.g. each for a count";
        input.input.addEventListener("input", () => { units[entry.id] = input.input.value.trim(); });
        selections.append(input.group);
      }
    }
  }
  expression.input.addEventListener("input", updateChoices);
  function insertExpression(text, cursorOffset = 0) {
    const { selectionStart, selectionEnd } = expression.input;
    expression.input.setRangeText(text, selectionStart, selectionEnd, "end");
    const cursor = selectionStart + text.length - cursorOffset;
    expression.input.setSelectionRange(cursor, cursor);
    expression.input.focus();
    updateChoices();
  }

  variable.select.addEventListener("change", () => { insert.disabled = !variable.select.value; });
  insert.addEventListener("click", () => {
    const entry = numeric.find((item) => item.id === variable.select.value);
    if (entry) insertExpression(`[${variableToken(entry)}]`);
  });

  const tools = element("div", undefined, "form-grid");
  function picker(caption, buttonLabel, options, action) {
    const control = selectField(caption, [["", `Choose ${caption.toLowerCase()}`], ...options]);
    const button = element("button", buttonLabel, "secondary");
    button.type = "button";
    button.disabled = true;
    control.select.addEventListener("change", () => { button.disabled = !control.select.value; });
    button.addEventListener("click", () => action(control.select.value));
    tools.append(control.group, button);
  }

  const binary = ["add", "subtract", "multiply", "divide"];
  picker("Function", "Insert function", [
    ["add", "Add"], ["subtract", "Subtract"], ["multiply", "Multiply"], ["divide", "Divide"],
    ["square", "Square"], ["sqrt", "Square root"], ["cube", "Cube"], ["cbrt", "Cube root"], ["factorial", "Factorial"],
  ], (name) => {
    const selected = expression.input.value.slice(expression.input.selectionStart, expression.input.selectionEnd);
    const separator = binary.includes(name) ? ", " : "";
    insertExpression(`${name}(${selected}${separator})`, selected ? (separator ? 1 : 0) : separator.length + 1);
  });
  picker("Constant", "Insert constant", [
    ["pi", "Pi (π)"], ["tau", "Tau (τ)"], ["e", "Euler’s number (e)"], ["goldenratio", "Golden ratio"],
    ["gravity", "Standard gravity (9.80665 m/s²)"], ["lightspeed", "Speed of light (299,792,458 m/s)"],
  ], (name) => insertExpression(name));

  const custom = element("details");
  custom.append(element("summary", "Custom or material constants"),
    element("p", "Enter a verified value and unit for material properties such as Young’s modulus."));
  const customRows = element("div");
  const customValues = new Map();
  function addConstant(name = "", value = "", unit = "") {
    const row = element("div", undefined, "form-grid");
    const constantName = textField("Constant name", name);
    const amount = textField("Constant value", value);
    const units = textField("Constant unit", unit);
    const add = element("button", "Insert custom constant", "secondary");
    const remove = element("button", "Remove constant", "secondary");
    add.type = remove.type = "button";
    constantName.input.pattern = "[^\\[\\]]+";
    add.addEventListener("click", () => {
      if (constantName.input.reportValidity()) insertExpression(`[constant:${constantName.input.value.trim()}]`);
    });
    remove.addEventListener("click", () => { customValues.delete(row); row.remove(); });
    row.append(constantName.group, amount.group, units.group, add, remove);
    customValues.set(row, [constantName.input, amount.input, units.input]);
    customRows.append(row);
  }
  for (const [name, constant] of Object.entries(existing?.constants || {})) addConstant(name, constant.value, constant.unit);
  const addCustom = element("button", "Add custom constant", "secondary");
  const addModulus = element("button", "Add Young’s modulus", "secondary");
  addCustom.type = addModulus.type = "button";
  addCustom.addEventListener("click", () => addConstant());
  addModulus.addEventListener("click", () => addConstant("Young’s modulus", "", "GPa"));
  custom.append(customRows, addCustom, addModulus);

  controls.append(label.group, expression.group, variable.group, insert);
  const destinations = element("div", undefined, "formula-destinations");
  const pickers = [];
  function updateRemoveButtons() {
    for (const picker of pickers) picker.removeButton.disabled = pickers.length === 1;
  }
  function addDestination(initial, removable) {
    const picker = formulaDestinationPicker(getTargets, currentKey, initial, () => addDestination(undefined, true),
      () => {
        pickers.splice(pickers.indexOf(picker), 1);
        picker.section.remove();
        updateRemoveButtons();
        pickers[0].focus();
      });
    pickers.push(picker);
    destinations.append(picker.section);
    updateRemoveButtons();
    if (removable) picker.focus();
  }
  addDestination(existing, false);
  details.addEventListener("toggle", () => {
    if (details.open) pickers.forEach((picker) => picker.refreshTargets());
  });
  const replace = element("label", "Replace an existing mapping at this destination");
  const allowReplace = element("input");
  allowReplace.type = "checkbox";
  replace.prepend(allowReplace);
  const save = element("button", "Save formula mapping");
  save.type = "submit";
  const status = element("p");
  status.setAttribute("role", "status");
  form.append(element("p", "Use +, -, *, / and parentheses. Insert a variable or type its requirement name in square brackets."),
    controls, tools, selections, custom, destinations, replace, save, status);
  if (existing) {
    const removeSaved = element("button", "Delete saved destination", "secondary");
    removeSaved.type = "button";
    removeSaved.addEventListener("click", async () => {
      removeSaved.disabled = save.disabled = true;
      status.classList.remove("error");
      status.textContent = "";
      try {
        const draft = mappingFieldsForSave(mapping);
        draft.derived_fields.splice(mapping.derived_fields.indexOf(existing), 1);
        const saved = await saveWorkbookMapping(mapping, draft);
        if (details.isConnected) await onSave(saved);
      } catch (failure) {
        status.textContent = failure.message;
        status.classList.add("error");
      } finally {
        removeSaved.disabled = save.disabled = false;
      }
    });
    form.insertBefore(removeSaved, status);
  }
  details.append(form);
  updateChoices();

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    save.disabled = true;
    status.classList.remove("error");
    status.textContent = "";
    try {
      const drafts = new Map();
      function draftFor(target) {
        if (!drafts.has(target.key)) drafts.set(target.key, {target, ...mappingFieldsForSave(target.mapping)});
        return drafts.get(target.key);
      }
      if (existing) draftFor(current).derived_fields.splice(mapping.derived_fields.indexOf(existing), 1);
      const constants = new Map();
      for (const inputs of customValues.values()) {
        const [name, value, unit] = inputs.map((input) => input.value.trim());
        if ([...constants.keys()].some((existingName) => existingName.toLowerCase() === name.toLowerCase())) {
          throw new Error("Use distinct names for custom constants.");
        }
        constants.set(name, { value, unit });
      }
      const formula = {label: label.input.value, expression: expression.input.value, constants: Object.fromEntries(constants),
        choices: Object.fromEntries(Object.entries(choices).filter(([id]) => selectedIds.includes(id))),
        operand_units: Object.fromEntries(Object.entries(units).filter(([id, value]) => {
          const requirement = operands.find((entry) => entry.id === id);
          return selectedIds.includes(id) && value && !requirement.candidates[choices[id] ?? 0]?.unit;
        }))};
      const selected = new Set();
      for (const picker of pickers) {
        const { target, field } = picker.read();
        const key = JSON.stringify([target.key, field.sheet, field.cell]);
        if (selected.has(key)) throw new Error(`Choose each workbook destination once (${field.sheet}!${field.cell}).`);
        selected.add(key);
        const next = draftFor(target);
        const sameCell = (entry) => entry.sheet === field.sheet && entry.cell.toUpperCase() === field.cell;
        if (allowReplace.checked) {
          next.fields = next.fields.filter((entry) => !sameCell(entry));
          next.derived_fields = next.derived_fields.filter((entry) => !sameCell(entry));
        }
        next.derived_fields.push({ ...field, ...formula,
          source_item_id: sourceItemId === target.mapping.item_id ? null : sourceItemId });
      }
      const changes = [...drafts.values()];
      const { mappings } = await postJson(`/api/analysis/extractions/${mapping.extraction_id}/mapping-batch`, {
        mappings: changes.map(({target, fields, derived_fields}) => ({
          template_id: target.mapping.template_id, item_id: target.mapping.item_id,
          proposed_family: target.mapping.proposed_family, fields, derived_fields,
        })),
      });
      if (details.isConnected) {
        status.textContent = `Saved formula to ${pickers.length} workbook ${pickers.length === 1 ? "cell" : "cells"}.`;
        await Promise.all(mappings.map((saved, index) => changes[index].target.onSave(saved)));
      }
    } catch (failure) {
      status.textContent = failure.message;
      status.classList.add("error");
    } finally {
      save.disabled = false;
    }
  });
  return details;
}
