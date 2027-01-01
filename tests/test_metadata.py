"""Metadata detection on small hand-written pages, one rule per test."""

from datetime import date

from credit_risk.pipeline.metadata import (
    ADJUSTMENT,
    COLUMN_DATES_REPEATED,
    COLUMNS_NOT_FOUND,
    CONSOLIDATED,
    DINAR,
    DRAFT,
    FINANCIAL_SECTOR,
    INTERIM,
    PRO_FORMA,
    PRO_FORMA_DOCUMENT,
    REAL,
    THOUSAND_DINARS,
    UNIT_NOT_FOUND,
    UNIT_UNCLEAR,
    VARIATION,
    Column,
    company_name,
    cover_period_end,
    detect_metadata,
    find_unit,
    header_columns,
    without_spanning_title,
)
from credit_risk.pipeline.statements import NOTES, OTHER

DEC_2024 = date(2024, 12, 31)
DEC_2023 = date(2023, 12, 31)

COVER = """AVIS DES SOCIÉTÉS
ETATS FINANCIERS INDIVIDUELS
SOCIETE EXEMPLE INDUSTRIE
Siège social : 1, rue de l'Exemple 1000 Tunis
La Société Exemple Industrie publie, ci-dessous, ses états financiers arrêtés au
31 décembre 2024 tels qu'ils seront soumis à l'approbation de l'Assemblée Générale."""

ASSETS = """BILAN
(Exprimé en Dinar Tunisien)
ACTIFS Notes 31/12/2024 31/12/2023
Immobilisations incorporelles 1 6 086 550 5 096 783
Total des actifs 18 000 000 17 500 000"""


def columns(*items: tuple[str, date | None]) -> list[Column]:
    return [Column(kind, day) for kind, day in items]


def test_company_name_is_the_line_after_the_titles():
    assert company_name(COVER) == "SOCIETE EXEMPLE INDUSTRIE"


def test_company_name_stops_at_the_head_office():
    cover = "ETATS FINANCIERS\nSOCIETE EXEMPLE -EXP SA￾Siège Social : Sousse\nLa société ..."
    assert company_name(cover) == "SOCIETE EXEMPLE -EXP SA"


def test_company_name_in_an_ocr_cover_with_markdown_titles():
    cover = "## ETATS FINANCIERS\n\n## AVIS DES SOCIÉTÉS\n\n## EXEMPLE\n\nSiège social : Tunis"
    assert company_name(cover) == "EXEMPLE"


def test_company_name_from_the_sentence_when_there_is_no_name_line():
    cover = "ETATS FINANCIERS\nLa société Exemple Plast publie, ci-dessous, ses états financiers"
    assert company_name(cover) == "EXEMPLE PLAST"


def test_period_end_from_the_cover_sentence_across_lines():
    assert cover_period_end(COVER) == DEC_2024


def test_period_end_written_with_dots():
    assert cover_period_end("... sur les états financiers de l'exercice clos au 31.12.2024.") == (
        DEC_2024
    )


def test_period_end_of_an_interim_cover():
    cover = "ses états financiers intermédiaires arrêtés au 30 juin 2025 accompagnés du rapport"
    assert cover_period_end(cover) == date(2025, 6, 30)


def test_no_period_end_without_the_cover_sentence():
    assert cover_period_end("Rapport du commissaire aux comptes\nExercice 2024") is None


def test_columns_from_dates():
    assert header_columns(ASSETS, DEC_2024) == columns((REAL, DEC_2024), (REAL, DEC_2023))


def test_columns_of_an_interim_statement():
    page = "ACTIFS Notes 30/06/2025 30/06/2024 31/12/2024\nCapital 10 000 10 000 10 000"
    assert header_columns(page, date(2025, 6, 30)) == columns(
        (REAL, date(2025, 6, 30)), (REAL, date(2024, 6, 30)), (REAL, DEC_2024)
    )


