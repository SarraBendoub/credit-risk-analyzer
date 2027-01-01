"""Tests of the straightening of leaning scanned pages."""

import numpy as np
import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageDraw

from credit_risk.pipeline.straighten import (
    lean_of,
    on_the_leaning_page,
    save_straight,
    turned,
)

WIDTH, HEIGHT = 1654, 2339  # A4 at 200 dpi


def page(angle: float) -> np.ndarray:
    """A scanned page of text lines, turned counter-clockwise by `angle` degrees."""
    image = Image.new("L", (WIDTH, HEIGHT), 240)
    draw = ImageDraw.Draw(image)
    for line in range(40):
        for word in range(8):
            left = 200 + 160 * word
            draw.rectangle([left, 300 + 40 * line, left + 110, 316 + 40 * line], fill=30)
    return turned(np.asarray(image), angle, 240)


@pytest.mark.parametrize("angle", [-2.0, -0.6, 0.0, 1.3, 4.0])
def test_the_lean_of_a_page_is_measured(angle):
    assert lean_of(page(angle)) == pytest.approx(-angle, abs=0.1)


def test_a_blank_page_does_not_lean():
    assert abs(lean_of(np.full((HEIGHT, WIDTH), 255, dtype=np.uint8))) < 0.15


def scanned_pdf(path, *angles: float) -> str:
    images = [Image.fromarray(page(angle)).convert("RGB") for angle in angles]
    images[0].save(path, save_all=True, append_images=images[1:], resolution=200)
    return str(path)


def test_only_the_leaning_pages_are_turned(tmp_path):
    source, copy = scanned_pdf(tmp_path / "scan.pdf", 0, 2, 0), str(tmp_path / "straight.pdf")
    angles = save_straight(source, [2, 3], copy)
    assert angles == {2: pytest.approx(-2, abs=0.1), 3: 0.0}
    with pdfium.PdfDocument(copy) as pdf, pdfium.PdfDocument(source) as original:
        assert len(pdf) == 2
        assert pdf[0].get_size() == pytest.approx(original[1].get_size(), abs=0.1)
        assert abs(lean_of(np.asarray(pdf[0].render(scale=2).to_pil().convert("L")))) < 0.1


def test_a_position_points_at_the_same_ink_on_the_original_page():
    original = np.full((800, 600), 255, dtype=np.uint8)
    original[100:110, 500:510] = 0  # a mark near the top right corner
    straight = turned(original, 3, 255)
    rows, columns = np.where(straight < 100)
    box = [columns.min(), rows.min(), columns.max() + 1, rows.max() + 1]
    left, top, right, bottom = on_the_leaning_page(box, 3, (600, 800))
    assert (left + right) / 2 == pytest.approx(505, abs=1)
    assert (top + bottom) / 2 == pytest.approx(105, abs=1)
