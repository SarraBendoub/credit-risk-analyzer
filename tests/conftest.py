"""Shared test setup: the tests use their own database, never the development one."""

import os
import uuid
from datetime import date
from decimal import Decimal

import pypdfium2 as pdfium
import pytest
from alembic import command
from alembic.config import Config

os.environ["CREDIT_RISK_DATABASE_URL"] = (
    "postgresql+psycopg://credit_risk:credit_risk@localhost:5433/credit_risk_test"
)


from credit_risk.db.models import Document, ExtractedValue, Page  # noqa: E402
from credit_risk.db.session import SessionLocal  # noqa: E402
from credit_risk.pipeline.steps import run_checks  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def database_tables():
    """Create the tables in the test database once, before all tests."""
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture
def statement_pdf(tmp_path) -> str:
    """The path of an empty two-page A4 PDF."""
    path = tmp_path / "statement.pdf"
    pdf = pdfium.PdfDocument.new()
    for _ in range(2):
        pdf.new_page(595, 842).close()
    pdf.save(path)
    pdf.close()
    return path.as_posix()


PERIOD = date(2023, 12, 31)
# Revenue is missing, and total equity and liabilities was misread: the balance sheet
# does not balance.
PRINTED = {
    "total_assets": "874 050 799",
    "total_equity_and_liabilities": "874 050 701",
    "total_equity": "512 300 000",
    "current_assets_total": "301 000 000",
    "current_liabilities_total": "250 000 000",
    "net_income": "12 500 000",
}
# A row the pipeline could not read: in the table, but it gave no value.
NOT_READ = ("Part des minoritaires", "2 118 195")


def amount_box(row: int) -> list[float]:
    """The position of the amount of a table row on page 2, in PDF points."""
    return [400.0, 100.0 + 20 * row, 480.0, 110.0 + 20 * row]


def statement_table() -> dict:
    """Page 2's table: one row per printed amount, labels in the first column."""
    rows = [*PRINTED.items(), NOT_READ]
    cells = []
    for row, (label, amount) in enumerate(rows):
        cells.append(
            {
                "row": row,
                "column": 0,
                "text": label,
                "position": [60.0, 100.0 + 20 * row, 300.0, 110.0 + 20 * row],
            }
        )
        cells.append({"row": row, "column": 1, "text": amount, "position": amount_box(row)})
    return {"rows": len(rows), "columns": 2, "cells": cells, "position": None}


@pytest.fixture
def reviewed_document(statement_pdf) -> int:
    """A processed document awaiting review, with its values checked."""
    with SessionLocal() as session:
        document = Document(
            file_path=statement_pdf,
            file_hash=uuid.uuid4().hex,
            status="awaiting_review",
            period_end=PERIOD,
            unit="dinar",
        )
        session.add(document)
        session.flush()
        text = "\n".join(f"| {field} | {amount} |" for field, amount in PRINTED.items())
        session.add_all(
            [
                Page(
                    document_id=document.id,
                    number=1,
                    is_scanned=False,
                    text="cover",
                    statement_type="other",
                ),
                Page(
                    document_id=document.id,
                    number=2,
                    is_scanned=False,
                    text=text,
                    statement_type="balance_sheet_equity_liabilities",
                    columns=[{"type": "real", "period_end": PERIOD.isoformat()}],
                    raw_tables=[statement_table()],
                    unmatched_rows=[
                        {"label": NOT_READ[0], "amounts": [NOT_READ[1]], "reason": "unknown label"}
                    ],
                ),
            ]
        )
        session.add_all(
            ExtractedValue(
                document_id=document.id,
                field=field,
                period_end=PERIOD,
                value=Decimal(amount.replace(" ", "")),
                raw_text=amount,
                page_number=2,
                position={"box": amount_box(row)},
                source="rule",
            )
            for row, (field, amount) in enumerate(PRINTED.items())
        )
        # Values of other columns: they neither count for the document's period nor lend it
        # their failed checks (last year's balance sheet does not balance).
        session.add_all(
            ExtractedValue(
                document_id=document.id,
                field=field,
                period_end=period_end,
                column_type=column_type,
                value=Decimal(amount),
                raw_text=amount,
                page_number=1,
                source="rule",
            )
            for field, period_end, column_type, amount in [
                ("revenue", date(2022, 12, 31), "real", "1"),
                ("revenue", PERIOD, "pro_forma", "1"),
                ("total_assets", date(2022, 12, 31), "real", "1"),
                ("total_equity_and_liabilities", date(2022, 12, 31), "real", "2"),
            ]
        )
        session.flush()
        run_checks(session, document)
        session.commit()
        return document.id
