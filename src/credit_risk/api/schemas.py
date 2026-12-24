"""Request and response formats of the API, validated by Pydantic.

Amounts are decimals, sent as strings in JSON so that no digit is lost; they are in
the document's unit, as printed in the PDF.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class DocumentSummary(BaseModel):
    id: int
    status: str
    company: str | None
    period_end: date | None
    uploaded_at: datetime
    # digital, scanned (read by OCR), mixed, or None while its pages are not read yet.
    kind: str | None


class Progress(BaseModel):
    """Where the processing of a document is: waiting in the queue, or at which step."""

    job_status: str
    # Jobs the worker takes before this one (it takes them in order, one at a time).
    waiting_before: int
    # The step running now, with its place among the pipeline's steps.
    step: str | None
    step_number: int
    step_count: int


class DocumentOut(BaseModel):
    id: int
    status: str
    company: str | None
    period_end: date | None
    page_count: int
    kind: str | None
    fiscal_year: int | None
    unit: str | None
    warnings: list[str]
    uploaded_at: datetime
    # Required fields with no value for the document's period: validation waits for them.
    missing_fields: list[str]
    # The latest processing job; None when the document was never queued.
    progress: Progress | None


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


class CellOut(BaseModel):
    text: str
    box: list[float] | None
    # The value read from this cell, when the cell gave one.
    value_id: int | None = None
    value: Decimal | None = None
    check_status: str | None = None
    # Why an amount of the table gave no value ("unknown label"...), from the pipeline.
    not_read: str | None = None


class StatementPage(BaseModel):
    """A page of a statement with its tables as extracted: every row and column, in the
    order of the document."""

    number: int
    statement: str
    name: str
    tables: list[list[list[CellOut]]]


class ColumnOut(BaseModel):
    """A column of amounts of a statement page: real, pro forma, adjustment or variation,
    and the date it describes."""

    type: str
    period_end: date | None


class PageSummary(BaseModel):
    number: int
    is_scanned: bool
    # What the page holds: a statement, the notes, or something else.
    kind: str | None
    name: str
    table_count: int
    # On statement pages: the columns of amounts found in the header, in order.
    columns: list[ColumnOut] = []


class PageContent(PageSummary):
    """A page as Docling read it, before any processing: its text (Markdown) and its
    tables, cell by cell."""

    text: str
    tables: list[list[list[CellOut]]]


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


class RatioInput(BaseModel):
    """A validated figure a ratio uses, with where it was read: to check it on the PDF."""

    field: str
    value: Decimal  # as printed, in the document's unit
    raw_text: str
    page_number: int | None
    label: str  # the field's name in the statement type


class RatioOut(BaseModel):
    """A ratio of one period, calculated at validation from the validated real figures.
    No value when a field it needs is missing (listed) or its divisor is zero. A percent
    is given as a share (0.125 for 12.5 %); an amount is in dinars."""

    id: int
    ratio: str
    name: str
    family: str
    unit: str
    meaning: str
    formula: str
    period_end: date
    value: Decimal | None
    missing: list[str]
    inputs: list[RatioInput]
    warnings: list[str]
    decision: str | None
    decision_reason: str | None
    formula_version: str


class DecisionIn(BaseModel):
    """The analyst accepts a ratio for the report, or refuses it with a reason."""

    decision: Literal["accepted", "refused"]
    reason: str | None = None
