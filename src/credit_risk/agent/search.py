"""Search the notes of a document: by words, by meaning, or both (hybrid).

- Words: PostgreSQL full-text search in French (stemming: "garanties" finds "garantie"),
  any word of the question counts. Accounting terms ("nantissement", "hypothèque") are
  found well this way.
- Meaning: cosine distance between the embedding of the question and of each passage
  (pgvector), which finds a passage worded differently from the question.
- Hybrid: both rankings merged by reciprocal rank fusion, which needs no score scaling:
  a passage ranked high by either method comes first.

Search by meaning is the default: measured on 31 documents (evaluation/notes_questions.yaml)
with bge-m3, it finds the right note among 5 passages for 88 % of the test questions,
against 80 % for hybrid and 78 % for words, because a question worded like an analyst
shares few words with the note headings and the word search then adds noise. Without the
question's embedding (the embedding model not available), the search falls back to words.

Every result carries its page, so that an answer can cite it.
"""

import re
from dataclasses import dataclass

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from credit_risk.db.models import NoteChunk

WORDS, MEANING, HYBRID = "words", "meaning", "hybrid"
CANDIDATES = 20  # passages taken from each method before merging
FUSION_K = 60  # reciprocal rank fusion constant, the usual value


@dataclass(frozen=True)
class Hit:
    chunk_id: int
    page_number: int
    heading: str | None
    text: str
    score: float


def words_query(question: str) -> str | None:
    """The question as a French full-text query where any word counts: "a | b | c"."""
    words = [w for w in re.findall(r"\w+", question.lower()) if len(w) > 2]
    return " | ".join(words) or None


def by_words(session: Session, document_id: int, question: str, limit: int) -> list[int]:
    query = words_query(question)
    if query is None:
        return []
    tsquery = func.to_tsquery(text("'french'"), query)
    rank = func.ts_rank(NoteChunk.search, tsquery)
    return list(
        session.scalars(
            select(NoteChunk.id)
            .where(NoteChunk.document_id == document_id, NoteChunk.search.op("@@")(tsquery))
            .order_by(rank.desc(), NoteChunk.id)
            .limit(limit)
        )
    )


def by_meaning(
    session: Session, document_id: int, vector: list[float] | None, limit: int
) -> list[int]:
    if vector is None:
        return []
    distance = NoteChunk.embedding.cosine_distance(vector)
    return list(
        session.scalars(
            select(NoteChunk.id)
            .where(NoteChunk.document_id == document_id, NoteChunk.embedding.is_not(None))
            .order_by(distance, NoteChunk.id)
            .limit(limit)
        )
    )


def fuse(rankings: list[list[int]]) -> list[tuple[int, float]]:
    """Reciprocal rank fusion: each ranking gives 1 / (k + rank) to each of its ids."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, chunk_id in enumerate(ranking, 1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1 / (FUSION_K + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def search_notes(
    session: Session,
    document_id: int,
    question: str,
    vector: list[float] | None,
    limit: int = 5,
    method: str = MEANING,
) -> list[Hit]:
    """The passages of the document's notes that best answer the question; `vector` is
    the question's embedding (None: search by words only)."""
    if vector is None:
        method = WORDS
    rankings = []
    if method in (WORDS, HYBRID):
        rankings.append(by_words(session, document_id, question, CANDIDATES))
    if method in (MEANING, HYBRID):
        rankings.append(by_meaning(session, document_id, vector, CANDIDATES))
    best = fuse(rankings)[:limit]
    chunks = {
        chunk.id: chunk
        for chunk in session.scalars(
            select(NoteChunk).where(NoteChunk.id.in_([chunk_id for chunk_id, _ in best]))
        )
    }
    return [
        Hit(chunk_id, chunks[chunk_id].page_number, chunks[chunk_id].heading,
            chunks[chunk_id].text, score)
        for chunk_id, score in best
    ]  # fmt: skip
