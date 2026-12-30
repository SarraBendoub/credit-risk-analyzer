from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from credit_risk.pipeline.metadata import REAL, Column
from credit_risk.pipeline.values import map_statements, table_rows
from credit_risk.pipeline.word_tables import (
    Box,
    holds_stuck_signs,
    loses_rows,
    split_merged_labels,
    split_merged_rows,
    table_from_characters,
)
from credit_risk.statement_types import get_statement_type

WIDTH = 4.0  # width of one character
SPACE = 2.4  # a space inside a label or a number, as in the PDFs seen


def line(top: float, *words: tuple[float, str]) -> list[Box]:
    """Characters of one printed line: each word starts at its x, spaces are small gaps."""
    characters = []
    for x, text in words:
        for character in text:
            if character == " ":
                x += SPACE
                continue
            characters.append(Box(character, x, top, x + WIDTH, top + 8))
            x += WIDTH
    return characters


def ends_at(right: float, text: str) -> tuple[float, str]:
    """A right-aligned amount: the x where it must start to end at `right`."""
    width = sum(SPACE if c == " " else WIDTH for c in text)
    return right - width, text


COLUMN_2024, COLUMN_2023 = 440.0, 512.0


def cells_of(table: dict) -> list[list[str]]:
    return [[cell.text for cell in row] for row in table_rows(table)]


# Ordinary rows: a column is only recognized when at least 3 amounts end at its edge.
BASE_ROWS = [
    line(130, (95, "Revenus"), (338, "17"), ends_at(COLUMN_2024, "293 152"),
         ends_at(COLUMN_2023, "288 366")),
    line(160, (95, "Charges de personnel"), (338, "19"),
         ends_at(COLUMN_2024, "2 602 133"), ends_at(COLUMN_2023, "2 481 705")),
    line(190, (95, "Total"), ends_at(COLUMN_2024, "2 895 285"),
         ends_at(COLUMN_2023, "2 770 071")),
]  # fmt: skip
FIRST_ROW = 4  # after the header and the base rows


def income_statement(*rows: list[Box]) -> dict:
    header = line(100, (90, "Notes"), ends_at(COLUMN_2024, "31/12/2024"),
                  ends_at(COLUMN_2023, "31/12/2023"))  # fmt: skip
    characters = [*header, *(c for row in [*BASE_ROWS, *rows] for c in row)]
    table = table_from_characters(characters)
    assert table is not None
    return table


def test_rows_and_columns_are_rebuilt_from_positions():
    assert cells_of(income_statement())[1:] == [
        ["Revenus", "17", "293 152", "288 366"],
        ["Charges de personnel", "19", "2 602 133", "2 481 705"],
        ["Total", "", "2 895 285", "2 770 071"],
    ]


def test_a_sign_printed_apart_joins_its_amount_and_a_lone_dash_is_zero():
    table = income_statement(
        # Servicom: "-" far left of the amount is its sign
        line(220, (95, "Resultat"), (364, "-"), ends_at(COLUMN_2024, "2 620 113"),
             (455, "-"), ends_at(COLUMN_2023, "2 611 651")),
        # a dash alone in the 2024 column is zero; the 2023 amount has a sign
        line(250, (95, "Achats"), (414, "-"), (455, "-"), ends_at(COLUMN_2023, "7 787")),
    )  # fmt: skip
    assert cells_of(table)[FIRST_ROW:] == [
        ["Resultat", "", "- 2 620 113", "- 2 611 651"],
        ["Achats", "", "-", "- 7 787"],
    ]


def test_an_amount_shifted_right_goes_to_its_nearest_column():
    table = income_statement(
        # bold total row printed 22 points right of its column
        line(220, (95, "Resultat Net"), ends_at(COLUMN_2024 + 2, "3 063 371"),
             ends_at(COLUMN_2023 + 22, "3 299 345")),
    )  # fmt: skip
    assert cells_of(table)[FIRST_ROW] == ["Resultat Net", "", "3 063 371", "3 299 345"]


def test_an_amount_between_two_columns_is_not_placed():
    table = income_statement(
        line(220, (95, "Divers"), ends_at(476, "8 903")),  # halfway: 36 points from each
    )  # fmt: skip
    row = cells_of(table)[FIRST_ROW]
    assert row[2:] == ["", ""]  # no amount stored for this row


def test_a_page_without_amount_columns_gives_no_table():
    assert table_from_characters(line(100, (95, "Rapport du commissaire aux comptes"))) is None


