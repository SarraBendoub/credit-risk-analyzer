"""Tests of the background worker: job claiming, step runs and resuming."""

import json
import uuid
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pypdfium2 as pdfium
import pytest
from sqlalchemy import delete, func, select, text

from credit_risk.db.models import (
    CheckResult,
    Company,
    Document,
    ExtractedValue,
    Job,
    NoteChunk,
    Page,
    StepRun,
)
from credit_risk.db.session import SessionLocal
from credit_risk.pipeline import digital, scanned, steps
from credit_risk.pipeline.llm_labels import LabelMapper
from credit_risk.pipeline.steps import STEPS
from credit_risk.worker import MAX_ATTEMPTS, claim_next_job, requeue_stuck_jobs, run_job


@pytest.fixture(autouse=True)
def empty_queue():
    """Start each test with no documents and no jobs in the test database."""
    with SessionLocal() as session:
        session.execute(delete(Document))
        session.execute(delete(Company))
        session.commit()


def use_pages(monkeypatch, pages: dict[int, digital.PageContent]) -> list[list[int]]:
    """Replace Docling and the PDF's text layer with the given pages: the text layer is
    their text, and Docling gives them as they are. Returns the page numbers Docling was
    asked to read, one list per call."""
    asked: list[list[int]] = []

    def text_layer(pdf_path):
        return [pages.get(number, digital.PageContent()).text for number in range(1, 21)]

    def read_pages(pdf_path, numbers):
        asked.append(list(numbers))
        return {number: pages[number] for number in numbers if number in pages}

    monkeypatch.setattr(digital, "text_layer", text_layer)
    monkeypatch.setattr(digital, "read_pages", read_pages)
    return asked


@pytest.fixture(autouse=True)
def fake_docling(monkeypatch):
    """Replace the Docling reader: its models are slow and are tested separately."""
    use_pages(monkeypatch, {1: digital.PageContent(text="Bilan", tables=[{"cells": []}])})


@pytest.fixture(autouse=True)
def fake_ocr(monkeypatch):
    """Replace the OCR reader: it is slow and is tested on real scans separately."""

    def read_scanned_pages(pdf_path, page_numbers, engine=None):
        return {number: digital.PageContent(text="Read by OCR") for number in page_numbers}

    monkeypatch.setattr(scanned, "read_scanned_pages", read_scanned_pages)


class FakeLLM:
    """Gives the answer set by the test (no field by default), like Ollama's chat."""

    answer: dict = {}

    def chat(self, **request):
        if isinstance(self.answer, Exception):
            raise self.answer
        return SimpleNamespace(message=SimpleNamespace(content=json.dumps(self.answer)))


@pytest.fixture(autouse=True)
def fake_llm(monkeypatch):
    """Replace the local LLM: tests run without Ollama and without a GPU."""
    llm = FakeLLM()
    monkeypatch.setattr(
        steps, "label_mapper", lambda statement_type: LabelMapper(statement_type, "fake", llm)
    )
    return llm


class FakeEmbedder:
    """Gives each text a vector of the embedding size, like Ollama's embed, or fails."""

    fails = False

    def embed(self, model, input):
        if self.fails:
            raise ConnectionError("Ollama is not running")
        return SimpleNamespace(embeddings=[[float(len(text) % 7)] * 1024 for text in input])


@pytest.fixture(autouse=True)
def fake_embedder(monkeypatch):
    """Replace the embedding model: tests run without Ollama."""
    embedder = FakeEmbedder()
    monkeypatch.setattr(steps, "embedder", lambda: embedder)
    return embedder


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
        assert page_one.raw_tables == []  # not a statement page: Docling does not read it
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


