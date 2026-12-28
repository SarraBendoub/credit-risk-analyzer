"""The figures of a document as the screens, the report and the agent read them: the values
of the real columns, by period, and the fields each ratio uses."""

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from credit_risk.db.models import Document, ExtractedValue
from credit_risk.pipeline.metadata import REAL
from credit_risk.pipeline.ratios import needed_fields
from credit_risk.statement_types import StatementType


def real_figures(session: Session, document: Document) -> dict[date, dict[str, ExtractedValue]]:
    """The values of the document's real columns (not pro forma), by period and field."""
    figures: dict[date, dict[str, ExtractedValue]] = {}
    for value in session.scalars(
        select(ExtractedValue).where(
            ExtractedValue.document_id == document.id, ExtractedValue.column_type == REAL
        )
    ):
        figures.setdefault(value.period_end, {})[value.field] = value
    return figures


def ratio_fields(statement_type: StatementType, formula: str, found: dict) -> list[str]:
    """The fields a ratio uses for one period, with the net income fallback (profit after
    tax plus extraordinary items) when net income is not printed."""
    fields = sorted(needed_fields(statement_type, formula))
    if "net_income" in fields and "net_income" not in found:
        fields += ["profit_after_tax", "extraordinary_items"]
    return fields
