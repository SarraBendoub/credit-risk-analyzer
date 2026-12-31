import pytest

from credit_risk.agent.columns import column_of, with_columns_named, with_header

HEADER = (
    "| Rubriques | Valeurs brutes au 31.12.2023 | Acquisitions | Valeurs brutes au 31.12.2024 |"
)
RULE = "|---|---|---|---|"
PACKAGING = "| Emballages | 48 672 008 | 2 943 697 | 53 149 583 |"
NAMED = "Emballages : Valeurs brutes 48 672 008 [2023] ; Acquisitions 2 943 697 ; "
NAMED += "Valeurs brutes 53 149 583 [2024]"


def table(*lines: str) -> str:
    return "\n".join(lines)


def test_each_amount_has_the_name_and_the_year_of_its_column():
    text = table("Les variations sont :", HEADER, RULE, PACKAGING, "(a) Voir plus bas.")
    assert with_columns_named(text) == table("Les variations sont :", NAMED, "(a) Voir plus bas.")


def test_a_passage_cut_from_its_table_gets_its_header_back():
    first = table("Note 1", HEADER, RULE, "| Terrains | 907 294 | | 907 294 |")
    second = "| Constructions | 4 636 421 | | 4 636 421 |"
    assert with_columns_named(with_header(PACKAGING, [first, second])) == NAMED


@pytest.mark.parametrize(
    "before",
    [
        [],
        [table("| Rubriques | 2024 |", "|---|---|", "| Caisse | 3 914 |")],  # other columns
        [table(HEADER, RULE, "| Terrains | 907 294 | | 907 294 |", "Fin du tableau.")],
    ],
)
def test_a_header_of_another_table_is_never_given(before):
    assert with_header(PACKAGING, before) == PACKAGING


def test_two_balances_of_the_same_year_keep_their_dates():
    text = table(
        "| Rubriques | Brut au 01/01/2019 | Brut au 31/12/2019 |",
        "|---|---|---|",
        "| Fonds | 5 | 7 |",
    )
    named = "Fonds : Brut au 01/01/2019 5 [2019] ; Brut au 31/12/2019 7 [2019]"
    assert with_columns_named(text) == named


def test_two_years_only_give_the_years_and_a_negative_amount_in_brackets():
    text = table(
        "| Rubriques | 31.12.2024 | 2 023 |", "|---|---|---|", "| Provision | <868 897> | 5 |"
    )
    assert with_columns_named(text) == "Provision : (868 897) [2024] ; 5 [2023]"


@pytest.mark.parametrize(
    "header",
    [
        "| Rubriques | Total | Total |",  # the same name twice
        "| Rubriques | | 2024 |",  # a column without a name
        "| Rubriques | Exercice 2024 2023 | Écart |",  # two years in one column
    ],
)
def test_a_table_whose_columns_cannot_be_told_apart_is_left_as_printed(header):
    text = table(header, "|---|---|---|", "| Stocks | 5 000 | 4 000 |")
    assert with_columns_named(text) == text


def test_the_year_is_taken_out_of_the_name_of_the_column():
    assert column_of("Solde au 31/12/2025 - Valeur brute") == ("Solde - Valeur brute", "2025")
    assert column_of("An 31/12/2025 Valeur nette") == ("Valeur nette", "2025")
    assert column_of("Dotations 2024") == ("Dotations", "2024")
