"""Measure how table rows become values, against evaluation/documents.yaml.

Uses the tables saved by read_statement_tables.py (Docling and OCR, as in the pipeline),
the page kinds written in documents.yaml, and the columns found by metadata detection, so
that this step is measured on its own. Three measures, for the period of each document:

- key values right: the amounts written by hand in documents.yaml;
- ratio fields found: the fields that ratios and derived values use;
- accounting checks: the checks of the statement type that can be calculated, and pass.

    python evaluation/evaluate_values.py               # both splits
    python evaluation/evaluate_values.py test -v       # one split, with unmatched rows
    python evaluation/evaluate_values.py development --llm qwen2.5:7b   # with the LLM step

    python evaluation/evaluate_values.py --simulated medium [--engine rapidocr]

With --llm, the unknown rows go to the LLM and its proposals are confirmed by the checks;
when evaluation/label_set_<split>.yaml exists, each kept proposal is compared with it.
With --simulated, the simulated scans of the development documents are measured instead,
from the tables their OCR gave (read_statement_tables.py --simulated).
"""

import json
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

import mlflow
import ollama
import pypdfium2 as pdfium
import yaml
from evaluate_statements import DATA, DOCUMENTS, OCR_TEXT, STATEMENT_IDS, expected_kinds, page_texts
from read_statement_tables import cache_path
from simulate_scans import simulated_documents
from tracked_run import start_run

from credit_risk.config import settings
from credit_risk.pipeline.llm_labels import LabelMapper, map_unknown_rows
from credit_risk.pipeline.metadata import REAL, detect_metadata
from credit_risk.pipeline.values import map_statements
from credit_risk.statement_types import evaluate, formula_names, get_statement_type
from credit_risk.tracing import start_tracing

TABLES = DATA / "test" / "statement_tables.json"
HERE = Path(__file__).parent


def expected_fields(split: str) -> dict[tuple, str]:
    """(file name, statement id, label) -> the field written by hand, or "none"."""
    path = HERE / f"label_set_{split}.yaml"
    if not path.exists():
        return {}
    rows = yaml.safe_load(path.read_text("utf-8"))
    return {(row["file"], row["statement"], row["label"]): row["field"] for row in rows}


def ratio_fields(statement_type) -> set[str]:
    """The fields that ratios and derived values use, except optional ones (often absent)."""
    names = set()
    for item in [*statement_type.ratios, *statement_type.derived]:
        names |= formula_names(item.formula)
    return {
        name for name, item in statement_type.fields.items() if name in names and not item.optional
    }


def simulated_texts(path: Path, saved: dict) -> list[str]:
    """The OCR text of the pages read (cover and statements); the other pages stay empty."""
    pdf = pdfium.PdfDocument(path)
    try:
        return [saved.get(str(n), {}).get("text", "") for n in range(1, len(pdf) + 1)]
    finally:
        pdf.close()


