"""Review the literal cells that feed workbook formulas."""

from contextlib import closing
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from functools import lru_cache
import re
from typing import Literal

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.formula import Tokenizer
from openpyxl.formula.tokenizer import TokenizerError
from openpyxl.utils.cell import get_column_letter, range_boundaries
from pydantic import Field

from rfq_analysis.contracts import Record
from .mappings import template

A1_RANGE = re.compile(r"(?:\$?[A-Z]{1,3}\$?[1-9]\d{0,6})(?::\$?[A-Z]{1,3}\$?[1-9]\d{0,6})?"
                      r"|\$?[A-Z]{1,3}:\$?[A-Z]{1,3}|\$?[1-9]\d{0,6}:\$?[1-9]\d{0,6}", re.I)
MAX_SCAN = 100_000


class InputChoice(Record):
    action: Literal["keep", "change"]
    value: str | None = Field(default=None, max_length=2000)
    kind: Literal["number", "text", "boolean"] = "number"


class WorkbookReview(Record):
    keep_remaining: bool = False
    choices: dict[str, InputChoice] = Field(default_factory=dict, max_length=2000)


def bounds_for(book, origin, reference):
    sheet_name, marker, address = reference.rpartition("!")
    if "[" in sheet_name:
        return []  # External links are reviewed separately.
    if marker:
        sheet_name = sheet_name.strip("'").replace("''", "'")
        if sheet_name not in book:
            return None
    else:
        sheet_name, address = origin.title, reference
    if A1_RANGE.fullmatch(address):
        sheet = book[sheet_name]
        left, top, right, bottom = range_boundaries(address)
        return [(sheet_name, left or 1, top or 1, right or sheet.max_column, bottom or sheet.max_row)]
    named = book[sheet_name].defined_names.get(address) or book.defined_names.get(address)
    if named is None or named.type != "RANGE":
        return None
    resolved = []
    for target_sheet, target_range in named.destinations:
        targets = bounds_for(book, origin, f"'{target_sheet.replace(chr(39), chr(39) * 2)}'!{target_range}") if A1_RANGE.fullmatch(target_range) else None
        if targets is None:
            return None
        resolved.extend(targets)
    return resolved or None


@lru_cache(maxsize=8)
def scan_formula_inputs(path, digest):
    inputs = {}
    warnings = {}
    seen_ranges = set()
    visited = 0
    with closing(load_workbook(path, data_only=False, keep_links=False)) as book:
        for sheet in book.worksheets:
            for formula in tuple(sheet._cells.values()):
                if formula.data_type != "f":
                    continue
                location = f"{sheet.title}!{formula.coordinate}"
                try:
                    expression = formula.value if isinstance(formula.value, str) else formula.value.text
                    tokens = Tokenizer(expression).items
                except (TokenizerError, AttributeError, TypeError):
                    warnings[location] = "Formula references need manual review."
                    continue
                for token in tokens:
                    if token.type == "FUNC" and token.value.upper().split(".")[-1] in {"INDIRECT(", "OFFSET("}:
                        warnings[location] = "Some references are determined at calculation time."
                    if token.type != "OPERAND" or token.subtype != "RANGE":
                        continue
                    ranges = bounds_for(book, sheet, token.value)
                    if ranges is None:
                        warnings[location] = "Some references need manual review."
                        continue
                    for bounds in ranges:
                        if bounds in seen_ranges:
                            continue
                        seen_ranges.add(bounds)
                        name, left, top, right, bottom = bounds
                        visited += (right - left + 1) * (bottom - top + 1)
                        if visited > MAX_SCAN:
                            warnings[location] = "The workbook reference range exceeds the review limit."
                            return list(inputs.values()), warnings
                        target = book[name]
                        for row in range(top, bottom + 1):
                            for column in range(left, right + 1):
                                cell = target._cells.get((row, column))
                                if isinstance(cell, MergedCell) or cell and cell.data_type == "f":
                                    continue
                                address = f"{get_column_letter(column)}{row}"
                                key = f"{name}!{address}"
                                if key in inputs:
                                    continue
                                value = cell.value if cell else None
                                if isinstance(value, (date, datetime, time)):
                                    value = value.isoformat()
                                    kind = "date"
                                elif isinstance(value, timedelta):
                                    value, kind = str(value), "date"
                                elif cell and cell.data_type == "e":
                                    kind = "error"
                                else:
                                    kind = "boolean" if isinstance(value, bool) else "number" if isinstance(value, (int, float)) else "text" if value is not None else "blank"
                                inputs[key] = {"key": key, "sheet": name, "cell": address, "value": value, "kind": kind}
    return list(inputs.values()), warnings


