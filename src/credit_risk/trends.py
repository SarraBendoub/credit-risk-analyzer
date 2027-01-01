"""The ratios of a company over the years, from all its annual statements."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from credit_risk.report.content import OUT_OF_SCOPE


@dataclass(frozen=True)
class YearRatio:
    """A ratio of one period, read in one document."""

    ratio: str
    period_end: date
    value: float | None
    accepted: bool
    document_id: int
    document_period: date


def outside_trends(warnings: Iterable[str]) -> list[str]:
    """Why a document is left out of the trends: six months do not compare with a year, nor
    a group with one of its companies. Same rule as the report."""
    return [warning for warning in warnings if warning in OUT_OF_SCOPE]


def year_ends(periods: Iterable[date]) -> list[date]:
    """The periods that close a year on the same day as the latest one, the oldest first."""
    periods = set(periods)
    latest = max(periods, default=None)
    return sorted(
        period
        for period in periods
        if (period.month, period.day) == (latest.month, latest.day)
        # A year that closes at the end of February closes on the 28th or the 29th.
        or (period.month == latest.month == 2 and min(period.day, latest.day) >= 28)
    )


def best_by_year(found: Iterable[YearRatio]) -> dict[tuple[str, date], YearRatio]:
    """One value for each ratio and period. A year is printed in its own statements and in
    those of the next year: figures the analyst accepted come first, then the most recent
    document, which restates the year as it compares with the following one."""
    best: dict[tuple[str, date], YearRatio] = {}
    for item in found:
        if item.value is None:
            continue
        key = (item.ratio, item.period_end)
        known = best.get(key)
        if known is None or (item.accepted, item.document_period) > (
            known.accepted,
            known.document_period,
        ):
            best[key] = item
    return best
