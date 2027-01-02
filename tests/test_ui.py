import time
import uuid
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import update
from streamlit.testing.v1 import AppTest

from credit_risk.agent.graph import Answer
from credit_risk.api import main
from credit_risk.api.main import app
from credit_risk.config import settings
from credit_risk.db.models import CheckResult, Company, Document, ExtractedValue, Page
from credit_risk.db.session import SessionLocal
from credit_risk.pipeline.checks import NUMBER_IN_SOURCE, UNIT_PLAUSIBLE
from credit_risk.report.summary import SummaryWriter
from credit_risk.statement_types import get_statement_type
from credit_risk.ui import client as api_client
from credit_risk.ui.background import workshop
from credit_risk.ui.client import ApiClient, ApiError
from credit_risk.ui.design import points_html
from credit_risk.ui.review import (
    DIGITAL_DOCUMENTS,
    NOT_READ,
    PROPOSED,
    PROPOSED_ROW,
    SCANNED_DOCUMENTS,
    SELECTED,
    UNUSED,
    amount_text,
    calculation,
    cell_state,
    columns_text,
    day,
    docling_frames,
    document_details,
    documents_in,
    draw_frames,
    failed_rules,
    figure_table,
    group_of,
    in_words,
    main_figures,
    pages_table,
    period_before,
    period_figures,
    plain_table,
    points_to_look_at,
    printed_in,
    progress_text,
    ratio_badge,
    ratio_text,
    selected_frame,
    split_ratios,
    table_changes,
    terms_table,
    why_not_calculable,
)
from credit_risk.ui.texts import ENGLISH, FRENCH, TEXTS, WORDS, text, word

APP = str(Path(api_client.__file__).with_name("app.py"))


def cell(text: str, value_id=None, status=None, not_read=None, box=None, value=None) -> dict:
    return {
        "text": text,
        "box": box,
        "value_id": value_id,
        "value": value,
        "check_status": status,
        "not_read": not_read,
    }


ROWS = [
    [
        cell("Capital social"),
        cell("14 662 164", 1, "passed", box=[10, 10, 20, 15], value="14662164.000"),
    ],
    [
        cell("Résultat net"),
        cell("(20 590 558)", 2, "failed", box=[10, 30, 20, 35], value="-20590558.000"),
    ],
    [cell("Part des minoritaires"), cell("2 118 195", not_read="unknown label")],
]


def test_digital_and_scanned_documents_are_listed_apart():
    documents = [
        {"id": 1, "kind": "digital"},
        {"id": 2, "kind": "scanned"},
        {"id": 3, "kind": "mixed"},  # some pages scanned: read by OCR too
        {"id": 4, "kind": None},  # pages not read yet: shown in both lists
    ]
    assert [d["id"] for d in documents_in(documents, DIGITAL_DOCUMENTS)] == [1, 4]
    assert [d["id"] for d in documents_in(documents, SCANNED_DOCUMENTS)] == [2, 3, 4]
    assert [group_of(d) for d in documents] == [
        DIGITAL_DOCUMENTS,
        SCANNED_DOCUMENTS,
        SCANNED_DOCUMENTS,
        DIGITAL_DOCUMENTS,
    ]


def test_progress_says_what_happens_now():
    queued = {"job_status": "queued", "waiting_before": 2, "step": None}
    assert progress_text(queued) == (0.0, "Waiting for the worker: 2 document(s) before it")
    assert (
        progress_text({**queued, "waiting_before": 0})[1] == "Waiting for the worker: next in line"
    )
    running = {
        "job_status": "running",
        "waiting_before": 0,
        "step": "read_scanned_pages",
        "step_number": 4,
        "step_count": 8,
    }
    assert progress_text(running) == (
        3 / 8,
        "Step 4 of 8: Reading the scanned pages (Docling and OCR)",
    )


def test_only_the_amounts_not_read_are_marked():
    # A value is shown as read, whatever its checks found: the screen shows no check.
    assert [cell_state(c) for row in ROWS for c in row] == [
        None,
        None,
        None,
        None,
        None,
        NOT_READ,
    ]


@pytest.mark.parametrize(
    ("value", "text"),
    [
        ("-150229.000", "-150 229"),
        ("5577515.245", "5 577 515,245"),
        ("90176.200", "90 176,200"),
        ("-0.500", "-0,500"),
        ("756", "756"),
        ("0.000", "0"),
    ],
)
def test_an_amount_is_written_one_way_for_every_document(value, text):
    assert amount_text(value) == text


