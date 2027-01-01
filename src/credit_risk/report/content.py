"""What the report says, from the figures the analyst accepted only: key figures, ratios
and their change, factual alerts. Pure functions: no database, no LLM.

A ratio is calculated from accepted figures only. When one of its figures exists but is
not accepted, the ratio shows no value and is listed as not verified by the analyst; when
a figure is not in the document at all, the ratio is not calculable.

Alerts describe facts with no threshold invented for the analyst: negative equity, a net
loss, a ratio whose divisor is negative, and a ratio that changes strongly from one period
to the next. The report never recommends approving or rejecting a loan.

A ratio whose previous figures are in the document but not accepted is not compared, and the
report says so: without it, "no alert" would hide a change nobody looked at.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from credit_risk.pipeline.metadata import CONSOLIDATED, FINANCIAL_SECTOR, INTERIM
from credit_risk.pipeline.ratios import (
    NEGATIVE_DIVISOR,
    calculate_ratios,
    formula_terms,
    formula_values,
    needed_fields,
    relative_change,
    to_dinars,
    with_net_income,
)
from credit_risk.statement_types import StatementType, formula_names

# Decision 001: version 1 analyses annual statements of one company outside the financial
# sector. Other documents are read and shown with a warning, but get no report.
OUT_OF_SCOPE = (INTERIM, CONSOLIDATED, FINANCIAL_SECTOR)
# A ratio that moves by more than this share of its previous value is pointed out.
STRONG_CHANGE = 0.25
KEY_FIGURES = (
    "revenue",
    "operating_profit",
    "net_income",
    "total_assets",
    "total_equity",
    "current_assets_total",
    "current_liabilities_total",
    "cash",
)

VERIFIED = "verified"
NOT_VERIFIED = "not_verified"  # a figure it needs is in the document but not accepted
NOT_CALCULABLE = "not_calculable"  # a figure is not in the document, or division by zero

NEGATIVE_EQUITY = "negative_equity"
NET_LOSS = "net_loss"
STRONG_RISE = "strong_rise"
STRONG_FALL = "strong_fall"


class OutOfScope(ValueError):
    """The document is outside version 1: no report is made for it."""

    def __init__(self, warnings: list[str]) -> None:
        super().__init__(", ".join(warnings))
        self.warnings = warnings


@dataclass(frozen=True)
class FigureIn:
    """A figure of the document as the database holds it, in the document's unit."""

    value: Decimal
    raw_text: str
    page_number: int
    accepted: bool
    corrected: bool = False  # the analyst corrected its text in the table


@dataclass(frozen=True)
class KeyFigure:
    field: str
    value: Decimal  # in dinars
    previous: Decimal | None
    raw_text: str
    page_number: int
    corrected: bool = False  # one of its amounts was corrected by the analyst


@dataclass(frozen=True)
class Term:
    """One name of a ratio's formula with its amounts, in dinars when the unit is known."""

    name: str
    derived: bool  # calculated from other figures, such as financial debt
    value: float | None
    previous: float | None


@dataclass(frozen=True)
class RatioLine:
    id: str
    name: str
    family: str
    unit: str
    status: str
    value: float | None
    previous: float | None
    warnings: tuple[str, ...] = ()
    not_compared: bool = False  # its previous figures are printed but not accepted
    terms: tuple[Term, ...] = ()  # what the formula is made of, in its order
    better: str = "higher"  # or "lower": which way the position improves
    previous_warnings: tuple[str, ...] = ()

    @property
    def change(self) -> float | None:
        """The change from the previous period, as a share of the previous value."""
        return relative_change(self.value, self.previous)

    @property
    def improved(self) -> bool | None:
        """Whether the change is an improvement; None when it cannot be said: no change, a
        negative divisor, or a negative debt ratio (no net debt, or no profit to repay it)."""
        if not self.change or NEGATIVE_DIVISOR in (*self.warnings, *self.previous_warnings):
            return None
        if self.better == "lower":
            return None if min(self.value, self.previous) < 0 else self.change < 0
        return self.change > 0


@dataclass(frozen=True)
class Alert:
    code: str
    subject: str  # the ratio or figure it is about
    improved: bool | None = None  # for a change: better or worse than the year before


@dataclass(frozen=True)
class Report:
    company: str | None
    period_end: date
    previous_period: date | None
    unit: str | None
    warnings: tuple[str, ...]
    figures: list[KeyFigure]
    ratios: list[RatioLine]
    alerts: list[Alert] = field(default_factory=list)

    @property
    def not_compared(self) -> list[RatioLine]:
        """The ratios that could be compared if the previous figures were accepted."""
        return [ratio for ratio in self.ratios if ratio.not_compared]


def accepted_values(figures: dict[str, FigureIn]) -> dict[str, Decimal]:
    """The accepted figures, as printed. A net income line printed but not accepted is
    not replaced by profit after tax: it waits for the analyst."""
    values = {name: figure.value for name, figure in figures.items() if figure.accepted}
    if "net_income" in figures and "net_income" not in values:
        values.pop("profit_after_tax", None)
    return values


def waiting_figures(needed: set[str], figures: dict[str, FigureIn]) -> set[str]:
    """The figures a ratio needs that are in the document but not accepted."""
    if "net_income" in needed and "net_income" not in figures:
        needed = needed | {"profit_after_tax"}  # the fallback with_net_income uses
    return {name for name in needed if name in figures and not figures[name].accepted}


