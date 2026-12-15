const workbookCoordinates = new Map();

function readWorkbookCoordinates(id) {
  if (!workbookCoordinates.has(id)) {
    const loading = api(`/api/analysis/workbooks/${encodeURIComponent(id)}/coordinates`).catch((failure) => {
      workbookCoordinates.delete(id);
      throw failure;
    });
    workbookCoordinates.set(id, loading);
  }
  return workbookCoordinates.get(id);
}

function excelColumn(index) {
  let name = "";
  while (index) {
    index--;
    name = String.fromCharCode(65 + index % 26) + name;
    index = Math.floor(index / 26);
  }
  return name;
}

function coordinateDropdown(label, pageSize, display) {
  const order = selectField(label, []);
  const block = selectField(`${label} range`, []);
  let maximum = 0;

  function render(value = "") {
    const first = Number(block.select.value || 1);
    const last = Math.min(first + pageSize - 1, maximum);
    const options = [new Option("Choose " + label.toLowerCase(), "")];
    for (let index = first; index <= last; index++) options.push(new Option(display(index), display(index)));
    order.select.replaceChildren(...options);
    order.select.value = value;
    order.select.disabled = maximum === 0;
  }

  block.select.addEventListener("change", () => render());
  return {
    group: [block.group, order.group], select: order.select,
    load(max, selected = "") {
      maximum = max;
      const options = [];
      for (let index = 1; index <= max; index += pageSize) {
        options.push(new Option(`${display(index)}–${display(Math.min(index + pageSize - 1, max))}`, index));
      }
      block.select.replaceChildren(...options);
      block.group.hidden = max <= pageSize;
      if (selected) {
        const numeric = display === excelColumn
          ? [...selected].reduce((value, letter) => value * 26 + letter.charCodeAt(0) - 64, 0)
          : Number(selected);
        if (numeric <= max) block.select.value = Math.floor((numeric - 1) / pageSize) * pageSize + 1;
      }
      render(selected);
    },
  };
}

function workbookCellPicker(label, optional, action) {
  const group = element("fieldset");
  group.append(element("legend", label));
  const choices = element("div", undefined, "form-grid");
  const row = coordinateDropdown(`${label} row`, 500, String);
  const column = coordinateDropdown(`${label} column`, 256, excelColumn);
  row.select.required = column.select.required = !optional;
  choices.append(...row.group, ...column.group);
  if (action) choices.append(action);
  group.append(choices);

  return {
    group,
    load(sheet, cell = "") {
      const parts = /^([A-Z]+)([0-9]+)$/i.exec(cell.toUpperCase());
      row.load(sheet?.rows || 0, parts?.[2]);
      column.load(sheet?.columns || 0, parts?.[1]);
    },
    get value() {
      if (Boolean(row.select.value) !== Boolean(column.select.value)) {
        throw new Error(`Choose both a row and a column for ${label.toLowerCase()}.`);
      }
      return column.select.value + row.select.value;
    },
  };
}

function formulaDestinationPicker(getTargets, currentKey, existing, add, remove) {
  const section = element("fieldset", undefined, "formula-destination");
  section.append(element("legend", "Workbook destination"));
  const controls = element("div", undefined, "form-grid");
  const workbook = selectField("Workbook", []);
  const worksheet = selectField("Worksheet", []);
  const unit = textField("Unit of Item used in Workbook", existing?.expected_unit || "");
  workbook.select.required = worksheet.select.required = true;
  const plus = element("button", "+ Add destination", "secondary");
  plus.type = "button";
  plus.addEventListener("click", add);
  const cell = workbookCellPicker("Destination cell", false, plus);
  const label = workbookCellPicker("Workbook label cell", false);
  const unitCell = workbookCellPicker("Unit of Item used in Workbook cell (optional)", true);
  const status = element("p");
  status.setAttribute("role", "status");
  controls.append(workbook.group, worksheet.group, unit.group);
  section.append(controls, cell.group, label.group, unitCell.group, status);
  let sheets = [];
  let revision = 0;

  function selectSheet(sheetName, initial) {
    const sheet = sheets.find((entry) => entry.name === sheetName);
    cell.load(sheet, initial?.cell);
    label.load(sheet, initial?.label_cell);
    unitCell.load(sheet, initial?.unit_cell);
  }

  async function loadWorkbook(initial) {
    const attempt = ++revision;
    const chosen = getTargets().find((entry) => entry.key === workbook.select.value);
    sheets = [];
    selectSheet("");
    worksheet.select.replaceChildren(new Option("Choose worksheet", ""));
    if (!chosen) return;
    status.textContent = "Loading worksheets…";
    try {
      const metadata = await readWorkbookCoordinates(chosen.mapping.template_id);
      if (attempt !== revision) return;
      sheets = metadata.worksheets;
      for (const sheet of sheets) worksheet.select.add(new Option(sheet.name, sheet.name));
      worksheet.select.value = initial?.sheet || (sheets.length === 1 ? sheets[0].name : "");
      selectSheet(worksheet.select.value, initial);
      status.textContent = "";
    } catch (failure) {
      if (attempt === revision) status.textContent = failure.message;
    }
  }

  function refreshTargets() {
    const prior = workbook.select.value;
    const targets = getTargets();
    updateOptions(workbook.select, "Choose workbook", targets.map((entry) => ({ key: entry.key, label: entry.label })));
    if (!prior && targets.some((entry) => entry.key === currentKey)) workbook.select.value = currentKey;
    if (prior && !workbook.select.value) loadWorkbook();
  }

  refreshTargets();
  workbook.select.addEventListener("change", () => loadWorkbook());
  worksheet.select.addEventListener("change", () => selectSheet(worksheet.select.value));
  loadWorkbook(existing);
  const removeButton = element("button", "Remove destination", "secondary");
  removeButton.type = "button";
  removeButton.addEventListener("click", remove);
  section.append(removeButton);
  return {
    section, refreshTargets, removeButton, focus: () => workbook.select.focus(),
    read() {
      const target = getTargets().find((entry) => entry.key === workbook.select.value);
      if (!target || !worksheet.select.value || !cell.value || !label.value) {
        throw new Error("Choose a mapped workbook, worksheet, destination cell and label cell.");
      }
      return { target, field: { sheet: worksheet.select.value, cell: cell.value, label_cell: label.value,
        unit_cell: unitCell.value || null, expected_unit: unit.input.value.trim() } };
    },
  };
}
