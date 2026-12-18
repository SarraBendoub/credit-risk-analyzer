"""Read the statement pages of the evaluation documents once, and keep their tables.

The pipeline readers are used: Docling for digital pages, OCR for scanned pages. They take
several seconds per page, so the measures read the saved result from
data/test/statement_tables.json (not in git) instead of running them each time.

    python evaluation/read_statement_tables.py
"""

import json
import sys
from pathlib import Path

import yaml

from credit_risk.pipeline.digital import read_pdf
from credit_risk.pipeline.pages import detect_page_types
from credit_risk.pipeline.scanned import read_scanned_pages

DATA = Path("data")
DOCUMENTS = Path(__file__).with_name("documents.yaml")
CACHE = DATA / "test" / "statement_tables.json"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    cache = json.loads(CACHE.read_text("utf-8")) if CACHE.exists() else {}
    for document in yaml.safe_load(DOCUMENTS.read_text("utf-8")):
        if document["scope"] != "in" or document["file"] in cache:
            continue
        path = DATA / document["file"]
        wanted = sorted({page for pages in document["statements"].values() for page in pages})
        scanned = set(n for n, s in enumerate(detect_page_types(path), start=1) if s)
        pages = {}
        digital = [n for n in wanted if n not in scanned]
        if digital:
            pages.update(read_pdf(str(path), digital[0], digital[-1]))
        if scanned & set(wanted):
            pages.update(read_scanned_pages(str(path), sorted(scanned & set(wanted))))
        cache[document["file"]] = {
            str(n): {"text": pages[n].text, "tables": pages[n].tables} for n in wanted if n in pages
        }
        CACHE.write_text(json.dumps(cache, ensure_ascii=False), "utf-8")
        print(document["file"], len(wanted), "pages", flush=True)
    print("done")


if __name__ == "__main__":
    main()