def test_a_rebuilt_table_is_read_like_a_docling_table():
    table = income_statement(
        line(220, (95, "Résultat net de l'exercice"), (364, "-"),
             ends_at(COLUMN_2024, "3 063 371"), (455, "-"),
             ends_at(COLUMN_2023, "3 299 345")),
    )  # fmt: skip
    columns = [Column(REAL, date(2024, 12, 31)), Column(REAL, date(2023, 12, 31))]
    mapping = map_statements(
        [(4, "income_statement", [table], columns)], get_statement_type("non_financial")
    )
    values = {(v.field, v.column): v.value for v in mapping.values}
    assert values[("net_income", columns[0])] == Decimal("-3063371")
    assert values[("revenue", columns[1])] == Decimal("288366")


SERVICOM = Path("data/test/servicom_efd311221.pdf")


@pytest.mark.real_pdfs
@pytest.mark.skipif(not SERVICOM.is_file(), reason="the evaluation PDFs are not available")
def test_servicom_income_statement_is_rebuilt():
    # Docling keeps this table as a single cell: its structure model loops on it.
    from credit_risk.pipeline.digital import read_pdf

    page = read_pdf(str(SERVICOM), 4, 4)[4]
    rows = {row[0]: row[2:] for row in cells_of(page.tables[0]) if row[0]}
    assert rows["Revenus"] == ["293 152", "288 366"]
    assert rows["Achats consommés"] == ["-", "- 7 787"]
    assert rows["Résultat Net"] == ["- 3 063 371", "- 3 299 345"]


def docling_cell(row: int, column: int, text: str, position: list[float]) -> dict:
    return {"row": row, "column": column, "text": text, "position": position}


def test_a_label_merged_across_two_rows_is_split():
    # Carthage: one tall label cell, the amounts of the second line without a label
    characters = [
        *line(707, (95, "Total des actifs courants"), ends_at(COLUMN_2024, "255 785 890")),
        *line(737, (95, "TOTAL DES ACTIFS"), ends_at(COLUMN_2024, "874 050 799")),
    ]
    table = {"rows": 2, "columns": 3, "cells": [
        docling_cell(0, 0, "Total des actifs courants TOTAL DES ACTIFS", [95, 707, 210, 745]),
        docling_cell(0, 2, "255 785 890", [390, 707, 440, 715]),
        docling_cell(1, 2, "874 050 799", [390, 737, 440, 745]),
    ]}  # fmt: skip
    assert split_merged_labels(table, characters) == ["TOTAL DES ACTIFS"]
    assert cells_of(table) == [
        ["Total des actifs courants", "", "255 785 890"],
        ["TOTAL DES ACTIFS", "", "874 050 799"],
    ]


def test_a_label_written_on_two_lines_is_kept_whole():
    # A long label wraps; its amounts are on its last line, no row below it lacks a label.
    characters = [
        *line(300, (95, "Encaissements provenant de la cession")),
        *line(312, (95, "d'immobilisations corporelles"), ends_at(COLUMN_2024, "48 500")),
        *line(340, (95, "Total"), ends_at(COLUMN_2024, "90 000")),
    ]
    label = "Encaissements provenant de la cession d'immobilisations corporelles"
    table = {"rows": 2, "columns": 3, "cells": [
        docling_cell(0, 0, label, [95, 300, 300, 320]),
        docling_cell(0, 2, "48 500", [410, 312, 440, 320]),
        docling_cell(1, 0, "Total", [95, 340, 120, 348]),
        docling_cell(1, 2, "90 000", [410, 340, 440, 348]),
    ]}  # fmt: skip
    assert split_merged_labels(table, characters) == []
    assert cells_of(table)[0][0] == label


def test_no_label_is_made_up_when_no_line_sits_at_the_amounts():
    # Servicom: the amounts of the row without label are inside the label box, but no
    # printed label line is at their height.
    characters = line(600, (95, "Autres Actifs courants"), ends_at(COLUMN_2024, "1 257 857"))
    table = {"rows": 2, "columns": 3, "cells": [
        docling_cell(0, 0, "Autres Actifs courants", [95, 600, 200, 625]),
        docling_cell(0, 2, "1 257 857", [400, 600, 440, 608]),
        docling_cell(1, 2, "34 012 755", [400, 615, 440, 623]),
    ]}  # fmt: skip
    assert split_merged_labels(table, characters) == []
    assert cells_of(table)[1][0] == ""


