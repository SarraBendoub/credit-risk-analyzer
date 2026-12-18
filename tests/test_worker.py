"""Tests of the background worker: job claiming, step runs and resuming."""

import uuid
from datetime import timedelta

import pypdfium2 as pdfium
import pytest
from sqlalchemy import delete, func, select, text

from credit_risk.db.models import Company, Document, ExtractedValue, Job, Page, StepRun
from credit_risk.db.session import SessionLocal
from credit_risk.pipeline import digital, scanned
from credit_risk.pipeline.steps import STEPS
from credit_risk.worker import MAX_ATTEMPTS, claim_next_job, requeue_stuck_jobs, run_job


@pytest.fixture(autouse=True)
def empty_queue():
    """Start each test with no documents and no jobs in the test database."""
    with SessionLocal() as session:
        session.execute(delete(Document))
        session.execute(delete(Company))
        session.commit()


@pytest.fixture(autouse=True)
def fake_docling(monkeypatch):
    """Replace the Docling reader: its models are slow and are tested separately."""

    def read_pdf(pdf_path):
        return {1: digital.PageContent(text="Bilan", tables=[{"cells": []}])}

    monkeypatch.setattr(digital, "read_pdf", read_pdf)


@pytest.fixture(autouse=True)
def fake_ocr(monkeypatch):
    """Replace the OCR reader: it is slow and is tested on real scans separately."""

    def read_scanned_pages(pdf_path, page_numbers, engine=None):
        return {number: digital.PageContent(text="Read by OCR") for number in page_numbers}

    monkeypatch.setattr(scanned, "read_scanned_pages", read_scanned_pages)


def add_job(file_path: str) -> int:
    """Create a document and its queued job, and return the job id."""
    with SessionLocal() as session:
        document = Document(file_path=file_path, file_hash=uuid.uuid4().hex)
        session.add(document)
        session.flush()
        job = Job(document_id=document.id)
        session.add(job)
        session.commit()
        return job.id


def make_pdf(tmp_path) -> str:
    """Write a small two-page PDF and return its path."""
    path = tmp_path / "report.pdf"
    pdf = pdfium.PdfDocument.new()
    for _ in range(2):
        pdf.new_page(595, 842).close()
    pdf.save(path)
    pdf.close()
    return path.as_posix()


def test_no_queued_job_returns_none():
    with SessionLocal() as session:
        assert claim_next_job(session) is None


def test_claimed_job_is_running():
    job_id = add_job("missing.pdf")
    with SessionLocal() as session:
        job = claim_next_job(session)
        assert job.id == job_id
        assert job.status == "running"
        assert job.attempts == 1
        assert job.started_at is not None


def test_two_workers_never_take_the_same_job():
    first_id = add_job("first.pdf")
    second_id = add_job("second.pdf")
    with SessionLocal() as worker_a, SessionLocal() as worker_b:
        # Worker A locks the first job and has not finished claiming it yet.
        locked = worker_a.scalar(
            select(Job).where(Job.id == first_id).with_for_update(skip_locked=True)
        )
        assert locked is not None
        # Worker B must skip the locked job instead of waiting for it.
        worker_b.execute(text("SET lock_timeout = '2s'"))
        job = claim_next_job(worker_b)
        assert job.id == second_id
        worker_a.rollback()


def test_successful_job_records_its_steps(tmp_path):
    add_job(make_pdf(tmp_path))
    with SessionLocal() as session:
        job = claim_next_job(session)
        run_job(session, job)
        steps = session.scalars(
            select(StepRun).where(StepRun.job_id == job.id).order_by(StepRun.id)
        ).all()
        document = session.get(Document, job.document_id)
        pages = session.scalars(select(Page).where(Page.document_id == document.id)).all()

        assert job.status == "done"
        assert job.finished_at is not None
        assert document.status == "awaiting_review"
        assert [(step.step, step.status) for step in steps] == [(name, "done") for name, _ in STEPS]
        assert all(step.duration_seconds is not None for step in steps)
        assert sorted(page.number for page in pages) == [1, 2]
        page_one = next(page for page in pages if page.number == 1)
        assert page_one.text == "Bilan"
        assert page_one.raw_tables == [{"cells": []}]
        # The fake pages hold no statement, so both are "other" (detection is tested elsewhere).
        assert [page.statement_type for page in pages] == ["other", "other"]
        # "Bilan" is not a cover page: no company is invented.
        assert document.company_id is None
        assert "company_not_found" in document.warnings


