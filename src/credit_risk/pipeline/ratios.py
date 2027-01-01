"""Ratios from the validated values of one period, calculated by code with the formulas of
the statement type (decision 003: the LLM never gives a number used in a calculation).

Values are stored as printed, in the document's unit; they are converted to dinars here,
by one function, so that an amount ratio (working capital) is in dinars whatever the unit.
A ratio whose values are missing, or whose divisor is zero, has no value and says why.
"""

import ast
import hashlib
import re
from dataclasses import dataclass
from decimal import Decimal

from credit_risk.pipeline.metadata import UNIT_FACTORS
from credit_risk.statement_types import StatementType, evaluate, formula_names

DIVISION_BY_ZERO = "division by zero"
UNIT_UNKNOWN = "unit of the document unknown"
# Warning: the divisor is negative, so the sign of the ratio says the opposite of what it
# seems (a loss over negative equity gives a positive return on equity).
NEGATIVE_DIVISOR = "negative_divisor"


@dataclass(frozen=True)
class RatioResult:
    id: str
    value: float | None
    missing: tuple[str, ...]  # the fields it needs that have no value
    reason: str | None  # why there is no value: None when it has one
    formula_version: str
    warnings: tuple[str, ...] = ()


def to_dinars(value: Decimal, unit: str) -> Decimal:
    """An amount as printed, in the document's unit, converted to dinars."""
    return value * UNIT_FACTORS[unit]


def relative_change(now: float | None, before: float | None) -> float | None:
    """The change from the previous period, as a share of the previous value: from -2 to
    -1 is +50 % (an improvement), whatever the sign. None without both values or when the
    previous one is zero."""
    if now is None or before in (None, 0):
        return None
    return (now - before) / abs(before)


def with_net_income(values: dict[str, Decimal]) -> dict[str, Decimal]:
    """Some income statements print no net income line (interim statements): it is then
    profit after tax plus extraordinary items, as the check net_income_adds_up states."""
    if "net_income" in values or "profit_after_tax" not in values:
        return values
    extraordinary = values.get("extraordinary_items", Decimal(0))
    return {**values, "net_income": values["profit_after_tax"] + extraordinary}


def needed_fields(statement_type: StatementType, formula: str) -> set[str]:
    """The fields a formula needs, with the fields of the derived values it uses."""
    derived = {item.id: item.formula for item in statement_type.derived}
    needed, to_open = set(), list(formula_names(formula))
    while to_open:
        name = to_open.pop()
        if name in derived:
            to_open.extend(formula_names(derived[name]))
        else:
            needed.add(name)
    return needed


def divisor(formula: str) -> str | None:
    """The divisor of a formula that is a division, as a formula: "a / (b + c)" -> "b + c"."""
    tree = ast.parse(formula, mode="eval").body
    if isinstance(tree, ast.BinOp) and isinstance(tree.op, ast.Div):
        return ast.unparse(tree.right)
    return None


def formula_version(statement_type: StatementType, formula: str) -> str:
    """A short fingerprint of the formula and of the derived values it uses: it changes
    when one of them changes, so a stored ratio says which formula gave it."""
    derived = {item.id: item.formula for item in statement_type.derived}
    used = sorted(name for name in derived if name in formula_names(formula))
    text = " | ".join([formula, *(f"{name} = {derived[name]}" for name in used)])
    return hashlib.sha256(text.encode()).hexdigest()[:8]


def formula_values(
    statement_type: StatementType,
    values: dict[str, Decimal],
    unit: str | None,
    printed: dict[str, Decimal] | None = None,
) -> dict[str, float | None]:
    """The value each name of a formula takes: the figures in dinars, charges positive, the
    optional ones not found as zero, and the derived values. `printed`: every figure read,
    when `values` are only the accepted ones; it tells how the charges are printed."""
    in_dinars = {
        field: value if unit is None else to_dinars(value, unit)
        for field, value in with_net_income(values).items()
    }
    return statement_type.values_for_formulas(
        {field: float(value) for field, value in in_dinars.items()},
        {field: float(value) for field, value in (printed or {}).items()},
    )


def formula_terms(statement_type: StatementType, formula: str) -> list[tuple[str, str | None]]:
    """The names of a formula in the order they are written, each derived value followed by
    the names of its own formula: [(name, formula of the derived value or None)]."""
    derived = {item.id: item.formula for item in statement_type.derived}
    terms: dict[str, str | None] = {}

    def add(text: str) -> None:
        for name in re.findall(r"[a-z_]+", text):
            if name not in terms:
                terms[name] = derived.get(name)
                add(derived.get(name, ""))

    add(formula)
    return list(terms.items())


def calculate_ratios(
    statement_type: StatementType,
    values: dict[str, Decimal],
    unit: str | None,
    printed: dict[str, Decimal] | None = None,
) -> list[RatioResult]:
    """Every ratio of the statement type for one period, from its values as printed. When
    the unit is unknown, the ratios without a unit are still right; an amount is not."""
    known = formula_values(statement_type, values, unit, printed)
    results = []
    for ratio in statement_type.ratios:
        missing = tuple(
            sorted(
                name
                for name in needed_fields(statement_type, ratio.formula)
                if known.get(name) is None
            )
        )
        value = evaluate(ratio.formula, known)
        reason = None
        if unit is None and ratio.unit == "amount":
            value, reason = None, UNIT_UNKNOWN
        elif value is None:
            reason = f"missing: {', '.join(missing)}" if missing else DIVISION_BY_ZERO
        below = divisor(ratio.formula)
        negative = value is not None and below and (evaluate(below, known) or 0) < 0
        results.append(
            RatioResult(
                ratio.id,
                value,
                missing,
                reason,
                formula_version(statement_type, ratio.formula),
                (NEGATIVE_DIVISOR,) if negative else (),
            )
        )
    return results
