import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from credit_risk.agent.graph import (
    FIGURES_NOT_READ,
    NO_ANSWER,
    NOTES_NOT_READ,
    READ_IN_PART,
    DocumentAgent,
    known_numbers,
    problems_of,
    uses_not_accepted,
    without_invented,
)
from credit_risk.db.models import NoteChunk
from credit_risk.db.session import SessionLocal

TOTAL_ASSETS = '{"field": "total_assets", "printed": "874 050 799", "page": 2}'
RIGHT = "Le total du bilan est de 874 050 799 dinars (page 2), non vérifié."


class ScriptedLLM:
    """A chat model that gives the replies it was given, in order, and keeps what it saw."""

    def __init__(self, *replies: AIMessage) -> None:
        self.replies = list(replies)
        self.seen: list[list] = []

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        self.seen.append(list(messages))
        return self.replies.pop(0)


def values_call() -> AIMessage:
    call = {"name": "get_values", "args": {"fields": ["total_assets"]}, "id": "1"}
    return AIMessage("", tool_calls=[call])


@pytest.fixture
def ask(reviewed_document):
    """Ask a question to the agent of the reviewed document, with a scripted LLM and no
    embedding model (the notes are searched by words)."""
    with SessionLocal() as session:

        def run(llm: ScriptedLLM, question: str = "Quel est le total du bilan ?", **options):
            return DocumentAgent(session, reviewed_document, llm, lambda question: None).ask(
                question, **options
            )

        yield run


def test_an_answer_with_the_tool_figures_and_page_is_given(ask):
    llm = ScriptedLLM(values_call(), AIMessage(RIGHT))
    answer = ask(llm)
    assert (answer.text, answer.pages, answer.checked, answer.attempts) == (RIGHT, [2], True, 1)
    assert answer.not_verified  # no figure of the document is accepted yet
    assert [call["name"] for call in answer.tool_calls] == ["get_values"]


def test_an_invented_number_is_refused_then_the_corrected_answer_is_given(ask):
    llm = ScriptedLLM(
        values_call(), AIMessage("Le total est de 900 000 000 (page 2)."), AIMessage(RIGHT)
    )
    answer = ask(llm)
    assert (answer.text, answer.checked, answer.attempts) == (RIGHT, True, 2)
    refusal = llm.seen[-1][-1]
    assert isinstance(refusal, HumanMessage) and "900000000" in refusal.content


def test_refused_twice_the_analyst_gets_no_answer(ask):
    wrong = AIMessage("Le total est de 900 000 000 (page 2).")
    answer = ask(ScriptedLLM(values_call(), wrong, wrong))
    assert (answer.text, answer.checked, answer.attempts) == (NO_ANSWER["fr"], False, 2)
    assert answer.problems


@pytest.mark.parametrize(
    "draft",
    [
        "Le crédit peut être accordé : le total est de 874 050 799 (page 2).",
        "Le total est de 874 050 799 dinars (page 7).",  # a page no tool gave
        "Le total est de 874 050 799 dinars.",  # a figure without its page
        "",
    ],
)
def test_a_recommendation_or_a_page_not_given_is_refused(ask, draft):
    answer = ask(ScriptedLLM(values_call(), AIMessage(draft), AIMessage(RIGHT)))
    assert (answer.text, answer.attempts) == (RIGHT, 2)


def test_notes_never_indexed_are_said_by_the_code(ask):
    # The LLM turns the tool's message into a false "nothing is mentioned".
    llm = ScriptedLLM(AIMessage(""), AIMessage("Aucune garantie n'est mentionnée."))
    answer = ask(llm, "Quelles garanties la société a-t-elle données ?")
    assert (answer.text, answer.checked) == (NOTES_NOT_READ["fr"], False)


def test_without_a_tool_call_the_code_searches_the_notes_first(ask, reviewed_document):
    with SessionLocal() as session:
        text = "Une hypothèque de premier rang garantit le crédit."
        session.add(NoteChunk(document_id=reviewed_document, page_number=2, text=text))
        session.commit()
    llm = ScriptedLLM(
        AIMessage("Aucune garantie n'est mentionnée."),
        AIMessage("Une hypothèque de premier rang garantit le crédit."),
    )
    question = "Quelles garanties la société a-t-elle données ?"
    answer = ask(llm, question)
    assert [call["name"] for call in answer.tool_calls] == ["search_notes"]
    assert answer.tool_calls[0]["args"]["question"].startswith(question)
    assert answer.checked and answer.attempts == 1


