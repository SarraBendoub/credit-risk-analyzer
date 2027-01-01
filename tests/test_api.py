import json
import uuid
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pypdfium2 as pdfium
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from PIL import Image
from sqlalchemy import func, select

from credit_risk.agent.graph import DocumentAgent
from credit_risk.api import main
from credit_risk.api.main import app
from credit_risk.config import settings
from credit_risk.db.models import (
    CheckResult,
    Company,
    Correction,
    Document,
    ExtractedValue,
    Job,
    Page,
    Report,
    StepRun,
)
from credit_risk.db.session import SessionLocal
from credit_risk.report.summary import SummaryWriter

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


def choose(document_id, row, column, field="total_equity_and_liabilities", **changes):
    """Choose a cell of page 2's table as a figure of 2023."""
    choice = {
        "field": field,
        "period_end": "2023-12-31",
        "page_number": 2,
        "table": 0,
        "row": row,
        "column": column,
        **changes,
    }
    return client.put(f"/documents/{document_id}/figures", json=choice)


def test_the_analyst_accepts_the_proposed_line(reviewed_document):
    value_id = values_of(reviewed_document)["net_income"]["id"]
    assert values_of(reviewed_document)["net_income"]["accepted"] is False
    response = client.post(f"/values/{value_id}/accept")
    assert response.status_code == 200
    assert response.json()["accepted"] is True
    assert client.post("/values/0/accept").status_code == 404


def test_another_line_is_read_from_the_table_and_the_checks_run_again(reviewed_document):
    wrong = values_of(reviewed_document)["total_equity_and_liabilities"]
    response = choose(reviewed_document, row=0, column=1)  # the cell "874 050 799"
    assert response.status_code == 200
    chosen = response.json()
    assert chosen["id"] == wrong["id"]  # the figure now comes from the chosen line
    assert (chosen["value"], chosen["raw_text"], chosen["source"]) == (
        "874050799.000",
        "874 050 799",
        "analyst",
    )
    assert chosen["accepted"] is True
    assert chosen["box"] == [400.0, 100.0, 480.0, 110.0]  # where the cell is on the page
    assert values_of(reviewed_document)["total_assets"]["check_status"] == "passed"
    with SessionLocal() as session:
        correction = session.scalar(
            select(Correction).where(Correction.extracted_value_id == wrong["id"])
        )
    assert (correction.old_value, correction.new_value, correction.reason) == (
        Decimal("874050701"),
        Decimal("874050799"),
        "line chosen by the analyst",
    )


def test_a_missing_figure_is_taken_from_a_line_of_the_table(reviewed_document):
    # Revenue was not found: the analyst picks its line (here the row not read).
    response = choose(reviewed_document, row=6, column=1, field="revenue")
    assert response.status_code == 200
    assert response.json()["value"] == "2118195.000"
    assert client.get(f"/documents/{reviewed_document}").json()["missing_fields"] == []


def test_only_a_cell_holding_an_amount_can_be_chosen(reviewed_document):
    assert choose(reviewed_document, row=0, column=0).status_code == 422  # a label
    assert choose(reviewed_document, row=0, column=1, field="turnover").status_code == 422
    assert choose(reviewed_document, row=0, column=1, table=3).status_code == 422
    assert choose(reviewed_document, row=0, column=1, page_number=9).status_code == 422


def test_ratios_are_calculated_from_the_current_real_figures(reviewed_document):
    url = f"/documents/{reviewed_document}/ratios"
    choose(reviewed_document, row=6, column=1, field="revenue")
    client.post(f"/values/{values_of(reviewed_document)['net_income']['id']}/accept")
    ratios = client.get(url).json()
    # 13 ratios for each real period, the latest first; the pro forma column gives none.
    assert [r["period_end"] for r in ratios] == ["2023-12-31"] * 13 + ["2022-12-31"] * 13
    found = {r["ratio"]: r for r in ratios if r["period_end"] == "2023-12-31"}
    roe = found["return_on_equity"]
    assert Decimal(roe["value"]) == round(Decimal(12500000 / 512300000), 6)
    assert roe["name"] == "Rentabilité des capitaux propres (ROE)"
    assert (roe["unit"], roe["formula"]) == ("percent", "net_income / total_equity")
    assert (roe["missing"], roe["warnings"]) == ([], [])
    assert len(roe["formula_version"]) == 8
    # Each figure with where it was read, and whether the analyst accepted it.
    assert [
        (f["field"], f["raw_text"], f["page_number"], f["accepted"]) for f in roe["inputs"]
    ] == [("net_income", "12 500 000", 2, True), ("total_equity", "512 300 000", 2, False)]
    assert roe["inputs"][1]["label"] == "Total des capitaux propres avant affectation"
    assert roe["accepted"] is False  # one figure still to accept
    # Operating profit was not extracted: the ratios that need it say so.
    assert found["operating_margin"]["value"] is None
    assert found["operating_margin"]["missing"] == ["operating_profit"]


