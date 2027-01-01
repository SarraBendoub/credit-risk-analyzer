"""Tests of the digital or scanned page detection."""

import ctypes

import pypdfium2 as pdfium
import pypdfium2.raw as raw
import pytest

from credit_risk.pipeline.pages import detect_page_types, is_scanned

PAGE_WIDTH, PAGE_HEIGHT = 595, 842  # A4 in points


def add_text_page(pdf: pdfium.PdfDocument, text: str) -> None:
    """Add a page with a text layer, like a digital statement."""
    page = pdf.new_page(PAGE_WIDTH, PAGE_HEIGHT)
    text_object = raw.FPDFPageObj_NewTextObj(pdf, b"Helvetica", 12)
    buffer = ctypes.create_string_buffer((text + "\x00").encode("utf-16-le"))
    raw.FPDFText_SetText(text_object, ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ushort)))
    raw.FPDFPageObj_Transform(text_object, 1, 0, 0, 1, 50, 700)
    raw.FPDFPage_InsertObject(page, text_object)
    raw.FPDFPage_GenerateContent(page)
    page.close()


def add_image_page(pdf: pdfium.PdfDocument, cover: float) -> None:
    """Add a page with one image and no text, like a scanned page."""
    page = pdf.new_page(PAGE_WIDTH, PAGE_HEIGHT)
    bitmap = pdfium.PdfBitmap.new_native(100, 100, raw.FPDFBitmap_BGR)
    bitmap.fill_rect((255, 255, 255, 255), 0, 0, 100, 100)
    image = pdfium.PdfImage.new(pdf)
    image.set_bitmap(bitmap)
    image.set_matrix(pdfium.PdfMatrix().scale(PAGE_WIDTH * cover, PAGE_HEIGHT))
    page.insert_obj(image)
    page.gen_content()
    page.close()


def save(pdf: pdfium.PdfDocument, path) -> str:
    pdf.save(path)
    pdf.close()
    return str(path)


@pytest.mark.parametrize(
    ("text", "cover", "expected"),
    [
        ("Stocks 1 250 300 " * 100, 0.0, False),  # a normal digital page
        ("Rapport Général", 0.0, False),  # a short section title page, like "Rapport Général"
        (
            "Stocks 1 250 300 " * 100,
            1.0,
            False,
        ),  # a scan with a full text layer: the text can be used
        ("", 1.0, True),  # a scanned page
        ("Page 3", 1.0, True),  # a scanned page with a small stamp such as "Page 3"
        ("", 0.0, False),  # an empty page: nothing to read anyway
        ("", 0.2, False),  # a page with only a logo
        # The assets as a picture under the text of the cover page (GIF Filter).
        ("publie ses états financiers arrêtés au 31 décembre 2020 " * 8, 0.42, True),
        ("publie ses états financiers arrêtés au 31 décembre 2020 " * 8, 0.25, False),
    ],
)
def test_is_scanned(text, cover, expected):
    assert is_scanned(text, cover) is expected


def test_detects_digital_and_scanned_pages(tmp_path):
    pdf = pdfium.PdfDocument.new()
    add_text_page(pdf, "Bilan au 31 décembre 2024 - Total des actifs 5 577 515,245")
    add_image_page(pdf, cover=1.0)
    add_text_page(pdf, "Rapport Général")
    add_image_page(pdf, cover=0.2)
    path = save(pdf, tmp_path / "mixed.pdf")

    assert detect_page_types(path) == [False, True, False, False]
