"""Tidying the statement tables: one printed row, one row of the table."""

from datetime import date
from pathlib import Path

import pytest

from credit_risk.pipeline.metadata import REAL, Column
from credit_risk.pipeline.tidy import tidy_tables
from credit_risk.pipeline.values import join_signs, map_statements
from credit_risk.pipeline.word_tables import Box
from credit_risk.statement_types import get_statement_type

WIDTH = 4.0
COLUMNS = [Column(REAL, date(2024, 12, 31)), Column(REAL, date(2023, 12, 31))]


def table(*rows: list[str]) -> dict:
    """A table without positions, as read on a scanned page."""
    cells = [
        {"row": r, "column": c, "text": text, "position": None}
        for r, row in enumerate(rows)
        for c, text in enumerate(row)
        if text
    ]
    return {"rows": len(rows), "columns": len(rows[0]), "cells": cells}


def texts(read: dict) -> list[list[str]]:
    rows = [[""] * read["columns"] for _ in range(read["rows"])]
    for cell in read["cells"]:
        rows[cell["row"]][cell["column"]] = cell["text"]
    return rows


def tidied(*rows: list[str]) -> list[list[str]]:
    read = table(*rows)
    tidy_tables([read])
    return texts(read)


class Page:
    """A digital page: its characters, and cells placed on its lines."""

    def __init__(self) -> None:
        self.characters: list[Box] = []

    def print(self, left: float, top: float, text: str) -> list[float]:
        """Print a text and give its box."""
        for index, letter in enumerate(text):
            if letter != " ":
                x = left + index * WIDTH
                self.characters.append(Box(letter, x, top, x + WIDTH, top + 8))
        return [left, top, left + len(text) * WIDTH, top + 8]


def around(*boxes: list[float]) -> list[float]:
    lefts, tops, rights, bottoms = zip(*boxes, strict=True)
    return [min(lefts), min(tops), max(rights), max(bottoms)]


def cell(row: int, column: int, text: str, position: list[float]) -> dict:
    return {"row": row, "column": column, "text": text, "position": position}


SERVICOM = [
    ["Capital social", "11 874 000", "11 874 000"],
    ["Total des capitaux propres", "12 32 857 030", "29 893 471"],
    ["Emprunts", "13 3 936 920", "5 905 380"],
    ["Fournisseurs", "14 879 867", "977 500"],
    ["Autres passifs courants", "15 25 874 802", "24 739 200"],
    ["Total des passifs", "40 205 586", "38 232 314"],
]


def test_notes_stuck_to_the_amounts_of_a_scan_get_their_own_column():
    assert tidied(*SERVICOM) == [
        ["Capital social", "", "11 874 000", "11 874 000"],
        ["Total des capitaux propres", "12", "32 857 030", "29 893 471"],
        ["Emprunts", "13", "3 936 920", "5 905 380"],
        ["Fournisseurs", "14", "879 867", "977 500"],  # not fourteen million
        ["Autres passifs courants", "15", "25 874 802", "24 739 200"],
        ["Total des passifs", "", "40 205 586", "38 232 314"],
    ]


def test_a_few_unreadable_amounts_are_not_notes():
    rows = SERVICOM[:4]  # two cells only: not enough to say they are notes
    assert tidied(*rows) == rows


def test_notes_that_do_not_follow_one_another_are_not_notes():
    rows = [list(row) for row in SERVICOM]
    rows[1][1] = "18 32 857 030"
    assert tidied(*rows) == rows


def test_a_digit_read_on_the_next_row_goes_back_to_its_amount():
    # Office Plast: the "1" of "1 699" was read at the start of the amount below.
    page = Page()
    minority, group = page.print(0, 0, "Intérêts"), page.print(0, 20, "Résultat")
    first, second = page.print(300, 0, "  1 699"), page.print(300, 20, "101 621")
    rest = [first[0] + 4 * WIDTH, *first[1:]]  # the box of "699" only
    read = {
        "rows": 2,
        "columns": 2,
        "cells": [
            cell(0, 0, "Intérêts", minority),
            cell(0, 1, "699", rest),
            cell(1, 0, "Résultat", group),
            cell(1, 1, "1 101 621", around(first, second)),
        ],
    }
    tidy_tables([read], page.characters)
    assert texts(read) == [["Intérêts", "1 699"], ["Résultat", "101 621"]]


