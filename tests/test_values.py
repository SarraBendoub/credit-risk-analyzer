"""Turning statement table rows into values, on small tables built by hand."""

from datetime import date
from decimal import Decimal

from credit_risk.pipeline.metadata import REAL, VARIATION, Column
from credit_risk.pipeline.values import (
    AMBIGUOUS_LABEL,
    DUPLICATE,
    NO_COLUMNS,
    NO_LABEL,
    UNKNOWN_LABEL,
    UNREADABLE_AMOUNT,
    map_statements,
)
from credit_risk.statement_types import get_statement_type

NON_FINANCIAL = get_statement_type("non_financial")
DEC_2024 = date(2024, 12, 31)
DEC_2023 = date(2023, 12, 31)
TWO_YEARS = [Column(REAL, DEC_2024), Column(REAL, DEC_2023)]
ASSETS = "balance_sheet_assets"
LIABILITIES = "balance_sheet_equity_liabilities"


def table(*rows: list[str]) -> dict:
    """A table in the Docling format saved by the pipeline."""
    cells = [
        {"row": r, "column": c, "text": text}
        for r, row in enumerate(rows)
        for c, text in enumerate(row)
        if text
    ]
    return {"rows": len(rows), "columns": max(len(row) for row in rows), "cells": cells}


def values_of(mapping, period=DEC_2024) -> dict[str, Decimal]:
    return {v.field: v.value for v in mapping.values if v.column.period_end == period}


ASSETS_TABLE = table(
    ["En dinar tunisien", "Notes", "31/12/2024", "31/12/2023"],
    ["ACTIFS NON COURANTS", "", "", ""],
    ["Immobilisations incorporelles", "3.1", "6 086 550", "5 096 783"],
    ["Amt/dép. immobilisations incorporelles", "", "(4 020 398)", "(3 448 888)"],
    ["Total des actifs non courants", "", "122 935 725", "120 015 762"],
    ["ACTIFS COURANTS", "", "", ""],
    ["Stocks", "3.5", "30 000", "-"],
    ["Liquidités et équivalents de liquidités", "3.9", "1 000", "2 000"],
    ["Total des actifs courants", "", "117 159 908", "112 476 406"],
    ["TOTAL ACTIFS", "", "240 095 633", "232 492 168"],
)


def test_rows_become_values_for_each_column():
    mapping = map_statements([(2, ASSETS, [ASSETS_TABLE], TWO_YEARS)], NON_FINANCIAL)

    current = values_of(mapping)
    assert current["intangible_assets"] == Decimal("6086550")
    assert current["non_current_assets_total"] == Decimal("122935725")
    assert current["total_assets"] == Decimal("240095633")
    assert values_of(mapping, DEC_2023)["total_assets"] == Decimal("232492168")


def test_a_value_keeps_its_source():
    mapping = map_statements([(2, ASSETS, [ASSETS_TABLE], TWO_YEARS)], NON_FINANCIAL)
    value = next(v for v in mapping.values if v.field == "intangible_assets")
    assert (value.raw_text, value.page, value.label) == (
        "6 086 550",
        2,
        "Immobilisations incorporelles",
    )
    assert value.column == Column(REAL, DEC_2024)


def test_the_note_column_is_not_read_as_amounts():
    mapping = map_statements([(2, ASSETS, [ASSETS_TABLE], TWO_YEARS)], NON_FINANCIAL)
    assert not any(v.raw_text in ("3.1", "3.5") for v in mapping.values)


def test_a_dash_is_zero_and_an_empty_cell_is_no_value():
    mapping = map_statements([(2, ASSETS, [ASSETS_TABLE], TWO_YEARS)], NON_FINANCIAL)
    assert values_of(mapping, DEC_2023)["inventories"] == 0
    rows = table(
        ["Notes", "2024", "2023"],
        ["Stocks", "30 000", ""],
        ["Total des actifs", "240 000", "230 000"],
    )
    mapping = map_statements([(2, ASSETS, [rows], TWO_YEARS)], NON_FINANCIAL)
    assert "inventories" not in values_of(mapping, DEC_2023)


def test_unknown_labels_are_listed_not_dropped():
    mapping = map_statements([(2, ASSETS, [ASSETS_TABLE], TWO_YEARS)], NON_FINANCIAL)
    unmatched = [(row.label, row.reason) for row in mapping.unmatched]
    assert ("Amt/dép. immobilisations incorporelles", UNKNOWN_LABEL) in unmatched
    row = next(r for r in mapping.unmatched if r.label.startswith("Amt/dép"))
    assert row.amounts == ["(4 020 398)", "(3 448 888)"]
    assert row.page == 2


def test_a_row_without_label_is_listed():
    rows = table(
        ["Notes", "2024", "2023"],
        ["Immobilisations incorporelles", "5 644 913", "3 984 530"],
        ["II.1", "1 664 118", "907 737"],  # SAH: a net subtotal with only a note
    )
    mapping = map_statements([(2, ASSETS, [rows], TWO_YEARS)], NON_FINANCIAL)
    assert [(r.label, r.reason) for r in mapping.unmatched] == [("II.1", NO_LABEL)]


