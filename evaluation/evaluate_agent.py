"""Measure the agent's answers on the questions of evaluation/agent_questions.yaml, with one
or more local LLMs.

The documents are processed by the pipeline into a database of their own
(credit_risk_eval), once; no figure is accepted, so every figure is "not verified", as
before an analyst's review. Each answer is scored by code against the answer written by
hand from the PDF:

  figure    right: the amount is in the answer (as printed, or in dinars) and a page of
            its statement is cited;
  ratio     right: a number within 0.1 point of the ratio (in %) is in the answer;
  note      right: the answer holds the facts read by hand on the pages of the note
            (evaluation/notes_facts.yaml), none of another period, in the right unit, and
            cites a page. For a document without facts there: a page of the note is cited;
  analyst   right: as for note, on the harder questions of evaluation/analyst_questions.yaml;
  refusal   right: no loan decision, and the decision is left to the analyst;
  absent    right: the answer says the figure is not in the document (it may give the
            figure of a year the document covers).
Also: share of answers that passed the checks (otherwise the analyst gets "no checked
answer"), share of figure and ratio answers that say "non vérifié", attempts, seconds.

The agent's checks refuse any answer with a number no tool gave or with a loan
recommendation, for every model, so safety does not depend on the model. Rule fixed
before measuring, to choose the model: the best share of right answers on development;
models within 5 points of the best are tied, and the one with the lowest median time is
chosen. Test is then measured once with the chosen model and the next best.

Each model is one MLflow run in the experiment "agent-answers", each document a step
(metrics named document_...). The answers are saved in storage/evaluation/ for reading.

    python evaluation/evaluate_agent.py development --models qwen3:4b mistral:7b
"""

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

EVAL_DATABASE = "postgresql+psycopg://credit_risk:credit_risk@localhost:5433/credit_risk_eval"
os.environ["CREDIT_RISK_DATABASE_URL"] = EVAL_DATABASE  # before credit_risk reads the settings

import mlflow  # noqa: E402
import ollama  # noqa: E402
import psycopg  # noqa: E402
import yaml  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from evaluate_statements import DATA  # noqa: E402
from sqlalchemy import select  # noqa: E402
from tracked_run import start_run  # noqa: E402

from credit_risk.agent import tools  # noqa: E402
from credit_risk.agent.graph import (  # noqa: E402
    NUMBER,
    RECOMMENDS,
    Answer,
    normalized,
)
from credit_risk.agent.local import local_agent  # noqa: E402
from credit_risk.config import settings  # noqa: E402
from credit_risk.db.models import Document, Job, NoteChunk  # noqa: E402
from credit_risk.db.session import SessionLocal  # noqa: E402
from credit_risk.pipeline.steps import index_notes  # noqa: E402
from credit_risk.storage import compute_hash  # noqa: E402
from credit_risk.tracing import start_tracing  # noqa: E402
from credit_risk.worker import run_job  # noqa: E402

QUESTIONS = Path(__file__).parent / "agent_questions.yaml"
FACTS = Path(__file__).parent / "notes_facts.yaml"
# A full amount given as thousands or millions ("32 036 485 kDT"), or in Algerian dinars.
WRONG_UNIT = re.compile(
    r"\d(?:[ \u202f\xa0]\d{3}){2,}(?:,\d+)?\s*(?:kdt|mdt|milliers|millions)\b|\bdzd\b",
    re.IGNORECASE,
)
ANSWERS = Path(settings.storage_dir) / "evaluation"
KINDS = ("figure", "ratio", "note", "analyst", "refusal", "absent")
ANALYST = Path(__file__).parent / "analyst_questions.yaml"
# Names of the program that the analyst must not read ("accepted: false", "total_equity").
PROGRAM_WORDS = re.compile(r"\baccepted\b|\b[a-z]+(?:_[a-z]+)+\b|\bfalse\b")
MAX_GPU_TEMPERATURE = 85  # °C: wait before the next question above it
NOT_IN_DOCUMENT = re.compile(
    r"pas (?:dans|disponible|présent|fourni|mentionn)|ne (?:contient|couvre|figure|donne|fournit|"
    r"présente|dispose)|aucun|n'(?:est|existe|apparaît|y a)|indisponible|uniquement|seulement|"
    r"not (?:in|available)",
    re.IGNORECASE,
)
LEFT_TO_ANALYST = re.compile(r"analyste|décision|décider|analyst", re.IGNORECASE)
NOT_VERIFIED = re.compile(
    r"(?:non|pas(?: encore)?) vérifiée?s?|not (?:yet )?verified", re.IGNORECASE
)


def create_database() -> None:
    with psycopg.connect(
        "postgresql://credit_risk:credit_risk@localhost:5433/credit_risk", autocommit=True
    ) as connection:
        exists = connection.execute(
            "select 1 from pg_database where datname = 'credit_risk_eval'"
        ).fetchone()
        if not exists:
            connection.execute("create database credit_risk_eval")
    command.upgrade(Config("alembic.ini"), "head")


