"""Measure the report summaries written by local LLMs, on the evaluation documents.

The figures of each document come from the pipeline (synonym dictionary only, on the tables
saved by read_statement_tables.py), all taken as accepted: this script measures the summary,
not the extraction. Documents out of scope (interim, consolidated, financial sector) get no
report and are left out, as in the application.

For each model and split, the measures, logged in the MLflow experiment "report-summary"
with the trace of every LLM call:

- kept_first_try: share of summaries whose first draft breaks no rule;
- kept: share kept after the one retry (the others are left for the analyst to write);
- first drafts with a digit outside a placeholder, an unknown placeholder, a loan
  recommendation, a contradiction (a ratio or figure said to rise when it fell, or the
  reverse), the periods in the wrong order ("from {x} to {x.previous}");
- alerts_mentioned: share of the alerts a kept summary names, on average;
- ratios_mentioned: share of the verified ratios a kept summary names, on average;
- values_named: share of the values written with a word of their name just before them
  ("la liquidité générale est de {current_ratio}", not "le ratio {current_ratio}");
- seconds and words per summary.

The kept/attempts/seconds of each document are logged as it is done, so a run can be
followed in MLflow while it runs; the measures above are logged at the end.

    python evaluation/evaluate_report_summary.py development qwen2.5:7b qwen3:4b
    python evaluation/evaluate_report_summary.py test qwen2.5:7b -v   # print the summaries
"""

import json
import sys
from collections import Counter
from decimal import Decimal
from statistics import mean

import mlflow
import ollama
import yaml
from evaluate_statements import DATA, DOCUMENTS, OCR_TEXT, STATEMENT_IDS, expected_kinds, page_texts
from evaluate_values import TABLES
from tracked_run import start_run

from credit_risk.config import settings
from credit_risk.pipeline.metadata import REAL, detect_metadata
from credit_risk.pipeline.values import map_statements
from credit_risk.report.content import OUT_OF_SCOPE, VERIFIED, FigureIn, Report, build_report
from credit_risk.report.summary import (
    PLACEHOLDER,
    SummaryWriter,
    alerts_mentioned,
    answer_text,
    problems,
    prompt_version,
    values_named,
)
from credit_risk.statement_types import get_statement_type
from credit_risk.tracing import start_tracing

LANGUAGE = "fr"
KINDS = {
    "digit": "digit outside a placeholder",
    "unknown_placeholder": "unknown placeholder",
    "recommendation": "recommendation",
    "contradiction": "contradiction",
    "wrong_order": "wrong order",
}


class Recorder:
    """An Ollama client that keeps every answer, to measure the first drafts too."""

    def __init__(self, client) -> None:
        self.client = client
        self.answers: list[str] = []

    def chat(self, **arguments):
        response = self.client.chat(**arguments)
        self.answers.append(answer_text(response.message.content))
        return response


def document_reports(split: str, statement_type) -> list[tuple[str, Report]]:
    """The report of each in-scope document of the split, every figure taken as accepted."""
    documents = yaml.safe_load(DOCUMENTS.read_text("utf-8"))
    ocr = json.loads(OCR_TEXT.read_text("utf-8")) if OCR_TEXT.exists() else {}
    tables = json.loads(TABLES.read_text("utf-8"))
    reports = []
    for document in documents:
        if document["split"] != split or document["scope"] != "in":
            continue
        if document["file"] not in tables:
            continue
        written = document["metadata"]
        if set(written.get("warnings", [])) & set(OUT_OF_SCOPE):
            continue
        texts = page_texts(DATA / document["file"], ocr)
        metadata = detect_metadata(texts, expected_kinds(document, len(texts)))
        saved = tables[document["file"]]
        pages = sorted(
            (number, STATEMENT_IDS[name], saved.get(str(number), {}).get("tables", []),
             metadata.columns.get(number))
            for name, numbers in document["statements"].items()
            for number in numbers
        )  # fmt: skip
        figures: dict = {}
        for value in reversed(map_statements(pages, statement_type).values):
            if value.column.type == REAL:
                figures.setdefault(value.column.period_end, {})[value.field] = FigureIn(
                    Decimal(value.value), value.raw_text, value.page, True
                )
        if not figures:
            continue
        reports.append(
            (
                document["file"],
                build_report(
                    statement_type,
                    written.get("company"),
                    written.get("unit"),
                    written.get("warnings", []),
                    figures,
                    written.get("period_end"),
                ),
            )
        )
    return reports


def main(split: str, models: list[str], verbose: bool) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    statement_type = get_statement_type("non_financial")
    reports = document_reports(split, statement_type)
    print(f"== {split}: {len(reports)} documents in scope")
    tracking = start_tracing("report-summary")
    for model in models:
        recorder = Recorder(ollama.Client(settings.ollama_url))
        writer = SummaryWriter(model, recorder)
        score = Counter()
        seconds, words, alerts, ratios, naming = [], [], [], [], []
        if tracking:
            start_run(run_name=f"{model} summary {split}")
            mlflow.log_params(
                {
                    "model": model,
                    "split": split,
                    "documents": len(reports),
                    "prompt_version": prompt_version(),
                }
            )
        for step, (name, report) in enumerate(reports, 1):
            recorder.answers.clear()
            draft = writer.write(report, LANGUAGE)
            first = problems(recorder.answers[0], report, LANGUAGE)
            for kind, start in KINDS.items():
                score[f"first_{kind}"] += any(found.startswith(start) for found in first)
            score["kept_first_try"] += not first
            score["kept"] += draft.text is not None
            seconds.append(draft.seconds)
            if draft.text is not None:
                words.append(len(draft.text.split()))
                share = values_named(draft.template, report, LANGUAGE)
                if share is not None:
                    naming.append(share)
                share = alerts_mentioned(draft.template, report)
                if share is not None:
                    alerts.append(share)
                named = {m.group(1) for m in PLACEHOLDER.finditer(draft.template)}
                verified = [r.id for r in report.ratios if r.status == VERIFIED]
                if verified:
                    ratios.append(sum(r in named for r in verified) / len(verified))
            if tracking:  # one point per document: the run can be followed while it runs
                mlflow.log_metrics(
                    {
                        "document_kept": float(draft.text is not None),
                        "document_attempts": draft.attempts,
                        "document_seconds": draft.seconds,
                        "documents_done": step,
                    },
                    step=step,
                )
            if verbose:
                print(f"\n-- {name} ({draft.attempts} attempt(s), {draft.seconds:.0f} s)")
                print(draft.text or f"REFUSED: {draft.problems}\n{draft.template}")
        count = len(reports)
        metrics = {
            "kept_first_try": score["kept_first_try"] / count,
            "kept": score["kept"] / count,
            **{f"first_drafts_{kind}": score[f"first_{kind}"] for kind in KINDS},
            "alerts_mentioned": mean(alerts) if alerts else 0.0,
            "ratios_mentioned": mean(ratios) if ratios else 0.0,
            "values_named": mean(naming) if naming else 0.0,
            "seconds_per_summary": mean(seconds),
            "words_per_summary": mean(words) if words else 0.0,
        }
        print(f"\n{model}:")
        for key, value in metrics.items():
            print(f"  {key:28} {value:.2f}")
        if tracking:
            mlflow.log_metrics(metrics)
            mlflow.end_run()


if __name__ == "__main__":
    arguments = [a for a in sys.argv[1:] if a != "-v"]
    main(arguments[0], arguments[1:] or [settings.summary_model], "-v" in sys.argv)