def test_an_unreadable_amount_is_listed():
    rows = table(
        ["Notes", "2024", "2023"],
        ["Total des actifs", "27 365 207 28 052 359", ""],  # two columns in one cell
    )
    mapping = map_statements([(2, ASSETS, [rows], TWO_YEARS)], NON_FINANCIAL)
    assert mapping.values == []
    assert [r.reason for r in mapping.unmatched] == [UNREADABLE_AMOUNT]


def test_the_section_decides_between_two_meanings_of_a_wording():
    # "Autres passifs financiers" is non-current in some statements and current in others.
    rows = table(
        ["Notes", "2024", "2023"],
        ["Passifs non courants", "", ""],
        ["Emprunts", "1 000", "900"],
        ["Autres passifs financiers", "500", "400"],
        ["Passifs courants", "", ""],
        ["Fournisseurs et comptes rattachés", "300", "200"],
        ["Autres passifs financiers", "70", "60"],
    )
    mapping = map_statements([(3, LIABILITIES, [rows], TWO_YEARS)], NON_FINANCIAL)
    current = values_of(mapping)
    assert current["other_non_current_financial_liabilities"] == 500
    assert current["other_current_financial_liabilities"] == 70


def test_a_wording_in_two_sections_without_context_is_ambiguous():
    rows = table(["Notes", "2024", "2023"], ["Autres passifs financiers", "500", "400"])
    mapping = map_statements([(3, LIABILITIES, [rows], TWO_YEARS)], NON_FINANCIAL)
    assert [r.reason for r in mapping.unmatched] == [AMBIGUOUS_LABEL]


def test_the_section_carries_over_to_the_next_page():
    first = table(["Notes", "2024", "2023"], ["Passifs courants", "", ""])
    second = table(["Notes", "2024", "2023"], ["Autres passifs financiers", "70", "60"])
    mapping = map_statements(
        [(3, LIABILITIES, [first], TWO_YEARS), (4, LIABILITIES, [second], TWO_YEARS)],
        NON_FINANCIAL,
    )
    assert values_of(mapping)["other_current_financial_liabilities"] == 70


def test_a_field_found_twice_with_another_value_keeps_the_first():
    rows = table(
        ["Notes", "2024", "2023"],
        ["Capitaux propres part du groupe", "20 590 558", "20 501 716"],
        ["Total des capitaux propres", "22 722 337", "20 513 314"],
    )
    mapping = map_statements([(3, LIABILITIES, [rows], TWO_YEARS)], NON_FINANCIAL)
    assert values_of(mapping)["total_equity"] == Decimal("20590558")
    assert [r.reason for r in mapping.unmatched] == [DUPLICATE, DUPLICATE]


def test_a_variation_column_gives_no_value():
    columns = [*TWO_YEARS, Column(VARIATION, None)]
    rows = table(
        ["Notes", "31/12/2025", "31/12/2024", "Variation"],
        ["Total des actifs", "359 186 454", "350 310 164", "8 876 290"],
    )
    mapping = map_statements([(2, ASSETS, [rows], columns)], NON_FINANCIAL)
    assert len(mapping.values) == 2
    assert all(v.column.type == REAL for v in mapping.values)


def test_columns_that_do_not_fit_are_reported():
    rows = table(["Notes", "2024"], ["Total des actifs", "240 095 633"])
    mapping = map_statements([(2, ASSETS, [rows], TWO_YEARS)], NON_FINANCIAL)
    assert mapping.values == []
    assert [r.reason for r in mapping.unmatched] == [NO_COLUMNS]


def test_a_page_without_columns_is_reported():
    mapping = map_statements([(2, ASSETS, [ASSETS_TABLE], None)], NON_FINANCIAL)
    assert mapping.values == []
    assert [(r.page, r.reason) for r in mapping.unmatched] == [(2, NO_COLUMNS)]


def test_a_note_column_without_header_is_not_read_as_amounts():
    rows = table(
        ["Actifs", "", "2024", "2023"],
        ["Immobilisations incorporelles", "II.1", "100", "90"],
        ["Stocks", "II.2", "300", "280"],
        ["Total des actifs", "", "650", "590"],
    )
    mapping = map_statements([(2, ASSETS, [rows], TWO_YEARS)], NON_FINANCIAL)
    assert values_of(mapping) == {
        "intangible_assets": 100,
        "inventories": 300,
        "total_assets": 650,
    }


def test_a_column_of_small_amounts_is_kept():
    # Statements in thousands of dinars can have amounts of 3 digits or less.
    rows = table(
        ["Notes", "2023", "2022"],
        ["Immobilisations incorporelles", "169", "37"],
        ["Stocks", "300", "280"],
        ["Total des actifs", "650", "590"],
    )
    mapping = map_statements([(2, ASSETS, [rows], TWO_YEARS)], NON_FINANCIAL)
    assert values_of(mapping)["total_assets"] == 650


