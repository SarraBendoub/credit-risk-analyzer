"""Check that the simulated scans behave like real ones, on the documents that have both.

SFBT and Telnet exist as digital PDFs and as "_moyen" scans in data/scanned/. On their
statement pages, the amount cells of the digital tables (read by Docling, saved by
read_statement_tables.py) are the right answers. The OCR reads the real scan and the
simulated ones; the share of those amounts found in the cells of each OCR table shows
whether a simulated level is as hard to read as a real scan. Cells are compared, not page
text, because the pipeline reads amounts from table cells.

    python evaluation/check_simulated_scans.py
"""

import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

from PIL import Image
from simulate_scans import DATA, LEVELS, simulate

from credit_risk.pipeline.numbers import AmountError, parse_amount
from credit_risk.pipeline.scanned import read_scanned_pages

TABLES = DATA / "test" / "statement_tables.json"

DOCUMENTS = {
    "pdf/sfbt_efd311225.pdf": [2, 3, 4, 5],
    "pdf/telnet_holding_efi300625 (1).pdf": [2, 3, 4, 5],
}


def amounts(tables: list[dict]) -> Counter:
    """The amounts of the table cells of a page; small numbers (notes, years) left out."""
    found = Counter()
    for table in tables:
        for cell in table["cells"]:
            try:
                value = parse_amount(cell["text"])
            except AmountError:
                continue
            if abs(value) >= 1000:
                found[value] += 1
    return found


def digital_amounts(file: str, pages: list[int]) -> dict[int, Counter]:
    saved = json.loads(TABLES.read_text("utf-8"))[file]
    return {n: amounts(saved[str(n)]["tables"]) for n in pages}


def real_scan(file: str, pages: list[int], folder: Path) -> Path:
    """A PDF made of the real scanned images, with the same page numbers as the original."""
    stem = Path(file).stem
    images = [
        Image.open(DATA / "scanned" / f"{stem}_p{n:02d}_moyen.png").convert("L")
        for n in range(1, max(pages) + 1)
    ]
    path = folder / f"{stem}_real.pdf"
    images[0].save(path, save_all=True, append_images=images[1:], resolution=200)
    return path


def found_share(path: Path, pages: list[int], expected: dict[int, Counter]) -> tuple[int, int]:
    read = read_scanned_pages(str(path), pages)
    found = total = 0
    for n in pages:
        got = amounts(read[n].tables)
        found += sum((expected[n] & got).values())
        total += sum(expected[n].values())
    return found, total


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    score = Counter()
    with tempfile.TemporaryDirectory() as folder:
        for file, pages in DOCUMENTS.items():
            expected = digital_amounts(file, pages)
            versions = {"real scan": real_scan(file, pages, Path(folder))}
            versions |= {f"simulated {level}": simulate(file, level) for level in LEVELS}
            for name, path in versions.items():
                found, total = found_share(path, pages, expected)
                score[name, "found"] += found
                score[name, "total"] += total
                print(f"  {Path(file).stem[:22]:22} {name:18} {found}/{total} amounts", flush=True)
    print("\nAmount cells of the digital tables found in the OCR tables (SFBT, Telnet):")
    for name in ["real scan", *(f"simulated {level}" for level in LEVELS)]:
        found, total = score[name, "found"], score[name, "total"]
        print(f"  {name:18} {found}/{total} = {found / total:.0%}")


if __name__ == "__main__":
    main()