def test_a_row_the_database_refuses_marks_the_job_failed(monkeypatch):
    # The rows a step adds are written to the database after the step: a refused row must
    # still fail the job, not leave it "running" until it is declared stuck.
    def save_too_large_value(session, document):
        session.add(
            ExtractedValue(
                document_id=document.id,
                field="total_assets",
                period_end=date(2024, 12, 31),
                value=Decimal(10) ** 18,  # more digits than the column holds
                raw_text="1 000 000 000 000 000 000",
                page_number=1,
                source="rule",
            )
        )

    monkeypatch.setattr("credit_risk.worker.STEPS", [("save_values", save_too_large_value)])
    add_job("any.pdf")
    with SessionLocal() as session:
        job = claim_next_job(session)
        run_job(session, job)
        step = session.scalar(select(StepRun).where(StepRun.job_id == job.id))

        assert job.status == "failed"
        assert job.error.startswith("save_values:")
        assert session.get(Document, job.document_id).status == "failed"
        assert step.status == "failed"
        assert session.scalar(select(func.count(ExtractedValue.id))) == 0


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
    use_pages(
        monkeypatch,
        {
            1: digital.PageContent(text=COVER),
            2: digital.PageContent(text=ASSETS),
        },
    )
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


def test_docling_reads_the_statement_pages_only(tmp_path, monkeypatch):
    # The pages are classified from the text layer first: the cover keeps its text and
    # gets no table, the balance sheet is read by Docling with its tables.
    asked = use_pages(
        monkeypatch,
        {
            1: digital.PageContent(text=COVER, tables=[{"cells": []}]),
            2: digital.PageContent(text=ASSETS + "\n(read by Docling)", tables=[assets_table()]),
        },
    )
    add_job(make_pdf(tmp_path))
    with SessionLocal() as session:
        job = claim_next_job(session)
        run_job(session, job)
        pages = session.scalars(
            select(Page).where(Page.document_id == job.document_id).order_by(Page.number)
        ).all()
        assert asked == [[2]]
        assert (pages[0].text, pages[0].raw_tables) == (COVER, [])
        assert pages[1].text.endswith("(read by Docling)")
        assert pages[1].raw_tables == [assets_table()]


def test_values_and_unmatched_rows_are_saved(tmp_path, monkeypatch):
    use_pages(
        monkeypatch,
        {
            1: digital.PageContent(text=COVER),
            2: digital.PageContent(text=ASSETS, tables=[assets_table()]),
        },
    )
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
        stock = next(  # the database gives the values in any order
            v
            for v in values
            if v.field == "inventories" and v.period_end.isoformat() == "2025-06-30"
        )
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
                "section": "current_assets",
            }
        ]


def cell_box(row: int, column: int) -> list[float]:
    """A made-up position for a cell: one line per row, one band per column."""
    return [100.0 * column, 20.0 * row, 100.0 * column + 80, 20.0 * row + 10]


def run_assets_page(tmp_path, monkeypatch, rows: list[list[str]], text: str = ASSETS):
    """Run the pipeline on a cover page and an assets page holding `rows`."""
    cells = [
        {"row": r, "column": c, "text": text, "position": cell_box(r, c)}
        for r, row in enumerate(rows)
        for c, text in enumerate(row)
    ]
    table = {"rows": len(rows), "columns": len(rows[0]), "cells": cells}

    use_pages(
        monkeypatch,
        {
            1: digital.PageContent(text=COVER),
            2: digital.PageContent(text=text, tables=[table]),
        },
    )
    add_job(make_pdf(tmp_path))
    session = SessionLocal()
    job = claim_next_job(session)
    run_job(session, job)
    return session, job


ROWS_WITH_UNKNOWN_LABELS = [
    ["ACTIFS", "30/06/2025", "30/06/2024", "31/12/2024"],
    ["Total actifs immobilisés nets", "400", "350", "380"],
    ["Caisse", "5", "4", "3"],
    ["Total des actifs courants", "250", "240", "240"],
    ["Total des actifs", "650", "590", "620"],
]