def test_a_document_still_processing_cannot_be_reviewed():
    document_id = upload(make_pdf()).json()["document_id"]
    assert choose(document_id, row=0, column=1).status_code == 409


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
    value_id = choose(reviewed_document, row=0, column=1).json()["id"]  # a correction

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
        10,  # steps in all, the last one indexes the notes
    )


# --- Report ------------------------------------------------------------------------------


class FakeLLM:
    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)

    def chat(self, model, messages, options, think):
        return SimpleNamespace(message=SimpleNamespace(content=self.answers.pop(0)))


def accept(document_id: int, *fields: str) -> None:
    found = values_of(document_id)
    for field in fields:
        assert client.post(f"/values/{found[field]['id']}/accept").status_code == 200


def test_no_report_before_a_figure_is_accepted(reviewed_document):
    response = client.post(f"/documents/{reviewed_document}/summary")
    assert response.status_code == 422
    assert response.json()["detail"] == "No figure is accepted yet: accept figures first."


def test_the_report_uses_the_accepted_figures_and_is_kept(reviewed_document, monkeypatch):
    accept(reviewed_document, "current_assets_total", "current_liabilities_total")
    llm = FakeLLM("La liquidité générale est de {current_ratio}.")
    monkeypatch.setattr(main, "summary_writer", lambda: SummaryWriter("fake-model", llm))
    draft = client.post(f"/documents/{reviewed_document}/summary").json()
    # 301 000 000 / 250 000 000, put in by the code.
    assert draft["text"] == "La liquidité générale est de 1,20x."
    assert (draft["problems"], draft["attempts"], draft["model"]) == ([], 1, "fake-model")

    body = {"language": "fr", "summary": draft["text"], "summary_by": "llm", "model": "fake"}
    created = client.post(f"/documents/{reviewed_document}/reports", json=body)
    assert created.status_code == 201
    listed = client.get(f"/documents/{reviewed_document}/reports").json()
    assert [r["id"] for r in listed] == [created.json()["id"]]
    content = client.get(f"/reports/{created.json()['id']}/file").content
    pdf = pdfium.PdfDocument(content)
    text = "".join(page.get_textpage().get_text_range() for page in pdf)
    pdf.close()
    assert "La liquidité générale est de 1,20x." in text
    # The equity is printed but not accepted: its ratios are not verified, not shown.
    assert "Non vérifiés par l'analyste" in text and "Autonomie financière" in text
    with SessionLocal() as session:
        report = session.get(Report, created.json()["id"])
        assert (report.summary_by, report.model) == ("llm", "fake")
        stored = Path(report.file_path)
    assert stored.parent == Path(settings.storage_dir) / "reports"

    client.delete(f"/documents/{reviewed_document}")
    assert not stored.exists()  # deleted with its document


def test_a_document_out_of_scope_gets_no_report(reviewed_document):
    accept(reviewed_document, "total_equity")
    with SessionLocal() as session:
        session.get(Document, reviewed_document).warnings = ["interim"]
        session.commit()
    response = client.post(f"/documents/{reviewed_document}/reports", json={})
    assert response.status_code == 422
    assert response.json()["detail"].startswith("Out of the scope of version 1 (interim)")


def scripted_agent(monkeypatch, llm) -> None:
    monkeypatch.setattr(
        main,
        "question_agent",
        lambda session, document_id: DocumentAgent(session, document_id, llm, lambda q: None),
    )