def test_digits_that_are_not_those_printed_are_left_alone():
    page = Page()
    first, second = page.print(300, 0, "  1 699"), page.print(300, 20, "101 621")
    read = {
        "rows": 2,
        "columns": 2,
        "cells": [
            cell(0, 0, "Intérêts", page.print(0, 0, "Intérêts")),
            cell(0, 1, "699", [first[0] + 4 * WIDTH, *first[1:]]),
            cell(1, 0, "Résultat", page.print(0, 20, "Résultat")),
            cell(1, 1, "7 101 621", around(first, second)),
        ],
    }
    tidy_tables([read], page.characters)
    assert texts(read) == [["Intérêts", "699"], ["Résultat", "7 101 621"]]


def test_a_label_on_two_lines_is_one_row():
    # Air Liquide: the note is beside the first line, the amounts beside the second.
    assert tidied(
        ["Décaissements en faveur de l'Etat (impôts et", "(22)", "", ""],
        ["taxes)", "", "<4 434 599>", "< 5 151 509>"],
        ["Acquisition d'immobilisations", "", "-4 341 224", "-6 366 836"],
        ["financières", "", "", ""],
    ) == [
        ["Décaissements en faveur de l'Etat (impôts et taxes)", "(22)",
         "<4 434 599>", "< 5 151 509>"],
        ["Acquisition d'immobilisations financières", "", "-4 341 224", "-6 366 836"],
    ]  # fmt: skip


def test_rows_of_their_own_are_not_joined():
    rows = [
        ["Variation des :", "", ""],
        ["stocks", "100 000", "200 000"],
        ["créances", "300 000", "400 000"],
        ["Autres variations", "", ""],
        ["- dettes", "500 000", "600 000"],
    ]
    assert tidied(*rows) == rows


def test_an_amount_printed_on_two_lines_is_joined():
    assert tidied(
        ["Encaissements", "49 775 857", "85 175 098"],
        ["Décaissements en faveur des fournisseurs", "< 20 459", ""],
        ["d'exploitation et du personnel", "226>", "<48 588 457>"],
    )[1] == [
        "Décaissements en faveur des fournisseurs d'exploitation et du personnel",
        "< 20 459 226>",
        "<48 588 457>",
    ]


def test_section_titles_in_their_own_column_get_their_row():
    assert tidied(
        ["", "", "Notes", "2024"],
        ["ACTIFS LIÉS AUX", "Stocks", "5", "62 937 256"],
        ["ACTIVITÉS COURANTES", "Moins : provisions", "", "-87 695"],
        ["", "", "", "62 849 561"],
        ["", "Clients et comptes rattachés", "6", "426 594"],
        ["", "Autres actifs courants", "7", "4 924 363"],
        ["", "Total des actifs courants", "", "68 337 562"],
    ) == [
        ["", "Notes", "2024"],
        ["ACTIFS LIÉS AUX ACTIVITÉS COURANTES", "", ""],
        ["Stocks", "5", "62 937 256"],
        ["Moins : provisions", "", "-87 695"],
        ["", "", "62 849 561"],
        ["Clients et comptes rattachés", "6", "426 594"],
        ["Autres actifs courants", "7", "4 924 363"],
        ["Total des actifs courants", "", "68 337 562"],
    ]


def test_a_lost_space_is_put_back_when_a_sum_confirms_the_amount():
    # Essoukna (OCR): each of the three amounts is in a printed sum.
    amounts = [
        row[1]
        for row in tidied(
            ["Emprunts", "12329 096"],
            ["Autres passifs financiers", "369 663"],
            ["Provisions", "1003 805"],
            ["Total des passifs non courants", "13702 564"],
        )
    ]
    assert amounts == ["12 329 096", "369 663", "1 003 805", "13 702 564"]


@pytest.mark.parametrize(
    "rows",
    [
        # Telnet: a lost decimal point, not a lost space; the amount is -1 375.600.
        (["Immobilisations", "90 176.200"], ["Provisions", "-1 375600"], ["Net", "88 800.600"]),
        # No sum to confirm it.
        (["Revenus", "2702 744"], ["Autres produits", "11 103"], ["Stocks", "281 850"]),
        # A space that is not between two thousands: a digit is missing.
        (["Revenus", "10 081 389"], ["Autres produits", "696 48"], ["Total", "10 777 870"]),
    ],
)
def test_an_amount_no_sum_confirms_stays_as_printed(rows):
    assert tidied(*rows) == list(rows)


