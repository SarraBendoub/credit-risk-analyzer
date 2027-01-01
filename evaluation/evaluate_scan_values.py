"""Compare the figures the pipeline reads on three scans with the figures read by eye.

Comparing a scan with its digital version misses what both read wrong, and two of these
scans (Essoukna, GIF Filter) have none; Servicom is a simulated scan. Every main line of
their statements was read on the page images and written in scan_values.yaml before looking
at what the pipeline found. The statement pages are read again with today's code, with the
dictionary only: no LLM, nothing is stored.

    python evaluation/evaluate_scan_values.py             # the three scans
    python evaluation/evaluate_scan_values.py servicom    # one of them
"""

import sys
from pathlib import Path

import yaml

from credit_risk.pipeline import digital, pages, scanned
from credit_risk.pipeline.metadata import REAL, detect_metadata
from credit_risk.pipeline.statements import classify_pages
from credit_risk.pipeline.values import map_statements
from credit_risk.statement_types import get_statement_type

HERE = Path(__file__).parent


def read_values(path: str, numbers: list[int]) -> dict[tuple, float]:
    """The real figures of the statement pages `numbers`, as the pipeline would store them."""
    statement_type = get_statement_type("non_financial")
    is_scanned = pages.detect_page_types(path)
    texts = digital.text_layer(path)
    read = scanned.read_scanned_pages(path, [n for n in numbers if is_scanned[n - 1]])
    for number, page in read.items():
        texts[number - 1] = page.text
    kinds = classify_pages(texts, statement_type)
    metadata = detect_metadata(texts, kinds)
    statements = {statement.id for statement in statement_type.statements}
    mapping = map_statements(
        [
            (number, kinds[number - 1], read[number].tables, metadata.columns.get(number))
            for number in numbers
            if number in read and kinds[number - 1] in statements
        ],
        statement_type,
    )
    return {
        (value.field, value.column.period_end): float(value.value)
        for value in mapping.values
        if value.column.type == REAL
    }


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    wanted = sys.argv[1].lower() if len(sys.argv) > 1 else ""
    for document in yaml.safe_load((HERE / "scan_values.yaml").read_text(encoding="utf-8")):
        if wanted not in document["company"].lower():
            continue
        found = read_values(str(HERE.parent / document["file"]), document["pages"])
        right, wrong, missing = 0, [], []
        for field, amounts in document["values"].items():
            for period, amount in zip(document["periods"], amounts, strict=True):
                read = found.pop((field, period), None)
                if read is None and amount != 0:  # a dash left empty counts as zero
                    missing.append((field, period.year, amount))
                elif read is not None and read != amount:
                    wrong.append((field, period.year, f"printed {amount}, read {read:.0f}"))
                else:
                    right += 1
        print(f"{document['company']}: {right} right, {len(wrong)} wrong, {len(missing)} missing")
        for name, rows in (("wrong", wrong), ("missing", missing), ("not expected", found.items())):
            for row in rows:
                print(f"    {name}:", *row)


if __name__ == "__main__":
    main()