def test_a_label_on_two_lines_around_its_amounts_is_joined():
    table = income_statement(
        line(220, (95, "Total des capitaux propres avant")),
        line(226, (338, "9"), ends_at(COLUMN_2024, "59 250 392"),
             ends_at(COLUMN_2023, "68 889 298")),
        line(232, (95, "affectation")),
    )  # fmt: skip
    assert cells_of(table)[FIRST_ROW:] == [
        ["Total des capitaux propres avant affectation", "9", "59 250 392", "68 889 298"],
    ]


def test_a_title_above_an_unlabelled_row_is_not_joined_to_it():
    table = income_statement(
        line(220, (95, "Actifs courants")),
        line(240, ends_at(COLUMN_2024, "59 250 392"), ends_at(COLUMN_2023, "68 889 298")),
        line(260, (95, "Stocks")),
    )  # fmt: skip
    assert ["", "", "59 250 392", "68 889 298"] in cells_of(table)


def test_a_page_whose_printed_rows_are_missing_is_noticed():
    characters = [
        character
        for k, amount in enumerate(["11 111 111", "22 222 222", "33 333 333", "44 444 444"])
        for character in line(100 + 20 * k, (95, "Total"), ends_at(COLUMN_2024, amount))
    ]

    def table(*amounts: str) -> dict:
        return {"cells": [docling_cell(k, 1, text, []) for k, text in enumerate(amounts)]}

    assert loses_rows([table("11 111 111")], characters)
    # one or two rows outside the table can be a header or a remark, not lost rows
    assert not loses_rows([table("11 111 111", "22 222 222")], characters)


def test_minus_signs_at_the_end_of_the_column_before_are_noticed():
    def table(*texts: str) -> dict:
        return {"cells": [docling_cell(k, 1, text, []) for k, text in enumerate(texts)]}

    assert holds_stuck_signs([table("- 32 857 030 -", "3 063 371 -", "66 053 862 -")])
    assert not holds_stuck_signs([table("- 32 857 030", "3 063 371", "-")])


def test_two_totals_merged_with_their_amounts_are_split():
    # Adwya
    characters = [
        *line(600, (95, "Total des actifs courants"), ends_at(COLUMN_2024, "81 194 997")),
        *line(620, (95, "Total des actifs"), ends_at(COLUMN_2024, "126 860 050")),
        *line(640, (95, "Notes"), ends_at(COLUMN_2024, "12 345")),
    ]
    table = {"rows": 2, "columns": 3, "cells": [
        docling_cell(0, 0, "Total des actifs courants Total des actifs", [95, 600, 210, 628]),
        docling_cell(0, 2, "81 194 997 126 860 050", [380, 600, 440, 628]),
        docling_cell(1, 0, "Notes", [95, 640, 120, 648]),
        docling_cell(1, 2, "12 345", [410, 640, 440, 648]),
    ]}  # fmt: skip
    assert split_merged_rows(table, characters) == 1
    assert cells_of(table) == [
        ["Total des actifs courants", "", "81 194 997"],
        ["Total des actifs", "", "126 860 050"],
        ["Notes", "", "12 345"],
    ]


def test_a_deduction_merged_with_the_net_row_below_is_split():
    # Servicom: read as one row, the receivables kept their gross amount without a warning.
    characters = [
        *line(400, (95, "Clients et comptes rattachés"), ends_at(COLUMN_2024, "10 643 190")),
        *line(412, (95, "Moins: provisions"), ends_at(COLUMN_2024, "(10 214 049)")),
        *line(424, (338, "8"), ends_at(COLUMN_2024, "429 141")),
    ]
    table = {"rows": 2, "columns": 3, "cells": [
        docling_cell(0, 0, "Clients et comptes rattachés", [95, 400, 210, 408]),
        docling_cell(0, 2, "10 643 190", [390, 400, 440, 408]),
        docling_cell(1, 0, "Moins: provisions", [95, 412, 170, 420]),
        docling_cell(1, 1, "8", [338, 424, 342, 432]),
        docling_cell(1, 2, "(10 214 049) 429 141", [380, 412, 440, 432]),
    ]}  # fmt: skip
    assert split_merged_rows(table, characters) == 1
    assert cells_of(table)[1:] == [
        ["Moins: provisions", "", "(10 214 049)"],
        ["", "8", "429 141"],
    ]
    mapping = map_statements(
        [(2, "balance_sheet_assets", [table], [Column(REAL, date(2024, 12, 31))])],
        get_statement_type("non_financial"),
    )
    assert [(v.field, v.value) for v in mapping.values] == [("trade_receivables", Decimal(429141))]


