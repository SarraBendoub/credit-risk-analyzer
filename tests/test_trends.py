"""The ratios of a company over the years."""

from datetime import date

import pytest

from credit_risk.pipeline.steps import company_key
from credit_risk.trends import year_ends
from credit_risk.ui.design import trend_image, trend_svg
from credit_risk.ui.review import trend_lines


def test_only_the_same_day_of_each_year_is_kept():
    periods = [date(2024, 6, 30), date(2023, 12, 31), date(2024, 12, 31), date(2022, 12, 31)]
    assert year_ends(periods) == [date(2022, 12, 31), date(2023, 12, 31), date(2024, 12, 31)]
    assert len(year_ends([date(2024, 2, 29), date(2025, 2, 28)])) == 2
    assert year_ends([]) == []


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("SOCIETE LAND'OR", "Land'Or S.A.", True),
        ("SOCIETE LES ATELIERS MECANIQUES DU SAHEL -AMS SA", "Ateliers Mécaniques du Sahel", False),
        ("Société Chimique Alkimia", "CHIMIQUE ALKIMIA", True),
        ("Air Liquide Tunisie", "Air Liquide Tunisie Services", False),
    ],
)
def test_a_company_is_recognised_without_its_legal_form(one, other, same):
    assert (company_key(one) == company_key(other)) is same


def test_a_chart_writes_every_value_and_keeps_the_place_of_a_missing_year():
    points = [
        ("2021", "20 %", 0.2, True),
        ("2022", "–", None, False),
        ("2023", "-5 %", -0.05, False),
    ]
    svg = trend_svg(points)
    assert svg.count("<rect") == 2 and "2022" in svg
    assert svg.count('class="accepted"') == 1 and svg.count('class="read"') == 1
    image = trend_image(points, "ROE")
    assert "<svg" not in image  # the page would remove it
    assert 'alt="ROE : 2021 20 %, 2022 –, 2023 -5 %"' in image


def test_the_values_of_a_chart_are_written_in_the_language_of_the_screen():
    point = {"period_end": "2023-12-31", "value": "-17601376", "accepted": True}
    trend = {"ratio": "working_capital", "family": "liquidity", "unit": "amount", "points": [point]}
    assert trend_lines([trend], "fr") == [
        ("Liquidité", [("Fonds de roulement", [("2023", "-17,6 M", -17601376.0, True)])])
    ]
