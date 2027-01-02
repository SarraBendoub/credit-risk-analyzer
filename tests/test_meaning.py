"""The answer says what an amount is: given or received, a guarantee or not, an event or not."""

import json

from credit_risk.agent.meaning import (
    denial_problems,
    meaning_problems,
    nothing_problems,
    quoted_commitments,
    with_sides,
    with_state_debts,
    with_wide_overdrafts,
    without_nothing,
    without_program_words,
)

COMMITMENTS = """Engagements donnés :
Garanties réelles Néant Néant Néant
Effets escomptés et non échus 24 356 900
Total 24 356 900
Engagements reçus
Cautions 248 250"""


def result(text: str, heading: str = "X. ENGAGEMENTS HORS BILAN") -> list[str]:
    return [json.dumps([{"page": 24, "heading": heading, "text": text}])]


def test_the_side_of_each_commitment_is_written():
    lines = with_sides(COMMITMENTS).split("\n")
    assert lines[1] == "Garanties réelles Néant [engagement donné]"
    assert lines[5] == "Cautions 248 250 [engagement reçu]"


def test_a_note_without_the_two_sides_is_unchanged():
    assert with_sides("Stocks 24 356 900") == "Stocks 24 356 900"


def test_a_guarantee_received_is_not_given():
    results = result(with_sides(COMMITMENTS))
    assert meaning_problems("Des cautions de 248 250 DT sont accordées (page 24).", results)
    assert not meaning_problems("Cautions reçues : 248 250 DT (page 24).", results)
    assert not meaning_problems("Engagements reçus :\n- cautions de 248 250 DT", results)


def test_discounted_bills_are_not_a_guarantee():
    results = result(with_sides(COMMITMENTS))
    assert meaning_problems("Les garanties réelles sont de 24 356 900 DT (page 24).", results)
    assert not meaning_problems("Effets escomptés : 24 356 900 DT (page 24).", results)


def test_a_debt_to_the_state_among_the_loans_is_told():
    note = "Emprunts bancaires 18 030 693\nAutres dettes envers l'Etat 40 833 580"
    results = result(note, "IV.11 Emprunts")
    told = with_state_debts("Les emprunts sont de 59 319 168 DT (page 24).", results)
    assert "dettes envers l'État" in told and told.endswith("(page 24).")
    already = "Emprunts : 18 030 693 DT, et 40 833 580 DT dus à l'État (page 24)."
    assert with_state_debts(already, results) == already


def test_statements_that_do_not_reflect_later_events_do_not_say_there_is_none():
    note = "Ils ne reflètent pas les évènements survenus postérieurement à cette date."
    results = result(note, "IX. Evénements postérieurs")
    assert meaning_problems("Non, aucun fait important n'est survenu (page 31).", results)
    assert not meaning_problems("Le document ne le précise pas (page 31).", results)


def test_a_later_event_is_not_denied():
    heading = "V. EVENEMENT POSTERIEURE A LA CLOTURE"
    decided = result("L'assemblée du 15 Juillet 2025 a décidé d'affecter le résultat.", heading)
    assert meaning_problems("Aucun événement n'est survenu après la clôture (page 7).", decided)
    nothing = result("La société n'a pas enregistré d'évènements importants.", heading)
    assert not meaning_problems("Aucun événement n'est survenu (page 9).", nothing)


def test_the_names_of_the_program_are_not_shown():
    labels = {"total_equity": "Total des capitaux propres", "revenue": "Revenus"}
    answer = "Le total_equity est de 5 DT (accepted: false) ; capitaux propres (total_equity)."
    assert without_program_words(answer, labels) == (
        "Le Total des capitaux propres est de 5 DT (non vérifié) ; capitaux propres."
    )


def test_a_note_named_after_one_side():
    text = with_sides("Cautions 248 250", "X. 4 Engagements reçus")
    assert text == "Cautions 248 250 [engagement reçu]"