def test_a_section_column_left_of_the_label():
    # OCR tables (Essoukna) put the section in a column of its own.
    rows = table(
        ["", "", "Notes", "2024", "2023"],
        ["Passifs non courants", "Autres passifs financiers", "", "500", "400"],
        ["Passifs courants", "Fournisseurs et comptes rattachés", "", "300", "200"],
        ["", "Autres passifs financiers", "", "70", "60"],
    )
    mapping = map_statements([(3, LIABILITIES, [rows], TWO_YEARS)], NON_FINANCIAL)
    current = values_of(mapping)
    assert current["other_non_current_financial_liabilities"] == 500
    assert current["trade_payables"] == 300
    assert current["other_current_financial_liabilities"] == 70


def test_one_misread_amount_does_not_lose_the_others_of_the_row():
    rows = table(
        ["Notes", "2024", "2023"],
        ["Total des capitaux propres avant affectation", "26 567 088", "29794 950"],  # OCR
    )
    mapping = map_statements([(3, LIABILITIES, [rows], TWO_YEARS)], NON_FINANCIAL)
    assert values_of(mapping) == {"total_equity": Decimal("26567088")}
    assert values_of(mapping, DEC_2023) == {}
    assert [r.reason for r in mapping.unmatched] == [UNREADABLE_AMOUNT]


def test_an_extra_number_column_on_the_left_is_dropped():
    # Plain note numbers look like amounts; the page has two columns, so the
    # last two amount columns are the values.
    notes_as_numbers = table(
        ["", "", "2024", "2023"],
        ["Stocks", "5", "30 000", "25 000"],
        ["Total des actifs courants", "6", "117 159 908", "112 476 406"],
    )
    mapping = map_statements([(2, ASSETS, [notes_as_numbers], TWO_YEARS)], NON_FINANCIAL)
    assert values_of(mapping)["inventories"] == Decimal("30000")
    assert values_of(mapping, DEC_2023)["current_assets_total"] == Decimal("112476406")


CASH_FLOW = "cash_flow_statement"
SIGN_COLUMNS_TABLE = table(  # Servicom prints each sign in a column of its own
    ["", "Notes", "", "décembre 2024", "", "31/12/2023"],
    ["Flux de trésorerie affectés aux activités d'investissement", "", "", "-", "", "29 079"],
    ["Trésorerie au début de l'exercice", "", "-", "798 636", "-", "792 426"],
    ["Trésorerie à la clôture de l'exercice", "31", "-", "830 742", "-", "798 636"],
)


def test_a_sign_printed_in_its_own_column_is_read():
    mapping = map_statements([(5, CASH_FLOW, [SIGN_COLUMNS_TABLE], TWO_YEARS)], NON_FINANCIAL)
    current, previous = values_of(mapping), values_of(mapping, DEC_2023)
    assert current["cash_at_end"] == Decimal("-830742")
    assert previous["cash_at_beginning"] == Decimal("-792426")
    assert current["investing_cash_flow"] == 0  # a dash in the amount column is still zero
    assert previous["investing_cash_flow"] == Decimal("29079")  # no sign printed
    value = next(v for v in mapping.values if v.field == "cash_at_end")
    assert (value.raw_text, value.label) == ("- 830 742", "Trésorerie à la clôture de l'exercice")


def test_a_lone_dash_among_amounts_is_zero_not_a_sign():
    rows = table(  # Unimed: "-" is the current year's zero, not the sign of 9 274 059
        ["Notes", "2024", "2023"],
        ["Liquidités et équivalents de liquidités", "-", "9 274 059"],
        ["Stocks", "200 700", "-"],
        ["Total des actifs", "240 000", "230 000"],
    )
    mapping = map_statements([(2, ASSETS, [rows], TWO_YEARS)], NON_FINANCIAL)
    assert values_of(mapping)["cash"] == 0
    assert values_of(mapping, DEC_2023)["cash"] == Decimal("9274059")


def test_an_amount_after_a_stuck_dash_is_not_guessed():
    rows = table(  # the dash after 3 063 371 is the sign of 3 299 345, or its zero
        ["", "Notes", "", "2024", "2023"],
        ["Résultat de l'exercice", "", "-", "3 063 371 -", "3 299 345"],
        ["Capital social", "", "-", "1 000", "1 000"],
        ["Total des capitaux propres", "", "", "2 000", "2 000"],
    )
    mapping = map_statements([(3, LIABILITIES, [rows], TWO_YEARS)], NON_FINANCIAL)
    assert "equity_net_income" not in values_of(mapping)
    assert "equity_net_income" not in values_of(mapping, DEC_2023)
    row = next(r for r in mapping.unmatched if r.label == "Résultat de l'exercice")
    assert (row.reason, row.amounts) == (UNREADABLE_AMOUNT, ["- 3 063 371 -", "3 299 345"])


def test_two_signs_for_one_amount_are_not_guessed():
    rows = table(
        ["", "Notes", "", "2024", "2023"],
        ["Capital social", "", "-", "- 1 000", "1 000"],
        ["Total des capitaux propres", "", "-", "2 000", "2 000"],
    )
    mapping = map_statements([(3, LIABILITIES, [rows], TWO_YEARS)], NON_FINANCIAL)
    assert "share_capital" not in values_of(mapping)
    assert values_of(mapping)["total_equity"] == Decimal("-2000")