def test_failed_step_marks_the_job_failed():
    add_job("does_not_exist.pdf")
    with SessionLocal() as session:
        job = claim_next_job(session)
        run_job(session, job)
        step = session.scalar(select(StepRun).where(StepRun.job_id == job.id))
        document = session.get(Document, job.document_id)

        assert job.status == "failed"
        assert job.error.startswith("check_file:")
        assert document.status == "failed"
        assert step.status == "failed"
        assert "File not found" in step.error


def test_restarted_job_skips_the_steps_already_done(tmp_path):
    # check_file finished before the crash: only the later steps must run again.
    job_id = add_job(make_pdf(tmp_path))
    with SessionLocal() as session:
        session.add(StepRun(job_id=job_id, step="check_file", status="done"))
        session.commit()

        job = claim_next_job(session)
        run_job(session, job)
        runs = session.scalars(select(StepRun.step).where(StepRun.job_id == job_id)).all()

        assert job.status == "done"
        assert sorted(runs) == sorted(name for name, _ in STEPS)


def make_running(job_id: int, started_ago: timedelta, attempts: int = 1) -> None:
    """Mark a job as running since some time ago, as a stopped worker would leave it."""
    with SessionLocal() as session:
        job = session.get(Job, job_id)
        job.status = "running"
        job.attempts = attempts
        job.started_at = func.now() - started_ago
        session.commit()


def test_stuck_job_goes_back_to_the_queue():
    job_id = add_job("report.pdf")
    make_running(job_id, started_ago=timedelta(hours=1))
    with SessionLocal() as session:
        assert requeue_stuck_jobs(session) == 1
        job = session.get(Job, job_id)
        assert job.status == "queued"
        assert session.get(Document, job.document_id).status == "queued"


def test_recent_running_job_is_left_alone():
    job_id = add_job("report.pdf")
    make_running(job_id, started_ago=timedelta(minutes=1))
    with SessionLocal() as session:
        assert requeue_stuck_jobs(session) == 0
        assert session.get(Job, job_id).status == "running"


def test_stuck_job_without_attempts_left_fails():
    job_id = add_job("report.pdf")
    make_running(job_id, started_ago=timedelta(hours=1), attempts=MAX_ATTEMPTS)
    with SessionLocal() as session:
        requeue_stuck_jobs(session)
        job = session.get(Job, job_id)
        assert job.status == "failed"
        assert job.error == f"Stopped after {MAX_ATTEMPTS} attempts"
        assert session.get(Document, job.document_id).status == "failed"


def test_scanned_pages_are_read_by_ocr_not_as_digital(tmp_path):
    job_id = add_job(make_pdf(tmp_path))
    with SessionLocal() as session:
        job = session.get(Job, job_id)
        session.add(StepRun(job_id=job_id, step="check_file", status="done"))
        session.add(StepRun(job_id=job_id, step="detect_pages", status="done"))
        session.add(Page(document_id=job.document_id, number=1, is_scanned=True))
        session.commit()

        job = claim_next_job(session)
        run_job(session, job)
        page = session.scalar(select(Page).where(Page.document_id == job.document_id))

        assert job.status == "done"
        assert page.text == "Read by OCR"


def test_a_step_is_visible_as_running_while_it_runs(tmp_path, monkeypatch):
    seen = []

    def look_from_another_connection(session, document):
        # What another program, such as the watch command, sees during the step.
        with SessionLocal() as other:
            seen.extend(other.scalars(select(StepRun.status).where(StepRun.step == "look")))

    monkeypatch.setattr("credit_risk.worker.STEPS", [("look", look_from_another_connection)])
    add_job(make_pdf(tmp_path))
    with SessionLocal() as session:
        job = claim_next_job(session)
        run_job(session, job)
        final = session.scalar(select(StepRun).where(StepRun.job_id == job.id))

    assert seen == ["running"]
    assert final.status == "done"
    assert final.duration_seconds is not None