def test_docling_cells_are_shown_as_read_and_framed_by_column():
    assert plain_table(ROWS).values.tolist() == [[c["text"] for c in row] for row in ROWS]
    frames = docling_frames([ROWS])
    # Cells without a position are not framed; the two amount cells are in column 2.
    assert [(box, colour) for box, colour, _ in frames] == [
        ([10, 10, 20, 15], frames[0][1]),
        ([10, 30, 20, 35], frames[0][1]),
    ]


def test_the_selected_cell_is_framed_on_the_page():
    assert selected_frame(ROWS[1][1]) == [([10, 30, 20, 35], SELECTED, 4)]
    assert selected_frame(ROWS[2][1]) == []  # no position on the page
    assert selected_frame(None) == []


def png(width: int, height: int) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (width, height), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def test_frames_are_drawn_at_the_image_scale():
    image = draw_frames(png(200, 200), [([40, 50, 60, 55], SELECTED, 2)], scale=2)
    # The box (80, 100)-(120, 110) in pixels, with a margin of 4 pixels.
    assert image.getpixel((76, 105)) == SELECTED
    assert image.getpixel((100, 96)) == SELECTED
    assert image.getpixel((100, 105)) == (255, 255, 255)  # the amount stays readable


@pytest.fixture
def screen(reviewed_document, monkeypatch) -> AppTest:
    """The review screen on the reviewed document, calling the API in this process."""
    monkeypatch.setattr(api_client, "make_client", lambda: ApiClient(TestClient(app)))
    screen = AppTest.from_file(APP, default_timeout=30)
    screen.session_state["document_id"] = reviewed_document
    return screen.run()


def html_of(tab) -> str:
    return "".join(block.proto.body for block in tab.get("html"))


def test_the_statement_table_is_shown_next_to_its_page(screen, reviewed_document):
    assert not screen.exception
    page = screen.radio(key=f"verify_page_{reviewed_document}")
    assert page.options == ["Page 2 · Balance sheet - equity and liabilities ⚠"]
    html = html_of(screen.tabs[1])
    assert html.count("<tr ") == 7  # every row of the table, the one not read included
    assert "data:image/jpeg;base64," in html  # the page itself
    assert "874 050 701" in html
    assert 'title="unknown label">2 118 195<' in html  # why an amount is not used


def test_the_top_names_the_company_and_its_main_figures(screen):
    html = html_of(screen.main)
    assert "31/12/2023 · 0 of 10 figures accepted" in html
    assert "874.1 M" in html and "512.3 M" in html


def test_the_required_figures_not_found_are_named(screen):
    assert any("Not found automatically: Revenue." in warning.value for warning in screen.warning)


def test_a_screen_without_the_api_says_so(monkeypatch):
    def refused(request):
        raise httpx.ConnectError("refused")

    nobody = ApiClient(httpx.Client(transport=httpx.MockTransport(refused), base_url="http://api"))
    monkeypatch.setattr(api_client, "make_client", lambda: nobody)
    screen = AppTest.from_file(APP, default_timeout=30).run()
    assert not screen.exception
    assert "The API does not answer" in html_of(screen.main)


def test_the_verify_tab_has_no_correction_and_no_validation(screen):
    labels = [button.label for button in screen.tabs[1].button]
    assert not {"Save the correction", "Add the value", "Validate the document"} & set(labels)
    assert not screen.tabs[1].text_input


def test_a_file_uploaded_twice_names_the_document_already_there():
    client = ApiClient(TestClient(app))
    content = b"%PDF-1.7\n" + uuid.uuid4().bytes
    first = client.upload("report.pdf", content)
    with pytest.raises(ApiError) as refused:
        client.upload("copy.pdf", content)
    assert refused.value.document_id == first
    assert str(refused.value) == f"This file was already uploaded as document {first}."


def test_the_scanned_list_does_not_show_digital_documents(screen, reviewed_document):
    assert screen.radio(key="group").value == DIGITAL_DOCUMENTS  # the document's own list
    screen.radio(key="group").set_value(SCANNED_DOCUMENTS).run()
    assert not screen.exception
    # no list at all when the database has no scanned document
    listed = [box for box in screen.selectbox if box.label == "Document"]
    assert not any(
        option.startswith(f"#{reviewed_document} ") for box in listed for option in box.options
    )


def test_the_raw_reading_is_shown_on_demand(screen):
    assert not [box for box in screen.tabs[0].selectbox if box.label == "Page"]
    screen.toggle(key="docling").set_value(True).run()
    read = screen.tabs[0]
    page = next(box for box in read.selectbox if box.label == "Page")
    assert page.format_func(page.value) == (
        "Page 2 · Balance sheet - equity and liabilities · digital · 1 table(s)"
    )
    table = read.dataframe[-1]
    assert table.value.values.tolist()[1] == ["total_equity_and_liabilities", "874 050 701"]


