"""Tests of the live progress screen."""

from sqlalchemy import delete

from credit_risk.db.models import Document, Job, Page, StepRun
from credit_risk.db.session import SessionLocal
from credit_risk.pipeline.steps import STEPS
from credit_risk.watch import format_duration, format_extraction, format_job, progress_lines

STEP_NAMES = [name for name, _ in STEPS]


def test_format_duration():
    assert format_duration(None) == ""
    assert format_duration(0.42) == "0.4 s"
    assert format_duration(12.4) == "12 s"
    assert format_duration(72) == "1 min 12 s"


def test_steps_not_started_are_waiting_in_a_running_job():
    lines = format_job(1, 7, "running", 5, {STEP_NAMES[0]: ("running", 5)})
    assert lines[0] == "Job 1 · document 7 · running · 5.0 s"
    assert "running" in lines[1]
    assert all("waiting" in line for line in lines[2:])


def test_steps_missing_from_a_finished_job_did_not_run():
    lines = format_job(1, 7, "failed", 1, {STEP_NAMES[0]: ("failed", 1)})
    assert "failed" in lines[1]
    assert all("not run" in line for line in lines[2:])


def test_progress_lines_show_the_running_step():
    with SessionLocal() as session:
        session.execute(delete(Document))
        document = Document(file_path="report.pdf", file_hash="watch-test")
        session.add(document)
        session.flush()
        job = Job(document_id=document.id, status="running")
        session.add(job)
        session.flush()
        session.add(StepRun(job_id=job.id, step=STEP_NAMES[0], status="running"))
        session.add(Page(document_id=document.id, number=1, is_scanned=False, text="Bilan"))
        session.add(Page(document_id=document.id, number=2, is_scanned=False, raw_tables=[{}, {}]))
        session.add(Page(document_id=document.id, number=3, is_scanned=True))
        session.add(Job(document_id=document.id))  # a second job, still queued
        session.commit()

        lines = progress_lines(session)
        expected = f"Job {job.id} · document {document.id} · running"

    assert lines[0] == "Jobs waiting in the queue: 1"
    assert any(expected in line for line in lines)
    assert any("⏳" in line and STEP_NAMES[0] in line for line in lines)
    assert "  📄 3 pages (1 scanned) · 1 read · 2 tables on 1 pages" in lines


def test_format_extraction():
    assert format_extraction(0, 0, 0, 0, 0) == "  📄 pages not detected yet"
    assert format_extraction(36, 0, 36, 20, 45) == (
        "  📄 36 pages (0 scanned) · 36 read · 45 tables on 20 pages"
    )
