import uuid
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from streamlit.testing.v1 import AppTest

from credit_risk.api.main import app
from credit_risk.ui import client as api_client
from credit_risk.ui.client import ApiClient, ApiError
from credit_risk.ui.review import (
    BACKGROUNDS,
    DIGITAL_DOCUMENTS,
    FRAMES,
    NOT_READ,
    SCANNED_DOCUMENTS,
    SELECTED,
    TO_VERIFY,
    amount_text,
    cell_state,
    columns_text,
    day,
    docling_frames,
    document_details,
    documents_in,
    draw_frames,
    group_of,
    page_frames,
    pages_table,
    plain_table,
    progress_text,
    selected_cell,
    styled_table,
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


def test_only_the_cells_that_need_the_analyst_are_coloured():
    # The value that passed its checks is shown plainly, like a label.
    assert [cell_state(c) for row in ROWS for c in row] == [
        None,
        None,
        None,
        TO_VERIFY,
        None,
        NOT_READ,
    ]
    unchecked = cell("756", 3, "unchecked", box=[10, 50, 20, 55], value="756.000")
    assert cell_state(unchecked) is None


def test_the_table_keeps_every_row_and_column_as_extracted():
    styler = styled_table(ROWS)
    # Amounts as the pipeline read them, "(20 590 558)" as a negative; the rest as printed.
    assert styler.data.values.tolist() == [
        ["Capital social", "14 662 164"],
        ["Résultat net", "-20 590 558"],
        ["Part des minoritaires", "2 118 195"],
    ]
    html = styler.to_html()
    assert BACKGROUNDS[TO_VERIFY] in html
    assert BACKGROUNDS[NOT_READ] in html
    assert html.count("background-color") == 2  # the passed value is not coloured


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


def test_a_click_gives_the_cell_from_its_row_and_column_name():
    assert selected_cell(ROWS, [(1, "2")])["text"] == "(20 590 558)"
    assert selected_cell(ROWS, []) is None


def test_docling_cells_are_shown_as_read_and_framed_by_column():
    assert plain_table(ROWS).values.tolist() == [[c["text"] for c in row] for row in ROWS]
    frames = docling_frames([ROWS])
    # Cells without a position are not framed; the two amount cells are in column 2.
    assert [(box, colour) for box, colour, _ in frames] == [
        ([10, 10, 20, 15], frames[0][1]),
        ([10, 30, 20, 35], frames[0][1]),
    ]


def test_the_amounts_to_verify_are_framed_and_the_selected_one_stands_out():
    # The passed value has no frame; the one not read has no position to frame.
    assert page_frames([ROWS], ROWS[1][1]) == [
        ([10, 30, 20, 35], FRAMES[TO_VERIFY], 2),
        ([10, 30, 20, 35], SELECTED, 5),
    ]
    # A value with no problem gets a frame only while it is selected.
    assert page_frames([ROWS], ROWS[0][1]) == [
        ([10, 30, 20, 35], FRAMES[TO_VERIFY], 2),
        ([10, 10, 20, 15], SELECTED, 5),
    ]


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


def metric(screen: AppTest, label: str) -> str:
    return next(m.value for m in screen.metric if m.label == label)


def click(screen: AppTest, document_id: int, row: int, column: int) -> AppTest:
    """Pick a cell of page 2's table, as a click does."""
    selection = {"rows": [], "columns": [], "cells": [[row, str(column)]]}
    screen.session_state[f"table_{document_id}_2_0"] = {"selection": selection}
    return screen.run()


def test_the_statement_table_is_shown_next_to_its_page(screen):
    assert not screen.exception
    page = next(box for box in screen.selectbox if box.label == "Statement page")
    assert page.format_func(page.value) == "Page 2 · Balance sheet - equity and liabilities"
    [table] = screen.tabs[2].dataframe
    assert len(table.value) == 7  # every row of the table, the one not read included
    assert metric(screen, "Required fields missing") == "1"


def test_a_flagged_amount_shows_why(screen, reviewed_document):
    click(screen, reviewed_document, row=1, column=2)
    assert [error.value for error in screen.error] == [
        "Total assets equal total equity and liabilities (874 050 799 vs 874 050 701)"
    ]


def test_an_amount_not_read_shows_the_reason(screen, reviewed_document):
    click(screen, reviewed_document, row=6, column=2)
    assert "was not read by the pipeline (unknown label)" in screen.warning[-1].value


def test_an_analyst_corrects_adds_and_validates(screen, reviewed_document):
    click(screen, reviewed_document, row=1, column=2)
    screen.text_input(key="correct_amount").input("874 050 799")
    screen.text_input(key="correct_reason").input("Misread digit")
    next(b for b in screen.button if b.label == "Save the correction").click().run()
    assert not screen.exception
    assert [error.value for error in screen.error] == []  # it balances now

    screen.text_input(key="add_amount").input("293 152 000")
    next(b for b in screen.button if b.label == "Add the value").click().run()
    assert metric(screen, "Required fields missing") == "0"

    next(b for b in screen.button if b.label == "Validate the document").click().run()
    assert screen.success[-1].value.startswith("Validated")


def test_a_file_uploaded_twice_names_the_document_already_there():
    client = ApiClient(TestClient(app))
    content = b"%PDF-1.7\n" + uuid.uuid4().bytes
    first = client.upload("report.pdf", content)
    with pytest.raises(ApiError) as refused:
        client.upload("copy.pdf", content)
    assert refused.value.document_id == first
    assert str(refused.value) == f"This file was already uploaded as document {first}."


def test_the_scanned_list_does_not_show_digital_documents(screen, reviewed_document):
    assert screen.sidebar.radio[0].value == DIGITAL_DOCUMENTS  # the document's own list
    screen.sidebar.radio[0].set_value(SCANNED_DOCUMENTS).run()
    listed = next(box for box in screen.sidebar.selectbox if box.label == "Document").options
    assert not any(option.startswith(f"#{reviewed_document} ") for option in listed)


def test_the_first_tab_shows_what_docling_read(screen):
    read = screen.tabs[1]
    page = next(box for box in read.selectbox if box.label == "Page")
    assert page.format_func(page.value) == (
        "Page 2 · Balance sheet - equity and liabilities · digital · 1 table(s)"
    )
    [table] = read.dataframe
    assert table.value.values.tolist()[1] == ["total_equity_and_liabilities", "874 050 701"]


def test_a_document_is_deleted_from_the_screen(screen, reviewed_document):
    screen.button(key="delete_document").click().run()
    assert not screen.exception
    listed = [b for b in screen.sidebar.selectbox if b.label == "Document"]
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
        text(FRENCH, "tab.read"),
        text(FRENCH, "tab.processed"),
    ]
    assert metric(screen, "Valeurs") == "10"  # the label is French, the count unchanged
