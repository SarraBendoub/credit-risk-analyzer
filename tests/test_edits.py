"""The analyst corrects a statement table: what changes, and what stays."""

import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from credit_risk.api.main import app, cell_grid
from credit_risk.db.models import Correction, Document, ExtractedValue, Page
from credit_risk.db.session import SessionLocal
from credit_risk.pipeline.edits import EditError, edited
from credit_risk.pipeline.steps import run_checks
from credit_risk.ui.review import shown_text

client = TestClient(app)
PERIOD = date(2023, 12, 31)


def box(row: int, column: int) -> list[float]:
    return [100.0 * column, 20.0 * row, 100.0 * column + 80, 20.0 * row + 10]


def table(*rows: list[str]) -> dict:
    cells = [
        {"row": r, "column": c, "text": text, "position": box(r, c)}
        for r, row in enumerate(rows)
        for c, text in enumerate(row)
        if text
    ]
    return {"rows": len(rows), "columns": len(rows[0]), "cells": cells}


@pytest.fixture
def statement(statement_pdf) -> int:
    """An income statement read by the rules, with one label they do not know."""
    rows = table(
        ["", "2023"],
        ["Revenus", "293 152"],
        ["Résultat d'exploitation", "120 000"],
        ["Resultat nef de l'exercice", "90 000"],  # misread
    )
    with SessionLocal() as session:
        document = Document(
            file_path=statement_pdf,
            file_hash=uuid.uuid4().hex,
            status="awaiting_review",
            period_end=PERIOD,
            unit="dinar",
        )
        session.add(document)
        session.flush()
        session.add(
            Page(
                document_id=document.id,
                number=2,
                is_scanned=False,
                text="Revenus 293 152 Résultat d'exploitation 120 000",
                statement_type="income_statement",
                columns=[{"type": "real", "period_end": PERIOD.isoformat()}],
                raw_tables=[rows],
                unmatched_rows=[
                    {
                        "label": "Resultat nef de l'exercice",
                        "amounts": ["90 000"],
                        "reason": "unknown label",
                    }
                ],
            )
        )
        for row, (name, text) in enumerate(
            [("revenue", "293 152"), ("operating_profit", "120 000")], start=1
        ):
            session.add(
                ExtractedValue(
                    document_id=document.id,
                    field=name,
                    period_end=PERIOD,
                    value=Decimal(text.replace(" ", "")),
                    raw_text=text,
                    page_number=2,
                    position={"box": box(row, 1)},
                    source="rule",
                    accepted=True,
                )
            )
        session.flush()
        run_checks(session, document)
        session.commit()
        return document.id


def correct(document_id: int, *cells: tuple[int, int, str], page: int = 2, index: int = 0):
    body = {"cells": [{"row": r, "column": c, "text": text} for r, c, text in cells]}
    return client.put(f"/documents/{document_id}/pages/{page}/tables/{index}", json=body)


def values_of(document_id: int) -> dict[str, dict]:
    return {v["field"]: v for v in client.get(f"/documents/{document_id}/values").json()}


def cells_of(document_id: int) -> list[list[dict]]:
    return client.get(f"/documents/{document_id}/statements").json()[0]["tables"][0]


def test_a_corrected_amount_changes_its_figure_which_waits_for_the_analyst(statement):
    assert correct(statement, (1, 1, "298 152")).status_code == 204
    values = values_of(statement)
    revenue = values["revenue"]
    assert (revenue["value"], revenue["source"]) == ("298152.000", "analyst")
    assert not revenue["accepted"]
    assert revenue["check_status"] != "failed"  # not searched in the text of the PDF
    assert values["operating_profit"]["accepted"]  # the other figures do not change
    cell = cells_of(statement)[1][1]
    assert (cell["text"], cell["printed"]) == ("298 152", "293 152")
    as_read = client.get(f"/documents/{statement}/pages/2").json()["tables"][0][1][1]
    assert as_read["text"] == "293 152"  # what was read from the PDF is still shown
    with SessionLocal() as session:
        kept = session.scalars(
            select(Correction).where(Correction.extracted_value_id == revenue["id"])
        ).all()
    assert [(c.old_value, c.new_value) for c in kept] == [(Decimal(293152), Decimal(298152))]


def test_a_corrected_label_gives_the_figure_it_names(statement):
    correct(statement, (3, 0, "Résultat net de l'exercice"))
    net_income = values_of(statement)["net_income"]
    assert (net_income["value"], net_income["accepted"]) == ("90000.000", False)
    assert net_income["source"] == "rule"  # its amount is the one read from the PDF
    assert all(cell["not_read"] is None for cell in cells_of(statement)[3])
    correct(statement, (3, 0, "Resultat nef de l'exercice"))  # back to what was read
    assert "net_income" not in values_of(statement)
    row = cells_of(statement)[3]
    assert (row[0]["printed"], row[1]["not_read"]) == (None, "unknown label")


