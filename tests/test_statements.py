"""Tests of statement detection, on small hand-written pages that copy the traps of the samples."""

from credit_risk.pipeline.statements import NOTES, OTHER, classify_pages, row_label
from credit_risk.statement_types import get_statement_type

NON_FINANCIAL = get_statement_type("non_financial")

COVER = "ETATS FINANCIERS\nSOCIETE EXEMPLE SA\nSiège social : Tunis"
CONTENTS = (
    "Sommaire\nBilan 2\nBilan - actifs 2\nEtat de résultat 4\n"
    "Etat de flux de trésorerie 5\nNotes aux états financiers 6"
)
ASSETS = """Bilan
Actifs Notes 31/12/2024 31/12/2023
Immobilisations incorporelles AC01 710 983 676 278
Moins : Amortissements AC02 -460 477 -329 145
Immobilisations corporelles AC03 30 531 335 29 106 574
Immobilisations financières AC05 289 224 186 764
Total des actifs immobilisés 17 504 593 17 321 292
Total des actifs non courants 17 997 900 17 644 671
Stocks AC08 13 732 175 14 023 125
Clients et comptes rattachés AC10 13 138 724 8 472 289
Liquidités et équivalents de liquidités AC14 8 184 517 5 648 201
Total des actifs courants 37 443 131 30 689 582
Total des actifs 55 441 031 48 334 253"""
# A Markdown table, as Docling writes the page text.
LIABILITIES = """## Bilan
| Capitaux propres et passifs | Notes | 31/12/2024 | 31/12/2023 |
|---|---|---|---|
| Capital social | CP01 | 1 000 000 | 1 000 000 |
| Réserves légales | | 100 000 | 100 000 |
| Résultat de l'exercice | | 50 000 | 40 000 |
| Total des capitaux propres avant affectation | | 1 150 000 | 1 140 000 |
| Emprunts | P01 | 300 000 | 350 000 |
| Total des passifs non courants | | 300 000 | 350 000 |
| Fournisseurs et comptes rattachés | | 200 000 | 180 000 |
| Concours bancaires et autres passifs financiers | | 50 000 | 30 000 |
| Total des passifs courants | | 250 000 | 210 000 |
| Total des passifs | | 550 000 | 560 000 |
| Total des capitaux propres et des passifs | | 1 700 000 | 1 700 000 |"""
INCOME = """Etat de résultat
+ Revenus 39 085 209 35 000 000
Total des produits d'exploitation 39 500 000 35 400 000
Achats consommés 20 000 000 18 000 000
Charges de personnel 5 000 000 4 500 000
Dotations aux amortissements et aux provisions 2 000 000 1 900 000
Total des charges d'exploitation 30 000 000 27 000 000
Résultat d'exploitation 9 500 000 8 400 000
- Charges financières nettes 2 543 849 2 100 000
Résultat des activités ordinaires avant impôt 7 000 000 6 300 000
Impôt sur les bénéfices 1 000 000 900 000
Résultat net de l'exercice 6 000 000 5 400 000"""
CASH_FLOW = """Etat de flux de trésorerie
Flux de trésorerie liés à l'exploitation
Résultat net 6 000 000 5 400 000
Flux de trésorerie provenant de l'exploitation 4 000 000 3 000 000
Flux de trésorerie affectés aux activités d'investissement -1 000 000 -800 000
Flux de trésorerie affectés aux activités de financement -900 000 -700 000
Variation de trésorerie 2 100 000 1 500 000"""
# The cash flow statement goes on over the next page.
CASH_FLOW_END = """Trésorerie au début de l'exercice 4 383 687 2 222 119
Trésorerie à la clôture de l'exercice 6 508 679 4 383 687"""
NOTES_START = (
    "NOTES AUX ETATS FINANCIERS\nI. Présentation de la société\nLa société a pour objet..."
)
# A note that details one balance sheet line repeats a few statement labels.
NOTE_DETAIL = """Note 8 : Capitaux propres
Capital social 1 000 000 1 000 000
Réserves légales 100 000 100 000
Total des capitaux propres avant affectation 1 150 000 1 140 000"""
# An income statement by business segment, in the notes: many income lines, but fewer.
INCOME_BY_SEGMENT = """Etat de résultat par pôle
Revenus 39 085 209 35 000 000
Total des produits d'exploitation 39 500 000 35 400 000
Charges de personnel 5 000 000 4 500 000
Total des charges d'exploitation 30 000 000 27 000 000
Résultat d'exploitation 9 500 000 8 400 000"""
AUDIT_START = (
    "Rapport Général\nTunis, le 22 mai 2025\nMesdames et Messieurs les actionnaires\n"
    "Nous avons effectué l'audit des états financiers... le bilan présente..."
)
AUDIT_NEXT = "Questions clés de l'audit\nLes questions clés de l'audit sont..."

DOCUMENT = [
    COVER,
    CONTENTS,
    ASSETS,
    LIABILITIES,
    INCOME,
    CASH_FLOW,
    CASH_FLOW_END,
    NOTES_START,
    NOTE_DETAIL,
    INCOME_BY_SEGMENT,
    AUDIT_START,
    AUDIT_NEXT,
]
EXPECTED = [
    OTHER,
    OTHER,
    "balance_sheet_assets",
    "balance_sheet_equity_liabilities",
    "income_statement",
    "cash_flow_statement",
    "cash_flow_statement",
    NOTES,
    NOTES,
    NOTES,
    OTHER,
    OTHER,
]