def test_a_field_proposed_by_the_llm_is_saved_when_a_check_confirms_it(
    tmp_path, monkeypatch, fake_llm
):
    fake_llm.answer = {"1": "non_current_assets_total", "2": "cash"}
    session, job = run_assets_page(tmp_path, monkeypatch, ROWS_WITH_UNKNOWN_LABELS)
    with session:
        values = session.scalars(
            select(ExtractedValue).where(ExtractedValue.document_id == job.document_id)
        ).all()
        assets = session.scalar(
            select(Page).where(Page.document_id == job.document_id, Page.number == 2)
        )

        # Total assets = non-current + current assets: the check confirms the proposal.
        confirmed = {(v.value, v.source) for v in values if v.field == "non_current_assets_total"}
        assert confirmed == {(400, "llm"), (350, "llm"), (380, "llm")}
        # They keep the place of their cell, to be shown on the page.
        first = next(v for v in values if v.field == "non_current_assets_total" and v.value == 400)
        assert first.position == {"box": cell_box(1, 1)}
        # No check tests cash: the proposal is only a suggestion for the analyst.
        assert not any(v.field == "cash" for v in values)
        assert assets.unmatched_rows == [
            {
                "label": "Caisse",
                "amounts": ["5", "4", "3"],
                "reason": "unknown label",
                "suggested_field": "cash",
            }
        ]


def test_a_field_proposed_by_the_llm_is_not_saved_when_a_check_fails(
    tmp_path, monkeypatch, fake_llm
):
    fake_llm.answer = {"1": "none", "2": "non_current_assets_total"}  # "Caisse": wrong
    session, job = run_assets_page(tmp_path, monkeypatch, ROWS_WITH_UNKNOWN_LABELS)
    with session:
        fields = session.scalars(
            select(ExtractedValue.field).where(ExtractedValue.document_id == job.document_id)
        ).all()
        assert "non_current_assets_total" not in fields


def test_without_the_llm_the_rows_stay_unmatched_and_the_document_is_flagged(
    tmp_path, monkeypatch, fake_llm
):
    fake_llm.answer = ConnectionError("Ollama is not running")
    session, job = run_assets_page(tmp_path, monkeypatch, ROWS_WITH_UNKNOWN_LABELS)
    with session:
        document = session.get(Document, job.document_id)
        assets = session.scalar(
            select(Page).where(Page.document_id == job.document_id, Page.number == 2)
        )
        assert job.status == "done"
        assert "llm_unavailable" in document.warnings
        assert [row["label"] for row in assets.unmatched_rows] == [
            "Total actifs immobilisés nets",
            "Caisse",
        ]


ROWS_WITH_A_WRONG_TOTAL = [
    ["ACTIFS", "30/06/2025", "30/06/2024", "31/12/2024"],
    ["Total des actifs non courants", "400 000", "350 000", "380 000"],
    ["Liquidités et équivalents de liquidités", "50 000", "40 000", "45 000"],
    ["Total des actifs courants", "250 000", "240 000", "240 000"],
    ["Total des actifs", "650 000", "600 000", "620 000"],  # 2024: 350 + 240 is 590
]


def test_check_results_are_saved_and_failed_values_are_flagged(tmp_path, monkeypatch):
    # Pages are read as markdown, with each table cell between bars, like real pages.
    text = "BILAN\n(Exprimé en milliers de dinars)\n" + "\n".join(
        "| " + " | ".join(row) + " |" for row in ROWS_WITH_A_WRONG_TOTAL
    )
    session, job = run_assets_page(tmp_path, monkeypatch, ROWS_WITH_A_WRONG_TOTAL, text)
    with session:
        results = session.scalars(
            select(CheckResult).where(CheckResult.document_id == job.document_id)
        ).all()
        values = session.scalars(
            select(ExtractedValue).where(ExtractedValue.document_id == job.document_id)
        ).all()

        assert job.status == "done"
        adds_up = {
            r.period_end.isoformat(): r.passed for r in results if r.check == "assets_add_up"
        }
        assert adds_up == {"2025-06-30": True, "2024-06-30": False, "2024-12-31": True}
        failed = next(r for r in results if r.check == "assets_add_up" and not r.passed)
        assert failed.fields == [
            "current_assets_total",
            "non_current_assets_total",
            "total_assets",
        ]
        assert failed.detail == {"left": 600000.0, "right": 590000.0}
        assert all(r.passed for r in results if r.check != "assets_add_up")
        status = {(v.field, v.period_end.isoformat()): v.check_status for v in values}
        assert status[("total_assets", "2024-06-30")] == "failed"
        assert status[("current_assets_total", "2024-06-30")] == "failed"
        assert status[("total_assets", "2025-06-30")] == "passed"
        assert status[("cash", "2024-06-30")] == "passed"  # its number is on its page

        # Running the checks again replaces their results.
        steps.run_checks(session, session.get(Document, job.document_id))
        session.commit()
        count = session.scalar(
            select(func.count()).where(CheckResult.document_id == job.document_id)
        )
        assert count == len(results)