def test_a_note_read_with_an_amount_gets_its_column():
    page = Page()
    label = page.print(40, 100, "Remboursements")
    note = page.print(200, 100, "8-3")
    first = page.print(40, 120, "Acquisitions")
    both = around(page.print(200, 120, "1-1 & 1-2"), page.print(300, 120, "(497 124)"))
    read = {"rows": 2, "columns": 3, "cells": [
        cell(0, 0, "Remboursements 8-3", around(label, note)),
        cell(0, 1, "(278 188)", page.print(300, 100, "(278 188)")),
        cell(0, 2, "(10 872)", page.print(400, 100, "(10 872)")),
        cell(1, 0, "Acquisitions", first),
        cell(1, 1, "1-1 & 1-2 (497 124)", both),
        cell(1, 2, "(791 227)", page.print(400, 120, "(791 227)")),
    ]}  # fmt: skip
    tidy_tables([read], page.characters)
    assert texts(read) == [
        ["Remboursements", "8-3", "(278 188)", "(10 872)"],
        ["Acquisitions", "1-1 & 1-2", "(497 124)", "(791 227)"],
    ]


def test_words_read_at_the_end_of_another_label_go_back():
    # Siphat: "Autres actifs" was read with the total above.
    page = Page()
    read = {"rows": 2, "columns": 2, "cells": [
        cell(0, 0, "Total des actifs non courants Autres actifs",
             page.print(40, 100, "Total des actifs non courants")),
        cell(0, 1, "10 228 122", page.print(300, 100, "10 228 122")),
        cell(1, 0, "courants", page.print(40, 140, "Autres actifs courants")),
        cell(1, 1, "1 259 221", page.print(300, 140, "1 259 221")),
    ]}  # fmt: skip
    tidy_tables([read], page.characters)
    assert [row[0] for row in texts(read)] == [
        "Total des actifs non courants",
        "Autres actifs courants",
    ]


def test_two_labels_read_as_one_are_split_when_one_has_no_amount():
    page = Page()  # Eurocycles
    first, second = "Encaissements provenant de cessions", "Décaissements pour acquisitions"
    read = {"rows": 1, "columns": 2, "cells": [
        cell(0, 0, f"{first} {second}",
             around(page.print(40, 100, first), page.print(40, 112, second))),
        cell(0, 1, "66 182", page.print(300, 112, "66 182")),
    ]}  # fmt: skip
    tidy_tables([read], page.characters)
    assert texts(read) == [[first, ""], [second, "66 182"]]


def test_a_sign_column_is_joined_to_its_amounts():
    read = table(
        ["", "", "Exercice", "2024", "2023"],
        ["Résultat net", "", "-", "3 063 371", "- 3 299 345"],
        ["Stocks", "", "", "-", "-"],
        ["Clients", "26", "-", "348 680", "343 163"],
    )
    joined = join_signs(read, COLUMNS)
    assert texts(joined) == [
        ["", "", "Exercice 2024", "2023"],
        ["Résultat net", "", "- 3 063 371", "- 3 299 345"],
        ["Stocks", "", "-", "-"],
        ["Clients", "26", "- 348 680", "343 163"],
    ]
    # A column of dashes that is one of the periods holds zeros, not signs.
    zeros = table(["Clients", "-", "348 680"], ["Stocks", "-", "343 163"])
    assert join_signs(zeros, COLUMNS) is zeros


def test_the_net_row_of_an_unknown_row_is_not_given_to_the_field_above():
    # AMS: the net amount names the row that is deducted from, not "Autres actifs courants".
    read = table(
        ["Autres actifs courants", "2 966 145", "2 485 146"],
        ["Valeurs mobilières", "1 062 544", "932 416"],
        ["Moins : Provisions", "-10 000", "-10 000"],
        ["Valeurs mobilières nettes", "1 052 544", "922 416"],
    )
    mapping = map_statements(
        [(1, "balance_sheet_assets", [read], COLUMNS)], get_statement_type("non_financial")
    )
    assert [(v.field, v.raw_text) for v in mapping.values] == [
        ("other_current_assets", "2 966 145"),
        ("other_current_assets", "2 485 146"),
    ]


