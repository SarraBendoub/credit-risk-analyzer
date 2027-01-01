"""Turning statement table rows into values, on small tables built by hand."""

from datetime import date
from decimal import Decimal

from credit_risk.pipeline.metadata import REAL, VARIATION, Column
from credit_risk.pipeline.values import (
    AMBIGUOUS_LABEL,
    DUPLICATE,
    NO_COLUMNS,
    NO_LABEL,
    STUCK_NOTE,
    UNKNOWN_LABEL,
    UNREADABLE_AMOUNT,
    FieldFinder,
    map_statements,
)
from credit_risk.statement_types import evaluate, get_statement_type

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


def test_a_note_number_stuck_to_the_label_is_left_out():
    # Servicom scan: the OCR read the note number as the end of the label.
    rows = table(
        ["ACTIFS COURANTS", "", "", ""],
        ["Liquidités et équivalents de liquidités 11", "", "28 856", "53 547"],
        ["Dépenses de la zone 11", "", "4 000", "5 000"],
    )
    mapping = map_statements([(2, ASSETS, [rows], TWO_YEARS)], NON_FINANCIAL)
    assert values_of(mapping) == {"cash": Decimal("28856")}
    assert [row.label for row in mapping.unmatched] == ["Dépenses de la zone 11"]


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


def test_a_period_the_header_missed_is_never_given_to_another_year():
    # Cellcom: 2025, 2024 restated and 2024 in the table, two columns read in the header.
    three_periods = table(
        ["", "Notes", "2024", "2023 (*)", "2023"],
        ["Stocks", "5", "30 000", "25 000", "24 000"],
        ["Total des actifs courants", "6", "117 159 908", "112 476 406", "112 000 000"],
        ["TOTAL ACTIFS", "", "240 095 633", "232 492 168", "232 000 000"],
    )
    mapping = map_statements([(2, ASSETS, [three_periods], TWO_YEARS)], NON_FINANCIAL)
    assert mapping.values == []
    assert [row.reason for row in mapping.unmatched] == [NO_COLUMNS]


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


# Gross, deductions, net: the fields hold net amounts (Tunisian balance sheets print assets
# gross, then "Moins : amortissements / provisions", then net).


def assets(*rows: list[str]):
    header = ["Actifs", "Notes", "31/12/2024", "31/12/2023"]
    return map_statements([(2, ASSETS, [table(header, *rows)], TWO_YEARS)], NON_FINANCIAL)


def test_the_net_row_without_label_gives_the_value():
    # SFBT: two deductions, then the net amounts alone on their row.
    mapping = assets(
        ["Immobilisations corporelles", "3", "623 576 361", "596 820 530"],
        ["Moins : Amortissements", "4", "-369 319 899", "-345 360 921"],
        ["Moins : Provisions", "5", "-1 352 711", "-782 787"],
        ["", "", "252 903 751", "250 676 822"],
    )
    assert values_of(mapping) == {"tangible_assets": Decimal("252903751")}
    assert values_of(mapping, DEC_2023) == {"tangible_assets": Decimal("250676822")}
    [value, _] = mapping.values
    assert value.label == "Immobilisations corporelles"  # the net row has none of its own
    assert mapping.unmatched == []  # the gross and deduction rows are details of the net


def test_the_net_row_with_an_unknown_wording_gives_the_value():
    mapping = assets(  # Alkimia
        ["Immobilisations incorporelles", "A1", "1 805 009", "1 805 009"],
        ["Moins : Amortissements des immobilisations incorporelles", "A2", "-1 802 437", "-1"],
        ["Immobilisations incorporelles nettes", "", "2 572", "4 316"],
    )
    assert values_of(mapping) == {"intangible_assets": Decimal("2572")}
    assert mapping.values[0].label == "Immobilisations incorporelles nettes"
    assert mapping.unmatched == []


def test_the_net_row_with_a_wording_of_the_same_field_is_not_a_duplicate():
    mapping = assets(  # TGH: "Valeurs d'exploitation nettes" is a wording of inventories
        ["Stocks", "II-5", "39 147 499", "40 774 895"],
        ["Provision sur stocks", "II-5-1", "-945 918", "-845 918"],
        ["Valeurs d'exploitation nettes", "", "38 201 581", "39 928 977"],
    )
    assert values_of(mapping) == {"inventories": Decimal("38201581")}
    assert mapping.unmatched == []


