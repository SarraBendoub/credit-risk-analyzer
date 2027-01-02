"""Measure whether the right table of the notes reaches the agent, for questions on one row
of a table (evaluation/row_questions.yaml), with and without the search by row names.

A question is found when the amount of its row is in what search_notes gives the LLM, so
this measures the search, not the answer; no LLM is asked. With --answers, the agent also
answers each question in the mode that searches the notes only, and the answer is right
when the checks passed and it gives the amount.

The documents are those of evaluate_agent.py, in its database.

    python evaluation/evaluate_note_rows.py development
    python evaluation/evaluate_note_rows.py test --scans --answers
"""

import argparse
import statistics
import sys
import time
from pathlib import Path

from evaluate_agent import ANSWERS, QUESTIONS, create_database, processed

# isort: split
import json
import re

import mlflow
import yaml
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from tracked_run import start_run

from credit_risk.agent import tools
from credit_risk.agent.local import embed_question, local_agent
from credit_risk.agent.vocabulary import for_the_search, topics_of
from credit_risk.config import settings
from credit_risk.db.models import Document
from credit_risk.db.session import engine
from credit_risk.tracing import start_tracing

ROW_QUESTIONS = Path(__file__).parent / "row_questions.yaml"
SCAN_QUESTIONS = Path(__file__).parent / "scan_row_questions.yaml"
COLUMN_QUESTIONS = Path(__file__).parent / "column_questions.yaml"
SCAN_COLUMN_QUESTIONS = Path(__file__).parent / "scan_column_questions.yaml"
APPLICATION = "postgresql+psycopg://credit_risk:credit_risk@localhost:5433/credit_risk"


def holds(text: str, amount: str, alone: bool = False) -> bool:
    """Whether the text has the amount, however its thousands and decimals are written, with
    or without the decimals of a full amount. `alone`: no other digits right after it."""
    forms = {amount.rstrip("%")}
    if re.fullmatch(r"[\d ]{5,}[.,]\d{2,3}", amount):
        forms.add(re.split(r"[.,]", amount)[0])
    after = r"(?![ .,\u202f\xa0]?\d)" if alone else r"(?!\d)"
    return any(
        re.search(r"(?<!\d)" + r"[ .,\u202f\xa0]?".join(re.sub(r"\D", "", form)) + after, text)
        for form in forms
    )


def scans(split: str, questions: Path = SCAN_QUESTIONS) -> tuple[dict, dict]:
    """The questions on scans and the documents, read in the application's database."""
    asked = yaml.safe_load(questions.read_text("utf-8"))
    asked = {key: entry[split] for key, entry in asked.items() if split in entry}
    with Session(create_engine(APPLICATION)) as session:
        found = session.execute(select(Document.file_hash, Document.id))
        ids = {file_hash: number for file_hash, number in found if file_hash in asked}
    if missing := set(asked) - set(ids):
        print(f"  not processed in the application, left out: {len(missing)} documents")
    return {key: asked[key] for key in asked if key in ids}, ids


def digital(split: str, questions: Path = ROW_QUESTIONS) -> tuple[dict, dict]:
    splits = {
        f: entry["split"] for f, entry in yaml.safe_load(QUESTIONS.read_text("utf-8")).items()
    }
    asked = yaml.safe_load(questions.read_text("utf-8"))
    asked = {file: entry for file, entry in asked.items() if splits[file] == split}
    create_database()
    return asked, processed(list(asked))


def given(session, document_id: int, question: str) -> str:
    """What the agent's first search of the notes gives the LLM."""
    topics, searched = topics_of(question), for_the_search(question)
    notes = tools.search_notes(
        session,
        document_id,
        searched,
        embed_question(searched),
        "|".join(topic.headings for topic in topics if topic.headings),
        "|".join(topic.lines for topic in topics if topic.lines),
        question,
    )
    return "\n".join(note.text for note in notes)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("split", choices=["development", "test", "held_out"])
    parser.add_argument("--scans", action="store_true", help="the scanned documents")
    parser.add_argument("--columns", action="store_true", help="the tables with columns")
    parser.add_argument(
        "--unnamed", action="store_true", help="give the tables without the names of the columns"
    )
    parser.add_argument("--rows", nargs="+", type=int, default=[0, tools.ROWS])
    parser.add_argument("--answers", action="store_true", help="ask the LLM too")
    arguments = parser.parse_args()
    tools.NAME_COLUMNS = not arguments.unnamed
    if arguments.scans:
        file = SCAN_COLUMN_QUESTIONS if arguments.columns else SCAN_QUESTIONS
        questions, ids = scans(arguments.split, file)
    else:
        file = COLUMN_QUESTIONS if arguments.columns else ROW_QUESTIONS
        questions, ids = digital(arguments.split, file)
    database = create_engine(APPLICATION) if arguments.scans else engine
    kind = "scans" if arguments.scans else "digital"
    kind += " columns" if arguments.columns else ""
    kind += " unnamed" if arguments.unnamed else ""
    count = sum(map(len, questions.values()))
    tracking = start_tracing("note-rows")
    for rows in arguments.rows:
        tools.ROWS = rows
        found, right, seconds, sizes, missed, log = 0, 0, [], [], [], []
        with Session(database) as session:
            for file, asked in questions.items():
                agent = local_agent(session, ids[file]) if arguments.answers else None
                for entry in asked:
                    text = given(session, ids[file], entry["question"])
                    sizes.append(len(text))
                    if holds(text, entry["amount"]):
                        found += 1
                    else:
                        missed.append(f"{file.split('/')[-1][:20]}: {entry['question']}")
                    if agent is None:
                        continue
                    start = time.perf_counter()
                    answer = agent.ask(entry["question"], notes_only=True)
                    seconds.append(time.perf_counter() - start)
                    good = answer.checked and holds(answer.text, entry["amount"], alone=True)
                    right += good
                    log.append({"file": file, **entry, "right": good, "answer": answer.text})
        metrics = {"found": found / count, "characters": statistics.mean(sizes)}
        if arguments.answers:
            metrics |= {"right": right / count, "seconds_median": statistics.median(seconds)}
            name = f"rows {rows} {arguments.split} {kind}.json"
            (ANSWERS / name).write_text(json.dumps(log, ensure_ascii=False, indent=1), "utf-8")
        print(
            f"== {arguments.split} {kind}, {rows} notes by row: {found} of {count} found", metrics
        )
        for line in missed:
            print("  missed", line)
        if tracking:
            with start_run(run_name=f"rows {rows} {arguments.split} {kind}"):
                mlflow.log_params(
                    {
                        "split": arguments.split,
                        "kind": kind,
                        "rows": rows,
                        "model": settings.agent_model,
                    }
                )
                mlflow.log_metrics(metrics)


if __name__ == "__main__":
    main()
