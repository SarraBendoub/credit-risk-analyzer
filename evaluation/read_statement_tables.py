"""Read the statement pages of the evaluation documents once, and keep their tables.

The pipeline readers are used: Docling for digital pages, OCR for scanned pages. They take
several seconds per page, so the measures read the saved result from
data/test/statement_tables.json (not in git) instead of running them each time.

    python evaluation/read_statement_tables.py
    python evaluation/read_statement_tables.py --simulated medium [--engine rapidocr]

With --simulated, the simulated scans of the development documents (simulate_scans.py) are
read by OCR: the cover page and the statement pages, which the measures use. Each level and
OCR engine has its own file, data/test/statement_tables_simulated_<level>_<engine>.json.
"""

import json
import sys
from pathlib import Path

import yaml
from simulate_scans import simulated_documents

from credit_risk.pipeline.digital import read_pdf
from credit_risk.pipeline.pages import detect_page_types
from credit_risk.pipeline.scanned import read_scanned_pages

DATA = Path("data")
DOCUMENTS = Path(__file__).with_name("documents.yaml")
CACHE = DATA / "test" / "statement_tables.json"


def cache_path(level: str | None, engine: str) -> Path:
    return (
        CACHE
        if level is None
        else DATA / "test" / f"statement_tables_simulated_{level}_{engine}.json"
    )


def main(level: str | None, engine: str) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    cache_file = cache_path(level, engine)
    cache = json.loads(cache_file.read_text("utf-8")) if cache_file.exists() else {}
    documents = yaml.safe_load(DOCUMENTS.read_text("utf-8"))
    if level:
        documents = simulated_documents(documents, "development", level)
    for document in documents:
        if document["scope"] != "in" or document["file"] in cache:
            continue
        path = DATA / document["file"]
        wanted = sorted({page for pages in document["statements"].values() for page in pages})
        if level:
            wanted = sorted({1, *wanted})  # the cover page gives the company and period
        scanned = set(n for n, s in enumerate(detect_page_types(path), start=1) if s)
        pages = {}
        digital = [n for n in wanted if n not in scanned]
        if digital:
            pages.update(read_pdf(str(path), digital[0], digital[-1]))
        if scanned & set(wanted):
            pages.update(read_scanned_pages(str(path), sorted(scanned & set(wanted)), engine))
        cache[document["file"]] = {
            str(n): {"text": pages[n].text, "tables": pages[n].tables} for n in wanted if n in pages
        }
        cache_file.write_text(json.dumps(cache, ensure_ascii=False), "utf-8")
        print(document["file"], len(wanted), "pages", flush=True)
    print("done")


if __name__ == "__main__":
    arguments = sys.argv[1:]
    main(
        arguments[arguments.index("--simulated") + 1] if "--simulated" in arguments else None,
        arguments[arguments.index("--engine") + 1] if "--engine" in arguments else "rapidocr",
    )