def test_an_unknown_gross_row_takes_the_field_of_its_net_row():
    mapping = assets(  # Alkimia: "AV" stuck to the gross label
        ["Clients et comptes rattachés AV", "A9", "26 209 247", "22 302 198"],
        ["Moins : Provisions pour dépréciation des comptes clients", "A10", "-9 193 708", "-1"],
        ["Clients et comptes rattachés nets", "", "17 015 539", "13 098 505"],
    )
    assert values_of(mapping) == {"trade_receivables": Decimal("17015539")}
    assert mapping.unmatched == []


def test_the_extra_rows_of_a_group_are_part_of_its_net_amount():
    mapping = assets(  # TGH: the net covers both gross rows
        ["Immobilisations financières", "II-3", "14 974 736", "11 238 693"],
        ["Titres mis en équivalence", "II-3-3", "1 342 806", "1 348 703"],
        ["Provisions sur immobilisations financières", "II-3-4", "-173 823", "-203 823"],
        ["Immobilisations financières nettes", "", "16 143 718", "12 383 573"],
    )
    assert values_of(mapping) == {"financial_assets": Decimal("16143718")}
    assert mapping.unmatched == []


def test_each_group_has_its_own_net_row():
    mapping = assets(
        ["Immobilisations incorporelles", "1", "5 577 515", "5 239 053"],
        ["Moins : Amortissements", "2", "-5 077 943", "-4 976 481"],
        ["", "", "499 572", "262 572"],
        ["Immobilisations corporelles", "3", "623 576 361", "596 820 530"],
        ["Moins : Amortissements", "4", "-369 319 899", "-345 360 921"],
        ["", "", "254 256 462", "251 459 609"],
        ["Total des actifs immobilisés", "", "254 756 034", "251 722 181"],
    )
    assert values_of(mapping) == {
        "intangible_assets": Decimal("499572"),
        "tangible_assets": Decimal("254256462"),
        "fixed_assets_total": Decimal("254756034"),
    }


def test_without_a_net_row_the_gross_amount_stays_and_the_deduction_is_listed():
    # Office Plast prints no net row: the gross amount is kept, and the subtotal check
    # flags it for the analyst. No amount is calculated: every value is printed.
    mapping = assets(
        ["Immobilisations incorporelles", "AC01", "710 983", "676 278"],
        ["Moins : Amortissements", "AC02", "-460 477", "-329 145"],
        ["Immobilisations corporelles", "AC03", "30 531 335", "29 106 574"],
        ["Moins : Amortissements,", "AC04", "-13 725 146", "-12 319 179"],
    )
    assert values_of(mapping) == {
        "intangible_assets": Decimal("710983"),
        "tangible_assets": Decimal("30531335"),
    }
    assert [(row.label, row.reason) for row in mapping.unmatched] == [
        ("Moins : Amortissements", UNKNOWN_LABEL),
        ("Moins : Amortissements,", UNKNOWN_LABEL),  # the last one, at the end of the table
    ]


def test_deductions_only_apply_to_the_statements_that_declare_them():
    # In the cash flow statement, "Amortissements et provisions" is a line of its own.
    cash_flow = table(
        ["", "Notes", "31/12/2024", "31/12/2023"],
        ["Flux de trésorerie provenant de l'exploitation", "", "1 000", "900"],
        ["Amortissements et provisions", "", "200", "150"],
        ["", "", "1 200", "1 050"],
    )
    mapping = map_statements([(5, "cash_flow_statement", [cash_flow], TWO_YEARS)], NON_FINANCIAL)
    assert values_of(mapping) == {"operating_cash_flow": Decimal("1000")}
    assert [row.reason for row in mapping.unmatched] == [UNKNOWN_LABEL, NO_LABEL]


