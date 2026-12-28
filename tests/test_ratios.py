"""Ratios from validated values, on a small company whose ratios are worked out by hand."""

from decimal import Decimal

import pytest

from credit_risk.pipeline.metadata import DINAR, THOUSAND_DINARS
from credit_risk.pipeline.ratios import (
    DIVISION_BY_ZERO,
    NEGATIVE_DIVISOR,
    UNIT_UNKNOWN,
    calculate_ratios,
    formula_version,
    needed_fields,
    relative_change,
    to_dinars,
)
from credit_risk.statement_types import get_statement_type

NON_FINANCIAL = get_statement_type("non_financial")

# A company whose statements are in dinars; charges printed negative, as many are.
COMPANY = {
    "total_assets": Decimal(1000),
    "total_equity_and_liabilities": Decimal(1000),
    "total_equity": Decimal(400),
    "non_current_assets_total": Decimal(600),
    "non_current_liabilities_total": Decimal(300),
    "current_assets_total": Decimal(400),
    "current_liabilities_total": Decimal(300),
    "inventories": Decimal(100),
    "cash": Decimal(60),
    "long_term_borrowings": Decimal(250),
    "bank_overdrafts_and_other_financial_liabilities": Decimal(50),
    "revenue": Decimal(2000),
    "operating_profit": Decimal(200),
    "depreciation_and_provisions": Decimal(-100),
    "net_financial_expenses": Decimal(-40),
    "net_income": Decimal(120),
}


def ratios(values=COMPANY, unit=DINAR) -> dict:
    return {r.id: r for r in calculate_ratios(NON_FINANCIAL, values, unit)}


# Worked out by hand: financial debt 250 + 50 = 300, net debt 300 - 60 = 240,
# EBITDA 200 + 100 = 300, simplified cash earnings 120 + 100 = 220.
EXPECTED = {
    "current_ratio": 400 / 300,
    "quick_ratio": (400 - 100) / 300,
    "cash_ratio": 60 / 300,
    "working_capital": 400 + 300 - 600,
    "equity_ratio": 400 / 1000,
    "gearing": 300 / 400,
    "net_debt_to_ebitda": 240 / 300,
    "interest_coverage": 200 / 40,
    "repayment_capacity": 300 / 220,
    "ebitda_margin": 300 / 2000,
    "operating_margin": 200 / 2000,
    "return_on_equity": 120 / 400,
    "return_on_assets": 120 / 1000,
}


def test_every_ratio_has_its_known_value():
    found = ratios()
    assert found.keys() == EXPECTED.keys()
    for ratio_id, expected in EXPECTED.items():
        assert found[ratio_id].value == pytest.approx(expected), ratio_id
        assert found[ratio_id].reason is None


def test_amounts_are_converted_to_dinars_with_the_document_unit():
    # Sitex prints its statements in thousands of dinars: an amount ratio is in dinars,
    # the other ratios do not change.
    assert to_dinars(Decimal("1234.5"), THOUSAND_DINARS) == Decimal("1234500")
    in_thousands = ratios(unit=THOUSAND_DINARS)
    assert in_thousands["working_capital"].value == pytest.approx(100_000)
    assert in_thousands["current_ratio"].value == pytest.approx(400 / 300)


def test_charges_printed_positive_give_the_same_ratios():
    positive = {
        **COMPANY,
        "depreciation_and_provisions": Decimal(100),
        "net_financial_expenses": Decimal(40),
    }
    assert ratios(positive)["ebitda_margin"].value == pytest.approx(300 / 2000)
    assert ratios(positive)["interest_coverage"].value == pytest.approx(200 / 40)


def test_a_ratio_with_a_missing_value_says_which():
    without = {k: v for k, v in COMPANY.items() if k != "operating_profit"}
    found = ratios(without)
    assert found["operating_margin"].value is None
    assert found["operating_margin"].missing == ("operating_profit",)
    assert found["operating_margin"].reason == "missing: operating_profit"
    # Through a derived value: EBITDA needs operating profit.
    assert found["ebitda_margin"].missing == ("operating_profit",)
    assert found["current_ratio"].value is not None  # the others are still calculated


def test_a_division_by_zero_gives_no_value():
    found = ratios({**COMPANY, "total_equity": Decimal(0)})
    assert found["return_on_equity"].value is None
    assert found["return_on_equity"].reason == DIVISION_BY_ZERO
    assert found["return_on_equity"].missing == ()


def test_net_income_falls_back_on_profit_after_tax_and_extraordinary_items():
    # STIP, Air Liquide interim: no net income line.
    without = {k: v for k, v in COMPANY.items() if k != "net_income"}
    found = ratios(
        {**without, "profit_after_tax": Decimal(100), "extraordinary_items": Decimal(20)}
    )
    assert found["return_on_equity"].value == pytest.approx(120 / 400)
    assert ratios(without)["return_on_equity"].missing == ("net_income",)


def test_the_formula_version_changes_with_the_formula_or_its_derived_values():
    gearing = next(r for r in NON_FINANCIAL.ratios if r.id == "gearing")
    version = formula_version(NON_FINANCIAL, gearing.formula)
    assert ratios()["gearing"].formula_version == version
    assert formula_version(NON_FINANCIAL, "financial_debt / total_assets") != version
    derived = [
        item.model_copy(update={"formula": "long_term_borrowings"})
        if item.id == "financial_debt"
        else item
        for item in NON_FINANCIAL.derived
    ]
    changed = NON_FINANCIAL.model_copy(update={"derived": derived})
    assert formula_version(changed, gearing.formula) != version
    assert needed_fields(NON_FINANCIAL, "net_debt / ebitda") >= {"cash", "operating_profit"}


def test_with_an_unknown_unit_only_the_amount_ratios_have_no_value():
    found = ratios(unit=None)
    assert found["working_capital"].value is None
    assert found["working_capital"].reason == UNIT_UNKNOWN
    assert found["current_ratio"].value == pytest.approx(400 / 300)


def test_a_negative_divisor_is_flagged():
    # Alkimia: negative equity and a loss give a positive return on equity.
    found = ratios({**COMPANY, "total_equity": Decimal(-200), "net_income": Decimal(-50)})
    assert found["return_on_equity"].value == pytest.approx(0.25)
    assert found["return_on_equity"].warnings == (NEGATIVE_DIVISOR,)
    assert found["gearing"].warnings == (NEGATIVE_DIVISOR,)
    assert found["return_on_assets"].warnings == ()  # total assets stay positive
    assert ratios()["return_on_equity"].warnings == ()


def test_a_change_is_a_share_of_the_previous_value_whatever_its_sign():
    assert relative_change(1.5, 1.0) == pytest.approx(0.5)
    assert relative_change(-1.0, -2.0) == pytest.approx(0.5)  # a loss halved improves
    assert relative_change(1.0, 0) is None
    assert relative_change(None, 1.0) is None and relative_change(1.0, None) is None
