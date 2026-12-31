import pytest

from credit_risk.agent.rows import by_rows, row_name, words

CLIENTS = """| Rubriques | 31.12.2024 | 31.12.2023 |
|-----------|------------|------------|
| Filiale Services | 43 536 075 | 65 832 823 |
| Autres clients | 3 117 110 | 4 676 061 |
| Provision pour dépréciation | <1 833 434> | <1 833 434> |"""
RELATED = "La société a facturé à la société Filiale Services un montant de 12 582 904 DT en 2024."
STOCKS = "Matières premières 451 342 1 170 438\nProvision pour dépréciation (868 897) (880 246)"
CHUNKS = [
    (1, "NOTE 31 : PARTIES LIÉES", RELATED),
    (2, "NOTE 4 : CLIENTS", CLIENTS),
    (3, "NOTE 3 : STOCKS", STOCKS),
]


@pytest.mark.parametrize(
    ("line", "name"),
    [
        ("| Emballages | 48 672 008 | 2 943 697 |", "Emballages"),
        ("| (13) | Revenus | 36 808 536 |", "Revenus"),
        ("Titres de placement 44 002 178 18 002 178", "Titres de placement"),
        ("Provision <868 897>", "Provision"),
        ("| Rubriques | Valeur brute | Total |", None),
        ("Les stocks sont valorisés au coût moyen.", None),
        ("48 672 008", None),
    ],
)
def test_the_name_of_a_row_of_amounts(line, name):
    assert row_name(line) == name


def test_words_have_no_accent_nor_plural_and_leave_out_what_names_nothing():
    assert words("Quel est le montant des Créances ?") == {"creance"}


def test_the_table_that_names_the_row_comes_before_the_text_that_repeats_it():
    assert by_rows(CHUNKS, "Quelle est la créance sur Filiale Services en 2024 ?")[0] == 2


def test_the_heading_of_the_note_chooses_between_two_rows_with_the_same_name():
    assert by_rows(CHUNKS, "Quelle provision pour dépréciation des stocks ?")[0] == 3
    assert by_rows(CHUNKS, "Quelle provision pour dépréciation des clients ?")[0] == 2


def test_no_row_is_given_when_the_question_names_none():
    assert by_rows(CHUNKS, "Y a-t-il des litiges en cours ?") == []
    assert by_rows(CHUNKS, "") == []