def test_a_field_split_over_rows_takes_their_printed_total():
    # Poulina: the heading names the group, its rows are parts, the row without label
    # is their total, to the dinar.
    mapping = assets(
        ["Immobilisations financières", "", "", ""],
        ["Immobilisations financières", "", "724 387 854", "626 361 589"],
        ["Autres Immobilisations financières", "", "28 563 430", "10 589 403"],
        ["", "2", "752 951 284", "636 950 993"],  # as printed: rounding, one dinar off
    )
    assert values_of(mapping) == {"financial_assets": Decimal("752951284")}
    assert values_of(mapping, DEC_2023) == {"financial_assets": Decimal("636950993")}
    assert mapping.values[0].label == "Immobilisations financières"
    assert mapping.unmatched == []  # the parts are details of the total


def test_a_row_without_label_that_is_not_the_sum_is_not_taken():
    mapping = assets(
        ["Immobilisations financières", "", "", ""],
        ["Immobilisations financières", "", "724 387 854", "626 361 589"],
        ["Autres Immobilisations financières", "", "28 563 430", "10 589 403"],
        ["", "2", "752 951 284", "636 950 994"],  # two dinars off: more than rounding
    )
    assert values_of(mapping) == {"financial_assets": Decimal("724387854")}
    assert [row.reason for row in mapping.unmatched] == [UNKNOWN_LABEL, NO_LABEL]


def test_without_a_heading_naming_the_field_no_total_is_taken():
    # The row without label may total other things than the field: nothing is guessed.
    mapping = assets(
        ["Immobilisations financières", "", "724 387 854", "626 361 589"],
        ["Autres Immobilisations financières", "", "28 563 430", "10 589 403"],
        ["", "2", "752 951 284", "636 950 992"],
    )
    assert values_of(mapping) == {"financial_assets": Decimal("724387854")}
    assert [row.reason for row in mapping.unmatched] == [UNKNOWN_LABEL, NO_LABEL]


def test_a_total_missing_in_one_column_is_not_taken():
    mapping = assets(
        ["Immobilisations financières", "", "", ""],
        ["Immobilisations financières", "", "724 387 854", "626 361 589"],
        ["Autres Immobilisations financières", "", "28 563 430", "10 589 403"],
        ["", "2", "752 951 284", ""],
    )
    assert values_of(mapping) == {"financial_assets": Decimal("724387854")}


def test_a_label_read_as_two_rows_is_joined_when_the_whole_is_known():
    # Elbene: the second line alone names another field, the net income in equity.
    rows = table(
        ["Notes", "2024", "2023"],
        ["Total des capitaux propres avant", "", ""],
        ["résultat de l'exercice", "26 882 546", "7 856 992"],
        ["Résultat net de l'exercice", "(24 476 773)", "(9 984 308)"],
        ["Passifs", "", ""],
        ["Total des passifs", "105 840 884", "78 622 965"],  # a title is not part of a label
    )
    mapping = map_statements([(3, LIABILITIES, [rows], TWO_YEARS)], NON_FINANCIAL)
    assert values_of(mapping) == {
        "equity_before_net_income": Decimal("26882546"),
        "equity_net_income": Decimal("-24476773"),
        "total_liabilities": Decimal("105840884"),
    }


def test_an_income_statement_by_function_is_read():
    # Air Liquide, Sitex, Artes: charges by function (cost of sales, distribution...)
    # instead of by nature (purchases, staff, depreciation).
    rows = table(
        ["Notes", "2024", "2023"],
        ["Revenus", "36 808 536", "37 119 208"],
        ["Coût des ventes", "<32 150 794>", "<30 863 798>"],
        ["Marge brute", "4 657 742", "6 255 410"],
        ["Autres produits d'exploitation (*)", "2 004 929", "1 937 635"],
        ["Frais de distribution", "<1 408 828>", "<1 257 520>"],
        ["Frais d'administration (*)", "<3 558 977>", "<3 670 525>"],
        ["Autres charges d'exploitation", "<520 025>", "<331 005>"],
        ["Résultat d'exploitation", "1 174 841", "2 933 995"],
        ["Produits financiers nets", "2 320 989", "3 526 771"],
        ["Produits des participations", "14 998 800", "12 748 980"],
    )
    mapping = map_statements([(4, "income_statement", [rows], TWO_YEARS)], NON_FINANCIAL)
    assert mapping.unmatched == []
    current = values_of(mapping)
    assert current["cost_of_sales"] == Decimal("-32150794")
    assert current["participation_income"] == Decimal("14998800")
    known = NON_FINANCIAL.values_for_formulas({k: float(v) for k, v in current.items()})
    for check in NON_FINANCIAL.checks:
        if check.id in ("gross_margin_adds_up", "operating_profit_by_function_adds_up"):
            assert evaluate(check.left, known) == evaluate(check.right, known)


