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
    company_id: int | None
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


class CompanyDocument(BaseModel):
    id: int
    status: str
    period_end: date | None
    kind: str | None
    # Why its figures are not in the trends: interim, consolidated or financial sector.
    left_out: list[str]


class TrendPoint(BaseModel):
    """A ratio at the end of one year; no value when no document gives its figures."""

    period_end: date
    value: Decimal | None
    accepted: bool = False
    document_id: int | None = None


class Trend(BaseModel):
    ratio: str
    name: str
    family: str
    unit: str
    better: str
    points: list[TrendPoint]


class CompanyOut(BaseModel):
    id: int
    name: str
    documents: list[CompanyDocument]
    trends: list[Trend]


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
    accepted: bool = False


class CellOut(BaseModel):
    text: str
    box: list[float] | None
    # The text read from the PDF, when the analyst corrected the cell.
    printed: str | None = None
    # The amount printed in the cell, also when it gave no value: detail rows are written
    # the same way as the others.
    amount: Decimal | None = None
    # A name for a row printed without a label, such as the net amount below "Moins :
    # amortissements"; shown apart, as it is not in the PDF.
    added_label: str | None = None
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


class CellChoiceIn(BaseModel):
    """The table cell the analyst chooses as a figure of a period: its amount is read from
    the table, never typed."""

    field: str
    period_end: date
    page_number: int
    table: int  # index of the table on the page
    row: int
    column: int


class CellEdit(BaseModel):
    row: int = Field(ge=0)
    column: int = Field(ge=0)
    text: str = Field(max_length=300)


class TableEditIn(BaseModel):
    """The cells of a statement table the analyst corrects, with their new text."""

    cells: list[CellEdit] = Field(min_length=1)


class RatioInput(BaseModel):
    """A figure a ratio uses, with where it was read and whether the analyst accepted it."""

    value_id: int
    field: str
    label: str  # the field's name in the statement type
    value: Decimal  # as printed, in the document's unit
    raw_text: str
    page_number: int | None
    accepted: bool


class RatioTerm(BaseModel):
    """A name of a ratio's formula, in the words of the statement tables. A derived value,
    such as the financial debt, has its own formula and is on no line of the tables."""

    name: str
    formula: str | None
    label: str | None  # the line of the tables; None for a derived value
    statement: str | None  # the statement the line is in
    value: Decimal | None  # as used by the formula: in dinars, a charge is positive
    found: bool  # False for a line not in the document: an optional one counts as zero
    page_number: int | None


class RatioOut(BaseModel):
    """A ratio of one period, calculated on request from the current real figures. No
    value when a field it needs is missing (listed) or its divisor is zero. A percent is
    given as a share (0.125 for 12.5 %); an amount is in dinars."""

    ratio: str
    name: str
    family: str
    unit: str
    meaning: str
    formula: str
    terms: list[RatioTerm]
    period_end: date
    value: Decimal | None
    needs: list[str]  # every field it uses; an optional one not found counts as zero
    missing: list[str]
    warnings: list[str]
    inputs: list[RatioInput]
    better: str  # "higher" or "lower": which way the position improves
    accepted: bool  # every figure it uses is accepted by the analyst
    formula_version: str  # fingerprint of the formula and the derived values it uses


class SummaryOut(BaseModel):
    """A summary draft of the LLM: `text` is filled in by the code, None when every
    attempt was refused; `problems` are those of the last attempt."""

    text: str | None
    template: str
    problems: list[str]
    attempts: int
    seconds: float
    model: str


class ReportIn(BaseModel):
    language: Literal["en", "fr"] = "fr"
    summary: str | None = None
    summary_by: Literal["llm", "analyst"] = "analyst"
    model: str | None = None


class ReportOut(BaseModel):
    id: int
    document_id: int
    language: str
    summary_by: str
    created_at: datetime


class QuestionIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    language: Literal["en", "fr"] = "fr"
    notes_only: bool = False  # answer from the notes, without the figures and ratios


class AnswerIn(BaseModel):
    text: str = Field(max_length=10_000)


class PlaceOut(BaseModel):
    """The part of a notes page that holds the amounts of an answer, in PDF points from the
    top left: the table, where the titles of its columns end, the rows
    around the amounts, and the amounts."""

    area: tuple[float, float, float, float]
    titles: float
    rows: tuple[float, float]
    amounts: list[tuple[float, float, float, float]]
    lean: float  # degrees to turn the page by, counter-clockwise: the positions are on it


class AnswerOut(BaseModel):
    """The agent's answer. `checked` is False when there is no checked answer (no draft
    passed the checks, or the figure or the notes were not read): the text says why.
    `not_verified`: it uses a figure the analyst has not accepted. `notes_searchable`:
    False when the document has no indexed notes, so the answer cannot rely on them."""

    text: str
    checked: bool
    not_verified: bool
    notes_searchable: bool
    pages: list[int]
    seconds: float
    model: str