def test_a_year_alone_takes_the_day_and_month_of_the_period():
    assert header_columns("Notes 2025 2024\nRevenus 1 000 900", date(2025, 6, 30)) == columns(
        (REAL, date(2025, 6, 30)), (REAL, date(2024, 6, 30))
    )
    assert header_columns("Notes 2024 2023", None) == columns((REAL, DEC_2024), (REAL, DEC_2023))


def test_dates_with_a_month_name_or_a_split_year():
    assert header_columns("NOTES 31-déc-22 31-déc-21", None) == columns(
        (REAL, date(2022, 12, 31)), (REAL, date(2021, 12, 31))
    )
    assert header_columns("Actifs Notes 2 023 2 022", None) == columns(
        (REAL, DEC_2023), (REAL, date(2022, 12, 31))
    )


def test_a_year_that_announces_its_full_date_is_one_column():
    for page in (  # the two ways of TPR
        "| PASSIFS | Notes | 2024 Au 31/12/2024 | 2023 Au 31/12/2023 |",
        "| ACTIFS | Notes | 2024 - Au 31/12/2024 | 2023 - Au 31/12/2023 |",
    ):
        assert header_columns(page, None) == columns((REAL, DEC_2024), (REAL, DEC_2023))


def test_the_length_of_the_period_in_a_header_is_not_an_amount():
    title = "Exercice de 12 mois clos le 31 Décembre"  # Cellcom
    page = f"| | Notes | {title} - 2024 | {title} - 2023 |"
    assert header_columns(page, None) == columns((REAL, DEC_2024), (REAL, DEC_2023))


def test_a_header_title_spread_over_the_notes_column_is_not_an_amount():
    # Alkimia scan: the title of the two year columns was read above "Notes" as well.
    page = "| Actifs | au 31 Décembre - Notes | au 31 Décembre - 2025 | au 31 Décembre - 2024 |"
    assert header_columns(page, None) == columns((REAL, date(2025, 12, 31)), (REAL, DEC_2024))


def test_a_year_followed_by_the_date_of_another_year_stays_a_column():
    assert header_columns("Notes 2024 31/12/2023", None) == columns(
        (REAL, DEC_2024), (REAL, DEC_2023)
    )


def test_an_ocr_table_header_row():
    page = "| | | Notes | 31 décembre 2024 | 31 décembre 2023 |\n|---|---|---|---|---|"
    assert header_columns(page, None) == columns((REAL, DEC_2024), (REAL, DEC_2023))


def test_a_page_title_repeated_in_every_header_cell_is_left_out():
    # Docling put the page title above the columns of a scanned balance sheet: every
    # header cell repeats its date, which made all the columns 2020.
    title = "Bilan arrêté au 31 Décembre 2020 (montants exprimés en dinars)"
    page = (
        f"| {title} - CAPITAUX PROPRES & PASSIFS | {title} | {title} - 31 Décembre 2020 "
        f"| {title} - 31 décembre 2019 | {title} - Var. |\n|---|---|---|---|---|\n"
        "| Capital social | 11 | 10 563 994 | 10 563 994 | |"
    )
    assert header_columns(page, None) == columns(
        (REAL, date(2020, 12, 31)), (REAL, date(2019, 12, 31)), (VARIATION, None)
    )


def test_a_header_merged_into_one_cell_is_read_when_there_is_no_other():
    # Servicom scan: the OCR put the whole header in one cell, repeated on the row.
    title = "| BILAN (Exprimé en dinars) | BILAN (Exprimé en dinars) |\n|---|---|\n"
    merged = "Exercices clos le Notes 31/12/2021 31/12/2020"
    page = f"{title}| {merged} | {merged} |\n| Stocks | 2 585 |"
    years = columns((REAL, date(2021, 12, 31)), (REAL, date(2020, 12, 31)))
    assert header_columns(page, None) == years
    # A title comparing two years does not replace the header of the columns.
    title = "Comparaison 31/12/2020 et 31/12/2021"
    page = f"| {title} | {title} | {title} |\n| Actif | 31/12/2021 | 31/12/2020 |"
    assert header_columns(page, None) == years


