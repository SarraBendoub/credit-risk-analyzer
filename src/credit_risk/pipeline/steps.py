"""The pipeline steps, run in order by the worker for each document."""

from collections.abc import Callable
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.orm import Session

from credit_risk.db.models import Document, Page
from credit_risk.pipeline.pages import detect_page_types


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
    for number, scanned in enumerate(detect_page_types(document.file_path), start=1):
        session.add(Page(document_id=document.id, number=number, is_scanned=scanned))


Step = Callable[[Session, Document], None]

STEPS: list[tuple[str, Step]] = [
    ("check_file", check_file),
    ("detect_pages", detect_pages),
]