def test_a_document_is_deleted_from_the_screen(screen, reviewed_document):
    screen.button(key="delete_document").click().run()
    assert not screen.exception
    listed = [b for b in screen.selectbox if b.label == "Document"]
    assert not any(
        option.startswith(f"#{reviewed_document} ") for box in listed for option in box.options
    )


def test_a_document_being_processed_shows_its_progress(monkeypatch):
    client = ApiClient(TestClient(app))
    document_id = client.upload("report.pdf", b"%PDF-1.7\n" + uuid.uuid4().bytes)
    monkeypatch.setattr(api_client, "make_client", lambda: client)
    screen = AppTest.from_file(APP, default_timeout=30)
    screen.session_state["document_id"] = document_id
    screen.run()
    assert not screen.exception
    [bar] = screen.get("progress")
    assert bar.proto.text.startswith("Waiting for the worker")


def test_every_text_exists_in_both_languages():
    assert TEXTS[ENGLISH].keys() == TEXTS[FRENCH].keys()
    assert WORDS[ENGLISH].keys() == WORDS[FRENCH].keys()
    assert word(FRENCH, "column_type", "real") == "réel"
    assert word(FRENCH, "kind", "a_new_kind") == "a new kind"  # unknown: shown as it is


def test_dates_and_columns_are_written_as_in_the_statements():
    assert day("2025-12-31") == "31/12/2025"
    assert day("2025-12-31T10:15:00") == "31/12/2025"
    assert day(None) is None
    columns = [
        {"type": "real", "period_end": "2025-12-31"},
        {"type": "variation", "period_end": None},
    ]
    assert columns_text(columns) == "31/12/2025 real · variation"
    assert columns_text(columns, FRENCH) == "31/12/2025 réel · variation"


def test_the_document_details_say_what_was_not_found():
    document = {
        "company": "Société Exemple",
        "period_end": "2025-12-31",
        "fiscal_year": None,
        "unit": "dinar",
        "kind": "digital",
        "page_count": 12,
        "status": "processed",
        "uploaded_at": "2026-01-15T09:00:00",
        "warnings": [],
    }
    details = dict(document_details(document, FRENCH))
    assert details["Entreprise"] == "Société Exemple"
    assert details["Date de clôture"] == "31/12/2025"
    assert details["Exercice"] == "non trouvé"
    assert details["Avertissements"] == "aucun"


def test_the_pages_table_can_keep_only_the_statement_pages():
    pages = [
        {"number": 1, "kind": "other", "is_scanned": False, "table_count": 0, "columns": []},
        {
            "number": 2,
            "kind": "balance_sheet_assets",
            "is_scanned": True,
            "table_count": 1,
            "columns": [{"type": "real", "period_end": "2025-12-31"}],
        },
    ]
    assert len(pages_table(pages)) == 2
    [row] = pages_table(pages, statements_only=True).values.tolist()
    assert row[0] == 2
    assert row[-1] == "31/12/2025 real"


def test_the_document_tab_shows_the_pdf_and_what_was_found(screen):
    document = screen.tabs[0]
    assert not screen.exception
    assert [header.value for header in document.subheader][:2] == [
        "The whole PDF",
        "What the pipeline found",
    ]
    [pages] = document.dataframe
    assert pages.value.values.tolist()[0][0] == 2  # statement pages only, by default


def test_the_screen_opens_in_french(reviewed_document, monkeypatch):
    monkeypatch.setattr(api_client, "make_client", lambda: ApiClient(TestClient(app)))
    screen = AppTest.from_file(APP, default_timeout=30)
    screen.session_state["document_id"] = reviewed_document
    screen.session_state["language"] = FRENCH
    screen.run()
    assert not screen.exception
    assert [tab.label for tab in screen.tabs] == [
        text(FRENCH, "tab.document"),
        text(FRENCH, "tab.verify"),
        text(FRENCH, "tab.ratios"),
        text(FRENCH, "tab.report"),
        text(FRENCH, "tab.questions"),
        text(FRENCH, "tab.company"),
    ]
    assert "0 chiffres acceptés sur 10" in html_of(screen.main)


@pytest.mark.parametrize(
    ("value", "unit", "language", "shown"),
    [
        ("1.333333", "ratio", ENGLISH, "1.33x"),
        ("1.333333", "ratio", FRENCH, "1,33x"),
        ("0.125", "percent", ENGLISH, "12.5 %"),
        ("-0.0234", "percent", FRENCH, "-2,3 %"),
        ("100000.4", "amount", ENGLISH, "100 000 TND"),
        (None, "ratio", FRENCH, "non calculable"),
    ],
)
def test_a_ratio_is_written_as_an_analyst_reads_it(value, unit, language, shown):
    assert ratio_text(value, unit, language) == shown


