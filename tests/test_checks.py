from datetime import date
from decimal import Decimal

from credit_risk.pipeline.checks import (
    ANALYST,
    FAILED,
    NUMBER_IN_SOURCE,
    PASSED,
    UNCHECKED,
    UNIT_PLAUSIBLE,
    CheckedValue,
    accounting_checks,
    in_source_text,
    run_checks,
    unit_plausible,
    value_status,
)
from credit_risk.pipeline.metadata import DINAR, THOUSAND_DINARS
from credit_risk.statement_types import get_statement_type

NON_FINANCIAL = get_statement_type("non_financial")
DEC_2023, DEC_2022 = date(2023, 12, 31), date(2022, 12, 31)


def value(field: str, amount: str, period=DEC_2023, page_text: str | None = None) -> CheckedValue:
    text = amount if page_text is None else page_text
    digits = amount.replace(" ", "").replace(",", ".").replace("(", "-").replace(")", "")
    digits = Decimal(0) if digits == "-" else Decimal(digits)
    return CheckedValue(field, period, "real", digits, amount, text)


BALANCED = [  # Carthage Cement, 2023
    value("total_assets", "874 050 799"),
    value("total_equity_and_liabilities", "874 050 799"),
]


def outcome_of(check: str, outcomes):
    return next(o for o in outcomes if o.check == check)


def test_a_balance_sheet_that_balances_passes():
    result = outcome_of("balance_sheet_balances", accounting_checks(NON_FINANCIAL, BALANCED))
    assert result.passed
    assert result.fields == ("total_assets", "total_equity_and_liabilities")
    assert result.detail == {"left": 874050799.0, "right": 874050799.0}


def test_a_difference_above_one_dinar_fails_and_names_its_fields():
    values = [BALANCED[0], value("total_equity_and_liabilities", "874 050 701")]
    result = outcome_of("balance_sheet_balances", accounting_checks(NON_FINANCIAL, values))
    assert not result.passed
    assert result.detail == {"left": 874050799.0, "right": 874050701.0}


def test_rounding_of_one_dinar_passes():
    values = [BALANCED[0], value("total_equity_and_liabilities", "874 050 800")]
    assert outcome_of("balance_sheet_balances", accounting_checks(NON_FINANCIAL, values)).passed


def test_a_missing_optional_field_counts_as_zero_and_is_not_listed():
    values = [  # no extraordinary items: net income is the profit after tax
        value("profit_after_tax", "12 500"),
        value("net_income", "12 500"),
    ]
    result = outcome_of("net_income_adds_up", accounting_checks(NON_FINANCIAL, values))
    assert result.passed
    assert result.fields == ("net_income", "profit_after_tax")


def test_each_column_is_checked_on_its_own():
    values = [*BALANCED, value("total_assets", "862 091 632", DEC_2022)]
    outcomes = accounting_checks(NON_FINANCIAL, values)
    # 2022 has no total equity and liabilities: its check cannot be calculated
    assert [(o.check, o.period_end) for o in outcomes if o.check == "balance_sheet_balances"] == [
        ("balance_sheet_balances", DEC_2023)
    ]


def test_a_number_is_found_in_its_page_whatever_its_format():
    page = "| Total des actifs | 874 050 799 | 862 091 632 |"
    checked = [
        value("total_assets", "874 050 799", page_text=page),
        value("net_income", "- 3 063 371", page_text="Résultat Net  - 3 063 371  - 3 299 345"),
        value("cash", "(4 020 398)", page_text="Amortissements | (4 020 398)"),
        value("revenue", "5 577 515,245", page_text="Revenus | 5 577 515,245"),
    ]
    assert all(o.passed for o in in_source_text(checked))


def test_a_number_made_of_pieces_of_two_cells_is_not_in_its_page():
    # Docling's fast mode cut "2 396 333" into "396" and "2 333"; a value read from such
    # cells is not printed on the page.
    page = "| Charges financières nettes | 22 - | 2 396 333 | 2 573 541 |"
    result = in_source_text([value("net_financial_expenses", "396 2 333", page_text=page)])
    assert [o.passed for o in result] == [False]
    assert result[0].check == NUMBER_IN_SOURCE


def test_a_number_inside_a_longer_one_is_not_found():
    page = "| Capital | 11 000 | 1 000 000 |"
    assert not in_source_text([value("share_capital", "1 000", page_text=page)])[0].passed