def test_a_label_on_the_row_below_its_amounts_goes_back_to_them():
    # Siphat: the gross amount and the deduction in one row, the deduction's label below
    characters = [
        *line(256, (95, "Immobilisations corporelles"), ends_at(COLUMN_2024, "63 583 726")),
        *line(268, (95, "Moins : amortissements"), ends_at(COLUMN_2024, "(57 142 461)")),
        *line(282, (338, "2"), ends_at(COLUMN_2024, "6 441 265")),
    ]
    table = {"rows": 2, "columns": 3, "cells": [
        docling_cell(0, 0, "Immobilisations corporelles", [95, 256, 210, 264]),
        docling_cell(0, 2, "63 583 726 (57 142 461)", [380, 256, 440, 276]),
        docling_cell(1, 0, "Moins : amortissements", [95, 268, 190, 276]),
        docling_cell(1, 1, "2", [338, 282, 342, 290]),
        docling_cell(1, 2, "6 441 265", [390, 282, 440, 290]),
    ]}  # fmt: skip
    assert split_merged_rows(table, characters) == 1
    assert cells_of(table) == [
        ["Immobilisations corporelles", "", "63 583 726"],
        ["Moins : amortissements", "", "(57 142 461)"],
        ["", "2", "6 441 265"],
    ]


def test_signs_of_two_rows_in_one_cell_go_to_their_rows():
    # Servicom's cash: "- -" beside the closing cash is also the sign of the opening cash.
    characters = [
        *line(698, (95, "Variation"), (364, "-"), ends_at(COLUMN_2024, "32 106")),
        *line(727, (95, "Ouverture"), (364, "-"), ends_at(COLUMN_2024, "798 636")),
        *line(741, (95, "Clôture"), (364, "-"), ends_at(COLUMN_2024, "830 742")),
    ]
    table = {"rows": 2, "columns": 3, "cells": [
        docling_cell(0, 0, "Variation Ouverture", [95, 698, 140, 735]),
        docling_cell(0, 1, "-", [364, 698, 368, 706]),
        docling_cell(0, 2, "32 106 798 636", [400, 698, 440, 735]),
        docling_cell(1, 0, "Clôture", [95, 741, 130, 749]),
        docling_cell(1, 1, "- -", [364, 727, 368, 749]),
        docling_cell(1, 2, "830 742", [400, 741, 440, 749]),
    ]}  # fmt: skip
    assert split_merged_rows(table, characters) == 1
    assert cells_of(table) == [
        ["Variation", "-", "32 106"],
        ["Ouverture", "-", "798 636"],
        ["Clôture", "-", "830 742"],
    ]


def test_a_wrapped_label_with_one_amount_is_not_split():
    characters = [
        *line(300, (95, "Encaissements provenant de la cession")),
        *line(312, (95, "d'immobilisations"), ends_at(COLUMN_2024, "48 500")),
    ]
    table = {"rows": 1, "columns": 3, "cells": [
        docling_cell(0, 0, "Encaissements provenant de la cession d'immobilisations",
                     [95, 300, 300, 320]),
        docling_cell(0, 2, "48 500", [410, 312, 440, 320]),
    ]}  # fmt: skip
    before = cells_of(table)
    assert split_merged_rows(table, characters) == 0
    assert cells_of(table) == before


REPAIRED = [
    ("adwya_efd311221.pdf", 2, "Total des actifs", "126 860 050"),
    ("sotipapier_efd311225.pdf", 3, "Total des capitaux propres avant", "59 250 392"),
    ("siphat_efd311219.pdf", 2, "", "6 441 265"),
    ("servicom_efd311221.pdf", 2, "", "429 141"),
]


@pytest.mark.real_pdfs
@pytest.mark.parametrize(("name", "number", "label", "amount"), REPAIRED)
def test_merged_or_skipped_rows_of_real_statements_are_repaired(name, number, label, amount):
    path = Path("data/test") / name
    if not path.is_file():
        pytest.skip("the evaluation PDFs are not available")
    from credit_risk.pipeline.digital import read_pdf

    page = read_pdf(str(path), number, number)[number]
    rows = [row for table in page.tables for row in cells_of(table) if amount in row]
    assert len(rows) == 1
    assert rows[0][0].startswith(label)
    assert bool(rows[0][0]) == bool(label)  # a net row has no label of its own
