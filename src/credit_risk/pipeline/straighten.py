"""Straighten scanned pages before they are read.

On a page that leans by 2 degrees, the amount at the right end of a row is printed a whole
row higher or lower than its label. The table model then puts each label one row away from
its amounts: every number is right, in front of the wrong name. The lean is measured on the
image, the page is turned back in a temporary copy, and the positions read on the copy are
turned again, so that they still point at the original page.
"""

import io
import math
from collections.abc import Iterable

import cv2
import numpy as np
import pypdfium2 as pdfium
from PIL import Image

MAX_LEAN = 5.0  # degrees looked at on each side
MIN_LEAN = 0.15  # degrees: below, a page is left as it is
MIN_GAIN = 1.02  # how much sharper the lines must be once turned
DPI = 200  # of the straightened copy, as most office scans
MEASURE_WIDTH = 1000  # pixels: enough to see the lines of text
JPEG_QUALITY = 92


def turned(image: np.ndarray, angle: float, paper: int) -> np.ndarray:
    """The image turned counter-clockwise by `angle` degrees around its centre."""
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
    return cv2.warpAffine(
        image, matrix, (width, height), flags=cv2.INTER_CUBIC, borderValue=(paper,) * 3
    )


def lean_of(image: np.ndarray) -> float:
    """The angle, in degrees counter-clockwise, that puts the lines of text of a grey page
    level. When they are level, the rows of pixels are either full of ink or empty, so the
    differences between neighbouring rows are the largest."""
    scale = MEASURE_WIDTH / image.shape[1]
    small = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    _, ink = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    margin = round(0.04 * MEASURE_WIDTH)  # the dark edges of a scan say nothing of the text
    ink = ink[margin:-margin, margin:-margin]

    def level(angle: float) -> float:
        rows = turned(ink, angle, 0).sum(axis=1, dtype=np.float64)
        return float(((rows[1:] - rows[:-1]) ** 2).sum())

    best = 0.0
    for step, reach in ((0.5, MAX_LEAN), (0.1, 0.5), (0.02, 0.1)):
        tries = np.arange(best - reach, best + reach + step / 2, step)
        best = float(max(tries, key=level))
    # A blank page, or a picture, looks the same at every angle: it is left as it is.
    clear = abs(best) <= MAX_LEAN and level(best) > level(0.0) * MIN_GAIN
    return best if clear else 0.0


def save_straight(pdf_path: str, numbers: Iterable[int], destination: str) -> dict[int, float]:
    """Copy these pages in a new PDF, the leaning ones straightened; the angle each page was
    turned by, 0 for a page copied as it is."""
    angles = {}
    source, copy = pdfium.PdfDocument(pdf_path), pdfium.PdfDocument.new()
    try:
        for number in numbers:
            page = source[number - 1]
            image = np.asarray(page.render(scale=DPI / 72).to_pil().convert("RGB"))
            grey = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
            angle = lean_of(grey)
            if abs(angle) < MIN_LEAN:
                angles[number] = 0.0
                copy.import_pages(source, [number - 1])
                continue
            angles[number] = angle
            buffer = io.BytesIO()
            straight = Image.fromarray(turned(image, angle, int(np.median(grey))))
            straight.save(buffer, format="JPEG", quality=JPEG_QUALITY)
            buffer.seek(0)
            width, height = page.get_size()
            picture = pdfium.PdfImage.new(copy)
            picture.load_jpeg(buffer, inline=True)
            picture.set_matrix(pdfium.PdfMatrix().scale(width, height))
            new = copy.new_page(width, height)
            new.insert_obj(picture)
            new.gen_content()
        copy.save(destination)
    finally:
        copy.close()
        source.close()
    return angles


def on_the_leaning_page(box: list[float], angle: float, size: tuple[float, float]) -> list[float]:
    """A box read on the straightened page, at its place on the original: its centre is
    turned back, its width and height are kept."""
    left, top, right, bottom = box
    x, y = (left + right) / 2 - size[0] / 2, (top + bottom) / 2 - size[1] / 2
    cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    # The page was turned counter-clockwise by `angle`, with y pointing down.
    x, y = x * cos - y * sin + size[0] / 2, x * sin + y * cos + size[1] / 2
    half_width, half_height = (right - left) / 2, (bottom - top) / 2
    return [
        round(side, 1)
        for side in (x - half_width, y - half_height, x + half_width, y + half_height)
    ]