def test_steps_left_running_by_a_stopped_worker_are_marked_interrupted(tmp_path):
    job_id = add_job(make_pdf(tmp_path))
    with SessionLocal() as session:
        session.add(StepRun(job_id=job_id, step="check_file", status="running"))
        session.commit()

        job = claim_next_job(session)
        run_job(session, job)
        statuses = session.scalars(
            select(StepRun.status).where(StepRun.job_id == job_id, StepRun.step == "check_file")
        ).all()

    assert sorted(statuses) == ["done", "interrupted"]


COVER = """ETATS FINANCIERS INTERMEDIAIRES
SOCIETE EXEMPLE
Siège social : Tunis
La société Exemple publie ses états financiers intermédiaires arrêtés au 30 juin 2025."""

ASSETS = """BILAN
(Exprimé en milliers de dinars)
ACTIFS Notes 30/06/2025 30/06/2024 31/12/2024
Immobilisations incorporelles 100 90 95
Immobilisations corporelles 200 180 190
Stocks 300 280 290
Liquidités et équivalents de liquidités 50 40 45
Total des actifs 650 590 620"""


def test_metadata_is_saved_on_the_document_and_its_pages(tmp_path, monkeypatch):
    def read_pdf(pdf_path):
        return {
            1: digital.PageContent(text=COVER),
            2: digital.PageContent(text=ASSETS),
        }

    monkeypatch.setattr(digital, "read_pdf", read_pdf)
    add_job(make_pdf(tmp_path))
    with SessionLocal() as session:
        job = claim_next_job(session)
        run_job(session, job)
        document = session.get(Document, job.document_id)
        assets = session.scalar(
            select(Page).where(Page.document_id == document.id, Page.number == 2)
        )

        assert job.status == "done"
        assert session.get(Company, document.company_id).name == "SOCIETE EXEMPLE"
        assert document.period_end.isoformat() == "2025-06-30"
        assert document.fiscal_year == 2025
        assert document.unit == "thousand_dinars"
        assert document.warnings == ["interim"]
        assert assets.statement_type == "balance_sheet_assets"
        assert assets.columns == [
            {"type": "real", "period_end": "2025-06-30"},
            {"type": "real", "period_end": "2024-06-30"},
            {"type": "real", "period_end": "2024-12-31"},
        ]


def assets_table() -> dict:
    rows = [
        ["ACTIFS", "Notes", "30/06/2025", "30/06/2024", "31/12/2024"],
        ["Immobilisations incorporelles", "1", "100", "90", "95"],
        ["Stocks", "", "300", "280", "290"],
        ["Amortissements cumulés", "", "(10)", "(9)", "(8)"],
        ["Total des actifs", "", "650", "590", "620"],
    ]
    cells = [
        {"row": r, "column": c, "text": text, "position": [10.0, 20.0, 30.0, 40.0]}
        for r, row in enumerate(rows)
        for c, text in enumerate(row)
    ]
    return {"rows": len(rows), "columns": 5, "cells": cells}


def test_values_and_unmatched_rows_are_saved(tmp_path, monkeypatch):
    def read_pdf(pdf_path):
        return {
            1: digital.PageContent(text=COVER),
            2: digital.PageContent(text=ASSETS, tables=[assets_table()]),
        }

    monkeypatch.setattr(digital, "read_pdf", read_pdf)
    add_job(make_pdf(tmp_path))
    with SessionLocal() as session:
        job = claim_next_job(session)
        run_job(session, job)
        values = session.scalars(
            select(ExtractedValue).where(ExtractedValue.document_id == job.document_id)
        ).all()
        assets = session.scalar(
            select(Page).where(Page.document_id == job.document_id, Page.number == 2)
        )

        assert job.status == "done"
        total = {(v.period_end.isoformat(), v.value) for v in values if v.field == "total_assets"}
        assert total == {("2025-06-30", 650), ("2024-06-30", 590), ("2024-12-31", 620)}
        stock = next(v for v in values if v.field == "inventories")
        assert (stock.raw_text, stock.page_number, stock.source, stock.column_type) == (
            "300",
            2,
            "rule",
            "real",
        )
        assert assets.unmatched_rows == [
            {
                "label": "Amortissements cumulés",
                "amounts": ["(10)", "(9)", "(8)"],
                "reason": "unknown label",
            }
        ]
