"""The pipeline steps, run in order by the worker for each document."""

from collections.abc import Callable
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from credit_risk.db.models import Company, Document, Page
from credit_risk.pipeline import digital, scanned
from credit_risk.pipeline.pages import detect_page_types
from credit_risk.pipeline.statements import classify_pages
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


Step = Callable[[Session, Document], None]

STEPS: list[tuple[str, Step]] = [
    ("check_file", check_file),
    ("detect_pages", detect_pages),
    ("read_digital_pages", read_digital_pages),
    ("read_scanned_pages", read_scanned_pages),
    ("detect_statements", detect_statements),
]