class ScriptedLLM:
    def __init__(self, *replies):
        self.replies = list(replies)

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def test_a_question_gets_a_checked_answer_with_its_pages(reviewed_document, monkeypatch):
    call = {"name": "get_values", "args": {"fields": ["total_assets"]}, "id": "1"}
    text = "Le total du bilan est de 874 050 799 dinars (page 2)."
    scripted_agent(monkeypatch, ScriptedLLM(AIMessage("", tool_calls=[call]), AIMessage(text)))
    body = {"question": "Quel est le total du bilan ?"}
    answer = client.post(f"/documents/{reviewed_document}/questions", json=body).json()
    assert (answer["text"], answer["pages"], answer["checked"]) == (text, [2], True)
    assert answer["not_verified"] and not answer["notes_searchable"]


def test_a_question_without_the_llm_says_so(reviewed_document, monkeypatch):
    scripted_agent(monkeypatch, ScriptedLLM(ConnectionError("refused")))
    body = {"question": "Quel est le total du bilan ?"}
    response = client.post(f"/documents/{reviewed_document}/questions", json=body)
    assert response.status_code == 503
    assert "Ollama" in response.json()["detail"]


def test_the_steps_of_the_agent_are_told_before_its_answer(reviewed_document, monkeypatch):
    call = {"name": "get_values", "args": {"fields": ["total_assets"]}, "id": "1"}
    wrong = AIMessage("Le total du bilan est de 900 000 000 dinars (page 2).")
    text = "Le total du bilan est de 874 050 799 dinars (page 2)."
    scripted_agent(
        monkeypatch, ScriptedLLM(AIMessage("", tool_calls=[call]), wrong, AIMessage(text))
    )
    url = f"/documents/{reviewed_document}/questions/followed"
    response = client.post(url, json={"question": "Quel est le total du bilan ?"})
    *steps, last = [json.loads(line) for line in response.text.splitlines()]
    assert [line["step"] for line in steps] == ["choosing", "get_values", "writing", "again"]
    assert (last["answer"]["text"], last["answer"]["pages"]) == (text, [2])


@pytest.mark.parametrize(
    ("failure", "told"), [(ConnectionError("refused"), "Ollama"), (KeyError("bug"), "API's log")]
)
def test_a_followed_question_always_ends(reviewed_document, monkeypatch, failure, told):
    scripted_agent(monkeypatch, ScriptedLLM(failure))
    url = f"/documents/{reviewed_document}/questions/followed"
    response = client.post(url, json={"question": "Quel est le total du bilan ?"})
    assert told in json.loads(response.text.splitlines()[-1])["error"]


def test_a_document_still_processing_gets_no_answer():
    document_id = upload(make_pdf()).json()["document_id"]
    body = {"question": "Quel est le total du bilan ?"}
    assert client.post(f"/documents/{document_id}/questions", json=body).status_code == 409
    followed = f"/documents/{document_id}/questions/followed"
    assert client.post(followed, json=body).status_code == 409


def test_an_empty_question_is_refused(reviewed_document):
    url = f"/documents/{reviewed_document}/questions"
    assert client.post(url, json={"question": ""}).status_code == 422


def test_a_formula_is_explained_with_the_lines_of_the_tables():
    from types import SimpleNamespace

    from credit_risk.api.main import ratio_terms
    from credit_risk.pipeline.ratios import formula_values
    from credit_risk.statement_types import get_statement_type

    statement_type = get_statement_type("non_financial")
    values = {
        "long_term_borrowings": Decimal(476),
        "other_non_current_financial_liabilities": Decimal(9726),
        "total_equity": Decimal(102992),
    }
    found = {name: SimpleNamespace(page_number=3) for name in values}
    known = formula_values(statement_type, values, "thousand_dinars")
    terms = ratio_terms(statement_type, "financial_debt / total_equity", known, found)
    debt, borrowings, others, overdrafts, current, equity = terms
    assert (debt.label, debt.value, debt.found) == (None, Decimal(10202000), True)
    assert debt.formula.startswith("long_term_borrowings + ")
    assert (borrowings.label, borrowings.value) == ("Emprunts", Decimal(476000))
    # The same wording is in two sections: the section tells them apart.
    assert others.label == "Autres passifs financiers (passifs non courants)"
    assert current.label == "Autres passifs financiers (passifs courants)"
    assert (overdrafts.value, overdrafts.found, overdrafts.page_number) == (0, False, None)
    assert (equity.statement, equity.page_number) == ("balance_sheet_equity_liabilities", 3)


