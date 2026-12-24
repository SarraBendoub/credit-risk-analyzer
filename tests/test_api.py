import uuid
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select

from credit_risk.api.main import app
from credit_risk.config import settings
from credit_risk.db.models import (
    CheckResult,
    Correction,
    Document,
    ExtractedValue,
    Job,
    Page,
    StepRun,
)
from credit_risk.db.session import SessionLocal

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
    first = upload(content).json()["document_id"]
    second = upload(content)
    assert second.status_code == 409
    assert second.json()["detail"]["document_id"] == first


def test_non_pdf_is_refused():
    assert upload(b"hello", name="notes.txt").status_code == 422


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
    assert document["page_count"] == 2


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


def test_ratios_are_calculated_at_validation_from_the_real_figures(reviewed_document):
    url = f"/documents/{reviewed_document}/ratios"
    assert client.get(url).json() == []  # none before validation
    client.post(f"/documents/{reviewed_document}/values", json=REVENUE)
    pro_forma = {**REVENUE, "field": "net_income", "column_type": "pro_forma", "value": "1"}
    assert client.post(f"/documents/{reviewed_document}/values", json=pro_forma).is_success
    client.post(f"/documents/{reviewed_document}/validate")

    ratios = client.get(url).json()
    # 13 ratios for each real period, the latest first; the pro forma column gives none.
    assert [r["period_end"] for r in ratios] == ["2023-12-31"] * 13 + ["2022-12-31"] * 13
    found = {r["ratio"]: r for r in ratios if r["period_end"] == "2023-12-31"}
    assert Decimal(found["return_on_equity"]["value"]) == round(Decimal(12500000 / 512300000), 6)
    assert found["return_on_equity"]["name"] == "Rentabilité des capitaux propres (ROE)"
    assert found["return_on_equity"]["unit"] == "percent"
    assert found["return_on_equity"]["formula"] == "net_income / total_equity"
    assert found["return_on_equity"]["missing"] == []
    assert len(found["return_on_equity"]["formula_version"]) == 8
    # Operating profit was not extracted: the ratios that need it say so.
    assert found["operating_margin"]["value"] is None
    assert found["operating_margin"]["missing"] == ["operating_profit"]
    # Each figure with where it was read, to check it on the PDF.
    assert found["return_on_equity"]["inputs"] == [
        {
            "field": "net_income",
            "value": "12500000.000",
            "raw_text": "12 500 000",
            "page_number": 2,
            "label": "Résultat net de l'exercice",
        },
        {
            "field": "total_equity",
            "value": "512300000.000",
            "raw_text": "512 300 000",
            "page_number": 2,
            "label": "Total des capitaux propres avant affectation",
        },
    ]
    assert found["return_on_equity"]["warnings"] == []
    assert found["return_on_equity"]["decision"] is None


def test_the_analyst_accepts_or_refuses_a_ratio_with_a_reason(reviewed_document):
    client.post(f"/documents/{reviewed_document}/values", json=REVENUE)
    ratios = client.get(f"/documents/{reviewed_document}/ratios").json()
    assert ratios == []
    client.post(f"/documents/{reviewed_document}/validate")
    ratio_id = client.get(f"/documents/{reviewed_document}/ratios").json()[0]["id"]
    url = f"/ratios/{ratio_id}/decision"

    assert client.post(url, json={"decision": "refused"}).status_code == 422  # no reason
    refused = client.post(url, json={"decision": "refused", "reason": "Interim figures"})
    assert refused.json()["decision"] == "refused"
    assert refused.json()["decision_reason"] == "Interim figures"
    accepted = client.post(url, json={"decision": "accepted"}).json()  # changed later
    assert (accepted["decision"], accepted["decision_reason"]) == ("accepted", None)
    assert client.post("/ratios/0/decision", json={"decision": "accepted"}).status_code == 404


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


def test_documents_are_listed_most_recent_first(reviewed_document):
    uploaded = upload(make_pdf()).json()["document_id"]
    listed = [document["id"] for document in client.get("/documents").json()]
    assert listed.index(uploaded) < listed.index(reviewed_document)


def test_a_page_is_shown_as_an_image_at_the_requested_scale(statement_pdf):
    with SessionLocal() as session:
        document = Document(file_path=statement_pdf, file_hash=uuid.uuid4().hex)
        session.add(document)
        session.commit()
        document_id = document.id

    response = client.get(f"/documents/{document_id}/pages/2/image", params={"scale": 1.5})
    assert response.headers["content-type"] == "image/png"
    assert Image.open(BytesIO(response.content)).size == (893, 1263)  # 595 x 842 points, rounded up
    assert client.get(f"/documents/{document_id}/pages/3/image").status_code == 404
    assert client.get(f"/documents/{document_id}/pages/1/image?scale=9").status_code == 422


def test_statement_tables_are_shown_as_extracted_with_their_values(reviewed_document):
    pages = client.get(f"/documents/{reviewed_document}/statements").json()
    assert [(page["number"], page["name"]) for page in pages] == [
        (2, "Balance sheet - equity and liabilities")
    ]
    [table] = pages[0]["tables"]
    rows = {row[0]["text"]: row for row in table}
    assert len(table) == 7  # every row, the one not read included
    wrong = values_of(reviewed_document)["total_equity_and_liabilities"]
    amount = rows["total_equity_and_liabilities"][1]
    assert (amount["text"], amount["value_id"], amount["check_status"]) == (
        "874 050 701",
        wrong["id"],
        "failed",
    )
    assert Decimal(amount["value"]) == Decimal(wrong["value"])  # the number read, for the screen
    assert rows["total_equity_and_liabilities"][0]["value_id"] is None  # the label
    not_read = rows["Part des minoritaires"][1]
    assert (not_read["text"], not_read["value_id"], not_read["not_read"]) == (
        "2 118 195",
        None,
        "unknown label",
    )
    assert amount["not_read"] is None


