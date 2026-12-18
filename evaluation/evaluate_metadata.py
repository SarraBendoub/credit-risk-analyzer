"""Measure metadata detection against evaluation/documents.yaml.

The page kinds come from documents.yaml, not from statement detection, so that this step
is measured on its own. Page texts are read as in evaluate_statements.py.

    python evaluation/evaluate_metadata.py            # both splits
    python evaluation/evaluate_metadata.py test       # one split
"""

import json
import re
import sys
from collections import Counter

import yaml
from evaluate_statements import DATA, DOCUMENTS, OCR_TEXT, expected_kinds, page_texts

from credit_risk.pipeline.metadata import (
    COLUMN_DATES_REPEATED,
    CONSOLIDATED,
    DRAFT,
    FINANCIAL_SECTOR,
    INTERIM,
    PRO_FORMA_DOCUMENT,
    detect_metadata,
    plain,
)

# Warnings that describe the document. The others ("unit_not_found"...) report a failure,
# which the other measures already count.
DOCUMENT_WARNINGS = {
    INTERIM,
    CONSOLIDATED,
    PRO_FORMA_DOCUMENT,
    FINANCIAL_SECTOR,
    DRAFT,
    COLUMN_DATES_REPEATED,
}


def same_name(expected: str, found: str | None) -> bool:
    """Names are compared without case, accents or punctuation."""
    words = lambda name: re.sub(r"[^a-z0-9]+", " ", plain(name)).strip()  # noqa: E731
    return found is not None and words(expected) == words(found)


def expected_columns(document: dict) -> dict[int, list[str]]:
    metadata = document["metadata"]
    by_statement = metadata.get("columns_by_statement", {})
    return {
        page: by_statement.get(name, metadata["columns"])
        for name, pages in document["statements"].items()
        for page in pages
    }


def compare(document: dict, found) -> list[tuple[str, bool, str]]:
    """(measure, right or not, what was found) for each key written in documents.yaml."""
    want = document["metadata"]
    results = []
    if "company" in want:
        results.append(
            ("company", same_name(want["company"], found.company), f"company {found.company!r}")
        )
    if "period_end" in want:
        ok = found.period_end == want["period_end"]
        results.append(("period_end", ok, f"period {found.period_end}"))
    if "unit" in want:
        results.append(("unit", found.unit == want["unit"], f"unit {found.unit}"))
    if "columns" in want:
        for page, columns in expected_columns(document).items():
            got = [
                f"{c.type} {c.period_end}" if c.period_end else c.type
                for c in found.columns.get(page, [])
            ]
            results.append(
                ("statement pages with the right columns", got == columns, f"p{page} {got}")
            )
    if "warnings" in want:
        got = sorted(set(found.warnings) & DOCUMENT_WARNINGS)
        results.append(("warnings", got == sorted(want["warnings"]), f"warnings {got}"))
    return results


def main(splits: list[str]) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    documents = yaml.safe_load(DOCUMENTS.read_text("utf-8"))
    ocr = json.loads(OCR_TEXT.read_text("utf-8")) if OCR_TEXT.exists() else {}

    for split in splits:
        right = Counter()
        total = Counter()
        selected = [d for d in documents if d["split"] == split and "metadata" in d]
        print(f"\n== {split}: {len(selected)} documents")
        for document in selected:
            path = DATA / document["file"]
            texts = page_texts(path, ocr)
            found = detect_metadata(texts, expected_kinds(document, len(texts)))
            errors = []
            for key, ok, detail in compare(document, found):
                total[key] += 1
                right[key] += ok
                if not ok:
                    errors.append(detail)
            total["documents fully right"] += 1
            right["documents fully right"] += not errors
            status = "ok" if not errors else "; ".join(errors)
            print(f"  {path.name[:38]:38} {status}")
        for key in total:
            print(f"  {key}: {right[key]}/{total[key]}")


if __name__ == "__main__":
    main(sys.argv[1:] or ["development", "test"])