def test_a_ratio_says_whether_its_figures_are_accepted():
    assert ratio_badge({"value": None, "accepted": True}) == ""
    assert ratio_badge({"value": "1.2", "accepted": False}) == ""
    assert ratio_badge({"value": "1.2", "accepted": True}) == "✓"


def test_the_proposed_line_is_highlighted():
    html = figure_table(ROWS, value_id=2).to_html()
    assert html.count(f"background-color: {PROPOSED};") == 1  # its amount
    assert html.count(f"background-color: {PROPOSED_ROW};") == 1  # the rest of its line
    assert html.count(f"color: {UNUSED}") == 1  # the amount not used stays grey
    assert PROPOSED not in figure_table(ROWS, value_id=None).to_html()


FIGURE_PERIOD = "2023-12-31"


def figure_page_key(field: str) -> str:
    return f"figure_table_{field}_{FIGURE_PERIOD}_2_0"


def test_the_analyst_accepts_a_line_or_takes_another_cell(screen, reviewed_document):
    client = ApiClient(TestClient(app))
    assert screen.radio(key=f"ratio_{FIGURE_PERIOD}").value == "current_ratio"  # the first ratio
    screen.toggle(key="change_figure").set_value(True).run()
    tab = screen.tabs[2]
    figure = next(radio for radio in tab.radio if radio.label == "Figure")
    assert figure.value == (FIGURE_PERIOD, "current_assets_total")  # its first figure
    assert [option.split(" · ")[1] for option in figure.options] == ["2023"] * 2 + ["2022"] * 2
    before = {v["field"]: v for v in client.values(reviewed_document)}
    proposed = {"value_id": before[figure.value[1]]["id"]}
    # The same figures for the year before are listed too, to click those not found.
    assert "0 of 4 figures accepted" in [caption.value for caption in tab.caption]

    screen.button(key=f"accept_{proposed['value_id']}").click().run()
    assert not screen.exception
    values = {v["field"]: v for v in client.values(reviewed_document)}
    assert values["current_assets_total"]["accepted"] is True

    # The equity ratio: total equity and liabilities is misread, the analyst takes the
    # right cell instead.
    period = [r for r in client.ratios(reviewed_document) if r["period_end"] == FIGURE_PERIOD]
    equity_ratio = next(r for r in period if r["ratio"] == "equity_ratio")
    screen.radio(key=f"ratio_{FIGURE_PERIOD}").set_value("equity_ratio").run()
    misread = next(
        f for f in equity_ratio["inputs"] if f["field"] == "total_equity_and_liabilities"
    )
    screen.radio(key=f"figure_{FIGURE_PERIOD}_equity_ratio").set_value(
        (FIGURE_PERIOD, "total_equity_and_liabilities")
    ).run()
    # Refusing deletes nothing: the screen asks for the right cell.
    screen.button(key=f"refuse_{misread['value_id']}").click().run()
    assert misread["field"] in {v["field"] for v in client.values(reviewed_document)}
    assert any("Click the right cell" in w.value for w in screen.tabs[2].warning)
    selection = {"rows": [], "columns": [], "cells": [[0, "2"]]}  # the cell "874 050 799"
    screen.session_state[figure_page_key("total_equity_and_liabilities")] = {"selection": selection}
    screen.run()
    next(b for b in screen.tabs[2].button if b.label.startswith("Take this cell")).click().run()
    assert not screen.exception
    values = {v["field"]: v for v in client.values(reviewed_document)}
    taken = values["total_equity_and_liabilities"]
    assert (taken["raw_text"], taken["source"], taken["accepted"]) == (
        "874 050 799",
        "analyst",
        True,
    )


def finish(screen: AppTest, kind: str, document_id: int) -> AppTest:
    """Wait for the background work, then run the page as its fragment does."""
    for _ in range(100):
        if not workshop().running((kind, document_id)):
            break
        time.sleep(0.05)
    return screen.run()


