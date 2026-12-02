"""Arithmetic on values already in the evidence, for the calculate tool.

The model writes a formula whose only inputs are evidence references, such as
({EV-001:orders} - {EV-001:comparison_orders}) / {EV-001:comparison_orders}. Code reads each value from its record,
computes the result and keeps the formula with its values, so a figure no tool returns directly (a share, a growth
rate, a difference, a per-unit value) is as traceable as any other evidence, and no model types a number.
"""

from __future__ import annotations

import ast
import operator
import re

from investigation.evidence import EvidenceRegistry
from investigation.facts import REFERENCE, FactError, number_text, reference_number

# How a result is shown: a ratio as a percentage, a difference of two rates in percentage points, an amount, a count,
# or a plain number.
CALCULATION_UNITS = ("percent", "pp", "currency", "integer", "number")
MAX_FORMULA_LENGTH = 400
_OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_SYMBOLS = str.maketrans({"×": "*", "÷": "/", "−": "-", "–": "-"})
_SHOWN = str.maketrans({"*": "×", "/": "÷", "−": "-", "–": "-"})
_PLACEHOLDER = re.compile(r"_v\d+")
_NOT_ARITHMETIC = "Write the formula with evidence references, + - * / and parentheses only."


class CalculationError(ValueError):
    """A formula code cannot compute: an unknown reference, a typed number, or something other than arithmetic."""


def calculate(formula: str, registry: EvidenceRegistry) -> dict[str, object]:
    """The formula's result, each input it read and the formula with their values in place of the references.

    The result is None when a divisor is zero or an input has no value (an order rate with no sessions), which the
    dashboard shows as Not available."""
    if len(formula) > MAX_FORMULA_LENGTH:
        raise CalculationError(f"Keep the formula under {MAX_FORMULA_LENGTH} characters; split it into two calculations.")
    inputs: list[dict[str, object]] = []

    def read(match: re.Match[str]) -> str:
        """Add the value a reference names to the inputs and return the placeholder that stands for it."""
        record = registry.get(match.group(1))
        if record is None:
            raise CalculationError(f"{match.group(0)}: no evidence has that ID")
        try:
            value, value_format = reference_number(record, match.group(2))
        except FactError as error:
            raise CalculationError(f"{match.group(0)}: {error}") from error
        inputs.append({"reference": match.group(0), "value": value, "format": value_format})
        return f" _v{len(inputs) - 1} "

    body = REFERENCE.sub(read, formula).translate(_SYMBOLS)
    if not inputs:
        raise CalculationError("A calculation reads evidence values: " + _NOT_ARITHMETIC)
    if re.search(r"\d", _PLACEHOLDER.sub(" ", body)):
        raise CalculationError("A typed number is not allowed. " + _NOT_ARITHMETIC)
    try:
        tree = ast.parse(body.strip(), mode="eval")
    except SyntaxError as error:
        raise CalculationError(_NOT_ARITHMETIC) from error

    def run(node: ast.AST) -> float | None:
        """The value of a parsed formula node; None when an input has no value or a divisor is zero."""
        if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
            left, right = run(node.left), run(node.right)
            if left is None or right is None or (isinstance(node.op, ast.Div) and right == 0):
                return None
            return _OPERATORS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            value = run(node.operand)
            return None if value is None else (-value if isinstance(node.op, ast.USub) else value)
        if isinstance(node, ast.Name) and _PLACEHOLDER.fullmatch(node.id):
            value = inputs[int(node.id[2:])]["value"]
            return None if value is None else float(value)  # type: ignore[arg-type]
        raise CalculationError(_NOT_ARITHMETIC)

    value = run(tree.body)
    values = iter(number_text(item["value"], str(item["format"])) for item in inputs)  # type: ignore[arg-type]
    shown = REFERENCE.sub(lambda _: next(values), formula).translate(_SHOWN)
    return {"value": value, "inputs": inputs, "shown": " ".join(shown.split())}
