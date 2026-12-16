"""The pipeline steps, run in order by the worker for each document."""

from collections.abc import Callable
from pathlib import Path

from sqlalchemy.orm import Session

from credit_risk.db.models import Document


def check_file(session: Session, document: Document) -> None:
    """Check that the stored file exists and starts like a PDF."""
    path = Path(document.file_path)
    if not path.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    with path.open("rb") as file:
        if file.read(4) != b"%PDF":
            raise ValueError(f"Not a PDF file: {path}")


Step = Callable[[Session, Document], None]

STEPS: list[tuple[str, Step]] = [
    ("check_file", check_file),
]
