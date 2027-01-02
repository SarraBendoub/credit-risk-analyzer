"""Measure how well local LLMs map unknown row labels, against evaluation/label_set_<split>.yaml.

For each model: rows right, fields found (rows that have a field), wrong fields given (the
dangerous error: a wrong amount), and the time per statement. The LLM gets the unknown rows of
each statement of each document in one question, with the fields the dictionary found.
When the MLflow server runs, each model is a run of the "label-mapping" experiment, with its
measures and the trace of every LLM call.

    python evaluation/evaluate_llm_labels.py development qwen2.5:7b qwen3:4b
    python evaluation/evaluate_llm_labels.py development qwen3:4b -v   # print the errors
"""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import mlflow
import ollama
import yaml
from tracked_run import start_run

from credit_risk.config import settings
from credit_risk.pipeline.llm_labels import LabelMapper, Row
from credit_risk.statement_types import get_statement_type
from credit_risk.tracing import start_tracing

HERE = Path(__file__).parent
ANSWERS = HERE.parent / "data" / "test" / "label_answers"  # git-ignored


def model_size(model: str) -> float:
    """The size of the model in Ollama, in GB: what it takes on the 6 GB GPU."""
    for item in ollama.Client(settings.ollama_url).list().models:
        if item.model == model or item.model == f"{model}:latest":
            return round(item.size / 1e9, 2)
    return 0.0


def measure(model: str, rows: list[dict], verbose: bool) -> tuple[Counter, list[dict]]:
    client = ollama.Client(settings.ollama_url)
    client.generate(model=model, prompt="", keep_alive="10m")  # load the model before timing
    mapper = LabelMapper(get_statement_type("non_financial"), model, client)
    statements = defaultdict(list)  # the unknown rows of each statement of each document
    for row in rows:
        statements[row["file"], row["statement"]].append(row)

    score = Counter()
    answers = []  # one per row, to compare models row by row (compare_label_models.py)
    for (_, statement_id), group in statements.items():
        answer = mapper.choose(
            statement_id,
            [Row(row["section"], row["label"]) for row in group],
            frozenset(group[0]["found"]),
        )
        score.update(statements=1, seconds=answer.seconds)
        for row, field_id in zip(group, answer.fields, strict=True):
            expected = None if row["field"] == "none" else row["field"]
            answers.append({**row, "answer": field_id or "none"})
            score.update(rows=1, right=field_id == expected)
            if expected:
                score.update(with_field=1, found=field_id == expected)
            if field_id and field_id != expected:
                score.update(wrong_field=1)
            if verbose and field_id != expected:
                print(f"    {row['label'][:70]!r:72} expected {expected}, got {field_id}")
    return score, answers


def main(split: str, models: list[str], verbose: bool) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    rows = yaml.safe_load((HERE / f"label_set_{split}.yaml").read_text("utf-8"))
    print(f"== {split}: {len(rows)} rows")
    tracking = start_tracing("label-mapping")
    for model in models:
        if tracking:
            start_run(run_name=f"{model} labels {split}")
            mlflow.log_params({"model": model, "split": split, "rows": len(rows)})
        s, answers = measure(model, rows, verbose)
        given = s["found"] + s["wrong_field"]  # the rows the model gave a field to
        if tracking:
            mlflow.log_metrics(
                {
                    "rows_right": s["right"],
                    "fields_found": s["found"],
                    "fields_to_find": s["with_field"],
                    "wrong_fields": s["wrong_field"],
                    "precision": s["found"] / given if given else 0,
                    "recall": s["found"] / s["with_field"],
                    "seconds_per_statement": s["seconds"] / s["statements"],
                    "model_size_gb": model_size(model),
                }
            )
            mlflow.log_dict(answers, "answers.json")
            mlflow.end_run()
        ANSWERS.mkdir(parents=True, exist_ok=True)
        (ANSWERS / f"{split}_{model.replace(':', '_')}.json").write_text(
            json.dumps(answers, ensure_ascii=False), "utf-8"
        )
        print(
            f"  {model:14} right {s['right']}/{s['rows']} | fields found "
            f"{s['found']}/{s['with_field']} | wrong fields {s['wrong_field']} | "
            f"precision {s['found'] / given if given else 0:.0%} | "
            f"{s['seconds'] / s['statements']:.1f} s per statement"
        )


if __name__ == "__main__":
    arguments = [a for a in sys.argv[1:] if a != "-v"]
    main(arguments[0], arguments[1:], "-v" in sys.argv)