NOTES = """NOTES AUX ETATS FINANCIERS
X. ENGAGEMENTS HORS BILAN
La société a donné une hypothèque de premier rang sur son terrain industriel en garantie
d'un crédit à moyen terme accordé par la banque."""


def run_with_notes(tmp_path, monkeypatch):
    """A document whose second page is a notes page after the balance sheet."""
    use_pages(
        monkeypatch,
        {1: digital.PageContent(text=ASSETS, tables=[assets_table()]),
         2: digital.PageContent(text=NOTES)},
    )  # fmt: skip
    add_job(make_pdf(tmp_path))
    session = SessionLocal()
    job = claim_next_job(session)
    run_job(session, job)
    return session, job


def test_the_notes_are_split_and_saved_with_their_embedding(tmp_path, monkeypatch):
    session, job = run_with_notes(tmp_path, monkeypatch)
    try:
        assert job.status == "done"
        # The page title before the first heading is not a passage.
        [chunk] = session.scalars(
            select(NoteChunk).where(NoteChunk.document_id == job.document_id)
        ).all()
        assert (chunk.page_number, chunk.heading) == (2, "X. ENGAGEMENTS HORS BILAN")
        assert chunk.text.startswith("La société a donné une hypothèque")
        assert len(chunk.embedding) == 1024
        assert "notes_not_embedded" not in session.get(Document, job.document_id).warnings
    finally:
        session.close()


def test_without_the_embedding_model_the_notes_are_searched_by_words(
    tmp_path, monkeypatch, fake_embedder
):
    fake_embedder.fails = True
    session, job = run_with_notes(tmp_path, monkeypatch)
    try:
        assert job.status == "done"
        # The page title before the first heading is not a passage.
        [chunk] = session.scalars(
            select(NoteChunk).where(NoteChunk.document_id == job.document_id)
        ).all()
        assert chunk.embedding is None
        assert "notes_not_embedded" in session.get(Document, job.document_id).warnings
    finally:
        session.close()


WIDE_NOTE = "Note 10 : Emprunts\n" + "BH 46 654 353 3 772 876 42 860 081 4 096 588\n" * 2


def note_page() -> int:
    """A document whose only page holds a note with a wide table."""
    with SessionLocal() as session:
        document = Document(file_path="notes.pdf", file_hash=uuid.uuid4().hex)
        session.add(document)
        session.flush()
        session.add(
            Page(
                document_id=document.id,
                number=1,
                is_scanned=False,
                text=WIDE_NOTE,
                statement_type="notes",
            )
        )
        session.commit()
        return document.id


def tables_after_the_step(document_id: int) -> list | None:
    with SessionLocal() as session:
        steps.read_note_tables(session, session.get(Document, document_id))
        session.commit()
        return session.scalar(select(Page.raw_tables).where(Page.document_id == document_id))


def test_the_wide_tables_of_the_notes_are_saved(monkeypatch):
    found = [{"rows": 1, "columns": 1, "cells": []}]
    monkeypatch.setattr(digital, "read_note_tables", lambda path, pages: {n: found for n in pages})
    assert tables_after_the_step(note_page()) == found


def test_a_note_table_that_cannot_be_read_does_not_stop_the_document(monkeypatch):
    def fail(path, pages):
        raise RuntimeError("out of memory")

    monkeypatch.setattr(digital, "read_note_tables", fail)
    assert tables_after_the_step(note_page()) is None
