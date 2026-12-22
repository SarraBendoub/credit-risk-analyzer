import uuid
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from credit_risk.api.main import app
from credit_risk.config import settings
from credit_risk.db.models import Correction, Document, ExtractedValue, Job, Page
from credit_risk.db.session import SessionLocal
from credit_risk.pipeline.steps import run_checks

client = TestClient(app)


@pytest.fixture(autouse=True)
def temporary_storage(tmp_path, monkeypatch):
    """Save uploaded files in a temporary folder, not in the real storage."""
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path))


def make_pdf() -> bytes:
    """A tiny fake PDF with unique content, so each test uploads a new file."""
    return b"%PDF-1.7\n" + uuid.uuid4().bytes


def upload(content: bytes, name: str = "report.pdf"):
    return client.post("/documents", files={"file": (name, content)})


def test_upload_returns_a_queued_document():
    response = upload(make_pdf())
    assert response.status_code == 201
    assert response.json()["status"] == "queued"


def test_upload_creates_a_queued_job():
    document_id = upload(make_pdf()).json()["document_id"]
    with SessionLocal() as session:
        job = session.scalar(select(Job).where(Job.document_id == document_id))
    assert job.status == "queued"


def test_stored_path_uses_forward_slashes():
    document_id = upload(make_pdf()).json()["document_id"]
    with SessionLocal() as session:
        document = session.get(Document, document_id)
    assert "\\" not in document.file_path


def test_same_file_twice_is_refused():
    content = make_pdf()
    upload(content)
    assert upload(content).status_code == 409


def test_non_pdf_is_refused():
    assert upload(b"hello", name="notes.txt").status_code == 422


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


@pytest.fixture
def reviewed_document() -> int:
    """A processed document awaiting review, with its values checked."""
    with SessionLocal() as session:
        document = Document(
            file_path="report.pdf",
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
                Page(document_id=document.id, number=1, is_scanned=False, text="cover"),
                Page(document_id=document.id, number=2, is_scanned=False, text=text),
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
                source="rule",
            )
            for field, amount in PRINTED.items()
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


def values_of(document_id: int) -> dict[str, dict]:
    """The values of the document's period, real column, by field."""
    response = client.get(f"/documents/{document_id}/values")
    assert response.status_code == 200
    return {
        value["field"]: value
        for value in response.json()
        if (value["period_end"], value["column_type"]) == ("2023-12-31", "real")
    }


REVENUE = {
    "field": "revenue",
    "period_end": "2023-12-31",
    "value": "293152000",
    "page_number": 2,
    "reason": "Revenue row not read",
}


def test_a_document_shows_its_status_and_missing_fields(reviewed_document):
    document = client.get(f"/documents/{reviewed_document}").json()
    assert document["status"] == "awaiting_review"
    assert document["unit"] == "dinar"
    assert document["missing_fields"] == ["revenue"]


def test_an_unknown_document_is_not_found():
    assert client.get("/documents/0").status_code == 404
    assert client.get("/documents/0/values").status_code == 404


def test_values_show_why_they_are_flagged(reviewed_document):
    values = values_of(reviewed_document)
    wrong = values["total_equity_and_liabilities"]
    assert wrong["check_status"] == "failed"
    assert wrong["label"] == "Total des capitaux propres et des passifs"
    assert wrong["value"] == "874050701.000"
    assert wrong["failed_checks"] == [
        {
            "check": "balance_sheet_balances",
            "description": "Total assets equal total equity and liabilities",
            "detail": {"left": 874050799.0, "right": 874050701.0},
        }
    ]
    assert [c["check"] for c in values["total_assets"]["failed_checks"]] == [
        "balance_sheet_balances"
    ]
    assert values["net_income"]["check_status"] == "passed"  # found in its page
    assert values["net_income"]["failed_checks"] == []


def test_a_correction_is_kept_and_the_checks_run_again(reviewed_document):
    wrong = values_of(reviewed_document)["total_equity_and_liabilities"]
    response = client.patch(
        f"/values/{wrong['id']}", json={"value": "874050799", "reason": "Misread digit"}
    )
    assert response.status_code == 200
    corrected = response.json()
    assert (corrected["value"], corrected["source"]) == ("874050799.000", "analyst")
    assert (corrected["check_status"], corrected["failed_checks"]) == ("passed", [])
    assert values_of(reviewed_document)["total_assets"]["check_status"] == "passed"
    with SessionLocal() as session:
        correction = session.scalar(
            select(Correction).where(Correction.extracted_value_id == wrong["id"])
        )
    assert (correction.old_value, correction.new_value, correction.reason) == (
        Decimal("874050701"),
        Decimal("874050799"),
        "Misread digit",
    )


def test_a_correction_needs_a_reason(reviewed_document):
    value_id = values_of(reviewed_document)["net_income"]["id"]
    response = client.patch(f"/values/{value_id}", json={"value": "1", "reason": ""})
    assert response.status_code == 422


def test_a_missing_value_can_be_added_from_its_page(reviewed_document):
    response = client.post(f"/documents/{reviewed_document}/values", json=REVENUE)
    assert response.status_code == 201
    added = response.json()
    assert (added["source"], added["raw_text"], added["check_status"]) == (
        "analyst",
        "293152000",
        "unchecked",  # no check tests revenue, and the analyst is its source
    )
    assert client.get(f"/documents/{reviewed_document}").json()["missing_fields"] == []
    with SessionLocal() as session:
        correction = session.scalar(
            select(Correction).where(Correction.extracted_value_id == added["id"])
        )
    assert (correction.old_value, correction.reason) == (None, "Revenue row not read")


def test_an_added_value_must_be_new_known_and_on_a_page(reviewed_document):
    url = f"/documents/{reviewed_document}/values"
    assert client.post(url, json={**REVENUE, "field": "net_income"}).status_code == 409
    assert client.post(url, json={**REVENUE, "field": "turnover"}).status_code == 422
    assert client.post(url, json={**REVENUE, "page_number": 9}).status_code == 422


def test_validation_waits_for_the_required_fields(reviewed_document):
    url = f"/documents/{reviewed_document}/validate"
    refused = client.post(url)
    assert refused.status_code == 422
    assert "revenue" in refused.json()["detail"]

    client.post(f"/documents/{reviewed_document}/values", json=REVENUE)
    # The failed balance check does not block validation: the analyst has reviewed it.
    response = client.post(url)
    assert response.status_code == 200
    assert response.json()["status"] == "validated"


def test_validated_values_cannot_change(reviewed_document):
    client.post(f"/documents/{reviewed_document}/values", json=REVENUE)
    client.post(f"/documents/{reviewed_document}/validate")
    value_id = values_of(reviewed_document)["net_income"]["id"]
    response = client.patch(f"/values/{value_id}", json={"value": "1", "reason": "late"})
    assert response.status_code == 409
    assert client.post(f"/documents/{reviewed_document}/validate").status_code == 409


def test_a_document_still_processing_cannot_be_reviewed():
    document_id = upload(make_pdf()).json()["document_id"]
    assert client.post(f"/documents/{document_id}/validate").status_code == 409
    assert client.post(f"/documents/{document_id}/values", json=REVENUE).status_code == 409