def replacement(choice):
    if choice.value is None or not choice.value.strip():
        raise ValueError("Enter a replacement value.")
    if choice.kind == "number":
        try:
            value = Decimal(choice.value)
            if not value.is_finite() or value and not -307 <= value.adjusted() <= 307:
                raise InvalidOperation
        except InvalidOperation as exc:
            raise ValueError("Enter a finite Excel number.") from exc
        return str(value)
    if choice.kind == "boolean":
        if choice.value.lower() not in {"true", "false"}:
            raise ValueError("Enter true or false.")
        return choice.value.lower() == "true"
    return choice.value


def apply_workbook_review(request, data, snapshot):
    path, digest = template(request, data.template_id)
    inputs, warnings = scan_formula_inputs(str(path), digest)
    state = data.workbook_review
    fields = {f'{field["target_sheet"]}!{field["target_cell"].upper()}': field for field in snapshot["fields"]}
    prices = {rate["target"] for rate in snapshot["catalog_rates"]}
    outputs = {f'{field["sheet"]}!{field["cell"].upper()}' for field in snapshot["outputs"]}
    required = {f'{cell["sheet"]}!{cell["cell"].upper()}'
                for step in snapshot.get("process_plan", {}).get("steps", []) for cell in step["writes"]}
    items = []
    blockers = snapshot["blockers"]
    decisions = []
    kept = []
    remaining = 0
    known = {entry["key"] for entry in inputs}
    if state.choices.keys() - known:
        blockers.append("A workbook value decision refers to a cell outside the current formula references.")
    for entry in inputs:
        key = entry["key"]
        field = fields.get(key)
        candidate = field["candidates"][0] if field and field["status"] == "ready_for_review" else None
        locked = key in prices or key in outputs or entry["kind"] in {"error", "date"} or bool(field and field.get("formula"))
        choice = state.choices.get(key)
        item = {**entry, "mapped_value": candidate["value"] if candidate else None,
                "locked": locked, "required": key in required}
        items.append(item)
        if choice:
            try:
                if locked:
                    raise ValueError("This cell is managed by its formula mapping, price approval, or workbook format.")
                if choice.action == "keep":
                    if entry["value"] is None:
                        raise ValueError("This cell is blank. Enter a value if the process requires one.")
                    value = entry["value"]
                else:
                    value = replacement(choice)
                if field and field["status"] != "ready_for_review":
                    reason = field.get("reason")
                    if data.ai and reason == "Choose a source value.":
                        message = f'{field["label"]} ({key}): {reason}'
                    elif not data.ai and field["status"] == "missing":
                        message = f'Review {field["label"]} in the RFQ (missing).'
                    else:
                        raise ValueError("Resolve the RFQ mapping for this cell first.")
                    if message in blockers:
                        blockers.remove(message)
                kind = entry["kind"] if choice.action == "keep" else choice.kind
                if field and (field["expected_unit"] or entry["kind"] == "number") and kind != "number":
                    raise ValueError("This mapped cell requires a numeric value.")
                if field:
                    field["status"] = "ready_for_review"
                    field["reason"] = ""
                    field["candidates"] = [{"kind": "workbook", "value": value, "unit": field["expected_unit"],
                                            "sheet": entry["sheet"], "cell": entry["cell"]}]
                decisions.append({"key": key, "sheet": entry["sheet"], "cell": entry["cell"], "action": choice.action,
                                  "kind": kind, "original_value": entry["value"], "value": value})
                item["decision"] = choice.action
            except ValueError as exc:
                blockers.append(f"{key}: {exc}")
            continue
        if candidate or key in prices or key in outputs:
            item["decision"] = "mapped"
        elif key in required and (entry["value"] is None or field is not None):
            item["decision"] = "deferred_to_process"
        elif entry["value"] is not None:
            if state.keep_remaining:
                item["decision"] = "keep"
                kept.append({key: entry[key] for key in ("sheet", "cell", "value", "kind")})
            else:
                remaining += 1

    if remaining:
        blockers.append(f"Confirm whether to keep the {remaining} existing workbook values or change them.")
    snapshot["workbook_values"] = {"request": state.model_dump(), "decisions": decisions, "kept": kept, "warnings": warnings,
                                   "kept_count": sum(item.get("decision") == "keep" for item in items)}
    return items
