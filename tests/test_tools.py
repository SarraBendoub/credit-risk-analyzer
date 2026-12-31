from datetime import date
from decimal import Decimal

import pytest
from conftest import PERIOD
from sqlalchemy import select

from credit_risk.agent.tools import (
    LINES,
    ToolError,
    get_ratios,
    get_values,
    plain_line,
    ratio_change,
    search_notes,
    with_columns,
)
from credit_risk.db.models import Document, ExtractedValue, NoteChunk, Page
from credit_risk.db.session import SessionLocal

LAST_YEAR = date(2022, 12, 31)


@pytest.fixture
def session(reviewed_document):
    """The reviewed document of conftest, with last year's current assets and liabilities
    (current ratio 1.00x) and two note passages."""
    with SessionLocal() as session:
        session.add_all(
            ExtractedValue(
                document_id=reviewed_document,
                field=field,
                period_end=LAST_YEAR,
                value=Decimal(amount),
                raw_text=amount,
                page_number=2,
                source="rule",
            )
            for field, amount in [
                ("current_assets_total", "100"),
                ("current_liabilities_total", "100"),
            ]
        )
        session.add_all(
            [
                NoteChunk(
                    document_id=reviewed_document,
                    page_number=21,
                    heading="X. ENGAGEMENTS HORS BILAN",
                    text="Une hypothèque de premier rang garantit le crédit.",
                ),
                NoteChunk(
                    document_id=reviewed_document,
                    page_number=10,
                    heading="II-4 Stocks",
                    text="Les stocks sont valorisés au coût moyen pondéré.",
                ),
            ]
        )
        session.flush()
        session.info["document_id"] = reviewed_document
        yield session
        session.rollback()


def test_values_come_with_their_page_and_status_latest_period_first(session):
    values = get_values(session, session.info["document_id"])
    assert [figure.period_end for figure in values.figures][0] == PERIOD
    assert values.figures[-1].period_end == LAST_YEAR
    # Pro forma columns are left out: the pro forma revenue of the fixture is not there.
    assert ("revenue", PERIOD) not in {(f.field, f.period_end) for f in values.figures}
    assets = next(f for f in values.figures if f.field == "total_assets" and f.period_end == PERIOD)
    assert assets.document_id == session.info["document_id"]
    assert (assets.printed, assets.page, assets.accepted) == ("874 050 799", 2, False)
    assert assets.label and assets.dinars == "874 050 799"


def test_asked_fields_and_period_and_the_missing_ones(session):
    values = get_values(session, session.info["document_id"], ["total_assets", "revenue"], PERIOD)
    assert [(f.field, f.period_end) for f in values.figures] == [("total_assets", PERIOD)]
    assert values.missing == ["revenue"]


def test_amounts_in_dinars_follow_the_unit(session):
    session.get(Document, session.info["document_id"]).unit = "thousand_dinars"
    [figure] = get_values(session, session.info["document_id"], ["net_income"], PERIOD).figures
    assert (figure.printed, figure.unit, figure.dinars) == (
        "12 500 000",
        "thousand_dinars",
        "12 500 000 000",
    )
    session.get(Document, session.info["document_id"]).unit = None
    [figure] = get_values(session, session.info["document_id"], ["net_income"], PERIOD).figures
    assert figure.dinars is None


def test_a_wrong_argument_tells_what_to_ask(session):
    document_id = session.info["document_id"]
    with pytest.raises(ToolError, match="Known fields: .*total_assets"):
        get_values(session, document_id, ["turnover"])
    with pytest.raises(ToolError, match="Periods: 2023-12-31, 2022-12-31"):
        get_values(session, document_id, period_end=date(2020, 12, 31))
    with pytest.raises(ToolError, match="Known ratios: .*current_ratio"):
        get_ratios(session, document_id, ["roe"])
    with pytest.raises(ToolError, match="no document"):
        get_values(session, document_id + 10_000)
    with pytest.raises(ToolError, match="empty"):
        search_notes(session, document_id, "  ", None)


def test_ratios_are_written_by_code_with_their_change_and_figures(session):
    [now, before] = get_ratios(session, session.info["document_id"], ["current_ratio"])
    assert (now.period_end, now.value) == (PERIOD, "1,20x")  # 301 000 000 / 250 000 000
    assert (now.previous_period, now.previous_value, now.change) == (LAST_YEAR, "1,00x", "+20,4 %")
    assert [(f.field, f.page) for f in now.figures] == [
        ("current_assets_total", 2),
        ("current_liabilities_total", 2),
    ]
    assert not now.accepted
    assert (before.period_end, before.previous_period, before.change) == (LAST_YEAR, None, None)
    [english] = get_ratios(session, session.info["document_id"], ["current_ratio"], "en")[:1]
    assert english.value == "1.20x"


def test_a_ratio_is_accepted_when_all_its_figures_are(session):
    document_id = session.info["document_id"]
    assets, liabilities = (
        session.scalars(
            select(ExtractedValue).where(
                ExtractedValue.document_id == document_id,
                ExtractedValue.period_end == PERIOD,
                ExtractedValue.field == field,
            )
        ).one()
        for field in ("current_assets_total", "current_liabilities_total")
    )
    assets.accepted = True
    session.flush()
    assert not get_ratios(session, document_id, ["current_ratio"])[0].accepted
    liabilities.accepted = True
    session.flush()
    [now, before] = get_ratios(session, document_id, ["current_ratio"])
    assert now.accepted and not before.accepted


