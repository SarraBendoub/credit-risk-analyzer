"""Decide whether each page of a PDF is digital (text layer) or scanned (image only)."""

import re

import pypdfium2 as pdfium
import pypdfium2.raw as raw

# Chosen from the sample documents: digital pages have at least 15 characters and
# images cover at most 20% of them; scanned pages have no text and a full-page image.
MAX_SCANNED_CHARACTERS = 50
MIN_SCANNED_IMAGE_COVER = 0.5
# A page can hold both: GIF Filter's assets are a picture under the text of the cover page.
# Such a picture is read by OCR when the text beside it holds no amount.
MIN_PICTURE_COVER = 0.3
AMOUNT = re.compile(r"\b\d{1,3}(?:[ .\u00a0\u202f]\d{3})+\b")


def image_cover(page: pdfium.PdfPage) -> float:
    """Share of the page area covered by images, between 0 and 1."""
    width, height = page.get_size()
    area = 0.0
    for image in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE]):
        left, bottom, right, top = image.get_bounds()
        area += (right - left) * (top - bottom)
    return min(area / (width * height), 1.0)


def is_scanned(text: str, cover: float) -> bool:
    """A page is scanned if it has almost no text and is mostly covered by an image, or if
    it has a large image and no amount in its text."""
    if len(text) < MAX_SCANNED_CHARACTERS:
        return cover >= MIN_SCANNED_IMAGE_COVER
    return cover >= MIN_PICTURE_COVER and not AMOUNT.search(text)


def detect_page_types(pdf_path: str) -> list[bool]:
    """Return, for each page of the PDF, True if the page is scanned."""
    pdf = pdfium.PdfDocument(pdf_path)
    try:
        result = []
        for page in pdf:
            text = page.get_textpage().get_text_range().strip()
            result.append(is_scanned(text, image_cover(page)))
        return result
    finally:
        pdf.close()
