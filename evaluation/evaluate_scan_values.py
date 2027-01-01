"""Compare the figures the pipeline reads with the figures read by eye on the page images.

Comparing a scan with its digital version misses what both read wrong, and two of these
scans (Essoukna, GIF Filter) have none; Servicom is a simulated scan. Every main line of
their statements was read on the page images and written in scan_values.yaml before looking
at what the pipeline found. The statement pages are read again with today's code; nothing is
stored. Unknown rows are left out unless --llm gives a model to map them, as the worker does.

With --new, the documents of new_values.yaml are measured instead: documents never used
before, of which the 19 most needed lines were read by eye.

    python evaluation/evaluate_scan_values.py             # the three scans
    python evaluation/evaluate_scan_values.py servicom    # one of them
    python evaluation/evaluate_scan_values.py --new [mip] [--llm qwen2.5:7b]
"""

import argparse
import sys
from pathlib import Path

import ollama
import yaml

from credit_risk.config import settings
from credit_risk.pipeline import digital, pages, scanned
from credit_risk.pipeline.llm_labels import LabelMapper, map_unknown_rows
from credit_risk.pipeline.metadata import REAL, detect_metadata
from credit_risk.pipeline.statements import classify_pages
from credit_risk.pipeline.values import map_statements
from credit_risk.statement_types import get_statement_type

HERE = Path(__file__).parent


def read_values(path: str, numbers: list[int], model: str | None = None) -> dict[tuple, float]:
    """The real figures of the statement pages `numbers`, as the pipeline would store them."""
    statement_type = get_statement_type("non_financial")
    is_scanned = pages.detect_page_types(path)
    texts = digital.text_layer(path)
    read = scanned.read_scanned_pages(path, [n for n in numbers if is_scanned[n - 1]])
    read |= digital.read_pages(path, [n for n in numbers if not is_scanned[n - 1]])
    for number, page in read.items():
        texts[number - 1] = page.text
    kinds = classify_pages(texts, statement_type)
    metadata = detect_metadata(texts, kinds)
    statements = {statement.id for statement in statement_type.statements}
    statement_pages = [
        (number, kinds[number - 1], read[number].tables, metadata.columns.get(number))
        for number in numbers
        if number in read and kinds[number - 1] in statements
    ]
    mapping = map_statements(statement_pages, statement_type)
    if model:
        mapper = LabelMapper(statement_type, model, ollama.Client(settings.ollama_url))
        for proposal, _ in map_unknown_rows(mapping, statement_pages, statement_type, mapper):
            mapping.values.extend(proposal.values)
    return {
        (value.field, value.column.period_end): float(value.value)
        for value in mapping.values
        if value.column.type == REAL
    }


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("company", nargs="?", default="")
    parser.add_argument("--new", action="store_true")
    parser.add_argument("--llm")
    options = parser.parse_args()
    wanted = options.company.lower()
    reference = HERE / ("new_values.yaml" if options.new else "scan_values.yaml")
    for document in yaml.safe_load(reference.read_text(encoding="utf-8")):
        if wanted not in document["company"].lower():
            continue
        found = read_values(str(HERE.parent / document["file"]), document["pages"], options.llm)
        right, wrong, missing = 0, [], []
        for field, amounts in document["values"].items():
            for period, amount in zip(document["periods"], amounts, strict=True):
                read = found.pop((field, period), None)
                if read is None and amount != 0:  # a dash left empty counts as zero
                    missing.append((field, period.year, amount))
                elif read is not None and read != amount:
                    wrong.append((field, period.year, f"printed {amount}, read {read:.3f}"))
                else:
                    right += 1
        print(f"{document['company']}: {right} right, {len(wrong)} wrong, {len(missing)} missing")
        # new_values.yaml holds only the main lines: the other figures read are not extra ones
        extra = [] if options.new else found.items()
        for name, rows in (("wrong", wrong), ("missing", missing), ("not expected", extra)):
            for row in rows:
                print(f"    {name}:", *row)


if __name__ == "__main__":
    main()
