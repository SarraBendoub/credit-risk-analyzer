"""The year written beside the amounts of the notes, and the checks of an answer's amounts
against their source. The amounts come from the errors seen on real documents."""

import json

import pytest

from credit_risk.agent.dated import with_years, years_of
from credit_risk.agent.sources import corrected, numbers_of, source_problems

LOANS = "Désignation Déc. 2023 Déc. 2022\nEmprunt - AB 21 825 890 24 522 951"


def passage(text: str, page: int = 18) -> str:
    note = {"page": page, "heading": "IV.9 Emprunts", "text": with_years(text)}
    return json.dumps([note], ensure_ascii=False)


def test_each_amount_gets_the_year_of_its_column():
    assert with_years(LOANS).splitlines()[1] == (
        "Emprunt - AB : 21 825 890 [2023] ; 24 522 951 [2022]"
    )


def test_a_header_on_several_lines():
    text = "Désignation Solde au\n31/12/2022\nSolde au\n31/12/2021\nLeasing 491 343 -"
    assert years_of([with_years(text)]) == [("491 343", "2022"), ("-", "2021")]


@pytest.mark.parametrize(
    "row",
    [
        "Attijari 260 726 672 813",  # two amounts cut anywhere
        "Variation des titres -37 500",  # one amount
        "Stocks 833 292 839 055 -5 763",  # three amounts
        "Total 32 036 485 25 246 110 6 790 375",
        "Une phrase sans montant",
    ],
)
def test_a_row_the_code_cannot_read_for_sure_is_left_as_printed(row):
    assert with_years(f"Désignation 31/12/2023 31/12/2022\n{row}").splitlines()[1] == row


def test_a_table_with_a_variation_column_is_left_as_printed():
    text = "Désignation 31/12/2023 31/12/2022 Variation\nStocks 5 000 000 4 000 000"
    assert with_years(text) == text


def test_an_amount_with_its_page_year_and_unit_is_accepted():
    answer = "Les emprunts sont de 21 825 890 DT en 2023, contre 24 522 951 DT en 2022 (page 18)."
    assert source_problems(answer, [passage(LOANS)]) == []


def test_dinars_given_as_thousands_get_their_unit():
    # Unimed: "32 036 485 kDT" for an amount in dinars.
    answer = corrected("La dette est de 21 825 890 kDT (page 18).", [passage(LOANS)])
    assert answer == "La dette est de 21 825 890 DT (page 18)."


def test_thousands_given_as_dinars_are_refused():
    result = passage("Une avance de 5.500kDT a été accordée à Azur Papier.", 22)
    assert source_problems("L'avance est de 5.500 dinars (page 22).", [result])
    assert source_problems("L'avance est de 5.500 kDT (page 22).", [result]) == []


def test_a_table_in_thousands_keeps_its_unit():
    result = passage("Partenaire Chiffre d'affaires (En kDT)\nOFOK 54 061 11 210", 21)
    assert source_problems("Le chiffre d'affaires est de 54 061 kDT (page 21).", [result]) == []


def test_another_currency_is_refused():
    # Carthage Cement: "14 800 137 DZD".
    line = "AMEN BANK : 21 825 890 DZD (page 18)"
    assert corrected(line, [passage(LOANS)]) == "AMEN BANK : 21 825 890 DT (page 18)"
    assert source_problems("La dette est de 21 825 890 dollars (page 18)", [passage(LOANS)])
    euros = passage("Un prêt de 150 000 Euro a été accordé.")
    assert source_problems("Le prêt est de 150 000 euros (page 18).", [euros]) == []


def test_an_amount_of_another_year_is_refused():
    result = [passage(LOANS)]
    assert source_problems("En 2023, la dette est de 24 522 951 DT (page 18).", result) == [
        "24 522 951 est le montant de 2022 : écris la bonne année."
    ]
    # Without a year, the reader takes it for the current one.
    assert source_problems("La dette est de 24 522 951 DT (page 18).", result)
    assert source_problems("La dette est de 21 825 890 DT (page 18).", result) == []


def test_an_amount_cited_on_another_page_gets_its_own():
    results = [passage(LOANS), passage("Les emprunts figurent au passif.", 8)]
    answer = corrected("Au passif, la dette est de 21 825 890 DT (page 8).", results)
    assert answer == "Au passif, la dette est de 21 825 890 DT (page 18) (page 8)."
    right = "La dette est de 21 825 890 DT (page 18). Elle figure au passif (page 8)."
    assert corrected(right, results) == right


def test_two_amounts_side_by_side_are_not_one_number():
    # SFBT "104 593 532 104 593 531" and Assad "491 343 445 832" (491 343 and 445 832).
    assert {"104593532", "104593531"} <= numbers_of("Total 104 593 532 104 593 531")
    assert numbers_of("Leasing 491 343 445 832") >= {"491343", "445832"}
    assert "491343445832" not in numbers_of("Leasing 491 343 445 832")
    assert "268125000.000" in numbers_of("268 125 000,000 268 125 000,000")
    assert "1234567890" in numbers_of("1 234 567 890")
    assert "2.450" in numbers_of("un emprunt de 2.450 MDT")
    assert "25921638521" in numbers_of("25 921 638.521")  # Telnet, millimes after a point