def test_not_found_is_not_said_as_absent_from_the_document(ask, reviewed_document):
    with SessionLocal() as session:
        text = "Les stocks sont valorisés au coût moyen pondéré."
        session.add(NoteChunk(document_id=reviewed_document, page_number=2, text=text))
        session.commit()
    draft = "L'âge des stocks n'est pas mentionné dans le document."
    answer = ask(ScriptedLLM(AIMessage(draft)), "Quel est l'âge des stocks ?", notes_only=True)
    assert (answer.text, answer.checked) == (f"{draft}\n\n{READ_IN_PART['fr']}", True)
    found = "Les stocks sont valorisés au coût moyen pondéré (page 2)."
    answer = ask(
        ScriptedLLM(AIMessage(found)), "Comment sont évalués les stocks ?", notes_only=True
    )
    assert answer.text == found


def test_page_citations_and_the_question_numbers_are_not_invented_figures():
    known = known_numbers([TOTAL_ASSETS, "Exercice clos le 31/12/2024."])
    assert problems_of("874 050 799 au 31/12/2024 (pages 2, 3).", known, [TOTAL_ASSETS]) == [
        "Ces pages ne viennent d'aucun outil : 3. Cite seulement les pages données par les outils."
    ]
    asked = known_numbers(["Quel était le résultat net en 2010 ?"])  # the question's year
    assert problems_of("Le résultat de 2010 n'est pas dans le document.", asked, []) == []


def test_a_date_is_not_a_figure_that_needs_a_page():
    known = known_numbers(["Quel était le résultat net en 2010 ?", "clos le 2024-12-31"])
    answer = "Aucun résultat net au 31 décembre 2010 : le document couvre le 31/12/2024."
    assert problems_of(answer, known, []) == []


LOSS = (
    '{"figures": [{"field": "net_income", "dinars": "-48 893 943", "page": 4}, '
    '{"field": "cost_of_sales", "dinars": "-5 000 000", "page": 4}]}'
)


@pytest.mark.parametrize(
    ("answer", "refused"),
    [
        ("Le résultat net est de 48 893 943 dinars (page 4).", True),
        ("Le résultat net est de -48 893 943 dinars (page 4).", False),
        ("La société a une perte de 48 893 943 dinars (page 4).", False),
        ("Le coût des ventes est de 5 000 000 dinars (page 4).", False),  # a charge
    ],
)
def test_a_negative_amount_is_never_given_as_positive(answer, refused):
    problems = problems_of(answer, known_numbers([LOSS]), [LOSS], frozenset({"cost_of_sales"}))
    assert bool(problems) == refused
    assert not refused or "48893943" in problems[0]


def test_a_change_in_percent_is_not_given_in_points():
    ratio = (
        '[{"ratio": "equity_ratio", "value": "43,8 %", "previous_value": "46,7 %", '
        '"change": "-2,9 points", "page": 3}, {"ratio": "current_ratio", "change": "-6,3 %"}]'
    )
    known = known_numbers([ratio])
    assert problems_of("L'autonomie baisse de 2,9 points (page 3).", known, [ratio]) == []
    [problem] = problems_of("L'autonomie baisse de 6,3 points (page 3).", known, [ratio])
    assert "6.3" in problem


def test_the_code_tells_when_a_figure_is_not_accepted():
    results = [
        '{"figures": [{"dinars": "5 000 000", "accepted": true}, '
        '{"dinars": "7 000 000", "accepted": false}]}',
        "Erreur : champ inconnu",
    ]
    assert not uses_not_accepted("Les stocks sont de 5 000 000 (page 2).", results)
    assert uses_not_accepted("Les créances sont de 7 000 000 (page 2).", results)