def test_an_answer_that_finds_nothing_is_shown_the_lines_on_the_subject():
    lines = result("Dividendes versés aux actionnaires (29 405 593)", "Lignes")
    assert denial_problems("Non, aucun dividende n'a été distribué.", lines, "Lignes")
    assert not denial_problems("29 405 593 DT ont été distribués.", lines, "Lignes")
    assert not denial_problems("Non.", result("Dividendes", "Autre note"), "Lignes")


def test_the_balance_sheet_total_is_not_the_bank_overdrafts_alone():
    field = "bank_overdrafts_and_other_financial_liabilities"
    figure = {"figures": [{"field": field, "printed": "102 395 227", "page": 3}]}
    results = [json.dumps(figure), *result("Concours bancaires 10 879 997", "NOTE 17")]
    answer = "102 395 227 DT de concours bancaires ;\n10 879 997 DT de concours bancaires"
    assert with_wide_overdrafts(answer, results) == (
        "102 395 227 DT de concours bancaires et autres passifs financiers ;\n"
        "10 879 997 DT de concours bancaires"
    )


def test_a_commitment_received_is_not_denied():
    results = result(with_sides(COMMITMENTS))
    assert denial_problems("La société n'a aucun engagement reçu.", results, "Lignes")
    nothing = result(with_sides("Engagements donnés\nAval 5 000\nEngagements reçus\nAval Néant"))
    assert not denial_problems("La société n'a aucun engagement reçu.", nothing, "Lignes")


MORTGAGES = """1/ Engagements donnés
* Hypothèques 796 443 346
2/ Engagements reçus
*Cautionnements 9 530 000"""


def found_note(text: str) -> list[str]:
    return [json.dumps([{"page": 38, "heading": "NOTE 29", "text": with_sides(text)}])]


def test_nothing_is_not_said_beside_the_amounts_given():
    # Carthage Cement: a right list of guarantees ended with "Néant.".
    answer = "Hypothèques : 796 443 346 (page 38)\n\nNéant (no information) for the banks."
    assert without_nothing(answer) == "Hypothèques : 796 443 346 (page 38)"
    kept = "Donnés : 796 443 346 (page 38)\n- Engagements reçus : Néant"
    assert without_nothing(kept) == kept
    assert without_nothing("Néant (page 38).") == "Néant (page 38)."


def test_nothing_alone_is_refused_when_the_note_gives_commitments():
    answer = "No bank names are mentioned in the document.\n\nNéant."
    [problem] = nothing_problems(answer, found_note(MORTGAGES))
    assert "796 443 346" in problem
    # The note itself says "Néant" of something: the answer can be right.
    assert nothing_problems(answer, found_note(COMMITMENTS)) == []
    assert nothing_problems("Hypothèques : 796 443 346 (page 38)", found_note(MORTGAGES)) == []


def test_nothing_is_refused_when_no_passage_says_it():
    # Somocer: the guarantees received are on a page the search did not give.
    found = found_note("Engagements hors bilan avec les parties liées\nTotal 6 726 040")
    [problem] = nothing_problems("Néant (page 29).", found)
    assert "Aucun passage" in problem


def test_the_commitments_received_are_shown_after_many_given_ones():
    given = "\n".join(f"Hypothèque {n} 1 000 00{n}" for n in range(9))
    text = f"Engagements donnés\n{given}\nEngagements reçus\nCaution client 250 000"
    [problem] = nothing_problems("Néant (page 38).", found_note(text))
    assert "250 000" in problem


def test_the_commitments_asked_about_are_copied_by_code():
    found = found_note(MORTGAGES)
    received = quoted_commitments("Quelles garanties a-t-elle reçues ?", found)
    assert received.splitlines()[2:] == ["- *Cautionnements 9 530 000 – engagement reçu (page 38)"]
    given = quoted_commitments("What guarantees did the company give?", found, "en")
    assert "796 443 346" in given and "9 530 000" not in given
    both = quoted_commitments("Quelles sont les garanties ?", found)
    assert "796 443 346" in both and "9 530 000" in both
    assert quoted_commitments("Quelles garanties ?", found_note("Rien ici")) is None