def test_each_page_gets_its_kind():
    assert classify_pages(DOCUMENT, NON_FINANCIAL) == EXPECTED


def test_running_header_naming_the_auditor_is_ignored():
    # Some documents are printed inside the auditor's report, with its title at the top of
    # every page: without removing that header, every page would look like the report.
    header = "Rapport des commissaires aux comptes | Société Exemple SA.\nPage {}\n"
    pages = [header.format(number) + text for number, text in enumerate(DOCUMENT, start=1)]
    assert classify_pages(pages, NON_FINANCIAL) == EXPECTED


def test_auditor_report_before_the_statements():
    pages = [COVER, AUDIT_START, AUDIT_NEXT, ASSETS, LIABILITIES, INCOME, CASH_FLOW, NOTES_START]
    assert classify_pages(pages, NON_FINANCIAL) == [
        OTHER,
        OTHER,
        OTHER,
        "balance_sheet_assets",
        "balance_sheet_equity_liabilities",
        "income_statement",
        "cash_flow_statement",
        NOTES,
    ]


def test_missing_statement_is_not_guessed_from_a_note():
    pages = [COVER, ASSETS, LIABILITIES, INCOME, NOTES_START, NOTE_DETAIL]
    assert "cash_flow_statement" not in classify_pages(pages, NON_FINANCIAL)


def test_rows_joined_by_the_ocr_still_count():
    joined = (
        "Etat de flux de trésorerie\n"
        "de liquidités Flux de trésoreries provenant de l'exploitation\n"
        "Flux de trésorerie lié aux activités d'investissement\n"
        "Flux de trésorerie lié aux activités de financement\n"
        "Trésorerie au début de l'exercice Trésorerie à la clôture de l'exercice"
    )
    kinds = classify_pages([COVER, joined, NOTES_START], NON_FINANCIAL)
    assert kinds[1] == "cash_flow_statement"


def test_row_label_drops_note_references_and_amounts():
    assert row_label("Immobilisations incorporelles AC01 710 983 676 278") == (
        "immobilisations incorporelles"
    )
    assert row_label(". Variation des stocks 0,000 0,000") == "variation des stocks"
    assert row_label("Total des actifs (1) 55 441 031") == "total des actifs"


def test_empty_document():
    assert classify_pages([], NON_FINANCIAL) == []


def test_auditor_report_is_a_title_not_words_in_a_sentence():
    note = "Opération courante. En\nconséquence, aucun rapport spécial n'a été émis à ce sujet."
    titles = "Rapports des commissaires aux comptes\nExercice 2024"
    kinds = classify_pages(
        [COVER, ASSETS, LIABILITIES, INCOME, CASH_FLOW, NOTES_START, note, titles], NON_FINANCIAL
    )
    assert kinds[-2:] == [NOTES, OTHER]


def test_a_cash_flow_statement_with_labels_on_two_lines():
    cash_flow = """ETAT DES FLUX DE TRESORERIE
Flux de trésorerie liés aux activités
d'investissement C.2 (271 326) (19 053)
Flux de trésorerie liés aux activités de
financement C.3 3 269 084 1 595 758
Trésorerie au début de l'exercice 1 440 984 (151 753)
Trésorerie à la clôture de la période C.4 (71 131) 1 440 983"""
    kinds = classify_pages([COVER, cash_flow, NOTES_START], NON_FINANCIAL)
    assert kinds == [OTHER, "cash_flow_statement", NOTES]


def test_a_page_opening_with_the_last_note_stays_with_the_notes():
    last = """X. EVENEMENTS POSTERIEURS A LA DATE DE CLOTURE
Les états financiers sont arrêtés par le conseil d'administration.
RAPPORT GENERAL DU COMMISSAIRE AUX COMPTES"""
    kinds = classify_pages([*DOCUMENT[:6], last, "Responsabilités de l'auditeur"], NON_FINANCIAL)
    assert kinds[-2:] == [NOTES, OTHER]


def test_an_auditor_report_is_found_by_its_heading_on_the_opinion():
    # ARTES: the report starts under the last note; Elbene: its title is damaged by the OCR.
    shared = "\n".join([f"La note continue, ligne {n} du texte." for n in "abcdefghij"])
    shared += "\nFondement de l'opinion\nNous avons effectué notre audit selon les normes."
    damaged = "## OBJFT : RAPORT GENFRAL\n## 2-Fondement de l'opinion avec réserves\nNous avons..."
    for first, kind in ((shared, NOTES), (damaged, OTHER)):
        pages = [COVER, ASSETS, LIABILITIES, INCOME, CASH_FLOW, NOTES_START, first, AUDIT_NEXT]
        assert classify_pages(pages, NON_FINANCIAL)[-2:] == [kind, OTHER]


def test_notes_printed_after_the_auditor_report_are_notes():
    more = "Notes complémentaires aux notes aux états financiers\nLes transactions en devises..."
    pages = [COVER, ASSETS, LIABILITIES, INCOME, CASH_FLOW, AUDIT_START, AUDIT_NEXT, more, "Suite"]
    assert classify_pages(pages, NON_FINANCIAL)[-4:] == [OTHER, OTHER, NOTES, NOTES]


def test_an_opinion_named_in_a_note_is_not_a_report():
    note = "Le fondement de l'opinion des auditeurs fait référence à un litige avec un client."
    pages = [COVER, ASSETS, LIABILITIES, INCOME, CASH_FLOW, NOTES_START, note]
    assert classify_pages(pages, NON_FINANCIAL)[-1] == NOTES