def test_a_section_title_read_with_its_first_row_is_told_apart():
    # Air Liquide, scanned: without it, two debts were missing and the debt was too low.
    read = table(
        ["Passifs", "", ""],
        ["Passifs non courants Emprunts", "476 025", "501 128"],
        ["Autres passifs financiers", "9 726 141", "9 616 386"],
    )
    mapping = map_statements([(3, LIABILITIES, [read], TWO_YEARS)], NON_FINANCIAL)
    assert values_of(mapping) == {
        "long_term_borrowings": Decimal(476025),
        "other_non_current_financial_liabilities": Decimal(9726141),
    }
    assert not mapping.unmatched


def test_letters_the_ocr_takes_for_one_another_do_not_hide_a_label():
    finder = FieldFinder(get_statement_type("non_financial"), "cash_flow_statement")
    for label in (
        "Flux de trésorerle provenant de (affecté à) l'exploitation",
        "Fiux de trésorerie provenant des activités d'exploitation",
    ):
        assert finder.find(label) == ("operating_cash_flow", None)
    assert finder.find("Flux de trésorerie provenant des placements")[0] is None


def test_several_notes_stuck_to_a_label_are_left_out():
    finder = FieldFinder(get_statement_type("non_financial"), "income_statement")
    assert not finder.knows("Charges de personnel 211 22")
    assert finder.knows(STUCK_NOTE.sub("", "Charges de personnel 211 22"))


def test_a_plural_or_an_apostrophe_lost_does_not_hide_a_label():
    finder = FieldFinder(get_statement_type("non_financial"), "income_statement")
    assert finder.find("RESULTAT DES ACTIVITES ORDINAIRE AVANT IMPOT")[0] == "profit_before_tax"
    finder = FieldFinder(get_statement_type("non_financial"), "cash_flow_statement")
    assert finder.find("Trésorerie à la clôture de lexercice")[0] == "cash_at_end"


def test_notes_written_with_a_spaced_dash_are_notes():
    mapping = assets(["Stocks", "A - 4", "102 092 300", "112 903 881"])  # City Cars
    assert values_of(mapping) == {"inventories": Decimal("102092300")}


def test_an_abbreviated_provision_is_followed_by_the_net_row():
    mapping = assets(  # AeTECH
        ["Stocks", "", "1 175 846", "1 162 049"],
        ["Prov : Stocks", "", "(682 346)", "(646 609)"],
        ["", "3", "493 501", "515 440"],
    )
    assert values_of(mapping) == {"inventories": Decimal("493501")}


def test_the_part_of_the_group_comes_before_the_result_of_the_whole():
    rows = table(  # Délice
        ["Résultat Net de l'exercice", "104 578 028", "100 839 566"],
        ["Part revenant aux intérêts minoritaires", "(3 564 657)", "(3 058 199)"],
        ["Résultat net consolidé (part revenant au groupe)", "101 013 371", "97 781 367"],
    )
    mapping = map_statements([(4, "income_statement", [rows], TWO_YEARS)], NON_FINANCIAL)
    assert values_of(mapping)["net_income"] == Decimal("101013371")
    assert {row.reason for row in mapping.unmatched} == {DUPLICATE}


def test_two_notes_in_one_cell_are_not_part_of_the_label():
    rows = table(["Trésorerie à la fin de l'exercice", "F-14 F-15", "-421 706", "-341 492"])
    mapping = map_statements([(5, "cash_flow_statement", [rows], TWO_YEARS)], NON_FINANCIAL)
    assert values_of(mapping) == {"cash_at_end": Decimal("-421706")}  # MPBS
