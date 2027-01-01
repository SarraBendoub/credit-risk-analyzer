"""Tests for the statement type configuration and its loader."""

import pytest
from pydantic import ValidationError

from credit_risk.statement_types import (
    StatementType,
    available_statement_types,
    evaluate,
    formula_names,
    get_statement_type,
    load_statement_type,
    normalize_label,
)

NON_FINANCIAL = get_statement_type("non_financial")


def minimal_type(**changes) -> dict:
    """A small valid statement type, changed by the test."""
    config = {
        "id": "test",
        "name": "Test",
        "statements": [
            {
                "id": "balance",
                "name": "Balance",
                "sections": [
                    {
                        "id": "assets",
                        "name": "Assets",
                        "fields": [
                            {"id": "cash", "label": "Liquidités"},
                            {"id": "total_assets", "label": "Total des actifs"},
                        ],
                    }
                ],
            }
        ],
        "ratios": [
            {
                "id": "cash_share",
                "name": "Cash share",
                "family": "liquidity",
                "formula": "cash / total_assets",
                "unit": "percent",
                "meaning": "Share of assets held as cash.",
            }
        ],
    }
    config.update(changes)
    return config


def test_non_financial_covers_the_four_statements():
    assert [s.id for s in NON_FINANCIAL.statements] == [
        "balance_sheet_assets",
        "balance_sheet_equity_liabilities",
        "income_statement",
        "cash_flow_statement",
    ]


def test_non_financial_ratios_cover_the_three_families():
    families = {ratio.family for ratio in NON_FINANCIAL.ratios}
    assert families == {"liquidity", "solvency", "profitability"}


@pytest.mark.parametrize(
    ("statement", "section", "printed", "field"),
    [
        # Wordings found in the sample statements (see docs/data-audit.md).
        ("balance_sheet_assets", "assets_total", "TOTAL DES ACTIFS", "total_assets"),
        ("balance_sheet_assets", "assets_total", "Total actifs", "total_assets"),
        (
            "balance_sheet_assets",
            "non_current_assets",
            "Immobilisation financières",
            "financial_assets",
        ),
        (
            "balance_sheet_assets",
            "current_assets",
            "Liquidités et Equivalents de Liquidités",
            "cash",
        ),
        (
            "balance_sheet_equity_liabilities",
            "current_liabilities",
            "Fournisseurs & comptes rattachés",
            "trade_payables",
        ),
        (
            "balance_sheet_equity_liabilities",
            "equity",
            "TOTAL DES CAPITAUX PROPRES AVANT AFFECTATION",
            "total_equity",
        ),
        (
            "balance_sheet_equity_liabilities",
            "equity",
            "Total des capitaux propres après résultat",
            "total_equity",
        ),
        ("income_statement", "operating_income", "+ Revenus", "revenue"),
        (
            "income_statement",
            "operating_expenses",
            "Achats d'approvisionnements consommés",
            "purchases_consumed",
        ),
        (
            "income_statement",
            "operating_expenses",
            "Achats consommés de matières et d'emballages",
            "purchases_consumed",
        ),
        ("income_statement", "operating_expenses", "Charges de personnel (*)", "staff_costs"),
        ("income_statement", "operating_expenses", "Charges de personnels", "staff_costs"),
        ("income_statement", "results", "- Charges financières nettes", "net_financial_expenses"),
        ("income_statement", "results", "Impôt sur les sociétés", "income_tax"),
        ("income_statement", "results", "RESULTAT NET DE L'EXERCICE", "net_income"),
        (
            "cash_flow_statement",
            "cash_flows",
            "Flux de trésorerie liés à l'exploitation",
            "operating_cash_flow",
        ),
    ],
)
def test_printed_wordings_find_their_field(statement, section, printed, field):
    assert NON_FINANCIAL.find_field(statement, section, printed) == field


def test_the_same_wording_can_mean_different_fields_in_different_sections():
    # "Autres passifs financiers" is non-current in some statements, current in others.
    statement = "balance_sheet_equity_liabilities"
    label = "Autres passifs financiers"
    assert (
        NON_FINANCIAL.find_field(statement, "non_current_liabilities", label)
        == "other_non_current_financial_liabilities"
    )
    assert (
        NON_FINANCIAL.find_field(statement, "current_liabilities", label)
        == "other_current_financial_liabilities"
    )


def test_unknown_label_finds_no_field():
    assert NON_FINANCIAL.find_field("income_statement", "results", "Chiffre magique") is None


def test_normalize_label_ignores_printing_differences():
    assert normalize_label("  * Résultat  NET de l'exercice : ") == "resultat net de l'exercice"
    assert normalize_label("Autres charges d'exploitation (*)") == "autres charges d'exploitation"
    assert normalize_label("Fournisseurs & comptes") == "fournisseurs et comptes"
    # The typographic apostrophe is kept, not removed with the accents.
    assert normalize_label("Achats d’approvisionnements") == "achats d'approvisionnements"
    # Words between < > are an alternative printed in the label.
    assert normalize_label("Flux affectés au <provenant du> financement") == (
        "flux affectes au financement"
    )


