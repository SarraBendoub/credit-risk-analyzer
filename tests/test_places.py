"""Tests of the search of the amounts of an answer on a notes page."""

import pytest

from credit_risk.pipeline.places import amounts_of, place_of
from credit_risk.pipeline.straighten import on_the_leaning_page
from credit_risk.pipeline.word_tables import Box


def table(rows: list[list[str]], top: float = 100) -> dict:
    """A table whose cells are 80 points wide and 10 high, on rows 20 points apart."""
    cells = [
        {"row": r, "column": c, "text": text,
         "position": [100 * c, top + 20 * r, 100 * c + 80, top + 20 * r + 10]}
        for r, row in enumerate(rows)
        for c, text in enumerate(row)
        if text
    ]  # fmt: skip
    return {"rows": len(rows), "columns": len(rows[0]), "cells": cells}


LOANS = table([["Banque", "31/12/2022", "31/12/2023"], ["BH", "3 772 876", "4 096 588,000"]])


def line(text: str, top: float, left: float = 0) -> list[Box]:
    """The characters of a printed line, 5 points each, spaces left out as in a PDF."""
    return [
        Box(letter, left + 5 * i, top, left + 5 * i + 4.9, top + 8)
        for i, letter in enumerate(text)
        if letter != " "
    ]


def test_dates_years_and_pages_are_not_amounts():
    answer = "Au 31/12/2023, l'emprunt BH vaut 4 096 588 DT, soit 12,5 % (page 26), contre 2022."
    assert amounts_of(answer) == {"4096588", "125"}


def test_the_cell_of_the_amount_is_found_with_its_table_and_titles():
    place = place_of("Il reste 4 096 588 DT à payer (page 26).", [LOANS], [])
    assert place.amounts == [(200, 120, 280, 130)]
    assert place.area == (0, 100, 280, 130)
    assert place.titles == 110


def test_the_table_with_the_most_amounts_is_chosen():
    other = table([["Total", "2023"], ["Emprunts", "4 096 588"]], top=400)
    place = place_of("De 3 772 876 à 4 096 588 DT.", [other, LOANS], [])
    assert len(place.amounts) == 2 and place.area[1] == 100


def test_without_a_table_the_printed_lines_around_the_amount_are_given():
    page = [
        *line("Un autre paragraphe", 20),
        *line("Libellé", 200),
        *line("2023", 200, left=200),
        *line("Clients", 220),
        *line("28 519 027", 220, left=200),
    ]
    place = place_of("Les clients valent 28 519 027 DT.", [], page)
    assert place.area[1] == 200  # from the titles, not from the paragraph far above
    assert place.amounts == [(200, 220, 249.9, 228)]


def test_an_amount_that_is_not_on_the_page_has_no_place():
    assert place_of("Le total est de 999 999 DT.", [LOANS], line("Clients 28 519 027", 20)) is None
    assert place_of("L'information n'est pas dans le document.", [LOANS], []) is None


def test_a_leaning_page_is_shown_level():
    def leaning(row: int, column: int, text: str) -> dict:
        x, y = 100 + 150 * column, 200 + 20 * row
        centre = on_the_leaning_page([x - 30, y - 5, x + 30, y + 5], 2, (600, 800))
        return {"row": row, "column": column, "text": text, "position": centre}

    rows = [["Loyer", "3 947 559", "3 776 012"], ["Entretien", "5 165 554", "3 978 326"]] * 3
    cells = [leaning(r, c, text) for r, row in enumerate(rows) for c, text in enumerate(row)]
    scan = {"rows": 6, "columns": 3, "cells": cells}
    place = place_of("L'entretien a coûté 5 165 554 DT.", [scan], [], (600, 800))
    assert place.lean == pytest.approx(2, abs=0.05)
    assert place.amounts[0] == pytest.approx((220, 215, 280, 225), abs=0.5)
    assert place_of("5 165 554 DT", [scan], []).lean == 0  # a digital page does not lean