def test_the_summary_never_replaces_what_the_analyst_wrote_meanwhile(
    screen, reviewed_document, monkeypatch
):
    client = ApiClient(TestClient(app))
    values = {value["field"]: value["id"] for value in client.values(reviewed_document)}
    client.accept(values["current_assets_total"])
    client.accept(values["current_liabilities_total"])
    ready = Event()

    class SlowAnswer:
        def chat(self, model, messages, options, think):
            ready.wait(20)
            content = "The current ratio is {current_ratio}."
            return SimpleNamespace(message=SimpleNamespace(content=content))

    monkeypatch.setattr(main, "summary_writer", lambda: SummaryWriter("fake", SlowAnswer()))
    screen.run()
    screen.button(key="write_summary").click().run()
    assert not screen.exception
    assert any("writing the summary" in info.value for info in screen.tabs[3].info)
    assert not [b for b in screen.button if b.key == "write_summary"]  # one at a time

    # The screen stays usable: the analyst writes, and accepts another figure.
    summary_key = f"summary_{reviewed_document}"
    screen.text_area(key=summary_key).set_value("My own words.").run()
    client.accept(values["total_equity"])
    ready.set()
    finish(screen, "summary", reviewed_document)
    assert screen.text_area(key=summary_key).value == "My own words."
    screen.button(key="use_draft").click().run()
    assert screen.text_area(key=summary_key).value == "The current ratio is 1.20x."
    assert any("accepted figures changed" in w.value for w in screen.tabs[3].warning)


def test_a_failure_of_the_llm_stays_on_the_screen(screen, reviewed_document, monkeypatch):
    def ask(*_, **__):
        raise ConnectionError("refused")

    monkeypatch.setattr(main, "question_agent", lambda *_: SimpleNamespace(ask=ask))
    screen.button(key="example_revenue").click().run()
    finish(screen, "question", reviewed_document)
    screen.run()  # the page runs again for another reason: the failure is still told
    assert not screen.exception
    assert any("is Ollama running" in error.value for error in screen.tabs[4].error)

    client = ApiClient(TestClient(app))
    client.accept(next(v["id"] for v in client.values(reviewed_document)))
    monkeypatch.setattr(main, "summary_writer", lambda: SimpleNamespace(write=ask))
    screen.run()
    screen.button(key="write_summary").click().run()
    finish(screen, "summary", reviewed_document)
    assert any("is Ollama running" in w.value for w in screen.run().tabs[3].warning)
    assert screen.button(key="write_summary")  # can be asked again


def test_the_report_is_written_then_created_from_accepted_figures(
    screen, reviewed_document, monkeypatch, tmp_path
):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path))
    tab = screen.tabs[3]
    assert [info.value for info in tab.info] == [
        "No accepted figure yet: accept figures in the Ratios tab first."
    ]
    client = ApiClient(TestClient(app))
    for value in client.values(reviewed_document):
        if value["field"] in ("current_assets_total", "current_liabilities_total"):
            client.accept(value["id"])

    class OneAnswer:
        def chat(self, model, messages, options, think):
            content = "The current ratio is {current_ratio}."
            return SimpleNamespace(message=SimpleNamespace(content=content))

    monkeypatch.setattr(main, "summary_writer", lambda: SummaryWriter("fake", OneAnswer()))
    screen.run()
    screen.button(key="write_summary").click().run()
    finish(screen, "summary", reviewed_document)
    assert not screen.exception
    summary = screen.text_area(key=f"summary_{reviewed_document}")
    assert summary.value == "The current ratio is 1.20x."
    screen.button(key="create_report").click().run()
    assert not screen.exception
    [report] = client.reports(reviewed_document)
    assert report["summary_by"] == "llm"  # kept as the LLM wrote it
    assert screen.selectbox(key="report_choice").value["id"] == report["id"]

    summary = screen.text_area(key=f"summary_{reviewed_document}")
    summary.set_value("The current ratio is 1.20x, as the analyst reads it.").run()
    screen.button(key="create_report").click().run()
    assert client.reports(reviewed_document)[0]["summary_by"] == "analyst"


def test_a_question_is_answered_with_its_pages_and_kept(screen, reviewed_document, monkeypatch):
    answer = Answer("Le total est de 874 050 799 dinars (page 2).", [2], not_verified=True)
    asked = []

    def ask(question, language, notes_only, follow):
        follow("search_notes")
        asked.append((question, language, notes_only))
        return answer

    monkeypatch.setattr(main, "question_agent", lambda *_: SimpleNamespace(ask=ask))
    screen.button(key="example_revenue").click().run()
    finish(screen, "question", reviewed_document)
    assert not screen.exception
    assert asked == [("What is the revenue for 2023?", "en", False)]
    tab = screen.tabs[4]
    assert answer.text in [message.value for message in tab.markdown]
    assert any("not accepted" in caption.value for caption in tab.caption)
    assert any("not indexed" in warning.value for warning in tab.warning)

    screen.button(key="cited_1_2").click().run()  # the page opens, nothing is asked again
    assert not screen.exception and len(asked) == 1
    screen.radio(key="question_where").set_value("notes").run()
    screen.chat_input(key="question").set_value("Quel est le total du bilan ?").run()
    finish(screen, "question", reviewed_document)
    assert not screen.exception
    assert asked[1] == ("Quel est le total du bilan ?", "en", True)
    history = screen.session_state[f"questions_{reviewed_document}"]
    assert [item["question"] for item in history] == [asked[1][0], asked[0][0]]


