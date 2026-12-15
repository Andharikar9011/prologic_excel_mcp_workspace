"""Calculate operator-authored formulas from RFQ values and explicit constants."""

import ast
from collections import Counter
from decimal import Decimal, localcontext
from fractions import Fraction
from math import factorial, isqrt
import re

from .contracts import UNITS

REFERENCE = re.compile(r"\[([^\[\]]+)\]")
NUMBER = re.compile(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")
COUNTS = {"1", "each", "ea", "no", "nos", "count", "pcs", "piece", "pieces",
          "station", "stations", "dimensionless", "unitless"}

STANDARD_CONSTANTS = {
    "pi": ("3.141592653589793238462643383279502884", "dimensionless"),
    "tau": ("6.283185307179586476925286766559005768", "dimensionless"),
    "e": ("2.718281828459045235360287471352662498", "dimensionless"),
    "goldenratio": ("1.618033988749894848204586834365638118", "dimensionless"),
    "gravity": ("9.80665", "m/s^2"),
    "lightspeed": ("299792458", "m/s"),
}
DERIVED_UNITS = {
    "m/s^2": (1, Counter(length=1, time=-2)),
    "n": (1, Counter(mass=1, length=1, time=-2)),
    "kn": (1000, Counter(mass=1, length=1, time=-2)),
    "pa": (1, Counter(mass=1, length=-1, time=-2)),
    "kpa": (1000, Counter(mass=1, length=-1, time=-2)),
    "mpa": (1000000, Counter(mass=1, length=-1, time=-2)),
    "gpa": (1000000000, Counter(mass=1, length=-1, time=-2)),
}


def unit_spec(unit):
    key = unit.strip().casefold().replace("²", "^2").replace("³", "^3")
    if not key:
        raise ValueError("Every formula variable needs a cited unit. Counts can use 'each' or 'stations'.")
    if key in COUNTS:
        return Fraction(1), Counter()
    if key in DERIVED_UNITS:
        factor, dimensions = DERIVED_UNITS[key]
        return Fraction(factor), dimensions
    power = re.fullmatch(r"(mm|cm|m|km)\^([23])", key)
    if power:
        exponent = int(power[2])
        return Fraction(UNITS[power[1]][1]) ** exponent, Counter(length=exponent)
    if key in UNITS:
        dimension, factor = UNITS[key]
        if dimension == "speed":
            return Fraction(factor) / 60, Counter(length=1, time=-1)
        return Fraction(factor), Counter({dimension: 1})
    numerator, slash, denominator = key.partition("/")
    if slash and denominator.strip() in COUNTS:
        return unit_spec(numerator)
    return Fraction(1), Counter({key: 1})


def integer_cube_root(value):
    if value < 2:
        return value
    estimate = 1 << ((value.bit_length() + 2) // 3)
    while True:
        smaller = (2 * estimate + value // (estimate * estimate)) // 3
        if smaller >= estimate:
            return estimate
        estimate = smaller


def formula_source(expression, choices, requirements, target_unit, operand_units=None, constants=None):
    operand_units = operand_units or {}
    variables = {}
    operands = {}
    used_constants = {}
    custom = {}
    for name, constant in (constants or {}).items():
        key = name.casefold()
        if key in custom:
            raise ValueError("Use distinct names for custom constants.")
        custom[key] = (name, constant)

    def use_constant(name, value, unit, source):
        scale, dimensions = unit_spec(unit)
        used_constants[(source, name)] = {"name": name, "value": str(value), "unit": unit, "source": source}
        return Fraction(value) * scale, dimensions

    def substitute(match):
        name = match[1].strip()
        if name.startswith("constant:"):
            picked = custom.get(name[9:].strip().casefold())
            if picked is None:
                raise ValueError(f"Enter the verified value and unit for {name[9:].strip()!r}.")
            label, constant = picked
            key = f"_rfq{len(variables)}"
            variables[key] = use_constant(label, constant.value, constant.unit, "operator")
            return key
        if name.startswith("id:"):
            requirement = requirements.get(name[3:])
        else:
            matches = [item for item in requirements.values() if item.label.casefold() == name.casefold()]
            if len(matches) > 1:
                raise ValueError(f"Multiple requirements are named {name!r}. Select the variable from the dropdown.")
            requirement = matches[0] if matches else None
        if requirement is None:
            raise ValueError(f"Unknown RFQ variable {name!r}.")
        index = choices.get(requirement.id)
        if index is None:
            if len(requirement.candidates) != 1 or requirement.question or (
                requirement.candidates[0].qualifier in {"minimum", "maximum"}
            ):
                raise ValueError(f"Choose a cited numeric value for {requirement.label}.")
            index = 0
        if not 0 <= index < len(requirement.candidates):
            raise ValueError(f"Choose a cited numeric value for {requirement.label}.")
        candidate = requirement.candidates[index]
        if candidate.number is None:
            raise ValueError(f"{requirement.label} needs a cited number. Text and ranges cannot be used in formulas.")
        supplied_unit = operand_units.get(requirement.id)
        if supplied_unit and candidate.unit:
            raise ValueError(f"Use the cited unit for {requirement.label}.")
        operand_unit = candidate.unit or supplied_unit or ""
        if not operand_unit.strip():
            raise ValueError(f"Confirm the source unit for {requirement.label}. Use ‘each’ for a count.")
        scale, units = unit_spec(operand_unit)
        key = f"_rfq{len(variables)}"
        variables[key] = (Fraction(candidate.number) * scale, units)
        operands[requirement.id] = {
            "requirement_id": requirement.id, "label": requirement.label, "candidate_index": index,
            "value": format(candidate.number, "f"), "unit": operand_unit, "cited_unit": candidate.unit,
            "qualifier": candidate.qualifier,
            "citations": [citation.model_dump() for citation in candidate.citations],
        }
        return key

    raw = expression.strip().removeprefix("=").strip()
    if re.search(r"[^a-zA-Zπτ0-9.,()+*/\s-]", REFERENCE.sub("0", raw)):
        raise ValueError("Use numbers, [RFQ variable names], supported functions, constants, and arithmetic operators.")
    syntax = REFERENCE.sub(substitute, raw)
    if (choices.keys() | operand_units.keys()) - operands.keys():
        raise ValueError("A selected value refers to a variable outside the formula.")
    try:
        tree = ast.parse(syntax, mode="eval")
    except SyntaxError as exc:
        raise ValueError("Check the arithmetic operators and parentheses in the formula.") from exc

    def bounded(number):
        if max(number.numerator.bit_length(), number.denominator.bit_length()) > 16000:
            raise ValueError("The formula has an intermediate value outside the supported range.")
        return number

    def arithmetic(operator, first, second):
        left, left_unit = first
        right, right_unit = second
        if operator in ("add", "subtract"):
            if left_unit != right_unit:
                raise ValueError("Addition and subtraction require matching units.")
            return bounded(left + right if operator == "add" else left - right), left_unit
        dimensions = left_unit.copy()
        if operator == "multiply":
            dimensions.update(right_unit)
            return bounded(left * right), dimensions
        if not right:
            raise ValueError("The formula divides by zero.")
        dimensions.subtract(right_unit)
        return bounded(left / right), dimensions

    def unary(name, number, dimensions):
        if name == "factorial":
            if dimensions != Counter() or number.denominator != 1 or not 0 <= number <= 170:
                raise ValueError("Factorial requires a dimensionless whole number from 0 to 170.")
            return Fraction(factorial(number.numerator)), Counter()
        power = 2 if name in ("square", "sqrt") else 3
        if name in ("square", "cube"):
            return bounded(number ** power), Counter({key: value * power for key, value in dimensions.items()})
        if name == "sqrt" and number < 0:
            raise ValueError("Square root requires a nonnegative value.")
        if any(value % power for value in dimensions.values()):
            raise ValueError("The root requires compatible unit powers, such as area for a square root.")
        root_dimensions = Counter({key: value // power for key, value in dimensions.items()})
        magnitude = abs(number)
        root_integer = isqrt if name == "sqrt" else integer_cube_root
        numerator = root_integer(magnitude.numerator)
        denominator = root_integer(magnitude.denominator)
        if numerator ** power == magnitude.numerator and denominator ** power == magnitude.denominator:
            root = Fraction(numerator, denominator)
        else:
            with localcontext() as precision:
                precision.prec = 40
                decimal = Decimal(magnitude.numerator) / Decimal(magnitude.denominator)
                root = Fraction(decimal.sqrt() if name == "sqrt" else decimal ** (Decimal(1) / 3))
        return (-root if number < 0 else root), root_dimensions

    def evaluate(node, depth=0):
        if depth > 32:
            raise ValueError("Use a shorter formula.")
        if isinstance(node, ast.Name):
            if node.id in variables:
                return variables[node.id]
            name = {"π": "pi", "τ": "tau"}.get(node.id, node.id.casefold())
            if name in STANDARD_CONSTANTS:
                return use_constant(name, *STANDARD_CONSTANTS[name], "standard")
            raise ValueError(f"Unknown formula constant {node.id!r}.")
        if isinstance(node, ast.Constant):
            literal = ast.get_source_segment(syntax, node) or ""
            if NUMBER.fullmatch(literal) and len(literal) <= 25:
                return Fraction(Decimal(literal)), Counter()
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value, unit = evaluate(node.operand, depth + 1)
            return (-value if isinstance(node.op, ast.USub) else value), unit
        if isinstance(node, ast.BinOp):
            operator = {ast.Add: "add", ast.Sub: "subtract", ast.Mult: "multiply", ast.Div: "divide"}.get(type(node.op))
            if operator:
                return arithmetic(operator, evaluate(node.left, depth + 1), evaluate(node.right, depth + 1))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            name = node.func.id.casefold()
            functions = {"square": "square", "sqrt": "sqrt", "squareroot": "sqrt", "cube": "cube",
                         "cbrt": "cbrt", "cuberoot": "cbrt", "factorial": "factorial"}
            if name in functions and len(node.args) == 1:
                return unary(functions[name], *evaluate(node.args[0], depth + 1))
            if name in ("add", "subtract", "multiply", "divide") and len(node.args) == 2:
                return arithmetic(name, *(evaluate(argument, depth + 1) for argument in node.args))
            raise ValueError(f"Unknown function or wrong number of arguments for {node.func.id!r}.")
        raise ValueError("Use only basic arithmetic and supported functions with RFQ variables and numbers.")

    number, dimensions = evaluate(tree.body)
    target_scale, target_dimensions = unit_spec(target_unit)
    if dimensions != target_dimensions:
        raise ValueError("The formula result does not match the workbook unit.")
    number /= target_scale
    with localcontext() as arithmetic:
        # Excel stores 15 significant decimal digits.
        arithmetic.prec = 15
        value = Decimal(number.numerator) / Decimal(number.denominator)
    if value and not -307 <= value.adjusted() <= 307:
        raise ValueError("The formula result is outside the supported Excel numeric range.")
    result = {"kind": "formula", "expression": expression, "operands": list(operands.values()),
            "value": format(value, "f"), "unit": target_unit,
            "citations": [citation for operand in operands.values() for citation in operand["citations"]]}
    if used_constants:
        result["constants"] = list(used_constants.values())
    return result
