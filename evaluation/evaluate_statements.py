"""Measure statement detection against evaluation/documents.yaml.

Digital pages use the PDF text layer, which stands in for the Docling text; scanned
pages use the OCR text saved by `evaluation/ocr_scanned_pages.py` in data/test/ocr_text.json.

    python evaluation/evaluate_statements.py            # both splits
    python evaluation/evaluate_statements.py test       # one split
"""

import json
import sys
from collections import Counter
from pathlib import Path

import pypdfium2 as pdfium
import yaml

from credit_risk.pipeline.pages import detect_page_types
from credit_risk.pipeline.statements import NOTES, OTHER, classify_pages
from credit_risk.statement_types import get_statement_type

DATA = Path("data")
DOCUMENTS = Path(__file__).with_name("documents.yaml")
OCR_TEXT = DATA / "test" / "ocr_text.json"
STATEMENT_IDS = {
    "assets": "balance_sheet_assets",
    "liabilities": "balance_sheet_equity_liabilities",
    "income": "income_statement",
    "cash_flow": "cash_flow_statement",
}


def expected_kinds(document: dict, page_count: int) -> list[str]:
    kinds = [OTHER] * page_count
    for first, last in document["notes"]:
        kinds[first - 1 : last] = [NOTES] * (last - first + 1)
    for name, pages in document["statements"].items():
        for page in pages:
            kinds[page - 1] = STATEMENT_IDS[name]
    return kinds


def page_texts(path: Path, ocr: dict) -> list[str]:
    pdf = pdfium.PdfDocument(path)
    texts = [page.get_textpage().get_text_range() for page in pdf]
    for number, is_scanned in enumerate(detect_page_types(path), start=1):
        if is_scanned:
            texts[number - 1] = ocr.get(path.name, {}).get(str(number), "")
    return texts


def main(splits: list[str]) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    documents = yaml.safe_load(DOCUMENTS.read_text("utf-8"))
    ocr = json.loads(OCR_TEXT.read_text("utf-8")) if OCR_TEXT.exists() else {}
    statement_type = get_statement_type("non_financial")

    for split in splits:
        pages = Counter()
        statements = Counter()
        documents_right = 0
        selected = [d for d in documents if d["split"] == split and d["scope"] == "in"]
        print(f"\n== {split}: {len(selected)} documents")
        for document in selected:
            path = DATA / document["file"]
            texts = page_texts(path, ocr)
            expected = expected_kinds(document, len(texts))
            found = classify_pages(texts, statement_type)
            wrong = [
                (number, want, got)
                for number, (want, got) in enumerate(zip(expected, found, strict=True), start=1)
                if want != got
            ]
            pages.update(right=len(texts) - len(wrong), total=len(texts))
            for statement in STATEMENT_IDS.values():
                want = {n for n, kind in enumerate(expected, 1) if kind == statement}
                got = {n for n, kind in enumerate(found, 1) if kind == statement}
                statements.update(right=want == got, total=1)
            documents_right += not wrong
            status = "ok" if not wrong else f"{len(wrong)} wrong: {wrong[:6]}"
            print(f"  {path.name[:38]:38} {document['scanned']:7} {status}")
        print(
            f"  pages right: {pages['right']}/{pages['total']}"
            f" | statements found on exactly the right pages: {statements['right']}"
            f"/{statements['total']} | documents fully right: {documents_right}/{len(selected)}"
        )


if __name__ == "__main__":
    main(sys.argv[1:] or ["development", "test"])
