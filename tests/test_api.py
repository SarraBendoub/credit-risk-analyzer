import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from credit_risk.api.main import app
from credit_risk.config import settings
from credit_risk.db.models import Document, Job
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
    upload(content)
    assert upload(content).status_code == 409


def test_non_pdf_is_refused():
    assert upload(b"hello", name="notes.txt").status_code == 422
