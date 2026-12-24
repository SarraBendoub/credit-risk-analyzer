"""Automatic checks on the values of a document, before the analyst validates them.

Three kinds of checks:
- the accounting checks of the statement type (the balance sheet balances, totals add
  up, net income is the same in two statements...), for each column of the statements;
- each value's number appears in the text of its page: a stored number must be found in
  its source (decision 003), so a number assembled from pieces of two cells is caught;
- the unit: the size of one field (total assets) in dinars must be plausible.

A check gives an Outcome: the check, the column it was run on, the fields it tested,
whether it passed, and the details the analyst sees. A value is failed when a check on
it failed, passed when checks tested it and all passed, and unchecked otherwise: a
missing value elsewhere in a check means the check cannot be calculated.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from credit_risk.pipeline.metadata import UNIT_FACTORS
from credit_risk.statement_types import StatementType, evaluate, formula_names

NUMBER_IN_SOURCE = "number_in_source_text"
UNIT_PLAUSIBLE = "unit_plausible"

# A value typed by the analyst: they are its source, so it is not searched in the page.
ANALYST = "analyst"

PASSED = "passed"
FAILED = "failed"
UNCHECKED = "unchecked"


@dataclass(frozen=True)
class CheckedValue:
    """A value to check, with the text of the page it was read from."""

    field: str
    period_end: date | None
    column_type: str
    value: Decimal
    raw_text: str
    page_text: str
    source: str = "rule"


@dataclass(frozen=True)
class Outcome:
    check: str
    period_end: date | None
    column_type: str | None
    fields: tuple[str, ...]
    passed: bool
    detail: dict = field(default_factory=dict)


def column_key(value: CheckedValue) -> tuple[date | None, str]:
    return value.period_end, value.column_type


def accounting_checks(statement_type: StatementType, values: list[CheckedValue]) -> list[Outcome]:
    """The checks of the statement type that can be calculated, for each column."""
    columns: dict[tuple[date | None, str], dict[str, float]] = defaultdict(dict)
    for value in values:
        # map_values keeps one value per field and column.
        columns[column_key(value)][value.field] = float(value.value)
    outcomes = []
    for (period_end, column_type), found in columns.items():
        known = statement_type.values_for_formulas(found)
        for check in statement_type.checks:
            left, right = evaluate(check.left, known), evaluate(check.right, known)
            if left is None or right is None:
                continue
            names = formula_names(check.left) | formula_names(check.right)
            outcomes.append(
                Outcome(
                    check.id,
                    period_end,
                    column_type,
                    tuple(sorted(name for name in names if name in found)),
                    abs(left - right) <= check.tolerance,
                    {"left": round(left, 3), "right": round(right, 3)},
                )
            )
    return outcomes


def number_pattern(raw_text: str) -> re.Pattern[str]:
    """The digits of a number, with any separators between its groups, and no digit just
    before or after it, separator or not: "1 000" is not found inside "11 000",
    "1 000 000" or "49 1 000". This relies on page texts keeping table cells apart (Docling
    writes them between bars): two amounts separated by a single space would read as one
    longer number."""
    groups = re.findall(r"\d+", raw_text)
    # Two look-behinds: Python's must each have a fixed width.
    return re.compile(r"(?<!\d)(?<!\d[\s.,])" + r"[\s.,]*".join(groups) + r"(?![\s.,]?\d)")


def in_source_text(values: list[CheckedValue]) -> list[Outcome]:
    """Whether the number of each value appears in the text of its page."""
    return [
        Outcome(
            NUMBER_IN_SOURCE,
            value.period_end,
            value.column_type,
            (value.field,),
            bool(number_pattern(value.raw_text).search(value.page_text)),
            {"raw_text": value.raw_text},
        )
        for value in values
        # a dash read as zero has no digits
        if value.source != ANALYST and re.search(r"\d", value.raw_text)
    ]


def unit_plausible(
    statement_type: StatementType, values: list[CheckedValue], unit: str | None
) -> list[Outcome]:
    """Whether the size of the unit check's field, in dinars, is in its plausible range."""
    check = statement_type.unit_check
    if check is None or unit is None:
        return []  # an unknown unit is already a warning on the document
    outcomes = []
    for value in values:
        if value.field != check.field:
            continue
        dinars = float(value.value) * UNIT_FACTORS[unit]
        outcomes.append(
            Outcome(
                UNIT_PLAUSIBLE,
                value.period_end,
                value.column_type,
                (value.field,),
                check.min_dinars <= dinars <= check.max_dinars,
                {
                    "unit": unit,
                    "dinars": round(dinars),
                    "range": [check.min_dinars, check.max_dinars],
                },
            )
        )
    return outcomes


def run_checks(
    statement_type: StatementType, values: list[CheckedValue], unit: str | None
) -> list[Outcome]:
    return [
        *accounting_checks(statement_type, values),
        *in_source_text(values),
        *unit_plausible(statement_type, values, unit),
    ]


def value_status(value: CheckedValue, outcomes: list[Outcome]) -> str:
    """Failed when a check on this value failed; passed when checks tested it."""
    mine = [
        outcome
        for outcome in outcomes
        if value.field in outcome.fields
        and (outcome.period_end, outcome.column_type) == column_key(value)
    ]
    if any(not outcome.passed for outcome in mine):
        return FAILED
    return PASSED if mine else UNCHECKED
