"""The accounting words added to an analyst's question."""

from credit_risk.agent.vocabulary import for_the_llm, for_the_search

GUARANTEES = "Quelles protections la société a-t-elle accordées à ses prêteurs ?"


def test_the_words_of_the_notes_are_added_to_the_question():
    question = "Quelles opérations ont eu lieu avec les actionnaires ou les filiales ?"
    for asked in (for_the_search(question), for_the_llm(question)):
        assert asked.startswith(question)
        assert "parties liées" in asked


def test_the_llm_gets_no_word_it_could_give_as_the_answer():
    assert "hypothèques" in for_the_search(GUARANTEES)
    assert "hypothèques" not in for_the_llm(GUARANTEES)


def test_a_question_without_a_known_topic_is_left_as_asked():
    question = "Quel est le total du bilan ?"
    assert for_the_search(question) == for_the_llm(question) == question


def test_a_question_on_everything_gets_no_words():
    question = "Parle des stocks, des clients, des emprunts et des garanties"
    assert for_the_llm(question) == question