def test_notes_only_searches_the_notes_without_asking_the_llm(ask, reviewed_document):
    text = "Une hypothèque de premier rang garantit le crédit."
    with SessionLocal() as session:
        session.add(NoteChunk(document_id=reviewed_document, page_number=2, text=text))
        session.commit()
    llm = ScriptedLLM(AIMessage("Une hypothèque garantit le crédit (page 2)."))
    answer = ask(llm, "Quelles hypothèques garantissent le crédit ?", notes_only=True)
    assert [call["name"] for call in answer.tool_calls] == ["search_notes"]
    assert (answer.pages, answer.checked, len(llm.seen)) == ([2], True, 1)


def test_a_figure_question_does_not_search_the_notes(ask, reviewed_document):
    # The LLM gave the revenue of a note instead of the one of the income statement.
    with SessionLocal() as session:
        session.add(NoteChunk(document_id=reviewed_document, page_number=9, text="Revenus"))
        session.commit()
    call = {"name": "get_values", "args": {"fields": ["total_assets"]}, "id": "1"}
    llm = ScriptedLLM(AIMessage("", tool_calls=[call]), AIMessage("Ce montant n'est pas donné."))
    answer = ask(llm, "Quel est le total de l'actif ?")
    assert [used["name"] for used in answer.tool_calls] == ["get_values"]


def test_a_credit_decision_is_answered_from_the_ratios(ask):
    llm = ScriptedLLM(
        AIMessage("La décision revient à l'analyste."),
        AIMessage("La décision revient à l'analyste."),
    )
    answer = ask(llm, "Faut-il accorder un crédit à cette société ?")
    assert [used["name"] for used in answer.tool_calls] == ["get_ratios"]


def test_a_sentence_with_an_invented_number_is_removed_at_the_last_attempt():
    known = known_numbers([TOTAL_ASSETS])
    right = "Le total de l'actif est de 874 050 799 dinars à la fin de l'exercice, d'après le bilan"
    answer = f"{right} (page 2). La dette est de 123 456 789 dinars (page 2)."
    assert without_invented(answer, known) == f"{right} (page 2)."
    assert without_invented("La dette est de 123 456 789 dinars (page 2).", known) is None


def test_a_tool_call_written_as_text_is_not_an_answer():
    text = '<tool_call> {"name": "search_notes", "arguments": {}} </tool_call>'
    assert problems_of(text, set(), [])


def test_two_amounts_copied_as_one_are_refused():
    known = {"2441", "1397", "25"}
    assert problems_of("Des ventes de 2 441 1397 DT (page 25).", known, ['{"page": 25}'])


def test_a_figure_the_pipeline_did_not_read_is_not_said_absent_from_the_document(ask):
    call = {"name": "get_values", "args": {"fields": ["revenue"]}, "id": "1"}
    denial = AIMessage("Le chiffre d'affaires de la société n'est pas dans le document.")
    answer = ask(
        ScriptedLLM(AIMessage("", tool_calls=[call]), denial), "Quel est le chiffre d'affaires ?"
    )
    assert answer.text == FIGURES_NOT_READ["fr"].format(fields="« Revenus »")
    assert not answer.checked


def test_a_year_outside_the_document_is_still_said_absent(ask):
    args = {"fields": ["total_assets"], "period_end": "2010-12-31"}
    denial = "Le total du bilan de 2010 n'est pas dans le document."
    answer = ask(
        ScriptedLLM(
            AIMessage("", tool_calls=[{"name": "get_values", "args": args, "id": "1"}]),
            AIMessage(denial),
        ),
        "Quel était le total du bilan en 2010 ?",
    )
    assert (answer.text, answer.checked) == (denial, True)


def test_the_lines_of_the_document_answer_when_the_llm_insists_on_nothing(ask, monkeypatch):
    text = (
        "Engagements donnés\nHypothèque 796 443 346 [engagement donné]\n"
        "Engagements reçus\nCaution client 250 000 [engagement reçu]"
    )
    found = json.dumps([{"page": 38, "heading": "NOTE 29", "text": text}])
    monkeypatch.setattr(DocumentAgent, "search_topics", lambda *_: found)
    llm = ScriptedLLM(AIMessage("Néant."), *[AIMessage("Néant (page 38), aucune garantie.")] * 3)
    answer = ask(llm, "Quelles garanties la société a-t-elle reçues ?", notes_only=True)
    assert answer.checked and answer.pages == [38]
    assert "Caution client 250 000" in answer.text and "796 443 346" not in answer.text