def test_a_label_corrected_after_its_amount_moves_the_figure(statement):
    correct(statement, (1, 1, "298 152"))
    correct(statement, (1, 0, "Autres produits d'exploitation"))
    values = values_of(statement)
    assert "revenue" not in values
    assert values["other_operating_income"]["value"] == "298152.000"


@pytest.mark.parametrize("source", ["llm", "analyst"])
def test_a_figure_linked_by_the_llm_or_the_analyst_keeps_its_field_and_sign(statement, source):
    with SessionLocal() as session:
        session.add(
            ExtractedValue(
                document_id=statement,
                field="net_income",
                period_end=PERIOD,
                value=Decimal(-90000),
                raw_text="- 90 000",  # the sign is printed in a column of its own
                page_number=2,
                position={"box": box(3, 1)},
                source=source,
            )
        )
        session.commit()
    correct(statement, (1, 1, "298 152"))
    assert values_of(statement)["net_income"]["value"] == "-90000.000"  # another cell
    correct(statement, (3, 1, "95 000"))
    assert values_of(statement)["net_income"]["value"] == "-95000.000"


def test_what_cannot_be_corrected_is_refused(statement):
    refused = correct(statement, (1, 1, "29x 152"))
    assert refused.status_code == 422 and "not an amount" in refused.json()["detail"]
    assert values_of(statement)["revenue"]["value"] == "293152.000"
    assert correct(statement, (9, 1, "1")).status_code == 422  # no such cell
    assert correct(statement, (1, 1, "1"), index=3).status_code == 422
    assert correct(statement, (1, 1, "1"), page=7).status_code == 404
    with SessionLocal() as session:
        session.get(Document, statement).status = "processing"
        session.commit()
    assert correct(statement, (1, 1, "298 152")).status_code == 409


def test_an_erased_amount_removes_its_figure(statement):
    assert correct(statement, (1, 1, "")).status_code == 204
    assert "revenue" not in values_of(statement)


def test_a_whole_page_is_accepted_at_once(statement):
    correct(statement, (1, 1, "298 152"), (3, 0, "Résultat net de l'exercice"))
    accepted = client.post(f"/documents/{statement}/pages/2/accept")
    assert accepted.json() == {"accepted": 3}
    assert all(value["accepted"] for value in values_of(statement).values())
    assert client.post(f"/documents/{statement}/pages/7/accept").status_code == 404


def test_an_amount_added_in_an_empty_cell_gets_its_place_on_the_page():
    read = table(["Revenus", "293 152"], ["Stocks", ""])
    added = edited(read, {(1, 1): "1 000"})["cells"][-1]
    assert (added["text"], added["printed"], added["position"]) == ("1 000", "", box(1, 1))
    assert len(read["cells"]) == 3  # the table given is not changed
    with pytest.raises(EditError):
        edited(read, {(5, 0): "x"})


def test_amounts_without_a_field_are_written_like_the_others():
    read = table(
        ["", "Notes", "2024"],
        ["Clients", "(13)", "<36 808 536>"],
        ["Moins: provisions", "(14)", "<868 897>"],
        ["Moins: provisions", "", "-"],
    )
    value = SimpleNamespace(id=1, value=Decimal(-36808536), check_status="passed")
    grid = cell_grid(read, {tuple(box(1, 2)): value}, [])
    assert [row[2].amount for row in grid] == [None, -36808536, -868897, None]
    assert [row[1].amount for row in grid] == [None] * 4  # note numbers
    shown = [shown_text(row[2].model_dump(mode="json")) for row in grid]
    assert shown == ["2024", "-36 808 536", "-868 897", "-"]


def test_a_row_printed_without_a_label_shows_the_name_of_its_figure():
    read = table(
        ["Immobilisations corporelles", "309 814"],
        ["Moins : amortissements", "(156 296)"],
        ["", "153 518"],
        ["Immobilisations financières", "724 387"],
        ["Autres immobilisations financières", "28 563"],
        ["", "752 950"],
        ["", "1 699"],  # no figure: nothing is made up
    )
    values = {
        tuple(box(row, 1)): SimpleNamespace(id=row, value=Decimal(1), check_status=None, field=name)
        for row, name in ((2, "tangible"), (5, "financial"))
    }
    names = {
        "tangible": "Immobilisations corporelles",
        "financial": "Immobilisations financières",
    }
    grid = cell_grid(read, values, [], names)
    assert [row[0].added_label for row in grid if not row[0].text] == [
        "Immobilisations corporelles (net)",
        "Immobilisations financières (total)",
        None,
    ]
    assert grid[2][0].text == ""  # the table itself is as printed
    assert shown_text(grid[2][0].model_dump(mode="json")) == "Immobilisations corporelles (net)"
