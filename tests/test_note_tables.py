"""Tests of the rows of the wide note tables, written with the names of their columns."""

from credit_risk.agent.note_tables import rows_of_table, with_tables


def table(rows: list[list[str]], spans: dict[tuple[int, int], int] | None = None) -> dict:
    """A table as the pipeline saves it."""
    spans = spans or {}
    cells = [
        {"row": r, "column": c, "column_span": spans.get((r, c), 1), "text": text}
        for r, row in enumerate(rows)
        for c, text in enumerate(row)
        if text
    ]
    return {"rows": len(rows), "columns": len(rows[0]), "cells": cells}


LOANS = table(
    [
        ["", "Solde au 31/12/2022", "", "Solde au 31/12/2023", ""],
        ["", "Echéances à +1 an", "Echéances à -1 an", "Echéances à +1 an", "Echéances à -1 an"],
        ["BH", "46 654 353", "3 772 876", "42 860 081", "4 096 588"],
        ["ATB", "6 325 581", "930 233", "-", "930 233"],
    ],
    {(0, 1): 2, (0, 3): 2},
)


def test_a_title_over_several_columns_names_each_of_them():
    text = with_tables("Emprunts\nBH 46 654 353 3 772 876 42 860 081 4 096 588", [LOANS])
    assert text.split("\n") == [
        "Emprunts",
        "BH : Solde - Echéances à +1 an 46 654 353 [2022] ; Solde - Echéances à -1 an 3 772 876 "
        "[2022] ; Solde - Echéances à +1 an 42 860 081 [2023] ; Solde - Echéances à -1 an "
        "4 096 588 [2023]",
    ]


def test_an_empty_cell_does_not_shift_the_next_columns():
    line = with_tables("ATB 6 325 581 930 233 - 930 233", [LOANS])
    assert line.endswith("Solde - Echéances à -1 an 930 233 [2023]")
    assert "+1 an 930 233" not in line


def test_tables_side_by_side_give_one_line_each():
    management = table(
        [
            ["Produits", "31.12.2023", "31.12.2022", "Charges", "31.12.2023", "31.12.2022"],
            ["Production", "90 179 178", "98 534 727", "Achats", "60 681 119", "61 653 014"],
        ]
    )
    text = with_tables(
        "Production 90 179 178 98 534 727 Achats 60 681 119 61 653 014", [management]
    )
    assert text.split("\n") == [
        "Production : 90 179 178 [2023] ; 98 534 727 [2022]",
        "Achats : 60 681 119 [2023] ; 61 653 014 [2022]",
    ]


def test_printed_rows_merged_in_one_cell_stay_as_printed():
    merged = table(
        [
            ["Libellé", "Brut", "Net"],
            ["CA Local CA Export", "394 486 850 88 900 280", "404 456 653 104 268 029"],
            ["Autres", "3 829 578", "5 230 902"],
        ]
    )
    assert list(rows_of_table(merged).values()) == ["Autres : Brut 3 829 578 ; Net 5 230 902"]


def test_columns_that_cannot_be_told_apart_leave_the_text():
    unnamed = table([["Libellé", "", ""], ["BH", "3 772 876", "4 096 588"]])
    printed = "BH 3 772 876 4 096 588"
    assert with_tables(printed, [unnamed]) == printed


def test_a_line_that_fits_two_different_rows_stays_as_printed():
    other = table([["Banque", "Brut", "Net"], ["Autre", "3 772 876", "4 096 588"]])
    first = table([["Banque", "Entrée", "Sortie"], ["BH", "3 772 876", "4 096 588"]])
    printed = "BH 3 772 876 4 096 588"
    assert with_tables(printed, [first, other]) == printed


def test_a_number_before_the_label_is_not_an_amount():
    numbered = table([["", "", "Acquisitions", "Cessions"], ["1.1", "Logiciels", "338 461", "120"]])
    assert with_tables("1.1 Logiciels 338 461 120", [numbered]) == (
        "Logiciels : Acquisitions 338 461 ; Cessions 120"
    )
