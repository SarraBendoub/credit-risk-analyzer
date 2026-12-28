import uuid

import pytest

from credit_risk.agent.search import HYBRID, MEANING, WORDS, fuse, search_notes, words_query
from credit_risk.db.models import Document, NoteChunk
from credit_risk.db.session import SessionLocal


def vector(*ones: int) -> list[float]:
    """A 1024-dimension vector with 1.0 at the given positions."""
    values = [0.0] * 1024
    for position in ones:
        values[position] = 1.0
    return values


PASSAGES = [
    # page, heading, text, embedding
    (10, "II-4 Stocks", "Les stocks sont valorisés au coût moyen pondéré.", vector(0)),
    (21, "X. ENGAGEMENTS HORS BILAN", "Une hypothèque de premier rang garantit le crédit.",
     vector(1)),
    (22, "XII. PARTIES LIEES", "Les transactions avec la société mère.", vector(2)),
]  # fmt: skip


@pytest.fixture
def session():
    with SessionLocal() as session:
        document = Document(file_path="x.pdf", file_hash=uuid.uuid4().hex)
        session.add(document)
        session.flush()
        for page, heading, text, embedding in PASSAGES:
            session.add(
                NoteChunk(
                    document_id=document.id,
                    page_number=page,
                    heading=heading,
                    text=text,
                    embedding=embedding,
                )
            )
        session.flush()
        session.info["document_id"] = document.id
        yield session
        session.rollback()


def pages(hits) -> list[int]:
    return [hit.page_number for hit in hits]


def test_words_are_found_in_french_with_their_forms(session):
    document_id = session.info["document_id"]
    # "hypothèques" (plural) finds "hypothèque"; the heading is searched too.
    hits = search_notes(session, document_id, "Quelles hypothèques ?", None, method=WORDS)
    assert pages(hits) == [21]
    assert pages(search_notes(session, document_id, "engagements", None, method=WORDS)) == [21]


def test_meaning_ranks_by_the_closest_embedding(session):
    document_id = session.info["document_id"]
    question = vector(2)
    question[0] = 0.5
    hits = search_notes(session, document_id, "x", question, limit=2, method=MEANING)
    assert pages(hits) == [22, 10]


def test_hybrid_puts_first_what_both_methods_find(session):
    document_id = session.info["document_id"]
    hits = search_notes(session, document_id, "garantie du crédit", vector(1), method=HYBRID)
    assert pages(hits)[0] == 21
    assert hits[0].heading == "X. ENGAGEMENTS HORS BILAN"


def test_meaning_by_default_and_words_without_an_embedding(session):
    document_id = session.info["document_id"]
    question = "stocks"  # found by words on page 10, by meaning on page 22
    by_default = pages(search_notes(session, document_id, question, vector(2)))
    assert by_default == pages(search_notes(session, document_id, question, vector(2), 5, MEANING))
    assert by_default != pages(search_notes(session, document_id, question, vector(2), 5, HYBRID))
    # Without the question's embedding, the search finds by words.
    assert pages(search_notes(session, document_id, "hypothèque", None)) == [21]


def test_another_document_is_never_searched(session):
    assert search_notes(session, session.info["document_id"] + 10_000, "stocks", vector(0)) == []


def test_fusion_and_query():
    assert fuse([[1, 2], [2, 3]])[0][0] == 2  # found by both
    assert words_query("Quelles sont les garanties ?") == "quelles | sont | les | garanties"
    assert words_query("à ?") is None
