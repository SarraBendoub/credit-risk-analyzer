"""Measure the search of the notes (the agent's search_notes tool) on the digital documents
of evaluation/notes_questions.yaml: search by words, by meaning, and hybrid.

The passages are made as the pipeline makes them (text layer, page classification,
split_notes on the notes pages, embedding with the configured model), saved in the test
database inside a transaction that is rolled back at the end, then searched with the two
wordings of each topic: a paraphrase that avoids the words of the note headings, and
accounting terms.

Metrics, for each method and wording:
  hit_at_5   share of questions with a page of the right note among the 5 passages
             returned (the agent reads 5 passages and cites their pages);
  mrr        mean of 1 / rank of the first right passage (0 if not in the 5).
Also: share of labelled pages that are indexed as notes, seconds to embed a page, seconds
per search, and characters returned (the 5 passages of the search by meaning, with their
heading): what the agent's LLM must read for each search, so its time.

Rule 1, search method, fixed before measuring: the method with the best hit_at_5 over
both wordings is chosen; within 0.02 of each other, the one with the better hit_at_5 on
paraphrases, as analysts do not use the words of the headings. Chosen: meaning.

Rule 2, embedding model and passage size, fixed before measuring them: the pair with the
best meaning_hit_at_5 on development; pairs within 0.02 of the best are tied, and among
them the one that returns the fewest characters, then the fastest to embed. The
characters tie-break was dropped after the first results: a model that prefers short
passages returns fewer characters without being cheaper (docs/evaluation.md). The
differences between pairs were within the uncertainty of the measure, so bge-m3 with
passages of 1,200 characters was kept.

A model whose vectors are shorter than the database column is padded with zeros, which
changes no cosine distance, so no ranking.

Each pair is one MLflow run in the experiment "notes-search", each document a step
(metrics named document_...).

    python evaluation/evaluate_notes_search.py development
    python evaluation/evaluate_notes_search.py development --models bge-m3 --sizes 600 1200
"""

import argparse
import sys
import time
from pathlib import Path

import mlflow
import ollama
import yaml
from evaluate_statements import DATA, DOCUMENTS
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from tracked_run import start_run

from credit_risk.agent.search import HYBRID, MEANING, WORDS, search_notes
from credit_risk.config import settings
from credit_risk.db.models import EMBEDDING_DIMENSIONS, Document, NoteChunk
from credit_risk.pipeline import digital, notes
from credit_risk.pipeline.statements import NOTES, classify_pages
from credit_risk.statement_types import get_statement_type
from credit_risk.tracing import start_tracing

QUESTIONS = Path(__file__).parent / "notes_questions.yaml"
TEST_DATABASE = "postgresql+psycopg://credit_risk:credit_risk@localhost:5433/credit_risk_test"
METHODS = (WORDS, MEANING, HYBRID)
WORDINGS = ("paraphrase", "terms")
LIMIT = 5


def first_right(pages: list[int], expected: set[int]) -> int | None:
    """Rank (from 1) of the first returned passage on an expected page."""
    return next((rank for rank, page in enumerate(pages, 1) if page in expected), None)


def padded(vector: list[float]) -> list[float]:
    """The vector at the length of the database column, completed with zeros."""
    return list(vector) + [0.0] * (EMBEDDING_DIMENSIONS - len(vector))


def notes_pages(split: str) -> tuple[dict, dict, dict]:
    """The topics of each document of the split, and its notes pages as the pipeline finds
    them: (labels, topics by file, notes pages by file)."""
    labels = yaml.safe_load(QUESTIONS.read_text("utf-8"))
    splits = {d["file"]: d["split"] for d in yaml.safe_load(DOCUMENTS.read_text("utf-8"))}
    documents = {f: t for f, t in labels["documents"].items() if splits[f] == split}
    statement_type = get_statement_type("non_financial")
    pages = {}
    for file in documents:
        texts = digital.text_layer(str(DATA / file))
        kinds = classify_pages(texts, statement_type)
        pages[file] = [(n, texts[n - 1]) for n, kind in enumerate(kinds, 1) if kind == NOTES]
    return labels, documents, pages


