"""Read the scanned pages of the collected documents with OCR once, and keep the text.

OCR takes several seconds per page, so evaluate_statements.py reads the saved text
from data/test/ocr_text.json (not in git) instead of running it each time.

    python evaluation/ocr_scanned_pages.py
"""

import json
import sys
from pathlib import Path

from credit_risk.pipeline.pages import detect_page_types
from credit_risk.pipeline.scanned import read_scanned_pages

sys.stdout.reconfigure(encoding="utf-8")
CACHE = Path("data/test/ocr_text.json")
cache = json.loads(CACHE.read_text("utf-8")) if CACHE.exists() else {}
for path in sorted(Path("data/test").glob("*.pdf")):
    scanned = [n for n, s in enumerate(detect_page_types(path), start=1) if s]
    todo = [n for n in scanned if str(n) not in cache.get(path.name, {})]
    if not todo:
        continue
    print(path.name, len(todo), "pages", flush=True)
    pages = read_scanned_pages(str(path), todo)
    cache.setdefault(path.name, {}).update({str(n): pages[n].text for n in todo if n in pages})
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), "utf-8")
print("done")
