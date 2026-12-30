from types import SimpleNamespace

from credit_risk.pipeline.notes import PASSAGE_SIZE, Passage, embed, is_heading, split_notes


def test_note_headings_are_recognised():
    for line in [
        "II-1 Immobilisations incorporelles (En DT)",
        "II- 2 Immobilisations corporelles",
        "VII. STOCK DE VIEILLES BATTERIES BLOQUE EN DOUANE",
        "I.Présentation du Groupe :",
        "Note 5 : Stocks",
        "3.1 Méthodes d'évaluation",
        "## II - PRINCIPES ET SYSTEME COMPTABLES",
        "B) NANTISSEMENT",
        "Note N°31 : Production immobilisée",
        "NOTE N° 13 : EMPRUNTS :",
        "B.10 EMPRUNTS",
        "B-10 Emprunts",
        "R.9 CHARGES FINANCIERES NETTES",
        "R6 – Autres charges d’exploitation :",
        "Note N°13-14 : Autres actifs courants",
    ]:
        assert is_heading(line), line
    for line in [
        "valorisées au coût d'acquisition selon la méthode du coût moyen pondéré. Le coût",
        "Immobilisations incorporelles en cours 26 -",  # a table row
        "Valeurs brutes Amortissements Provisions Valeurs comptables nettes",
        "b) le droit au bail des lieux d'exploitation",  # a list item
        "Terrains 12 991 374 9 474 101",
        "1. Première hypothèse : Aucune participation n'est détenue à titre temporaire, dans "
        "l'unique perspective de sa sortie",  # a long numbered sentence
        "41.666 DT HTVA.",  # an amount
        "1.351.492 DT.",
    ]:
        assert not is_heading(line), line


def test_a_passage_keeps_its_page_and_the_heading_of_its_note():
    passages = split_notes(
        [
            (6, "NOTES AUX ETATS FINANCIERS\nI-5 Les stocks\nLes stocks sont valorisés au coût "
             "moyen pondéré, les produits finis au coût de production."),
            (7, "Une provision est constituée pour les articles à rotation lente.\n"
             "I-6 Les placements\nNéant."),
        ]
    )  # fmt: skip
    assert passages == [
        # The page title before the first heading says nothing: it is not a passage.
        Passage(
            6,
            "I-5 Les stocks",
            "Les stocks sont valorisés au coût moyen pondéré, les produits finis au coût de "
            "production.",
        ),
        # The note continues on the next page: its passage keeps the heading.
        Passage(
            7, "I-5 Les stocks", "Une provision est constituée pour les articles à rotation lente."
        ),
        Passage(7, "I-6 Les placements", "Néant."),  # short, but an answer
    ]
    assert passages[0].searchable.startswith("I-5 Les stocks\nLes stocks sont valorisés")


def test_a_long_note_is_cut_into_passages_on_the_same_page():
    line = "Le détail des emprunts bancaires à moyen terme figure dans le tableau ci-dessous."
    passages = split_notes([(9, "II-10 Emprunts\n" + "\n".join([line] * 40))])
    assert len(passages) > 1
    assert all(p.page_number == 9 and p.heading == "II-10 Emprunts" for p in passages)
    assert all(len(p.text) <= PASSAGE_SIZE + len(line) for p in passages)
    smaller = split_notes([(9, "II-10 Emprunts\n" + "\n".join([line] * 40))], size=600)
    assert len(smaller) > len(passages)
    assert all(len(p.text) <= 600 + len(line) for p in smaller)


def test_a_short_piece_of_the_same_note_joins_the_passage_before():
    long = "Les immobilisations sont amorties selon le mode linéaire. " * 25
    passages = split_notes([(4, f"I-3 Immobilisations\n{long}\nfin.")])
    assert passages[-1].text.endswith("fin.")
    assert all(p.text != "fin." for p in passages)


class Embedder:
    def __init__(self, fails_at: int | None = None) -> None:
        self.calls = []
        self.fails_at = fails_at

    def embed(self, model, input):
        self.calls.append(len(input))
        if len(self.calls) == self.fails_at:
            raise ConnectionError("Ollama is not running")
        return SimpleNamespace(embeddings=[[1.0, 0.0] for _ in input])


def test_embeddings_are_asked_in_batches():
    embedder = Embedder()
    assert embed(["a"] * 70, embedder, "bge-m3") == [[1.0, 0.0]] * 70
    assert embedder.calls == [32, 32, 6]


def test_without_the_embedding_model_there_is_no_vector():
    assert embed(["a"] * 70, Embedder(fails_at=2), "bge-m3") is None


def test_a_page_number_alone_is_not_a_passage():
    passages = split_notes([(18, "NOTE 3 – CLIENTS\nLes créances sont saines.\n20")])
    assert passages == [Passage(18, "NOTE 3 – CLIENTS", "Les créances sont saines.\n20")]
    assert split_notes([(19, "21"), (20, "NOTE 4 – STOCKS\n- 21 -")]) == []


def test_running_headers_and_footers_are_left_out():
    notes = [("Stocks", "Les stocks sont évalués au coût moyen."),
             ("Emprunts", "Les emprunts sont remboursés en cinq ans."),
             ("Clients", "Total 12 345 678"),
             ("Capitaux propres", "Total 9 876 543")]  # fmt: skip
    pages = [
        (n, f"SOCIETE X - NOTES AUX ETATS FINANCIERS\nNote {n} : {subject}\n{text}"
            f"\nRapport annuel {n} | P a g e")
        for n, (subject, text) in enumerate(notes, 10)
    ]  # fmt: skip
    passages = split_notes(pages)
    # The totals are kept, even at the bottom of every page: no amount is dropped.
    assert [(p.heading, p.text) for p in passages] == [
        (f"Note {n} : {subject}", text) for n, (subject, text) in enumerate(notes, 10)
    ]
    # On two pages only, a repeated line is kept: it may be part of a note.
    assert len(split_notes(pages[:2])[0].text.splitlines()) == 2


def test_a_note_named_by_the_codes_of_its_balance_sheet_lines_has_its_own_heading():
    # Office Plast, New Body Line: without it, the notes of a page were one passage.
    text = (
        "AC05 & AC06 : Immobilisations financières :\nLe solde s'élève à 1 489 338 dinars.\n"
        "AC07&AC08 : Stocks :\nMoins : Provisions sur stock -16 742 -16 742"
    )
    assert [(p.heading, p.text) for p in split_notes([(9, text)])] == [
        (
            "AC05 & AC06 : Immobilisations financières",
            "Le solde s'élève à 1 489 338 dinars.",
        ),
        ("AC07&AC08 : Stocks", "Moins : Provisions sur stock -16 742 -16 742"),
    ]