def test_a_sentence_with_two_dates_above_the_table_is_not_its_header():
    # GIF Filter: the assets are on the cover page.
    page = (
        "ses états financiers arrêtés au 31 décembre 2020 tels qu'ils seront soumis à "
        "l'Assemblée qui se tiendra en date du 26 décembre 2022.\n\n"
        "| ACTIFS | | 31 Décembre 2020 | 31 décembre 2019 | Var. |\n|---|---|---|---|---|"
    )
    assert header_columns(page, None) == columns(
        (REAL, date(2020, 12, 31)), (REAL, date(2019, 12, 31)), (VARIATION, None)
    )


def test_a_header_row_without_a_shared_title_is_kept_whole():
    # "31 décembre 2024 - Notes" shares nothing with the other cells: nothing is removed.
    page = "| Actif | 31 décembre 2024 - Notes | 31 décembre 2024 | 31 décembre 2023 |"
    assert without_spanning_title(page) == page


def test_a_period_line_and_a_row_of_amounts_are_not_headers():
    page = (
        "Période du 01/01/2024 au 31/12/2024\n"
        "Résultat 2 015 300 2 014 100\n"
        "Notes 31/12/2024 31/12/2023"
    )
    assert header_columns(page, DEC_2024) == columns((REAL, DEC_2024), (REAL, DEC_2023))


def test_the_column_after_an_adjustment_is_pro_forma():
    page = (
        "ACTIFS NOTES Au 31/12/2024 Ajustement Au 31/12/2024\n"
        "Pro Forma Au 31/12/2023\n"
        "Capital social 108 000 000 0 108 000 000 108 000 000"
    )
    assert header_columns(page, DEC_2024) == columns(
        (REAL, DEC_2024), (ADJUSTMENT, DEC_2024), (PRO_FORMA, DEC_2024), (REAL, DEC_2023)
    )


def test_a_variation_column_has_no_period():
    assert header_columns("Notes 31/12/2025 31/12/2024 Variation", None) == columns(
        (REAL, date(2025, 12, 31)), (REAL, DEC_2024), (VARIATION, None)
    )


def test_no_columns_without_a_header():
    assert header_columns("Revenus 1 000 900\nTotal 2 000 1 800", DEC_2024) is None


def test_unit_in_dinars_or_thousands():
    assert find_unit(["(Exprimé en Dinar Tunisien)"]) == (DINAR, False)
    assert find_unit(["(Exprimé en milliers de Dinars)"]) == (THOUSAND_DINARS, False)
    assert find_unit(["(Exprimé en milliers Dinars)"]) == (THOUSAND_DINARS, False)
    assert find_unit(["Montants en KDT"]) == (THOUSAND_DINARS, False)


def test_unit_written_differently_on_two_pages_is_unclear():
    unit, unclear = find_unit(["(en dinars)", "(en dinars)", "(en milliers de dinars)"])
    assert (unit, unclear) == (DINAR, True)


def test_no_unit():
    assert find_unit(["BILAN\nActifs 2024 2023"]) == (None, False)


def kinds(*pairs: tuple[int, str], count: int) -> list[str]:
    found = [NOTES] * count
    found[0] = OTHER
    for number, kind in pairs:
        found[number - 1] = kind
    return found


def test_metadata_of_an_annual_individual_document():
    texts = [COVER, ASSETS, "Note 5 : Emprunts\nLes emprunts sont présentés en milliers de dinars"]
    metadata = detect_metadata(texts, kinds((2, "balance_sheet_assets"), count=3))

    assert metadata.company == "SOCIETE EXEMPLE INDUSTRIE"
    assert metadata.period_end == DEC_2024
    assert metadata.unit == DINAR  # read from the statement pages, not from the notes
    assert metadata.columns == {2: columns((REAL, DEC_2024), (REAL, DEC_2023))}
    assert metadata.warnings == []


