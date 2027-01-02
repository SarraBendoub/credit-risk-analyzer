"""Measure the time to read the digital pages, before and after reading the tables of the
statement pages only, on the digital documents of evaluation/documents.yaml.

Before: Docling reads every page (layout and table structure). After: the pages are
classified from the PDF's text layer, and Docling reads the statement pages only, as the
pipeline does now. The tables of the statement pages must be the same both ways, or the
change would lose figures: their cells are compared (the box of a whole table can move by
a tenth of a point when Docling reads fewer pages, which changes no figure). The statement
pages written by hand in documents.yaml must all be among the pages Docling reads.

Each document is a step of one MLflow run in the experiment "page-reading": pages,
seconds before and after, and whether the statement tables are identical.

    python evaluation/time_page_reading.py development
"""

import sys
import time

import mlflow
import torch
import yaml
from evaluate_statements import DATA, DOCUMENTS
from tracked_run import start_run

from credit_risk.pipeline import digital
from credit_risk.pipeline.statements import classify_pages
from credit_risk.statement_types import get_statement_type
from credit_risk.tracing import start_tracing


def same_cells(before: list[dict], after: list[dict]) -> bool:
    """The same tables, cell by cell: rows, columns, text and position of every cell."""
    return len(before) == len(after) and all(
        (b["rows"], b["columns"], b["cells"]) == (a["rows"], a["columns"], a["cells"])
        for b, a in zip(before, after, strict=True)
    )


def main(split: str) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    statement_type = get_statement_type("non_financial")
    statement_ids = {statement.id for statement in statement_type.statements}
    documents = [
        d
        for d in yaml.safe_load(DOCUMENTS.read_text("utf-8"))
        if d["split"] == split and d["scope"] == "in" and d["scanned"] == "none"
    ]
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"== {split}: {len(documents)} digital documents, Docling on {device}")
    first = DATA / documents[0]["file"]
    digital.read_pdf(str(first), 1, 1)  # load the models before timing
    tracking = start_tracing("page-reading")
    if tracking:
        start_run(run_name=f"statement pages only {split}")
        mlflow.log_params({"split": split, "documents": len(documents), "device": device})
    totals = {
        "pages": 0,
        "before": 0.0,
        "after": 0.0,
        "identical": 0,
        "statement_pages": 0,
        "true_pages": 0,
        "true_pages_read": 0,
    }
    for step, document in enumerate(documents, 1):
        path = str(DATA / document["file"])
        start = time.perf_counter()
        before = digital.read_pdf(path)
        seconds_before = time.perf_counter() - start

        start = time.perf_counter()
        texts = digital.text_layer(path)
        kinds = classify_pages(texts, statement_type)
        wanted = [n for n, kind in enumerate(kinds, 1) if kind in statement_ids]
        after = digital.read_pages(path, wanted)
        seconds_after = time.perf_counter() - start

        identical = all(same_cells(before[n].tables, after[n].tables) for n in wanted)
        true_pages = {n for numbers in document["statements"].values() for n in numbers}
        totals["true_pages"] += len(true_pages)
        totals["true_pages_read"] += len(true_pages & set(wanted))
        totals["pages"] += len(texts)
        totals["before"] += seconds_before
        totals["after"] += seconds_after
        totals["identical"] += identical
        totals["statement_pages"] += len(wanted)
        print(
            f"  {document['file'][:45]:45} {len(texts):3} pages, {len(wanted)} statement:"
            f" {seconds_before:6.1f} s -> {seconds_after:5.1f} s"
            + ("" if identical else "  CELLS DIFFER")
            + ("" if true_pages <= set(wanted) else f"  MISSED {sorted(true_pages - set(wanted))}")
        )
        if tracking:
            mlflow.log_metrics(
                {
                    "pages": len(texts),
                    "seconds_before": seconds_before,
                    "seconds_after": seconds_after,
                    "tables_identical": float(identical),
                },
                step=step,
            )
    metrics = {
        "seconds_per_page_before": totals["before"] / totals["pages"],
        "seconds_per_page_after": totals["after"] / totals["pages"],
        "speed_up": totals["before"] / totals["after"],
        "documents_with_identical_cells": totals["identical"] / len(documents),
        "true_statement_pages_read": totals["true_pages_read"] / totals["true_pages"],
        "statement_pages_share": totals["statement_pages"] / totals["pages"],
    }
    for key, value in metrics.items():
        print(f"  {key:32} {value:.2f}")
    if tracking:
        mlflow.log_metrics(metrics)
        mlflow.end_run()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "development")
