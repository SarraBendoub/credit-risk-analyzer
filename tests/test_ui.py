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
from credit_risk.ui.review import HIGHLIGHT, flagged_first, highlight, table_rows, value_label

APP = str(Path(api_client.__file__).with_name("app.py"))


def a_value(status: str, label: str = "Total des actifs", **changes) -> dict:
    value = {
        "id": 1,
        "label": label,
        "period_end": "2023-12-31",
        "column_type": "real",
        "raw_text": "874 050 799",
        "page_number": 2,
        "source": "rule",
        "check_status": status,
    }
    return {**value, **changes}


def test_flagged_values_come_first_in_page_order():
    values = [
        a_value("passed", "A"),
        a_value("failed", "B"),
        a_value("unchecked", "C"),
        a_value("failed", "D"),
    ]
    assert [value["label"] for value in flagged_first(values)] == ["B", "D", "A", "C"]


def test_a_value_is_named_with_its_column_and_amount_as_printed():
    assert value_label(a_value("failed")) == "⚠ Total des actifs · 2023-12-31 = 874 050 799"
    pro_forma = a_value("passed", column_type="pro_forma")
    assert value_label(pro_forma) == "Total des actifs · 2023-12-31 (pro_forma) = 874 050 799"


def test_the_table_shows_amounts_as_printed():
    assert table_rows([a_value("failed")]) == [
        {
            "Check": "⚠ failed",
            "Field": "Total des actifs",
            "Period": "2023-12-31",
            "Column": "real",
            "Amount": "874 050 799",
            "Page": 2,
            "Source": "rule",
        }
    ]


def png(width: int, height: int) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (width, height), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def test_the_box_of_a_value_is_framed_at_the_image_scale():
    image = highlight(png(200, 200), [40, 50, 60, 55], scale=2)
    # The box (80, 100)-(120, 110) in pixels, with a margin of 6 pixels.
    assert image.getpixel((74, 105)) == HIGHLIGHT
    assert image.getpixel((100, 94)) == HIGHLIGHT
    assert image.getpixel((100, 105)) == (255, 255, 255)  # the amount stays readable


def test_a_value_without_a_box_shows_the_plain_page():
    image = highlight(png(50, 50), None, scale=2)
    assert image.getcolors() == [(50 * 50, (255, 255, 255))]


@pytest.fixture
def screen(reviewed_document, monkeypatch) -> AppTest:
    """The review screen on the reviewed document, calling the API in this process."""
    monkeypatch.setattr(api_client, "make_client", lambda: ApiClient(TestClient(app)))
    screen = AppTest.from_file(APP, default_timeout=30)
    screen.session_state["document_id"] = reviewed_document
    return screen.run()


def metric(screen: AppTest, label: str) -> str:
    return next(m.value for m in screen.metric if m.label == label)


def test_flagged_values_are_visible_at_a_glance(screen):
    assert not screen.exception
    assert metric(screen, "Required fields missing") == "1"
    assert metric(screen, "Flagged by the checks") != "0"
    reviewed = screen.main.selectbox[0]
    # The first value offered for review is a flagged one, with the reason it is flagged.
    assert reviewed.value["check_status"] == "failed"
    assert [error.value for error in screen.error] == [
        "The number is not found in the text of its page"
    ]
    reviewed.select(next(v for v in reviewed.options if "actifs · 2023" in v)).run()
    assert [error.value for error in screen.error] == [
        "Total assets equal total equity and liabilities (874 050 799 vs 874 050 701)"
    ]
    assert screen.button[-1].disabled  # validation waits for the missing revenue


def test_an_analyst_corrects_adds_and_validates(screen):
    wrong = next(
        value
        for value in screen.main.selectbox[0].options
        if value.startswith("⚠ Total des capitaux propres et des passifs · 2023")
    )
    screen.main.selectbox[0].select(wrong).run()
    screen.text_input(key="correct_amount").input("874 050 799")
    screen.text_input(key="correct_reason").input("Misread digit")
    screen.button(key="FormSubmitter:correction-Save the correction").click().run()
    assert not screen.exception
    assert not any(
        option.startswith("⚠ Total des capitaux propres et des passifs · 2023")
        for option in screen.main.selectbox[0].options
    )

    screen.text_input(key="add_amount").input("293 152 000")
    screen.button(key="FormSubmitter:add_value-Add the value").click().run()
    assert metric(screen, "Required fields missing") == "0"

    screen.button[-1].click().run()
    assert screen.success[-1].value.startswith("Validated")


def test_a_file_uploaded_twice_names_the_document_already_there():
    client = ApiClient(TestClient(app))
    content = b"%PDF-1.7\n" + uuid.uuid4().bytes
    first = client.upload("report.pdf", content)
    with pytest.raises(ApiError) as refused:
        client.upload("copy.pdf", content)
    assert refused.value.document_id == first
    assert str(refused.value) == f"This file was already uploaded as document {first}."