def test_ratios_calculate_from_values():
    values = NON_FINANCIAL.values_for_formulas(
        {
            "operating_profit": 300,
            "depreciation_and_provisions": 100,
            "long_term_borrowings": 500,
            "bank_overdrafts_and_other_financial_liabilities": 300,
            "cash": 200,
        }
    )
    assert values["ebitda"] == 400
    # The two optional "other financial liabilities" lines are missing, so they count as 0.
    assert values["financial_debt"] == 800
    assert values["net_debt"] == 600
    ratio = next(r for r in NON_FINANCIAL.ratios if r.id == "net_debt_to_ebitda")
    assert evaluate(ratio.formula, values) == 1.5


def test_missing_required_value_or_zero_division_gives_no_result():
    assert evaluate("a / b", {"a": 1}) is None
    assert evaluate("a / b", {"a": 1, "b": 0}) is None
    assert evaluate("-(a - b) * 2", {"a": 1, "b": 4}) == 6


@pytest.mark.parametrize(
    "formula", ["__import__('os')", "a ** 2", "a.real", "a if b else c", "'text'", "a +"]
)
def test_formulas_may_only_be_arithmetic(formula):
    with pytest.raises(ValueError):
        formula_names(formula)


def test_ratio_with_unknown_field_is_refused():
    config = minimal_type()
    config["ratios"][0]["formula"] = "cash / total_asets"
    with pytest.raises(ValidationError, match="unknown names: total_asets"):
        StatementType.model_validate(config)


def test_wording_used_by_two_fields_of_one_section_is_refused():
    config = minimal_type()
    config["statements"][0]["sections"][0]["fields"][1]["synonyms"] = ["LIQUIDITES"]
    with pytest.raises(ValidationError, match="belongs to both cash and total_assets"):
        StatementType.model_validate(config)


def test_id_used_twice_is_refused():
    config = minimal_type()
    config["ratios"][0]["id"] = "cash"
    with pytest.raises(ValidationError, match="more than once: cash"):
        StatementType.model_validate(config)


def test_unknown_required_field_is_refused():
    config = minimal_type()
    config["required_fields"] = ["cash", "turnover"]
    with pytest.raises(ValidationError, match="required fields unknown: turnover"):
        StatementType.model_validate(config)


def test_unknown_key_is_refused():
    config = minimal_type()
    config["ratios"][0]["formule"] = "cash"
    with pytest.raises(ValidationError):
        StatementType.model_validate(config)


def test_a_new_statement_type_is_only_a_new_file(tmp_path):
    import yaml

    (tmp_path / "bank.yaml").write_text(yaml.safe_dump(minimal_type(id="bank")), "utf-8")

    assert available_statement_types(tmp_path) == ["bank"]
    bank = load_statement_type(tmp_path / "bank.yaml")
    assert bank.find_field("balance", "assets", "LIQUIDITÉS") == "cash"


def test_unknown_statement_type_is_refused():
    with pytest.raises(ValueError, match="unknown statement type 'bank'"):
        get_statement_type("bank")


def test_charges_printed_negative_are_seen_positive_by_formulas():
    printed_positive = {
        "operating_profit": 22_199_136.0,
        "operating_expenses_total": 239_357_291.0,
        "depreciation_and_provisions": 9_000_000.0,
    }
    printed_negative = {  # as in Land'Or: "(239 357 291)"
        "operating_profit": 22_199_136.0,
        "operating_expenses_total": -239_357_291.0,
        "depreciation_and_provisions": -9_000_000.0,
    }
    for values in (printed_positive, printed_negative):
        known = NON_FINANCIAL.values_for_formulas(values)
        assert known["depreciation_and_provisions"] == 9_000_000.0
        assert known["ebitda"] == 31_199_136.0


def test_a_net_financial_income_keeps_its_meaning():
    # The document prints charges negative, so a positive "charges financières nettes"
    # line is a net income: seen as a negative charge.
    known = NON_FINANCIAL.values_for_formulas(
        {"operating_expenses_total": -1_000.0, "net_financial_expenses": 50.0}
    )
    assert known["operating_expenses_total"] == 1_000.0
    assert known["net_financial_expenses"] == -50.0


def test_each_section_prints_charges_its_own_way():
    # As in AMS: operating charges printed positive, the results section negative.
    known = NON_FINANCIAL.values_for_formulas(
        {
            "operating_expenses_total": 39_987_555.0,
            "net_financial_expenses": -7_034_679.0,
            "other_ordinary_losses": -370_476.0,
            "income_tax": -52_000.0,
        }
    )
    assert known["operating_expenses_total"] == 39_987_555.0
    assert known["net_financial_expenses"] == 7_034_679.0
    assert known["income_tax"] == 52_000.0


