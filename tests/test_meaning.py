"""The answer says what an amount is: given or received, a guarantee or not, an event or not."""

import json

from credit_risk.agent.meaning import meaning_problems, with_sides, without_program_words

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
    assert meaning_problems("La société doit 59 319 168 DT aux banques (page 18).", results)
    assert not meaning_problems(
        "18 030 693 DT aux banques et 40 833 580 DT à l'État (page 18).", results
    )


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
