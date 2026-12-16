"""Execute approved workbook process steps and persist their checkpoints."""

from contextlib import closing
import json

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from pydantic import Field

from excel import workbook_engine
from excel.approved_inputs import numeric, restore_local_link_targets, set_value
from rfq_analysis.contracts import Record
from .workbook_values import InputChoice, replacement


class StepResponse(Record):
    step: int = Field(ge=1, le=25)
    confirmed: bool = False
    note: str = Field(default="", max_length=1000)
    values: dict[str, InputChoice] = Field(default_factory=dict, max_length=50)


def ensure_checkpoints(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS process_checkpoints (
            run_id INTEGER PRIMARY KEY REFERENCES costing_runs,
            state_json TEXT NOT NULL
        )
    """)


def load_checkpoint(connection, run_id):
    ensure_checkpoints(connection)
    row = connection.execute("SELECT state_json FROM process_checkpoints WHERE run_id = ?", (run_id,)).fetchone()
    return json.loads(row["state_json"]) if row else {"completed": [], "responses": {}}


def store_checkpoint(connection, run_id, state):
    connection.execute("""
        INSERT INTO process_checkpoints VALUES (?, ?)
        ON CONFLICT(run_id) DO UPDATE SET state_json = excluded.state_json
    """, (run_id, json.dumps(state, default=str)))


def address(reference):
    return f'{reference["sheet"]}!{reference["cell"].upper()}'


def staged_snapshot(snapshot):
    """Leave step-owned writes for their designated stage."""
    steps = snapshot.get("process_plan", {}).get("steps", [])
    delayed = {address(cell) for step in steps for cell in step["writes"]}
    approved = {}
    fields = []
    for field in snapshot["fields"]:
        key = f'{field["target_sheet"]}!{field["target_cell"].upper()}'
        if key not in delayed:
            fields.append(field)
        elif field["candidates"]:
            source = field["candidates"][0]
            kind = source.get("kind", "rfq")
            if kind != "workbook":
                approved[key] = {"value": source["value"], "kind": "number" if field["expected_unit"] else "auto",
                                 "source": kind}
    rates = []
    for rate in snapshot["catalog_rates"]:
        if rate["target"] not in delayed:
            rates.append(rate)
        else:
            approved[rate["target"]] = {"value": rate["product"]["price"], "kind": "number", "source": "approved_rate"}
    decisions = []
    for decision in snapshot.get("workbook_values", {}).get("decisions", []):
        if decision["key"] not in delayed:
            decisions.append(decision)
        else:
            approved[decision["key"]] = {**decision, "source": "workbook_review"}
    for entry in snapshot.get("workbook_values", {}).get("kept", []):
        key = address(entry)
        if key in delayed:
            approved.setdefault(key, {**entry, "action": "keep", "source": "workbook_review"})
    base = {**snapshot, "fields": fields, "catalog_rates": rates}
    if "workbook_values" in base:
        base["workbook_values"] = {**base["workbook_values"], "decisions": decisions}
    return base, approved


def write_step_values(session_id, values):
    writes = [(key, entry) for key, entry in values.items() if entry.get("action") != "keep"]
    if not writes:
        return
    path = workbook_engine._session_path(session_id)
    with closing(load_workbook(path, keep_links=True)) as book:
        for key, entry in writes:
            sheet, _, cell = key.rpartition("!")
            target = book[sheet][cell]
            expects_number = entry["kind"] == "number" or (
                entry["kind"] == "auto" and target.data_type == "n" and target.value is not None
            )
            set_value(target, numeric(entry["value"]) if expects_number else entry["value"])
        book.save(path)


def review_reads(session_id, requested, *, inputs_ready):
    if not requested:
        return [], []
    path = workbook_engine._session_path(session_id)
    literals, missing, formulas = [], [], set()
    with closing(load_workbook(path, keep_links=False)) as book:
        for ref in requested:
            cell = book[ref["sheet"]][ref["cell"]]
            if cell.data_type == "f":
                formulas.add((ref["sheet"], cell.coordinate))
            elif cell.value is None:
                missing.append(address(ref))
            elif cell.data_type == "e":
                raise ValueError(f'{address(ref)} contains Excel error {cell.value}.')
            else:
                literals.append({"cell": address(ref), "value": cell.value})
    if not formulas or missing or not inputs_ready:
        return literals, missing

    response = workbook_engine.recalculate(session_id, checkpoint_cells=formulas)
    if not response["success"]:
        failures = ", ".join(f"{error['sheet']}!{error['cell']} {error['error']}"
                             for error in response.get("formula_errors", []))
        raise ValueError(failures or response.get("error", "Could not calculate the process checkpoint."))
    restore_local_link_targets(session_id)
    values = []
    with closing(load_workbook(path, data_only=True, keep_links=False)) as book:
        for ref in requested:
            cell = book[ref["sheet"]][ref["cell"]]
            if cell.value is None:
                raise ValueError(f'{address(ref)} has no calculated value for this step.')
            elif cell.data_type == "e":
                raise ValueError(f'{address(ref)} contains Excel error {cell.value}.')
            else:
                values.append({"cell": address(ref), "value": cell.value})
    return values, []


def execute_process(request, run_id, attempt, snapshot, session_id, approved, publish):
    registry = request.app.state.registry
    steps = snapshot.get("process_plan", {}).get("steps", [])
    if not steps:
        return []

    with registry.connect() as connection:
        state = load_checkpoint(connection, run_id)
    completed = state["completed"]
    input_units = {f'{field["target_sheet"]}!{field["target_cell"].upper()}': field["expected_unit"]
                   for field in snapshot["fields"] if field["expected_unit"]}
    outputs = {address(field) for field in snapshot["outputs"]}
    prior_writes = set()
    for entry in completed:
        write_step_values(session_id, entry["writes"])
        prior_writes.update(entry["writes"])

    for index, step in enumerate(steps[len(completed):], len(completed) + 1):
        progress = {"step": index, "total": len(steps), "title": step["title"], "action": step["action"]}
        publish("recalculating", session_id, {"process_step": progress})
        response = state["responses"].get(str(index), {})
        destinations = [address(ref) for ref in step["writes"]]
        writes = {key: approved[key] for key in destinations if key in approved and key not in prior_writes}
        writes.update(response.get("values", {}))
        write_step_values(session_id, writes)
        missing = [key for key in destinations if key not in writes and key not in prior_writes]
        decision = step["decision"]
        if not (decision or step["reads"] or step["writes"]):
            decision = "Confirm that you completed this instruction."
        try:
            readings, missing_reads = review_reads(session_id, step["reads"], inputs_ready=not missing)
        except ValueError as failure:
            raise ValueError(f"Process step {index} ({step['title']}): {failure}") from failure
        later_writes = {address(ref) for later in steps[index:] for ref in later["writes"]}
        for key in missing_reads:
            if key in later_writes and key not in destinations:
                raise ValueError(f"Process step {index} reads blank {key} before its planned write. Review the step order.")
        needed = list(dict.fromkeys([*missing, *missing_reads]))
        if needed or decision and not response.get("confirmed"):
            required_kinds = {}
            if needed:
                path = workbook_engine._session_path(session_id)
                with closing(load_workbook(path, keep_links=False)) as book:
                    for key in needed:
                        sheet, _, cell = key.rpartition("!")
                        target = book[sheet][cell]
                        if key in outputs or isinstance(target, MergedCell) or target.data_type in {"f", "e", "d"}:
                            raise ValueError(f"{key} cannot be supplied as a process input.")
                        if key in input_units or target.data_type == "n" and target.value is not None:
                            required_kinds[key] = "number"
            publish("paused", session_id, {
                "process_step": progress, "decision": decision if not needed else "", "missing_values": needed,
                "required_kinds": required_kinds, "input_units": {key: input_units[key] for key in needed if key in input_units},
                "reads": readings, "completed_steps": completed,
            })
            return None
        completed.append({**progress, "reads": readings, "writes": writes, "decision": decision,
                          "confirmed": response.get("confirmed", False), "note": response.get("note", "")})
        prior_writes.update(writes)
        with registry.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            active = connection.execute(
                "SELECT attempt FROM run_calculations WHERE run_id = ?", (run_id,),
            ).fetchone()
            if active["attempt"] != attempt:
                return None
            store_checkpoint(connection, run_id, state)
    return completed


def record_response(connection, run_id, pending, data):
    step = pending["process_step"]["step"]
    if data.step != step:
        raise ValueError("This process step changed. Refresh the run before continuing.")
    if set(data.values) != set(pending["missing_values"]):
        raise ValueError("Supply a value for each cell requested by this step.")
    if pending["decision"] and not data.confirmed:
        raise ValueError("Confirm the process decision before continuing.")
    if data.confirmed and not pending["decision"]:
        raise ValueError("Review the calculated values before confirming the process decision.")
    state = load_checkpoint(connection, run_id)
    prior = state["responses"].get(str(step), {})
    submitted = dict(prior.get("values", {}))
    for key, choice in data.values.items():
        if choice.action != "change":
            raise ValueError("Enter a confirmed value for each requested workbook cell.")
        if pending.get("required_kinds", {}).get(key) == "number" and choice.kind != "number":
            raise ValueError(f"{key} requires a numeric value.")
        submitted[key] = {"kind": choice.kind, "value": replacement(choice), "source": "operator_step"}
    state["responses"][str(step)] = {"values": submitted, "confirmed": data.confirmed or prior.get("confirmed", False),
                                     "note": data.note or prior.get("note", "")}
    store_checkpoint(connection, run_id, state)
