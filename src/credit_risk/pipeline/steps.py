"""The pipeline steps, run in order by the worker for each document."""

from collections.abc import Callable
from datetime import date
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from credit_risk.db.models import Company, Document, ExtractedValue, Page
from credit_risk.pipeline import digital, scanned
from credit_risk.pipeline.metadata import Column, detect_metadata
from credit_risk.pipeline.pages import detect_page_types
from credit_risk.pipeline.statements import NOTES, OTHER, classify_pages
from credit_risk.pipeline.values import map_statements
from credit_risk.statement_types import get_statement_type

DEFAULT_STATEMENT_TYPE = "non_financial"


def check_file(session: Session, document: Document) -> None:
    """Check that the stored file exists and starts like a PDF."""
    path = Path(document.file_path)
    if not path.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    with path.open("rb") as file:
        if file.read(4) != b"%PDF":
            raise ValueError(f"Not a PDF file: {path}")


def detect_pages(session: Session, document: Document) -> None:
    """Save one page row per PDF page, saying whether the page is scanned."""
    # Remove the pages of an earlier attempt, so the step can safely run again.
    session.execute(delete(Page).where(Page.document_id == document.id))
    for number, is_scanned in enumerate(detect_page_types(document.file_path), start=1):
        session.add(Page(document_id=document.id, number=number, is_scanned=is_scanned))


def read_digital_pages(session: Session, document: Document) -> None:
    """Save the text and tables of the digital pages. Scanned pages are read by OCR later."""
    pages = session.scalars(
        select(Page).where(Page.document_id == document.id, Page.is_scanned.is_(False))
    ).all()
    if not pages:
        return
    content = digital.read_pdf(document.file_path)
    for page in pages:
        page_content = content.get(page.number, digital.PageContent())
        page.text = page_content.text
        page.raw_tables = page_content.tables


def read_scanned_pages(session: Session, document: Document) -> None:
    """Save the text and tables of the scanned pages, read with OCR."""
    pages = session.scalars(
        select(Page).where(Page.document_id == document.id, Page.is_scanned.is_(True))
    ).all()
    if not pages:
        return
    content = scanned.read_scanned_pages(document.file_path, [page.number for page in pages])
    for page in pages:
        page_content = content.get(page.number, digital.PageContent())
        page.text = page_content.text
        page.raw_tables = page_content.tables


def detect_statements(session: Session, document: Document) -> None:
    """Save what each page holds: a financial statement, the notes, or something else."""
    company = session.get(Company, document.company_id) if document.company_id else None
    statement_type = get_statement_type(
        company.statement_type if company else DEFAULT_STATEMENT_TYPE
    )
    pages = session.scalars(
        select(Page).where(Page.document_id == document.id).order_by(Page.number)
    ).all()
    kinds = classify_pages([page.text or "" for page in pages], statement_type)
    for page, kind in zip(pages, kinds, strict=True):
        page.statement_type = kind


def detect_document_metadata(session: Session, document: Document) -> None:
    """Save the company, period, unit and warnings of the document, and each page's columns."""
    pages = session.scalars(
        select(Page).where(Page.document_id == document.id).order_by(Page.number)
    ).all()
    metadata = detect_metadata(
        [page.text or "" for page in pages], [page.statement_type or "" for page in pages]
    )
    document.period_end = metadata.period_end
    document.fiscal_year = metadata.period_end.year if metadata.period_end else None
    document.unit = metadata.unit
    document.warnings = metadata.warnings
    for page in pages:
        columns = metadata.columns.get(page.number)
        page.columns = [column.as_json() for column in columns] if columns else None
    if document.company_id is None and metadata.company:
        document.company_id = company_named(session, metadata.company).id


def company_named(session: Session, name: str) -> Company:
    """The company with this name (any letter case), created if it is not known yet."""
    company = session.scalar(select(Company).where(func.lower(Company.name) == name.lower()))
    if company is None:
        company = Company(name=name)
        session.add(company)
        session.flush()  # to get its id
    return company


def map_values(session: Session, document: Document) -> None:
    """Save a value for each statement row whose label is a known field, in each column.

    Rows that give no value are kept on their page with the reason.
    """
    session.execute(delete(ExtractedValue).where(ExtractedValue.document_id == document.id))
    company = session.get(Company, document.company_id) if document.company_id else None
    statement_type = get_statement_type(
        company.statement_type if company else DEFAULT_STATEMENT_TYPE
    )
    pages = session.scalars(
        select(Page)
        .where(Page.document_id == document.id, Page.statement_type.not_in([OTHER, NOTES]))
        .order_by(Page.number)
    ).all()
    mapping = map_statements(
        [
            (page.number, page.statement_type, page.raw_tables or [], columns_of(page))
            for page in pages
        ],
        statement_type,
    )
    for value in mapping.values:
        session.add(
            ExtractedValue(
                document_id=document.id,
                field=value.field,
                period_end=value.column.period_end,
                column_type=value.column.type,
                value=value.value,
                raw_text=value.raw_text,
                page_number=value.page,
                position={"box": value.position} if value.position else None,
                source="rule",
            )
        )
    for page in pages:
        page.unmatched_rows = [
            row.as_json() for row in mapping.unmatched if row.page == page.number
        ]


def columns_of(page: Page) -> list[Column] | None:
    """The columns saved by the metadata step, back as Column objects."""
    if not page.columns:
        return None
    return [
        Column(item["type"], date.fromisoformat(item["period_end"]) if item["period_end"] else None)
        for item in page.columns
    ]


Step = Callable[[Session, Document], None]

STEPS: list[tuple[str, Step]] = [
    ("check_file", check_file),
    ("detect_pages", detect_pages),
    ("read_digital_pages", read_digital_pages),
    ("read_scanned_pages", read_scanned_pages),
    ("detect_statements", detect_statements),
    ("detect_metadata", detect_document_metadata),
    ("map_values", map_values),
]