def test_the_amounts_of_an_answer_are_found_on_a_notes_page(reviewed_document, tmp_path):
    table = {
        "rows": 2,
        "columns": 2,
        "cells": [
            {"row": 0, "column": 1, "text": "2023", "position": [200, 100, 260, 110]},
            {"row": 1, "column": 0, "text": "BH", "position": [50, 120, 90, 130]},
            {"row": 1, "column": 1, "text": "4 096 588", "position": [200, 120, 260, 130]},
        ],
    }
    with SessionLocal() as session:
        session.add(
            Page(
                document_id=reviewed_document,
                number=7,
                is_scanned=True,
                statement_type="notes",
                text="BH 4 096 588",
                raw_tables=[table],
            )
        )
        session.commit()

    with pdfium.PdfDocument.new() as pdf:
        for _ in range(7):
            pdf.new_page(595, 842)
        pdf.save(tmp_path / "seven_pages.pdf")
    with SessionLocal() as session:
        session.get(Document, reviewed_document).file_path = str(tmp_path / "seven_pages.pdf")
        session.commit()

    def place(number: int, text: str):
        return client.post(
            f"/documents/{reviewed_document}/pages/{number}/place", json={"text": text}
        )

    found = place(7, "Il reste 4 096 588 DT (page 7).").json()
    assert found["amounts"] == [[200, 120, 260, 130]] and found["titles"] == 110
    assert place(7, "Il reste 1 234 567 DT (page 7).").json() is None
    assert place(2, "Il reste 874 050 799 DT (page 2).").json() is None  # a statement page
    assert place(99, "4 096 588").status_code == 404


def company_with(*statements) -> tuple[int, list[int]]:
    """A company with documents: (year, warnings, accepted, {year: (assets, equity)})."""
    with SessionLocal() as session:
        company = Company(name=uuid.uuid4().hex)
        session.add(company)
        session.flush()
        documents = []
        for year, warnings, accepted, amounts in statements:
            document = Document(
                file_path="none.pdf",
                file_hash=uuid.uuid4().hex,
                status="awaiting_review",
                company_id=company.id,
                period_end=date(year, 12, 31),
                unit="dinar",
                warnings=warnings,
            )
            session.add(document)
            session.flush()
            documents.append(document.id)
            session.add_all(
                ExtractedValue(
                    document_id=document.id,
                    field=field,
                    period_end=date(printed, 12, 31),
                    value=Decimal(amount),
                    raw_text=str(amount),
                    page_number=1,
                    source="rule",
                    accepted=accepted,
                )
                for printed, pair in amounts.items()
                for field, amount in zip(
                    ("total_equity_and_liabilities", "total_equity"), pair, strict=True
                )
            )
        session.commit()
        return company.id, documents


def equity_ratios(company_id: int) -> list[tuple]:
    company = client.get(f"/companies/{company_id}").json()
    [trend] = [trend for trend in company["trends"] if trend["ratio"] == "equity_ratio"]
    return [
        (point["period_end"][:4], point["value"] and float(point["value"]), point["document_id"])
        for point in trend["points"]
    ]


def test_the_ratios_of_a_company_follow_its_years_over_its_documents():
    company_id, [old, new] = company_with(
        (2021, [], False, {2020: (100, 20), 2021: (100, 30)}),
        (2022, [], False, {2021: (100, 35), 2022: (100, 40)}),
    )
    # 2021 is printed in both: the latest document restates it.
    assert equity_ratios(company_id) == [
        ("2020", 0.2, old),
        ("2021", 0.35, new),
        ("2022", 0.4, new),
    ]


def test_the_figures_accepted_come_before_a_later_document():
    company_id, [old, new] = company_with(
        (2021, [], True, {2021: (100, 30)}), (2022, [], False, {2021: (100, 35), 2022: (100, 40)})
    )
    assert equity_ratios(company_id) == [("2021", 0.3, old), ("2022", 0.4, new)]


def test_consolidated_statements_are_listed_but_not_in_the_trends():
    company_id, [_, group] = company_with(
        (2021, [], False, {2021: (100, 30)}), (2022, ["consolidated"], False, {2022: (100, 90)})
    )
    assert [year for year, *_ in equity_ratios(company_id)] == ["2021"]
    listed = client.get(f"/companies/{company_id}").json()["documents"]
    assert [(item["id"] == group, item["left_out"]) for item in listed] == [
        (True, ["consolidated"]),
        (False, []),
    ]


def test_an_unknown_company_is_not_found():
    assert client.get("/companies/999999999").status_code == 404