def main(
    splits: list[str], verbose: bool, model: str | None, simulated: str | None, engine: str
) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    documents = yaml.safe_load(DOCUMENTS.read_text("utf-8"))
    ocr = json.loads(OCR_TEXT.read_text("utf-8")) if OCR_TEXT.exists() else {}
    tables = json.loads(TABLES.read_text("utf-8"))
    if simulated:
        documents = simulated_documents(documents, "development", simulated)
        tables = json.loads(cache_path(simulated, engine).read_text("utf-8"))
        splits = ["development"]
    statement_type = get_statement_type("non_financial")
    needed = ratio_fields(statement_type)
    mapper = (
        LabelMapper(statement_type, model, ollama.Client(settings.ollama_url)) if model else None
    )
    tracking = bool(model) and start_tracing("label-mapping")

    for split in splits:
        score = Counter()
        unmatched_reasons = Counter()
        llm = Counter()
        labels = expected_fields(split)
        selected = [
            d for d in documents if d["split"] == split and "values" in d and d["file"] in tables
        ]
        kind = f" (simulated {simulated} scans, {engine})" if simulated else ""
        print(f"\n== {split}{kind}: {len(selected)} documents")
        if tracking:
            start_run(run_name=f"{model} values {split}")
            mlflow.log_params({"model": model, "split": split, "documents": len(selected)})
        for document in selected:
            if simulated:
                texts = simulated_texts(DATA / document["file"], tables[document["file"]])
            else:
                texts = page_texts(DATA / document["file"], ocr)
                # The pipeline reads the headers of the statement pages in Docling's text,
                # where a header can be written differently from the PDF's text layer (TPR).
                for number, page in tables[document["file"]].items():
                    texts[int(number) - 1] = page.get("text") or texts[int(number) - 1]
            kinds = expected_kinds(document, len(texts))
            metadata = detect_metadata(texts, kinds)
            saved = tables[document["file"]]
            pages = [
                (number, STATEMENT_IDS[name], saved.get(str(number), {}).get("tables", []),
                 metadata.columns.get(number))
                for name, numbers in document["statements"].items()
                for number in numbers
            ]  # fmt: skip
            pages.sort()
            mapping = map_statements(pages, statement_type)
            if mapper:
                name = document.get("simulated_from", document["file"]).split("/")[-1]
                statement_of = {number: statement_id for number, statement_id, _, _ in pages}
                for proposal, status in map_unknown_rows(mapping, pages, statement_type, mapper):
                    mapping.values.extend(proposal.values)
                    key = (name, statement_of[proposal.row.page], proposal.row.label)
                    if key in labels:
                        right = labels[key] == proposal.field
                        llm.update({f"{status} {'right' if right else 'wrong'}": 1})
                        if verbose and not right:
                            print(
                                f"      LLM {status} wrong: {proposal.row.label[:60]!r} -> "
                                f"{proposal.field} (expected {labels[key]})"
                            )
            current = {
                value.field: value.value
                for value in reversed(mapping.values)
                if value.column.type == REAL and value.column.period_end == metadata.period_end
            }

            wrong = []
            for field_id, expected in document["values"].items():
                got = current.get(field_id)
                ok = got is not None and got == Decimal(str(expected))
                score.update(values_right=ok, values=1, values_wrong=got is not None and not ok)
                if not ok:
                    wrong.append(f"{field_id} {got} (expected {expected})")
            found = needed & set(current)
            score.update(fields_found=len(found), fields=len(needed))

            known = statement_type.values_for_formulas({k: float(v) for k, v in current.items()})
            failed = []
            for check in statement_type.checks:
                left, right = evaluate(check.left, known), evaluate(check.right, known)
                if left is None or right is None:
                    continue
                passed = abs(left - right) <= check.tolerance
                score.update(checks_passed=passed, checks=1)
                if not passed:
                    failed.append(check.id)
            unmatched_reasons.update(row.reason for row in mapping.unmatched)

            status = "ok" if not wrong else "; ".join(wrong)
            missing = sorted(needed - found)
            print(f"  {document['file'].split('/')[-1][:34]:34} {status}")
            if missing:
                print(f"      ratio fields not found: {missing}")
            if failed:
                print(f"      checks failed: {failed}")
            if verbose:
                for row in mapping.unmatched:
                    print(f"      p{row.page} {row.reason}: {row.label[:60]!r} {row.amounts[:3]}")

        print(
            f"  key values right: {score['values_right']}/{score['values']}"
            f" (wrong: {score['values_wrong']})"
            f" | ratio fields found: {score['fields_found']}/{score['fields']}"
            f" | checks passed: {score['checks_passed']}/{score['checks']}"
        )
        print(f"  rows without a value: {dict(unmatched_reasons)}")
        if mapper:
            print(f"  LLM proposals kept ({model}): {dict(sorted(llm.items()))}")
        if tracking:
            mlflow.log_metrics(
                {
                    "key_values_right": score["values_right"],
                    "key_values_wrong": score["values_wrong"],
                    "ratio_fields_found": score["fields_found"],
                    "checks_passed": score["checks_passed"],
                    "checks_calculated": score["checks"],
                    **{name.replace(" ", "_"): count for name, count in llm.items()},
                }
            )
            mlflow.end_run()


if __name__ == "__main__":
    arguments = [a for a in sys.argv[1:] if a != "-v"]
    options = {}
    for option in ("--llm", "--simulated", "--engine"):
        if option in arguments:
            at = arguments.index(option)
            options[option] = arguments[at + 1]
            del arguments[at : at + 2]
    main(
        arguments or ["development", "test"],
        "-v" in sys.argv,
        options.get("--llm"),
        options.get("--simulated"),
        options.get("--engine", "rapidocr"),
    )