REAL_ROWS = [
    ("air_liquide_efi300625.pdf", 5, "< 20 459 226>", "Décaissements en faveur des fournisseurs"),
    ("siphat_efd311219.pdf", 2, "1 259 221", "Autres actifs courants"),
    ("stip_efd311224.pdf", 3, "-85 273 366", "Résultats reportés"),
    ("ams_efc311219.pdf", 4, "(497 124)", "Décaissements affectés à l'acquisition"),
]  # fmt: skip


@pytest.mark.real_pdfs
@pytest.mark.parametrize(("name", "number", "amount", "label"), REAL_ROWS)
def test_real_statements_are_tidied(name, number, amount, label):
    path = Path("data/test") / name
    if not path.is_file():
        pytest.skip("the evaluation PDFs are not available")
    from credit_risk.pipeline.digital import read_pdf

    page = read_pdf(str(path), number, number)[number]
    rows = [row for read in page.tables for row in texts(read) if amount in row]
    assert rows and rows[0][0].startswith(label)


def test_amounts_read_beside_the_next_label_go_back_to_their_own():
    # City Cars: a net row without label took the label below, and shifted the next rows.
    page = Page()
    rows = [("Provisions", "29 069"), ("", "112 874 812"), ("Clients", "15 959 950")]
    places = [
        (page.print(0, 20 * i, label) if label else None, page.print(300, 20 * i, amount))
        for i, (label, amount) in enumerate(rows)
    ]
    read = {
        "rows": 3,
        "columns": 2,
        "cells": [
            cell(0, 0, "Provisions", places[0][0]),
            cell(0, 1, "29 069", places[0][1]),
            cell(1, 0, "Clients", places[2][0]),
            cell(1, 1, "112 874 812", places[1][1]),
            cell(2, 1, "15 959 950", places[2][1]),
        ],
    }
    tidy_tables([read], page.characters)
    assert texts(read) == [list(row) for row in rows]


def test_a_row_cut_down_to_its_note_is_read_again_on_the_page():
    page = Page()
    rows = [["Ventes", "R-1", "1 000"], ["Achats", "R-2", "2 000"], ["Frais", "R-3", "3 000"]]
    rows.append(["Total", "R-4", "6 000"])
    cells = []
    for index, row in enumerate(rows):
        for column, text in enumerate(row):
            place = page.print(200 * column, 20 * index, text)
            if index < 3 or column == 1:
                cells.append(cell(index, column, text, place))
    read = {"rows": 4, "columns": 3, "cells": cells}
    tidy_tables([read], page.characters)
    assert texts(read) == rows


def test_two_amounts_in_one_cell_are_parted_when_there_is_one_way_only():
    rows = [["Emprunts", "34 976 060", "27 746 669"]] * 3  # Simpar
    assert tidied(*rows, ["TOTAL", "", "96 719 928 75 936 408"])[-1] == [
        "TOTAL",
        "96 719 928",
        "75 936 408",
    ]
    several = ["TOTAL", "", "21 718 975 561 292 100"]
    assert tidied(*rows, several)[-1] == several


def test_cells_read_above_their_label_go_back_beside_it():
    page = Page()  # City Cars
    gross, net = page.print(300, 0, "112 903 881"), page.print(300, 40, "112 874 812")
    read = {
        "rows": 4,
        "columns": 3,
        "cells": [
            cell(0, 1, "A - 4", page.print(200, 0, "A - 4")),
            cell(0, 2, "(29 069)", page.print(300, 20, "(29 069)")),
            cell(1, 0, "Stocks", page.print(0, 0, "Stocks")),
            cell(1, 2, "112 903 881", gross),
            cell(2, 0, "Provisions", page.print(0, 20, "Provisions")),
            cell(3, 2, "112 874 812", net),
        ],
    }
    tidy_tables([read], page.characters)
    assert texts(read) == [
        ["Stocks", "A - 4", "112 903 881"],
        ["Provisions", "", "(29 069)"],
        ["", "", "112 874 812"],
    ]