def check(check_id: str, values: dict[str, float]) -> bool:
    known = NON_FINANCIAL.values_for_formulas(values)
    found = next(c for c in NON_FINANCIAL.checks if c.id == check_id)
    return abs(evaluate(found.left, known) - evaluate(found.right, known)) <= found.tolerance


def test_profit_after_tax_includes_the_contributions_on_profits():
    sfbt = {  # tax and "Contribution au profit de l'Etat" printed negative
        "profit_before_tax": 331_882_577.12,
        "income_tax": -56_247_937.6,
        "profit_contributions": -8_437_190.64,
        "profit_after_tax": 267_197_448.88,
    }
    assert check("profit_after_tax_adds_up", sfbt)


def test_a_lost_minus_sign_fails_the_profit_after_tax_check():
    servicom = {"profit_before_tax": -3_062_473.0, "income_tax": 898.0}
    assert check("profit_after_tax_adds_up", servicom | {"profit_after_tax": -3_063_371.0})
    signs_lost_by_ocr = {"profit_before_tax": 3_062_473.0, "income_tax": 898.0}
    assert not check(
        "profit_after_tax_adds_up", signs_lost_by_ocr | {"profit_after_tax": 3_063_371.0}
    )


def test_the_other_way_of_a_flow_between_brackets_is_ignored():
    for label, field in (
        ("Flux de trésorerie provenant de (affecté à) l'exploitation", "operating_cash_flow"),
        (
            "Flux de trésorerie provenant des (affectés aux) activités d'exploitation",
            "operating_cash_flow",
        ),
        (
            "Flux de trésorerie provenant de (affectés aux) activités de financement",
            "financing_cash_flow",
        ),
    ):
        assert NON_FINANCIAL.find_field("cash_flow_statement", "cash_flows", label) == field


OFFICE_PLAST = {  # consolidated: charges printed negative, a deferred tax that is a gain
    "Résultat courant des sociétés intégrées": ("profit_before_tax", 826_338.0),
    "Impôts sur les sociétés exigibles": ("income_tax", -143_374.0),
    "Impôts sur les bénéfices différés": ("deferred_tax", 12_293.0),
    "Résultat net des sociétés intégrées": ("integrated_result", 695_257.0),
    "Quote-part dans le résultat des sociétés mises en équivalence": (
        "equity_method_result",
        -46_637.0,
    ),
    "Intérêts minoritaires": ("minority_result", 13_584.0),
    "Résultat revenant à la société consolidante": ("net_income", 635_036.0),
}


def test_the_result_lines_of_consolidated_statements():
    for label, (field, _) in OFFICE_PLAST.items():
        assert NON_FINANCIAL.find_field("income_statement", "results", label) == field
    values = dict(OFFICE_PLAST.values())
    assert check("integrated_result_adds_up", values)
    assert check("group_net_income_adds_up", values)
    assert not check("group_net_income_adds_up", values | {"minority_result": 0.0})


def test_associates_counted_before_the_tax_are_not_counted_again():
    tgh = {  # the share of the associates is already in the profit before tax
        "equity_method_result": -73_851.0,
        "profit_before_tax": 1_554_922.0,
        "income_tax": -389_369.0,
        "profit_after_tax": 1_165_554.0,
        "net_income": 1_165_554.0,
    }
    assert check("net_income_adds_up", tgh)
    known = NON_FINANCIAL.values_for_formulas(tgh)
    other = next(c for c in NON_FINANCIAL.checks if c.id == "group_net_income_adds_up")
    assert evaluate(other.right, known) is None  # this layout has no such line


def test_a_deferred_tax_alone_follows_the_sign_of_the_other_charges():
    small_tax = {  # the deferred gain is larger than the tax: the tax still gives the sign
        "profit_before_tax": 1_000.0,
        "income_tax": -50.0,
        "deferred_tax": 200.0,
        "profit_after_tax": 1_150.0,
    }
    assert check("profit_after_tax_adds_up", small_tax)


def test_net_income_adds_up_with_extraordinary_items():
    values = {"profit_after_tax": 1_000.0, "extraordinary_items": -200.0, "net_income": 800.0}
    assert check("net_income_adds_up", values)
    assert not check("net_income_adds_up", values | {"net_income": 1_000.0})


def test_normalize_label_ignores_how_a_line_is_calculated():
    assert normalize_label("RESULTAT D'EXPLOITATION ( I -II )") == "resultat d'exploitation"
    assert normalize_label("Flux de trésorerie provenant de (affectés à ) l'exploitation") == (
        "flux de tresorerie provenant de l'exploitation"
    )


def test_the_part_of_the_minority_interests_explains_the_net_income():
    # Délice prints it as a charge, between the result of the whole and the group's.
    values = NON_FINANCIAL.values_for_formulas(
        {
            "net_financial_expenses": -19_691_634,
            "profit_after_tax": 104_578_028,
            "minority_share": -3_564_657,
            "net_income": 101_013_371,
        }
    )
    (check,) = [item for item in NON_FINANCIAL.checks if item.id == "net_income_adds_up"]
    assert evaluate(check.left, values) == evaluate(check.right, values)