def test_interim_consolidated_and_draft_documents_are_warned():
    cover = "DRAFT\nETATS FINANCIERS CONSOLIDES INTERMEDIAIRES\nGROUPE EXEMPLE\nSiège : Tunis"
    metadata = detect_metadata([cover, ASSETS], kinds((2, "balance_sheet_assets"), count=2))
    assert {INTERIM, CONSOLIDATED, DRAFT} <= set(metadata.warnings)


def test_pro_forma_documents_are_warned():
    cover = "Etats Financiers Consolidés Pro Forma\nSOCIETE EXEMPLE HOLDING SA\nSiège : Tunis"
    metadata = detect_metadata([cover, ASSETS], kinds((2, "balance_sheet_assets"), count=2))
    assert PRO_FORMA_DOCUMENT in metadata.warnings


def test_financial_sector_companies_are_warned():
    cover = "ETATS FINANCIERS\nEXEMPLE LEASING\nSiège social : Tunis"
    metadata = detect_metadata([cover, ASSETS], kinds((2, "balance_sheet_assets"), count=2))
    assert FINANCIAL_SECTOR in metadata.warnings


def test_a_page_without_header_gets_the_columns_of_the_page_before():
    continuation = "Flux liés au financement 1 000 900\nTrésorerie à la clôture 2 000 1 800"
    texts = [COVER, ASSETS, continuation]
    found = detect_metadata(
        texts, kinds((2, "cash_flow_statement"), (3, "cash_flow_statement"), count=3)
    )
    assert found.columns[3] == found.columns[2]


def test_a_header_that_repeats_a_date_takes_the_columns_of_the_page_before():
    typo = "Notes 30/06/2024 30/06/2024 31/12/2024\nRésultat 1 000 900 800"
    interim = ASSETS.replace("31/12/2024 31/12/2023", "30/06/2025 30/06/2024 31/12/2024")
    texts = [COVER, interim, typo]
    found = detect_metadata(
        texts, kinds((2, "balance_sheet_assets"), (3, "cash_flow_statement"), count=3)
    )
    assert found.columns[3] == found.columns[2]
    assert COLUMN_DATES_REPEATED in found.warnings


def test_missing_unit_and_columns_are_warned():
    page = "BILAN\nImmobilisations incorporelles 6 086 550 5 096 783"
    found = detect_metadata([COVER, page], kinds((2, "balance_sheet_assets"), count=2))
    assert {UNIT_NOT_FOUND, COLUMNS_NOT_FOUND} <= set(found.warnings)


def test_unit_unclear_is_warned():
    other_unit = ASSETS.replace("Dinar Tunisien", "milliers de dinars")
    texts = [COVER, ASSETS, ASSETS, other_unit]
    found = detect_metadata(
        texts,
        kinds(
            (2, "balance_sheet_assets"),
            (3, "income_statement"),
            (4, "cash_flow_statement"),
            count=4,
        ),
    )
    assert found.unit == DINAR
    assert UNIT_UNCLEAR in found.warnings


def test_period_end_falls_back_on_the_first_column():
    cover = "ETATS FINANCIERS\nSOCIETE EXEMPLE\nSiège social : Tunis"
    found = detect_metadata([cover, ASSETS], kinds((2, "balance_sheet_assets"), count=2))
    assert found.period_end == DEC_2024


def test_no_company_name_when_page_one_is_not_a_cover():
    assert company_name("Bilan\nActifs 2024 2023\nStocks 1 000 900") is None


def test_a_header_cell_repeated_over_two_columns_counts_once():
    # SIAME: both dates were read as one cell over the two columns.
    page = "| | Notes | 31/12/2024 31/12/2023 | 31/12/2024 31/12/2023 |\n| Stocks | 2.1 | 10 | 9 |"
    assert header_columns(page, DEC_2024) == columns((REAL, DEC_2024), (REAL, DEC_2023))