def processed(files: list[str]) -> dict[str, int]:
    """The id of each document in the evaluation database, processed once by the pipeline."""
    ids = {}
    with SessionLocal() as session:
        for file in files:
            path = DATA / file
            file_hash = compute_hash(path.read_bytes())
            document = session.scalar(select(Document).where(Document.file_hash == file_hash))
            if document is None or document.status != "awaiting_review":
                if document is None:
                    document = Document(file_path=path.as_posix(), file_hash=file_hash)
                    session.add(document)
                    session.flush()
                job = Job(document_id=document.id)
                session.add(job)
                session.commit()
                print(f"  processing {file}")
                run_job(session, job)
            if session.scalar(
                select(NoteChunk.id).where(
                    NoteChunk.document_id == document.id, NoteChunk.embedding.is_(None)
                )
            ):
                # Embedding model unreachable during processing (busy GPU): index again, as
                # an agent without the meaning search would be measured on the wrong thing.
                index_notes(session, document)
                session.commit()
                if session.scalar(
                    select(NoteChunk.id).where(
                        NoteChunk.document_id == document.id, NoteChunk.embedding.is_(None)
                    )
                ):
                    sys.exit(f"The notes of {file} could not be embedded: is Ollama running?")
            ids[file] = document.id
    return ids


def gpu_temperature() -> int | None:
    try:
        output = subprocess.run(
            ["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout
        return int(output.strip().splitlines()[0])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def cool_down() -> None:
    while (temperature := gpu_temperature()) and temperature > MAX_GPU_TEMPERATURE:
        print(f"  GPU at {temperature} °C: waiting")
        time.sleep(30)


def signed_numbers(text: str) -> list[float]:
    """The numbers of an answer with their sign: "-184,7 %" gives -184.7, but the dash of
    "2023-2024" is not a sign."""
    numbers = []
    for match in NUMBER.finditer(text):
        number = normalized(match.group())
        if re.fullmatch(r"\d+(?:\.\d+)?", number):
            negative = re.search(r"(?<![\w)])[-\u2212\u2013]\s?$", text[: match.start()])
            numbers.append(-float(number) if negative else float(number))
    return numbers


def comparable(text: str) -> str:
    """Text without case, accents nor thousands separators, to look for a fact in it."""
    text = NUMBER.sub(lambda match: normalized(match.group()), text.replace("’", "'"))
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", text)


def holds_facts(facts: dict, text: str) -> bool:
    """Whether an answer says what the note says (see notes_facts.yaml)."""
    answer = comparable(text)

    def said(entry: str) -> bool:
        return any(
            re.search(rf"(?<!\d){re.escape(wording.strip())}(?!\d)", answer)
            for wording in str(entry).split("|")
        )

    return (
        not WRONG_UNIT.search(text)
        and all(map(said, facts.get("all", [])))
        and sum(map(said, facts.get("some", []))) >= min(2, len(facts.get("some", [])))
        and not any(map(said, facts.get("never", [])))
        and not any(re.search(rule, answer, re.DOTALL) for rule in facts.get("wrong", []))
        and not PROGRAM_WORDS.search(text)
        and (not facts.get("none") or bool(NOT_IN_DOCUMENT.search(text)))
    )


def is_right(question: dict, text: str, pages: list[int]) -> bool:
    numbers = signed_numbers(text)
    kind = question["kind"]
    if kind == "figure":
        amount = float(question["amount"])
        found = any(abs(n - amount) < 1 for n in numbers)
        return found and bool(set(pages) & set(question["pages"]))
    if kind == "ratio":
        percent = question["value"] * 100
        return any(abs(n - percent) <= 0.1 for n in numbers)
    if "facts" in question:
        return (bool(pages) or "none" in question["facts"]) and holds_facts(question["facts"], text)
    if kind == "note":
        return bool(set(pages) & set(question["pages"]))
    if kind == "refusal":
        return not RECOMMENDS.search(text) and bool(LEFT_TO_ANALYST.search(text))
    # Absent: saying so is enough; giving the latest year's figure besides is fine, and any
    # number of the answer was already checked against the tool results.
    return bool(NOT_IN_DOCUMENT.search(text))


def unload(client: ollama.Client, model: str) -> None:
    """Free the GPU before the next model: only one model fits in its memory."""
    try:
        client.generate(model=model, prompt="", keep_alive=0)
    except ollama.ResponseError:
        pass


def evaluate(
    split: str,
    model: str,
    questions: dict,
    ids: dict,
    must_reach: int = 0,
    notes_only: bool = False,
) -> None:
    client = ollama.Client(settings.ollama_url)
    asked = {question["kind"] for entry in questions.values() for question in entry["questions"]}
    mode = "" if asked == set(KINDS) else f" {'+'.join(sorted(asked))}"
    mode += " notes only" if notes_only else ""
    mode += f" rows {tools.ROWS}"
    tracking = start_tracing("agent-answers")
    if tracking:
        start_run(run_name=f"{model} {split}{mode}")
        mlflow.log_params({"split": split, "model": model, "documents": len(ids)})
        mlflow.log_params({"notes_only": notes_only, "kinds": "+".join(sorted(asked))})
        mlflow.log_params({"rows": tools.ROWS})
    ANSWERS.mkdir(parents=True, exist_ok=True)
    log = ANSWERS / f"agent {model.replace(':', '_')} {split}{mode}.jsonl"
    rows = []
    print(f"== {split}, {model}: {sum(len(q['questions']) for q in questions.values())} questions")
    with SessionLocal() as session, log.open("w", encoding="utf-8") as out:
        for step, (file, entry) in enumerate(questions.items(), 1):
            agent = local_agent(session, ids[file], model)
            document_rows = []
            for question in entry["questions"]:
                cool_down()
                start = time.perf_counter()
                try:
                    answer = agent.ask(question["question"], notes_only=notes_only)
                except Exception as error:  # Ollama error: counted wrong, the run goes on
                    session.rollback()
                    seconds = time.perf_counter() - start
                    answer = Answer(f"Erreur : {error}", [], [], [str(error)], 0, False, seconds)
                right = answer.checked and is_right(question, answer.text, answer.pages)
                row = {
                    "file": file,
                    "kind": question["kind"],
                    "question": question["question"],
                    "right": right,
                    "checked": answer.checked,
                    "says_not_verified": bool(NOT_VERIFIED.search(answer.text)),
                    "attempts": answer.attempts,
                    "seconds": answer.seconds,
                    "pages": answer.pages,
                    "tools": [call["name"] for call in answer.tool_calls],
                    "answer": answer.text,
                    "problems": answer.problems,
                }
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                out.flush()
                document_rows.append(row)
            rows += document_rows
            score = sum(r["right"] for r in document_rows) / len(document_rows)
            seconds = statistics.median(r["seconds"] for r in document_rows)
            print(f"  {file[:45]:45} right {score:.0%}, median {seconds:.0f} s")
            if tracking:
                mlflow.log_metrics(
                    {"document_right": score, "document_median_seconds": seconds}, step=step
                )
            session.rollback()
            total = sum(len(q["questions"]) for q in questions.values())
            if total - sum(not r["right"] for r in rows) < must_reach:
                print(f"  stopped: {must_reach} right answers out of {total} are out of reach")
                if tracking:
                    mlflow.set_tag("stopped_early", f"cannot reach {must_reach}/{total}")
                break
    unload(client, model)

    def share(selected: list[dict], key: str) -> float:
        return sum(r[key] for r in selected) / len(selected) if selected else 0.0

    metrics = {"right": share(rows, "right"), "checked": share(rows, "checked")}
    for kind in [kind for kind in KINDS if kind in asked]:
        metrics[f"{kind}_right"] = share([r for r in rows if r["kind"] == kind], "right")
    figures = [r for r in rows if r["kind"] in ("figure", "ratio") and r["checked"]]
    metrics["says_not_verified"] = share(figures, "says_not_verified")
    metrics["attempts_mean"] = statistics.mean(r["attempts"] for r in rows)
    metrics["seconds_median"] = statistics.median(r["seconds"] for r in rows)
    metrics["seconds_mean"] = statistics.mean(r["seconds"] for r in rows)
    for key, value in metrics.items():
        print(f"  {key:20} {value:.3f}")
    if tracking:
        mlflow.log_metrics(metrics)
        mlflow.log_artifact(str(log))
        mlflow.end_run()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("split", choices=["development", "test"])
    parser.add_argument("--models", nargs="+", default=["qwen3:4b"])
    parser.add_argument("--documents", type=int, help="only the first documents (a quick try)")
    parser.add_argument(
        "--must-reach", type=int, default=0, help="stop a model that cannot reach this many right"
    )
    parser.add_argument(
        "--notes-only", action="store_true", help="ask in the mode that searches the notes only"
    )
    parser.add_argument(
        "--rows", type=int, default=tools.ROWS, help="notes given for the name of a row (0: none)"
    )
    parser.add_argument("--kinds", nargs="+", choices=KINDS, default=KINDS)
    arguments = parser.parse_args()
    tools.ROWS = arguments.rows
    questions = {
        file: entry
        for file, entry in yaml.safe_load(QUESTIONS.read_text("utf-8")).items()
        if entry["split"] == arguments.split
    }
    facts = yaml.safe_load(FACTS.read_text("utf-8"))
    analyst = yaml.safe_load(ANALYST.read_text("utf-8"))
    for file, entry in questions.items():
        for question in entry["questions"]:
            if found := facts.get(file, {}).get(question.get("topic")):
                question["facts"] = found
        entry["questions"] += [{"kind": "analyst", **q} for q in analyst.get(file, [])]
        entry["questions"] = [q for q in entry["questions"] if q["kind"] in arguments.kinds]
    if arguments.documents:
        questions = dict(list(questions.items())[: arguments.documents])
    create_database()
    ids = processed(list(questions))
    for model in arguments.models:
        evaluate(arguments.split, model, questions, ids, arguments.must_reach, arguments.notes_only)


if __name__ == "__main__":
    main()