def ratio_lines(
    statement_type: StatementType,
    current: dict[str, FigureIn],
    previous: dict[str, FigureIn],
    unit: str | None,
) -> list[RatioLine]:
    # Every figure read says how the document prints its charges: the tax, not accepted, can
    # be the only one that shows that financial expenses of -45 million are a charge.
    printed = {name: figure.value for name, figure in current.items()}
    printed_before = {name: figure.value for name, figure in previous.items()}
    now = (statement_type, accepted_values(current), unit, printed)
    earlier_period = (statement_type, accepted_values(previous), unit, printed_before)
    calculated = calculate_ratios(*now)
    before = {r.id: r for r in calculate_ratios(*earlier_period)}
    possible = {
        r.id for r in calculate_ratios(statement_type, printed_before, unit) if r.value is not None
    }
    described = {ratio.id: ratio for ratio in statement_type.ratios}
    amounts = formula_values(*now)
    amounts_before = formula_values(*earlier_period)
    lines = []
    for result in calculated:
        about = described[result.id]
        needed = needed_fields(statement_type, about.formula)
        # A figure waiting for the analyst comes first: an optional one would otherwise
        # count as zero and give a value that was never checked.
        if waiting_figures(needed, current):
            status = NOT_VERIFIED
        elif result.value is not None:
            status = VERIFIED
        else:
            status = NOT_CALCULABLE
        # The same rule for the previous period: no value from figures still waiting.
        waiting_before = bool(waiting_figures(needed, previous))
        comparable = status == VERIFIED and not waiting_before
        earlier = before[result.id].value if comparable else None
        written = formula_names(about.formula)
        terms = tuple(
            Term(
                name,
                formula is not None,
                amounts.get(name),
                None if earlier is None else amounts_before.get(name),
            )
            for name, formula in formula_terms(statement_type, about.formula)
            if name in written
        )
        lines.append(
            RatioLine(
                result.id,
                about.name,
                about.family,
                about.unit,
                status,
                result.value + 0.0 if status == VERIFIED else None,  # + 0.0: no "-0"
                None if earlier is None else earlier + 0.0,
                result.warnings,
                status == VERIFIED and waiting_before and result.id in possible,
                terms if status == VERIFIED else (),
                about.better,
                before[result.id].warnings if comparable else (),
            )
        )
    return lines


def key_figures(
    current: dict[str, FigureIn], previous: dict[str, FigureIn], unit: str | None
) -> list[KeyFigure]:
    def in_dinars(values: dict[str, Decimal], name: str) -> Decimal | None:
        value = with_net_income(values).get(name)
        if value is None or unit is None:
            return value
        return to_dinars(value, unit)

    now, before = accepted_values(current), accepted_values(previous)
    figures = []
    for name in KEY_FIGURES:
        value = in_dinars(now, name)
        if value is None:
            continue
        source = current.get(name) or current["profit_after_tax"]  # net income fallback
        earlier = previous.get(name) if name in before else None
        figures.append(
            KeyFigure(
                name,
                value,
                in_dinars(before, name),
                source.raw_text,
                source.page_number,
                source.corrected or (earlier is not None and earlier.corrected),
            )
        )
    return figures


def alerts_of(figures: list[KeyFigure], ratios: list[RatioLine]) -> list[Alert]:
    found = {figure.field: figure.value for figure in figures}
    alerts = []
    if found.get("total_equity", 0) < 0:
        alerts.append(Alert(NEGATIVE_EQUITY, "total_equity"))
    if found.get("net_income", 0) < 0:
        alerts.append(Alert(NET_LOSS, "net_income"))
    for ratio in ratios:
        if NEGATIVE_DIVISOR in ratio.warnings and ratio.value:  # a zero has no sign
            alerts.append(Alert(NEGATIVE_DIVISOR, ratio.id))
        change = ratio.change
        if change is not None and abs(change) > STRONG_CHANGE:
            code = STRONG_RISE if change > 0 else STRONG_FALL
            alerts.append(Alert(code, ratio.id, ratio.improved))
    return alerts


def build_report(
    statement_type: StatementType,
    company: str | None,
    unit: str | None,
    warnings: list[str],
    figures: dict[date, dict[str, FigureIn]],
    period_end: date | None = None,
) -> Report:
    """The report of a document from its real figures by period. `period_end` is the
    document's period; the latest period with figures when it has none."""
    outside = [warning for warning in warnings if warning in OUT_OF_SCOPE]
    if outside:
        raise OutOfScope(outside)
    periods = sorted(figures, reverse=True)
    if not periods:
        raise ValueError("no real figure in this document")
    latest = period_end if period_end in figures else periods[0]
    earlier = [period for period in periods if period < latest]
    previous_period = earlier[0] if earlier else None
    current = figures[latest]
    previous = figures.get(previous_period, {}) if previous_period else {}
    lines = ratio_lines(statement_type, current, previous, unit)
    found = key_figures(current, previous, unit)
    return Report(
        company,
        latest,
        previous_period,
        unit,
        tuple(warnings),
        found,
        lines,
        alerts_of(found, lines),
    )
