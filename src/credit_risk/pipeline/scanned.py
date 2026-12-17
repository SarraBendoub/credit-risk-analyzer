"""Read the text and tables of scanned pages with OCR.

Docling runs the OCR engine on the page image, then the same layout and table models
as for digital pages. The result goes through the same conversion as digital pages,
so the rest of the pipeline does not need to know whether a page was scanned.

The engine is chosen with the `ocr_engine` setting, so engines can be compared.
On the SFBT scan, RapidOCR read 93 of the 94 balance sheet amounts exactly; the other
one had a decimal point instead of a comma, with every digit right.
"""

from collections.abc import Iterable
from functools import cache

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import (
    EasyOcrOptions,
    OcrMode,
    PdfPipelineOptions,
    RapidOcrOptions,
    TesseractCliOcrOptions,
)
from docling.document_converter import DocumentConverter, PdfFormatOption

from credit_risk.config import settings
from credit_risk.pipeline.digital import PageContent, document_to_pages

# Read the whole page image, even if the page has a few characters of text.
OCR_OPTIONS = {
    # The torch backend uses PyTorch, already installed for Docling.
    "rapidocr": lambda: RapidOcrOptions(backend="torch", mode=OcrMode.FULL_PAGE),
    "easyocr": lambda: EasyOcrOptions(lang=["fr"], mode=OcrMode.FULL_PAGE),
    "tesseract": lambda: TesseractCliOcrOptions(lang=["fra"], mode=OcrMode.FULL_PAGE),
}


@cache
def get_ocr_converter(engine: str) -> DocumentConverter:
    """Create the converter of an OCR engine once: its models take time to load."""
    options = PdfPipelineOptions(
        do_ocr=True, do_table_structure=True, ocr_options=OCR_OPTIONS[engine]()
    )
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )


def consecutive_runs(numbers: Iterable[int]) -> list[tuple[int, int]]:
    """Group page numbers into (first, last) runs: [1, 2, 3, 7, 8] -> [(1, 3), (7, 8)]."""
    runs: list[tuple[int, int]] = []
    for number in sorted(set(numbers)):
        if runs and number == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], number)
        else:
            runs.append((number, number))
    return runs


def read_scanned_pages(
    pdf_path: str, page_numbers: Iterable[int], engine: str | None = None
) -> dict[int, PageContent]:
    """Read the given pages of a PDF with OCR, keyed by page number from 1."""
    converter = get_ocr_converter(engine or settings.ocr_engine)
    pages: dict[int, PageContent] = {}
    for first, last in consecutive_runs(page_numbers):
        document = converter.convert(pdf_path, page_range=(first, last)).document
        pages.update(document_to_pages(document))
    return pages