def test_the_changed_cells_of_the_table_are_found():
    rows = [[{"text": "Revenus"}, {"text": "293 152"}], [{"text": "Stocks"}, {"text": ""}]]
    corrected = plain_table(rows)
    assert table_changes(rows, corrected) == []
    corrected.iat[0, 1] = " 298 152 "
    corrected.iat[1, 0] = None  # an emptied cell
    assert table_changes(rows, corrected) == [
        {"row": 0, "column": 1, "text": "298 152"},
        {"row": 1, "column": 0, "text": ""},
    ]


def test_the_table_is_corrected_on_demand_and_the_page_accepted(screen, reviewed_document):
    processed = screen.tabs[1]
    assert not [b for b in processed.button if b.label == "Save the corrections"]
    screen.toggle(key=f"edit_{reviewed_document}_2").set_value(True).run()
    assert not screen.exception
    save = next(b for b in screen.tabs[1].button if b.label == "Save the corrections")
    assert save.disabled  # nothing changed yet
    ApiClient(TestClient(app)).correct_table(
        reviewed_document, 2, 0, [{"row": 0, "column": 1, "text": "874 050 701"}]
    )
    screen.toggle(key=f"edit_{reviewed_document}_2").set_value(False).run()
    assert "Read from the PDF: 874 050 799" in html_of(screen.tabs[1])  # as read
    screen.button(key="accept_page_2").click().run()
    assert not screen.exception
    assert any("are accepted" in message.value for message in screen.success)


def test_a_ratio_without_a_value_says_what_the_tables_do_not_give():
    margin = {"ratio": "ebitda_margin", "value": None, "missing": ["depreciation_and_provisions"]}
    coverage = {"ratio": "interest_coverage", "value": None, "missing": []}
    current = {"ratio": "current_ratio", "value": "3.23", "missing": []}
    assert split_ratios([margin, current, coverage]) == ([current], [margin, coverage])
    name = word(ENGLISH, "field", "depreciation_and_provisions")
    assert why_not_calculable(margin) == f"not found in the statement tables: {name}"
    assert "no net financial expenses" in why_not_calculable(coverage)


def test_the_ratios_not_calculable_are_listed_apart(screen):
    def choices() -> list[str]:
        return screen.radio(key=f"ratio_{FIGURE_PERIOD}").options

    assert choices()
    assert not any("not calculable" in option for option in choices())
    screen.toggle(key="ratio_others").set_value(True).run()
    assert any("not calculable" in option for option in choices())
    listed = [box.label for box in screen.tabs[2].expander]
    assert not any("not calculable" in label for label in listed)
    assert any(label.startswith("Not calculable from the statement tables") for label in listed)


def test_a_formula_is_written_with_the_words_of_the_tables():
    def term(name, label=None, formula=None, value="0.000", found=True, page=3) -> dict:
        return {
            "name": name,
            "label": label,
            "formula": formula,
            "statement": None if formula else "balance_sheet_equity_liabilities",
            "value": value,
            "found": found,
            "page_number": page if found and not formula else None,
        }

    gearing = {
        "ratio": "gearing",
        "formula": "financial_debt / total_equity",
        "value": "0.102507",
        "unit": "ratio",
        "terms": [
            term(
                "financial_debt",
                formula="long_term_borrowings + depreciation_and_provisions",
                value="10557460.000",
            ),
            term("long_term_borrowings", "Emprunts", value="10557460.000"),
            term("depreciation_and_provisions", "Dotations", found=False),
            term("total_equity", "Total des capitaux propres", value="102992808.000"),
        ],
    }
    assert (
        in_words(gearing, gearing["formula"], FRENCH)
        == "Dettes financières ÷ Total des capitaux propres"
    )
    assert calculation(gearing, FRENCH) == "10 557 460 ÷ 102 992 808 = 0,10x"
    kind = word(FRENCH, "kind", "balance_sheet_equity_liabilities")
    missing = word(FRENCH, "field", "depreciation_and_provisions")
    closest = word(FRENCH, "closest", "depreciation_and_provisions")
    assert terms_table(gearing, FRENCH).values.tolist() == [
        ["Dettes financières", f"= Emprunts à long terme + {missing}", "", "10 557 460", ""],
        ["Emprunts à long terme", "« Emprunts »", kind, "10 557 460", "3"],
        [missing, f"ligne la plus proche : {closest}", "",
         "aucune ligne trouvée : compté 0", ""],
        ["Total des capitaux propres", "« Total des capitaux propres »", kind, "102 992 808", "3"],
    ]  # fmt: skip
    assert calculation({**gearing, "value": None}, FRENCH) is None


