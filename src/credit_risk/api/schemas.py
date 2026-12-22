"""Request and response formats of the API, validated by Pydantic.

Amounts are decimals, sent as strings in JSON so that no digit is lost; they are in
the document's unit, as printed in the PDF.
"""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field


class DocumentSummary(BaseModel):
    id: int
    status: str
    company: str | None
    period_end: date | None
    uploaded_at: datetime


class DocumentOut(BaseModel):
    id: int
    status: str
    company: str | None
    period_end: date | None
    page_count: int
    fiscal_year: int | None
    unit: str | None
    warnings: list[str]
    uploaded_at: datetime
    # Required fields with no value for the document's period: validation waits for them.
    missing_fields: list[str]


class FailedCheck(BaseModel):
    check: str
    description: str
    detail: dict


class ValueOut(BaseModel):
    id: int
    field: str
    label: str
    period_end: date
    column_type: str
    value: Decimal
    raw_text: str
    page_number: int
    # Where the amount is on its page: left, top, right, bottom in PDF points from the top
    # left corner; none when the table gave no position.
    box: list[float] | None
    source: str
    check_status: str
    failed_checks: list[FailedCheck]


class CorrectionIn(BaseModel):
    value: Decimal
    reason: str = Field(min_length=1)


class NewValueIn(BaseModel):
    """A value the pipeline did not find, typed by the analyst from the given page."""

    field: str
    period_end: date
    column_type: str = "real"
    value: Decimal
    page_number: int
    reason: str = Field(min_length=1)
