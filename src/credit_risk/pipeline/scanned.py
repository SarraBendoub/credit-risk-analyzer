"""Read the text and tables of scanned pages with OCR.

Docling runs the OCR engine on the page image, then the same layout and table models
as for digital pages. The result goes through the same conversion as digital pages,
so the rest of the pipeline does not need to know whether a page was scanned.

The engine is chosen with the `ocr_engine` setting, so engines can be compared.
On the SFBT scan, RapidOCR read 93 of the 94 balance sheet amounts exactly; the other
one had a decimal point instead of a comma, with every digit right.

Leaning pages are straightened first (straighten.py): otherwise the labels of a table are
put one row away from their amounts. The minus signs the OCR leaves out are then looked for on
the image (printed_dashes.py).
"""

import tempfile
from collections.abc import Iterable
from functools import cache
from pathlib import Path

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
from credit_risk.pipeline.printed_dashes import add_dashes, grey_page
from credit_risk.pipeline.straighten import on_the_leaning_page, save_straight
from credit_risk.pipeline.tidy import tidy_tables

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


def read_scanned_pages(
    pdf_path: str, page_numbers: Iterable[int], engine: str | None = None
) -> dict[int, PageContent]:
    """Read the given pages of a PDF with OCR, keyed by page number from 1."""
    numbers = sorted(set(page_numbers))
    if not numbers:
        return {}
    converter = get_ocr_converter(engine or settings.ocr_engine)
    with tempfile.TemporaryDirectory() as folder:
        copy = str(Path(folder) / "straight.pdf")
        angles = save_straight(pdf_path, numbers, copy)
        document = converter.convert(copy).document
        read = document_to_pages(document)
        for index, page in read.items():
            tidy_tables(page.tables)
            image = grey_page(copy, index) if page.tables else None
            for table in page.tables:
                add_dashes(table, image)
    pages = {}
    for index, page in read.items():
        number = numbers[index - 1]
        size = document.pages[index].size
        for table in page.tables if angles[number] else []:
            for cell in table["cells"]:
                if cell["position"]:
                    cell["position"] = on_the_leaning_page(
                        cell["position"], angles[number], (size.width, size.height)
                    )
        pages[number] = page
    return pages