def test_a_ratio_without_value_says_why(session):
    [margin, _] = get_ratios(session, session.info["document_id"], ["operating_margin"])
    assert margin.period_end == PERIOD
    assert margin.value is None and margin.change is None
    assert "revenue" in margin.missing and "revenue" in margin.reason


def test_notes_search_returns_passages_with_their_page(session):
    [passage] = search_notes(session, session.info["document_id"], "Quelles hypothèques ?", None)
    assert (passage.page, passage.heading) == (21, "X. ENGAGEMENTS HORS BILAN")
    assert passage.document_id == session.info["document_id"]
    assert "hypothèque" in passage.text


@pytest.mark.parametrize(
    ("now", "before", "unit", "text"),
    [
        (0.4376, 0.4672, "percent", "-2,9 points"),  # 43,8 % and 46,7 % as shown
        (-0.10, 0.05, "percent", "-15,0 points"),
        (1.5, 1.2, "ratio", "+25,0 %"),
        (1.5, None, "percent", None),
        (1.5, 0, "ratio", None),
    ],
)
def test_a_percentage_changes_in_points(now, before, unit, text):
    assert ratio_change(now, before, unit, "fr") == text


def test_the_whole_note_is_given_not_the_piece_found(session):
    # The table is cut in two passages: the total is in the second one.
    document = Document(file_path="a.pdf", file_hash="whole-note", status="awaiting_review")
    session.add(document)
    session.flush()
    for text in ("Désignation 2023 2022\nEmprunts Amen Bank 5 000 4 000", "Total 7 000 6 000"):
        session.add(
            NoteChunk(document_id=document.id, page_number=9, heading="B-10 Emprunts", text=text)
        )
    session.flush()
    notes = search_notes(session, document.id, "Combien doit-elle à Amen Bank ?", None)
    assert [note.page for note in notes] == [9]
    assert notes[0].text.splitlines()[1:] == [
        "Emprunts Amen Bank : 5 000 [2023] ; 4 000 [2022]",
        "Total : 7 000 [2023] ; 6 000 [2022]",
    ]


def test_the_note_whose_row_is_named_is_given_first(session):
    document = session.get(Document, session.info["document_id"])
    for number in range(12):  # a long note that repeats the name, as for related parties
        text = f"Filiale Services : créance, facture et convention de services numéro {number}."
        session.add(NoteChunk(document_id=document.id, page_number=9, heading="B.9", text=text))
    row = "| Filiale Services | 43 536 075 | 65 832 823 |"
    session.add(NoteChunk(document_id=document.id, page_number=4, heading="B.4 CLIENTS", text=row))
    session.flush()
    notes = search_notes(session, document.id, "Quelle créance sur Filiale Services ?", None)
    assert notes[0].page == 4
    # A note named by the topic of the question is enough: no row is searched.
    notes = search_notes(session, document.id, "Filiale Services ?", None, headings="stocks")
    assert notes[0].page == 10


def test_notes_never_indexed_are_not_an_empty_answer(reviewed_document):
    with SessionLocal() as session, pytest.raises(ToolError, match="not indexed"):
        search_notes(session, reviewed_document, "garanties", None)


def test_the_notes_and_lines_named_by_the_topic_are_given(session):
    document = Document(file_path="b.pdf", file_hash="named-note", status="awaiting_review")
    session.add(document)
    session.flush()
    for heading, text in (("B.4 STOCKS", "Moins : Provisions 951 101"), ("B.5", "Clients")):
        session.add(NoteChunk(document_id=document.id, page_number=21, heading=heading, text=text))
    cash_flow = "| Dividendes versés aux actionnaires | | (29 405 593) |\n| Capital | | 5 000 |"
    for number, kind, text in (
        (1, "other", "Dividendes versés"),
        (5, "cash_flow_statement", cash_flow),
    ):
        session.add(
            Page(
                document_id=document.id,
                number=number,
                is_scanned=False,
                text=text,
                statement_type=kind,
            )
        )
    session.flush()
    found = search_notes(session, document.id, "hypothèques", None, r"\bstocks\b", "dividendes")
    assert [(p.page, p.heading, p.text) for p in found] == [
        (5, LINES, "Dividendes versés aux actionnaires (29 405 593)"),
        (21, "B.4 STOCKS", "Moins : Provisions 951 101"),
    ]


def test_a_statement_line_has_the_year_of_each_amount():
    years = ["2023", "2022"]
    assert (
        with_columns("Dividendes - (240 000)", years) == "Dividendes : - [2023] ; (240 000) [2022]"
    )
    assert with_columns("Dividendes 5 000", years).endswith("(colonnes dans l'ordre : 2023, 2022)")
    assert plain_line("| Dividendes | - | &lt;240 000&gt; |", "divid") == "Dividendes - (240 000)"