def test_a_debt_printed_with_another_one_is_not_shown_as_missing():
    overdrafts = {
        "name": "bank_overdrafts_and_other_financial_liabilities",
        "label": "Concours bancaires et autres passifs financiers",
        "formula": None,
        "statement": "balance_sheet_equity_liabilities",
        "value": "355294.000",
        "found": True,
        "page_number": 3,
    }
    others = {
        **overdrafts,
        "name": "other_current_financial_liabilities",
        "label": "Autres passifs financiers",
        "value": "0.000",
        "found": False,
        "page_number": None,
    }
    line = terms_table({"terms": [overdrafts, others]}, FRENCH).iat[1, 1]
    assert line == (
        "pas de ligne séparée : normalement compris dans "
        "« Concours bancaires et autres passifs financiers »"
    )


def test_the_figures_of_a_ratio_are_accepted_at_once(screen, reviewed_document):
    sheet = html_of(screen.tabs[2])
    assert sheet.count('src="data:image/png') == 2  # the two printed lines of the ratio
    screen.button(key="accept_ratio").click().run()
    assert not screen.exception
    accepted = {
        value["field"]
        for value in ApiClient(TestClient(app)).values(reviewed_document)
        if value["accepted"]
    }
    assert accepted == {"current_assets_total", "current_liabilities_total"}


def test_both_years_of_a_ratio_are_shown_and_accepted(screen, reviewed_document):
    client = ApiClient(TestClient(app))
    fields = ("current_assets_total", "current_liabilities_total")
    with SessionLocal() as session:
        session.add_all(
            ExtractedValue(
                document_id=reviewed_document,
                field=field,
                period_end=date(2022, 12, 31),
                column_type="real",
                value=Decimal(200),
                raw_text="200",
                page_number=2,
                position={"box": [400.0, 300.0, 480.0, 310.0]},
                source="rule",
            )
            for field in fields
        )
        session.commit()
    for value in client.values(reviewed_document):
        if value["field"] in fields and value["period_end"] == FIGURE_PERIOD:
            client.accept(value["id"])
    screen.run()
    assert not screen.exception
    # This year is accepted, last year is not: the report tab says what it cannot compare.
    [warning] = [w.value for w in screen.tabs[3].warning]
    assert "cannot compare with 2022" in warning and "Current ratio" in warning
    headings = [m.value for m in screen.tabs[2].markdown]
    assert "**31/12/2023**" in headings and "**31/12/2022**" in headings
    button = screen.button(key="accept_ratio")
    assert button.label == "Accept these figures (2)"
    button.click().run()
    assert not screen.exception
    accepted = {
        (value["field"], value["period_end"])
        for value in client.values(reviewed_document)
        if value["accepted"]
    }
    assert accepted == {(f, p) for f in fields for p in (FIGURE_PERIOD, "2022-12-31")}
    assert not screen.tabs[3].warning


def test_an_interim_period_is_compared_with_the_same_day_a_year_before():
    periods = ["2025-06-30", "2024-12-31", "2024-06-30"]
    assert period_before("2025-06-30", periods) == "2024-06-30"
    assert period_before("2024-12-31", periods) == "2024-06-30"
    assert period_before("2024-06-30", periods) is None


def test_the_main_figures_are_in_dinars():
    values = [
        {"field": name, "value": value, "column_type": kind, "period_end": "2024-12-31"}
        for name, value, kind in [
            ("revenue", "36808.536", "real"),
            ("revenue", "1", "pro_forma"),
            ("net_income", "-204.056", "real"),
        ]
    ]
    figures = period_figures({"unit": "thousand_dinars"}, values, "2024-12-31")
    assert [shown for _, shown in main_figures(figures, FRENCH)] == ["36,8 M", "-204 056"]


def test_the_points_to_look_at_follow_the_alerts_of_the_report():
    def ratio(name: str, value: str) -> dict:
        about = {"name": name, "family": "profitability", "unit": "percent", "warnings": []}
        better = "lower" if name == "gearing" else "higher"
        return {"ratio": name, "value": value, "better": better, **about}

    now = [ratio("operating_margin", "0.032"), ratio("roe", "0.198"), ratio("gearing", "1.42")]
    before = [ratio("operating_margin", "0.079"), ratio("roe", "0.202"), ratio("gearing", "1.95")]
    points = points_to_look_at({"net_income": Decimal(-5)}, now, before, FRENCH)
    assert len(points) == 3  # the loss, the margin and the debt, not the stable return
    assert points[1] == ("Marge opérationnelle : 7,9 % → 3,2 %", False)
    assert points[2][1]  # less debt: an improvement
    shown = points_html(points, FRENCH)
    assert shown.index("À regarder") < shown.index("Marge") < shown.index("En amélioration")