def test_documents_say_whether_they_are_digital_or_scanned(reviewed_document):
    with SessionLocal() as session:
        scan = Document(file_path="scan.pdf", file_hash=uuid.uuid4().hex)
        session.add(scan)
        session.flush()
        session.add_all(
            Page(document_id=scan.id, number=number, is_scanned=scanned)
            for number, scanned in [(1, True), (2, True)]
        )
        session.commit()
        scan_id = scan.id
    queued = upload(make_pdf()).json()["document_id"]  # pages not read yet

    kinds = {document["id"]: document["kind"] for document in client.get("/documents").json()}
    assert (kinds[reviewed_document], kinds[scan_id], kinds[queued]) == ("digital", "scanned", None)
    assert client.get(f"/documents/{scan_id}").json()["kind"] == "scanned"


def test_the_whole_pdf_is_given_back_as_uploaded(statement_pdf, tmp_path):
    with SessionLocal() as session:
        kept = Document(file_path=statement_pdf, file_hash=uuid.uuid4().hex)
        gone = Document(file_path=str(tmp_path / "removed.pdf"), file_hash=uuid.uuid4().hex)
        session.add_all([kept, gone])
        session.commit()
        kept_id, gone_id = kept.id, gone.id

    response = client.get(f"/documents/{kept_id}/file")
    assert response.headers["content-type"] == "application/pdf"
    assert response.content == Path(statement_pdf).read_bytes()
    assert client.get(f"/documents/{gone_id}/file").status_code == 404
    assert client.get("/documents/999999/file").status_code == 404


def test_each_page_is_listed_and_shown_as_docling_read_it(reviewed_document):
    pages = client.get(f"/documents/{reviewed_document}/pages").json()
    assert [(p["number"], p["name"], p["table_count"]) for p in pages] == [
        (1, "Other page", 0),
        (2, "Balance sheet - equity and liabilities", 1),
    ]
    assert [p["columns"] for p in pages] == [
        [],  # not a statement page
        [{"type": "real", "period_end": "2023-12-31"}],  # the fixture's period
    ]
    page = client.get(f"/documents/{reviewed_document}/pages/2").json()
    assert page["columns"] == pages[1]["columns"]
    assert page["text"].startswith("| total_assets | 874 050 799 |")
    first_amount = page["tables"][0][0][1]
    assert (first_amount["text"], first_amount["value_id"]) == ("874 050 799", None)
    assert client.get(f"/documents/{reviewed_document}/pages/9").status_code == 404


def test_a_deleted_document_goes_with_everything_read_from_it(reviewed_document):
    value_id = values_of(reviewed_document)["net_income"]["id"]
    client.patch(f"/values/{value_id}", json={"value": "1", "reason": "test"})

    assert client.delete(f"/documents/{reviewed_document}").status_code == 204
    assert client.get(f"/documents/{reviewed_document}").status_code == 404
    with SessionLocal() as session:
        for table in (Page, ExtractedValue, CheckResult):
            left = session.scalar(
                select(func.count()).where(table.document_id == reviewed_document)
            )
            assert left == 0, table.__name__
        assert (
            session.scalar(select(func.count()).where(Correction.extracted_value_id == value_id))
            == 0
        )


def test_deleting_removes_the_stored_copy_but_no_other_file(tmp_path):
    document_id = upload(make_pdf()).json()["document_id"]
    elsewhere = tmp_path / "elsewhere"  # not the storage folder (tmp_path in these tests)
    elsewhere.mkdir()
    original = elsewhere / "statement.pdf"
    original.write_bytes(make_pdf())
    with SessionLocal() as session:
        stored = Path(session.get(Document, document_id).file_path)
        outside = Document(file_path=original.as_posix(), file_hash=uuid.uuid4().hex)
        session.add(outside)
        session.commit()
        outside_id = outside.id
    assert stored.is_file()

    client.delete(f"/documents/{document_id}")
    client.delete(f"/documents/{outside_id}")
    assert not stored.exists()
    assert original.is_file()  # not the application's copy: left alone


def test_a_document_being_processed_cannot_be_deleted():
    document_id = upload(make_pdf()).json()["document_id"]
    with SessionLocal() as session:
        session.scalar(select(Job).where(Job.document_id == document_id)).status = "running"
        session.commit()
    assert client.delete(f"/documents/{document_id}").status_code == 409
    assert client.get(f"/documents/{document_id}").status_code == 200


def test_a_queued_document_says_how_many_wait_before_it():
    first = upload(make_pdf()).json()["document_id"]
    second = upload(make_pdf()).json()["document_id"]
    before_first = client.get(f"/documents/{first}").json()["progress"]
    before_second = client.get(f"/documents/{second}").json()["progress"]
    assert before_second["job_status"] == "queued"
    assert before_second["waiting_before"] == before_first["waiting_before"] + 1


def test_a_document_being_processed_says_which_step_runs():
    document_id = upload(make_pdf()).json()["document_id"]
    with SessionLocal() as session:
        job = session.scalar(select(Job).where(Job.document_id == document_id))
        job.status = "running"
        session.add(StepRun(job_id=job.id, step="check_file", status="done"))
        session.add(StepRun(job_id=job.id, step="read_scanned_pages", status="running"))
        session.commit()
    progress = client.get(f"/documents/{document_id}").json()["progress"]
    assert (progress["step"], progress["step_number"], progress["step_count"]) == (
        "read_scanned_pages",
        4,
        8,
    )
