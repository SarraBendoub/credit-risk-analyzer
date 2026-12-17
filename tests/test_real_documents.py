"""Tests on the original samples: are the balance sheets read with their rows intact?

These tests run the real Docling and OCR models (a few minutes) and need the private
`data/` folder, which is not in the repository. They are skipped by default;
run them before changing the reading code:

    python -m pytest -m real_pdfs
"""

import re
import unicodedata
from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest

from credit_risk.pipeline.digital import read_pdf
from credit_risk.pipeline.pages import detect_page_types
from credit_risk.pipeline.scanned import read_scanned_pages

DATA = Path("data/pdf")
SCANS = Path("data/scanned")

pytestmark = [
    pytest.mark.real_pdfs,
    pytest.mark.skipif(not DATA.is_dir(), reason="the sample PDFs (data/pdf) are not available"),
]

# Balance sheet pages of each sample: assets first, then equity and liabilities.
BALANCE_SHEETS = {
    "landor_efc311224.pdf": (2, 3),
    "office_plast_efc311224.pdf": (2, 3),
    "poulina (1).pdf": (2, 3),
    "sah_efd311224.pdf": (2, 3),
    "sfbt_efd311225.pdf": (2, 3),
    "telnet_holding_efi300625 (1).pdf": (2, 3),
    "tgh_rcac_efc_pro_forma_efc311224.pdf": (4, 5),
}

# TGH prints totals that differ by 1 dinar (rounding in the PDF itself).
ROUNDING_TOLERANCE = Decimal(1)


def plain(text: str) -> str:
    """Upper case, without accents and with single spaces, to compare labels."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().upper()
    return re.sub(r"\s+", " ", text).strip()


def amount(text: str) -> Decimal | None:
    """A simple reading of the amounts of these tables. Not the real parser (task #14)."""
    text = re.sub(r"[\s  ]", "", text).replace(",", ".")
    return Decimal(text) if re.fullmatch(r"-?\d+(\.\d+)?", text) else None


def rows(table: dict) -> list[list[str]]:
    grid = [[""] * table["columns"] for _ in range(table["rows"])]
    for cell in table["cells"]:
        grid[cell["row"]][cell["column"]] = cell["text"]
    return grid


def total_row(pages: dict, page_number: int, is_total) -> list[Decimal]:
    """The amounts on the last row of the page whose label matches `is_total`.

    The last one, because subtotals such as "Total des actifs immobilisés" come first.
    """
    found = []
    for table in pages[page_number].tables:
        for row in rows(table):
            if row and is_total(plain(row[0])):
                found = [value for value in map(amount, row[1:]) if value is not None]
    return found


@pytest.fixture(scope="module", params=sorted(BALANCE_SHEETS))
def balance_sheet(request):
    name = request.param
    first, last = BALANCE_SHEETS[name]
    return name, first, last, read_pdf(str(DATA / name), first, last)


def test_balance_sheet_pages_have_tables(balance_sheet):
    name, first, last, pages = balance_sheet
    for number in (first, last):
        assert pages[number].tables, f"{name}: no table found on page {number}"


def assert_balanced(name: str, pages: dict, first: int, last: int) -> None:
    """Total assets equal total equity and liabilities, in every column."""
    assets = total_row(
        pages, first, lambda label: label.startswith(("TOTAL DES ACTIFS", "TOTAL ACTIFS"))
    )
    equity_and_liabilities = total_row(
        pages, last, lambda label: "TOTAL" in label and "CAPITAUX PROPRES ET" in label
    )

    assert assets, f"{name}: total assets row not found"
    assert len(assets) == len(equity_and_liabilities), f"{name}: not the same number of columns"
    for asset, liability in zip(assets, equity_and_liabilities, strict=True):
        assert abs(asset - liability) <= ROUNDING_TOLERANCE, f"{name}: {asset} != {liability}"


def test_total_assets_equal_total_equity_and_liabilities(balance_sheet):
    name, first, last, pages = balance_sheet
    assert_balanced(name, pages, first, last)


@pytest.fixture(scope="module")
def sfbt_scan(tmp_path_factory) -> str:
    """A scanned PDF built from the SFBT page images, as a scanner would produce it."""
    from PIL import Image

    images = [Image.open(path).convert("RGB") for path in sorted(SCANS.glob("sfbt_*.png"))]
    if not images:
        pytest.skip("the SFBT scan images (data/scanned) are not available")
    path = tmp_path_factory.mktemp("scan") / "sfbt_scan.pdf"
    images[0].save(path, save_all=True, append_images=images[1:], resolution=150)
    return str(path)


def test_sfbt_scan_pages_are_detected_as_scanned(sfbt_scan):
    assert all(detect_page_types(sfbt_scan))


def amounts(pages: dict, numbers: tuple[int, ...]) -> Counter:
    """All the amounts in the tables of these pages, compared by value."""
    found = Counter()
    for number in numbers:
        for table in pages[number].tables:
            found.update(
                value for value in (amount(cell["text"]) for cell in table["cells"]) if value
            )
    return found


# Share of the balance sheet amounts of the digital PDF that the OCR must read exactly.
MIN_OCR_ACCURACY = 0.97


def test_sfbt_scan_amounts_match_the_digital_pdf(sfbt_scan):
    # SFBT exists as a digital PDF and as a scan: the digital amounts are the truth.
    scan = read_scanned_pages(sfbt_scan, [2, 3])
    digital = read_pdf(str(DATA / "sfbt_efd311225.pdf"), 2, 3)
    assert scan[2].tables and scan[3].tables

    expected = amounts(digital, (2, 3))
    read_right = sum((expected & amounts(scan, (2, 3))).values())
    accuracy = read_right / sum(expected.values())
    assert accuracy >= MIN_OCR_ACCURACY, f"{read_right} of {sum(expected.values())} amounts"