def evaluate(split: str, model: str, size: int, labels: dict, documents: dict, pages: dict):
    client = ollama.Client(settings.ollama_url)
    print(f"== {split}, {model}, passages of {size} characters: {len(documents)} documents")
    tracking = start_tracing("notes-search")
    if tracking:
        start_run(run_name=f"{model} {size} {split}")
        mlflow.log_params(
            {
                "split": split,
                "documents": len(documents),
                "embedding_model": model,
                "passage_size": size,
                "limit": LIMIT,
            }
        )
    returned = []
    ranks = {(m, w): [] for m in METHODS for w in WORDINGS}
    totals = {"pages": 0, "embed_seconds": 0.0, "searches": 0, "search_seconds": 0.0}
    labelled = indexed = 0
    engine = create_engine(TEST_DATABASE)
    with engine.connect() as connection:
        transaction = connection.begin()
        session = Session(bind=connection)
        for step, (file, topics) in enumerate(documents.items(), 1):
            passages = notes.split_notes(pages[file], size)
            start = time.perf_counter()
            vectors = notes.embed([p.searchable for p in passages], client, model)
            totals["embed_seconds"] += time.perf_counter() - start
            totals["pages"] += len(pages[file])
            if vectors is None:
                raise SystemExit(f"The embedding model {model} does not answer.")
            document = Document(file_path=file, file_hash=f"evaluation {file}")
            session.add(document)
            session.flush()
            session.add_all(
                NoteChunk(
                    document_id=document.id,
                    page_number=p.page_number,
                    heading=p.heading,
                    text=p.text,
                    embedding=padded(vector),
                )
                for p, vector in zip(passages, vectors, strict=True)
            )
            session.flush()
            indexed_pages = {n for n, _ in pages[file]}
            document_hits = {m: [] for m in METHODS}
            misses = []
            for topic, expected_pages in topics.items():
                expected = set(expected_pages)
                labelled += len(expected)
                indexed += len(expected & indexed_pages)
                for wording in WORDINGS:
                    question = labels["topics"][topic][wording]
                    vector = padded(client.embed(model=model, input=question).embeddings[0])
                    for method in METHODS:
                        start = time.perf_counter()
                        hits = search_notes(session, document.id, question, vector, LIMIT, method)
                        totals["search_seconds"] += time.perf_counter() - start
                        totals["searches"] += 1
                        rank = first_right([hit.page_number for hit in hits], expected)
                        ranks[method, wording].append(rank)
                        document_hits[method].append(rank is not None)
                        if method == MEANING:
                            returned.append(
                                sum(len(hit.heading or "") + len(hit.text) for hit in hits)
                            )
                            if rank is None:
                                misses.append(f"{topic}/{wording}")
            print(
                f"  {file[:45]:45} {len(pages[file]):3} notes pages, {len(passages):3} passages:"
                + "".join(f"  {m} {sum(h)}/{len(h)}" for m, h in document_hits.items())
                + (f"  meaning missed {', '.join(misses)}" if misses else "")
            )
            if tracking:
                mlflow.log_metrics(
                    {f"document_{m}_hit_at_5": sum(h) / len(h) for m, h in document_hits.items()}
                    | {"document_passages": len(passages)},
                    step=step,
                )
        transaction.rollback()

    metrics = {}
    for (method, wording), found in ranks.items():
        metrics[f"{method}_{wording}_hit_at_5"] = sum(r is not None for r in found) / len(found)
        metrics[f"{method}_{wording}_mrr"] = sum(1 / r for r in found if r) / len(found)
    for method in METHODS:
        found = ranks[method, "paraphrase"] + ranks[method, "terms"]
        metrics[f"{method}_hit_at_5"] = sum(r is not None for r in found) / len(found)
        metrics[f"{method}_mrr"] = sum(1 / r for r in found if r) / len(found)
    metrics["labelled_pages_indexed"] = indexed / labelled
    metrics["embed_seconds_per_page"] = totals["embed_seconds"] / totals["pages"]
    metrics["seconds_per_search"] = totals["search_seconds"] / totals["searches"]
    metrics["characters_returned"] = sum(returned) / len(returned)
    for key, value in metrics.items():
        print(f"  {key:32} {value:.3f}")
    if tracking:
        mlflow.log_metrics(metrics)
        mlflow.end_run()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("split", choices=["development", "test"])
    parser.add_argument("--models", nargs="+", default=[settings.embedding_model])
    parser.add_argument("--sizes", nargs="+", type=int, default=[notes.PASSAGE_SIZE])
    arguments = parser.parse_args()
    labels, documents, pages = notes_pages(arguments.split)
    for model in arguments.models:
        for size in arguments.sizes:
            evaluate(arguments.split, model, size, labels, documents, pages)


if __name__ == "__main__":
    main()