def test_the_end_of_a_longer_number_is_not_found():
    # Land'Or page 2: "372 385" is the end of "49 372 385", not an amount of the page.
    page = "| Total des Stocks | | 49 372 385 | 48 023 218 |"
    assert not in_source_text([value("inventories", "372 385", page_text=page)])[0].passed
    assert not in_source_text([value("inventories", "372.385", page_text="49.372.385")])[0].passed
    assert in_source_text([value("inventories", "49 372 385", page_text=page)])[0].passed


def test_a_number_after_a_note_in_its_own_cell_is_found():
    page = "| Stocks | 3 | 49 372 385 |"  # the bar keeps the note apart
    assert in_source_text([value("inventories", "49 372 385", page_text=page)])[0].passed


def test_a_dash_read_as_zero_is_not_searched():
    assert in_source_text([value("inventories", "-", page_text="Stocks | - | -")]) == []


def test_a_value_typed_by_the_analyst_is_not_searched_in_its_page():
    typed = CheckedValue("revenue", DEC_2023, "real", Decimal(293152), "293152", "", ANALYST)
    assert in_source_text([typed]) == []


def test_a_plausible_total_in_dinars_passes():
    result = unit_plausible(NON_FINANCIAL, BALANCED, DINAR)
    assert [(o.check, o.passed) for o in result] == [(UNIT_PLAUSIBLE, True)]


def test_a_total_read_in_the_wrong_unit_fails():
    # Carthage prints dinars; read as thousands, its total would be 874 billion dinars.
    assert not unit_plausible(NON_FINANCIAL, BALANCED, THOUSAND_DINARS)[0].passed
    # Sitex prints thousands; read as dinars, 228 605 dinars is too small.
    sitex = [value("total_assets", "228 605")]
    assert not unit_plausible(NON_FINANCIAL, sitex, DINAR)[0].passed
    assert unit_plausible(NON_FINANCIAL, sitex, THOUSAND_DINARS)[0].passed


def test_an_unknown_unit_is_not_checked():
    # The document already has a "unit not found" warning.
    assert unit_plausible(NON_FINANCIAL, BALANCED, None) == []


def test_a_value_is_failed_passed_or_unchecked():
    wrong = value("total_equity_and_liabilities", "874 050 701")
    alone = value("revenue", "293 152", page_text="")  # not on its page text either
    lonely_period = value("cash", "16 723 677", DEC_2022)
    values = [BALANCED[0], wrong, alone, lonely_period]
    outcomes = run_checks(NON_FINANCIAL, values, DINAR)
    assert value_status(BALANCED[0], outcomes) == FAILED  # in the failed balance check
    assert value_status(wrong, outcomes) == FAILED
    assert value_status(alone, outcomes) == FAILED  # its number is not on its page
    assert value_status(lonely_period, outcomes) == PASSED  # only its source was checked
    no_check = CheckedValue("cash", DEC_2022, "real", Decimal(0), "-", "")
    assert value_status(no_check, run_checks(NON_FINANCIAL, [no_check], DINAR)) == UNCHECKED


def test_a_gross_amount_taken_for_a_net_one_fails_the_subtotal_check():
    # Alkimia 2025: the lines of "Total des actifs immobilisés" are net amounts.
    net = [
        value("fixed_assets_total", "68 707 136"),
        value("intangible_assets", "2 572"),
        value("tangible_assets", "31 392 082"),
        value("financial_assets", "37 312 483"),
    ]
    assert outcome_of("fixed_assets_add_up", accounting_checks(NON_FINANCIAL, net)).passed
    gross = [net[0], value("intangible_assets", "1 805 009"), *net[2:]]
    result = outcome_of("fixed_assets_add_up", accounting_checks(NON_FINANCIAL, gross))
    assert not result.passed
    assert "intangible_assets" in result.fields


def test_current_assets_add_up_with_optional_lines_left_out():
    # Alkimia 2025 prints no short-term investments: an optional line counts as zero.
    values = [
        value("current_assets_total", "59 436 240"),
        value("inventories", "17 327 006"),
        value("trade_receivables", "17 015 539"),
        value("other_current_assets", "17 249 308"),
        value("cash", "7 844 387"),
    ]
    assert outcome_of("current_assets_add_up", accounting_checks(NON_FINANCIAL, values)).passed