def test_the_amounts_of_an_answer_are_found_on_the_pages_it_cites():
    statements = [{"number": 3, "tables": [ROWS]}, {"number": 4, "tables": [ROWS]}]
    answer = "Le résultat net est de -20 590 558 dinars en 2023 (page 3)."
    [(page, row, found)] = printed_in(answer, [3], statements)
    assert (page["number"], row[0]["text"], found["value_id"]) == (3, "Résultat net", 2)
    assert printed_in(answer, [9], statements) == []


def test_the_company_tab_shows_its_years_and_opens_another_document(reviewed_document, monkeypatch):
    with SessionLocal() as session:
        company = Company(name=uuid.uuid4().hex)
        document = session.get(Document, reviewed_document)
        session.add(company)
        session.flush()
        document.company_id = company.id
        other = Document(
            file_path=document.file_path,
            file_hash=uuid.uuid4().hex,
            status="awaiting_review",
            company_id=company.id,
            period_end=date(2021, 12, 31),
            unit="dinar",
        )
        session.add(other)
        session.flush()
        for field, amount in (("total_equity_and_liabilities", 200), ("total_equity", 50)):
            session.add(
                ExtractedValue(
                    document_id=other.id,
                    field=field,
                    period_end=other.period_end,
                    value=amount,
                    raw_text=str(amount),
                    page_number=2,
                    source="rule",
                )
            )
        session.add(Page(document_id=other.id, number=1, is_scanned=True, text="read by OCR"))
        session.commit()
        other_id = other.id
    monkeypatch.setattr(api_client, "make_client", lambda: ApiClient(TestClient(app)))
    screen = AppTest.from_file(APP, default_timeout=30)
    screen.session_state["document_id"] = reviewed_document
    company_tab = screen.run().tabs[5]
    assert not screen.exception
    html = html_of(company_tab)
    assert "Equity ratio : 2021 25.0 %" in html
    company_tab.button(key=f"open_{other_id}").click().run()
    assert not screen.exception
    assert screen.session_state["document_id"] == other_id  # from the list of scans


def test_a_rule_that_fails_is_shown_with_its_figures(screen):
    # The balance sheet of the document does not balance: one amount was misread.
    html = html_of(screen.tabs[1])
    assert "Calculations of this page to compare with the PDF: 1" in html
    assert "Total assets = total equity and liabilities" in html
    assert "874 050 799 ≠ 874 050 701 (difference: 98)" in html


def test_a_page_whose_rules_pass_has_no_message(reviewed_document, screen):
    with SessionLocal() as session:
        session.execute(
            update(CheckResult)
            .where(CheckResult.document_id == reviewed_document)
            .values(passed=True)
        )
        session.commit()
    screen.run()
    assert "cr-rules" not in html_of(screen.tabs[1])
    assert "⚠" not in screen.radio(key=f"verify_page_{reviewed_document}").options[0]


def test_a_failed_rule_uses_the_words_of_the_pdf_and_every_page_it_reads():
    failed = {"check": "net_income_matches_balance_sheet", "detail": {"left": 100.0, "right": 90.0}}
    common = {"period_end": "2024-12-31", "column_type": "real", "failed_checks": [failed]}
    values = [
        common | {"id": 1, "field": "equity_net_income", "value": "90.000", "page_number": 3},
        common | {"id": 2, "field": "net_income", "value": "100.000", "page_number": 4},
    ]
    statements = [{"tables": [[[cell("Résultat net de l'exercice"), cell("90", value_id=1)]]]}]
    [rule] = failed_rules(values, statements, FRENCH)
    assert (rule.amounts, rule.period, rule.pages) == (
        "100 ≠ 90 (écart : 10)",
        "31/12/2024",
        {3, 4},
    )
    assert rule.figures == [("Résultat net de l'exercice", "90", 3), ("Résultat net", "100", 4)]


def test_every_rule_has_its_sentence_in_both_languages():
    rules = {check.id for check in get_statement_type("non_financial").checks}
    for rule in rules | {NUMBER_IN_SOURCE, UNIT_PLAUSIBLE}:
        assert all(f"rule.{rule}" in WORDS[language] for language in (ENGLISH, FRENCH))
