"""The monitoring page: what it counts, and that it opens without MLflow."""

import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from credit_risk import monitoring
from credit_risk.api.main import app
from credit_risk.db.models import Correction, Document, ExtractedValue, Job, StepRun
from credit_risk.db.session import SessionLocal
from credit_risk.ui import client as api_client
from credit_risk.ui.client import ApiClient
from credit_risk.ui.monitoring import duration, indicators

client = TestClient(app)
APP = str(Path(__file__).parents[1] / "src" / "credit_risk" / "ui" / "app.py")


@pytest.fixture(autouse=True)
def no_mlflow(monkeypatch):
    monkeypatch.setattr(monitoring.tracing, "start_tracing", lambda: False)


def processed(document_id: int, *steps, error: str | None = None) -> None:
    """A job of the document with its steps: (name, status, seconds)."""
    with SessionLocal() as session:
        job = Job(document_id=document_id, status="failed" if error else "done", error=error)
        session.add(job)
        session.flush()
        session.add_all(
            StepRun(job_id=job.id, step=step, status=status, duration_seconds=seconds)
            for step, status, seconds in steps
        )
        session.commit()


def metrics_of(document_id: int) -> dict:
    documents = client.get("/metrics").json()["documents"]
    return next(document for document in documents if document["id"] == document_id)


def test_a_document_is_measured_on_its_latest_processing(reviewed_document):
    processed(reviewed_document, ("read_digital_pages", "done", 500))
    processed(reviewed_document, ("read_digital_pages", "done", 40), ("run_checks", "done", 2))
    found = metrics_of(reviewed_document)
    assert (found["seconds"], found["pages"], found["scanned_pages"]) == (42, 2, 0)
    assert 0 < found["checks_failed"] < found["checks"]  # the balance sheet does not balance


def test_a_step_with_nothing_to_do_is_not_counted(reviewed_document):
    def runs() -> int:
        steps = client.get("/metrics").json()["steps"]
        return sum(step["runs"] for step in steps if step["step"] == "read_scanned_pages")

    processed(reviewed_document, ("read_scanned_pages", "done", 30))
    before = runs()
    processed(reviewed_document, ("read_scanned_pages", "done", 0.001))
    assert runs() == before


def test_a_figure_corrected_twice_counts_once(reviewed_document):
    with SessionLocal() as session:
        values = session.query(ExtractedValue).filter_by(document_id=reviewed_document).all()
        for value in values[:4]:
            value.accepted = True
        for amount in (1, 2):
            session.add(
                Correction(extracted_value_id=values[0].id, new_value=amount, reason="test")
            )
        session.commit()
    found = metrics_of(reviewed_document)
    assert (found["corrected"], found["accepted"]) == (1, 4)


def test_a_failed_document_says_why():
    with SessionLocal() as session:
        document = Document(file_path="x.pdf", file_hash=uuid.uuid4().hex, status="failed")
        session.add(document)
        session.commit()
        document_id = document.id
    processed(document_id, ("check_file", "failed", 0.1), error="check_file: not a PDF")
    found = metrics_of(document_id)
    assert (found["status"], found["error"]) == ("failed", "check_file: not a PDF")
    [step] = [s for s in client.get("/metrics").json()["steps"] if s["step"] == "check_file"]
    assert step["failed"] >= 1


def test_the_calls_of_the_llm_are_measured_by_kind(monkeypatch):
    def call(name: str, milliseconds: int, state: str = "OK"):
        tags = {"mlflow.traceName": name}
        return SimpleNamespace(
            info=SimpleNamespace(tags=tags, execution_duration=milliseconds, state=state)
        )

    class Traces(list):
        token = None

    calls = Traces([call("agent_answer", 20_000), call("agent_answer", 30_000, "ERROR")])
    fake = SimpleNamespace(
        get_experiment_by_name=lambda name: SimpleNamespace(experiment_id="1"),
        search_traces=lambda **asked: calls,
    )
    monkeypatch.setattr(monitoring.tracing, "start_tracing", lambda: True)
    monkeypatch.setattr(monitoring, "MlflowClient", lambda: fake)
    [answers] = monitoring.llm_metrics()
    assert (answers.call, answers.calls, answers.failed) == ("agent_answer", 2, 1)
    assert (answers.median_seconds, answers.longest_seconds) == (25, 30)


def test_a_failure_of_mlflow_does_not_close_the_page(monkeypatch):
    def broken():
        raise ConnectionError("gone")

    monkeypatch.setattr(monitoring.tracing, "start_tracing", lambda: True)
    monkeypatch.setattr(monitoring, "MlflowClient", broken)
    assert monitoring.llm_metrics() is None


def test_the_indicators_say_what_they_are_counted_on():
    document = {
        "status": "awaiting_review",
        "pages": 20,
        "seconds": 100.0,
        "checks": 50,
        "checks_failed": 1,
        "accepted": 0,
        "corrected": 0,
        "llm_problems": ["llm_unavailable"],
    }
    shown = indicators({"documents": [document]}, "fr")
    assert [value for _, value, _ in shown] == ["0,0 %", "5,0 s", "2,0 %", "–", "1"]
    assert shown[2][2] == "1 contrôles comptables sur 50"


@pytest.mark.parametrize(
    ("seconds", "shown"),
    [(None, "–"), (0.02, "< 0.1 s"), (1.25, "1.2 s"), (48, "48 s"), (372, "6 min 12 s")],
)
def test_a_duration_is_written_as_it_is_read(seconds, shown):
    assert duration(seconds, "en") == shown


def test_the_page_opens_and_goes_back_to_the_document(reviewed_document, monkeypatch):
    processed(reviewed_document, ("read_digital_pages", "done", 40))
    monkeypatch.setattr(api_client, "make_client", lambda: ApiClient(TestClient(app)))
    screen = AppTest.from_file(APP, default_timeout=30)
    screen.session_state["document_id"] = reviewed_document
    screen.run().button(key="monitoring").click().run()
    assert not screen.exception
    assert not screen.tabs
    assert any("MLflow does not answer" in info.value for info in screen.info)
    assert f"#{reviewed_document} Company not found" in set(screen.dataframe[-1].value["Document"])
    screen.button(key="monitoring").click().run()
    assert not screen.exception
    assert screen.tabs and screen.session_state["document_id"] == reviewed_document
