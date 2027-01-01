"""Read the text and tables of digital pages with Docling.

The output is our own small format (plain dicts saved as JSON), so the rest of the
pipeline does not depend on Docling. Numbers stay as text: they are parsed later by
the French number parser (decision 003).

Positions are in PDF points with the origin at the top left of the page, as
[left, top, right, bottom], so the review screen can highlight a cell.

Layout models: the default model (Heron) reads 6 of the 7 sample balance sheets; it
misses the SAH tables, which the larger Egret model finds. Egret alone misses SFBT.
So a page is read again with Egret only when Heron found no table on a page full of
numbers.

The table structure model sometimes loops on a table and never ends a row; Docling then
keeps the whole table as a single cell (Servicom's income statement). The other layout model
and the fast structure model read such a table with numbers cut in two or columns shifted,
so the table of that page is rebuilt from the positions of its characters instead
(word_tables.py), as is a page full of numbers where neither layout model finds a table
(Somocer's income statement), or where Docling skipped printed rows (Sotipapier). The
characters also split a label that Docling merged across two printed rows ("Total des actifs
courants TOTAL DES ACTIFS"). The tables are then tidied (tidy.py), so that each printed row
is one row of the table.

Docling reads the tables of the statement pages only (read_pages): the pages are first
classified from the text layer of the PDF, which is how page classification is measured.
The other pages keep that text; reading the tables of dozens of note pages took most of
the processing time. Only the wide tables of the notes are read too, for the agent
(read_note_tables).
"""

import re
import sys
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import pypdfium2 as pdfium
from docling.datamodel.base_models import InputFormat
from docling.datamodel.layout_model_specs import (
    DOCLING_LAYOUT_EGRET_LARGE,
    DOCLING_LAYOUT_HERON,
)
from docling.datamodel.pipeline_options import LayoutOptions, PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import BoundingBox, DoclingDocument, TableItem

from credit_risk.pipeline.tidy import tidy_tables
from credit_risk.pipeline.word_tables import (
    holds_stuck_signs,
    loses_rows,
    page_characters,
    split_merged_labels,
    split_merged_rows,
    table_from_characters,
)


@dataclass
class PageContent:
    """What was read on one page."""

    text: str = ""
    tables: list[dict] = field(default_factory=list)


LAYOUT_MODELS = {"default": DOCLING_LAYOUT_HERON, "fallback": DOCLING_LAYOUT_EGRET_LARGE}

# A number written with thousands groups, such as "5 577 515" or "90 176.200".
GROUPED_NUMBER = re.compile(r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+")
MIN_NUMBERS_FOR_A_TABLE = 10


@cache
def get_converter(layout: str = "default") -> DocumentConverter:
    """Create each Docling converter once: loading its models takes several seconds."""
    options = PdfPipelineOptions(
        do_ocr=False,
        do_table_structure=True,
        layout_options=LayoutOptions(model_spec=LAYOUT_MODELS[layout]),
    )
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )


def needs_fallback(page: PageContent) -> bool:
    """True when no table was found on a page that is full of numbers."""
    return not page.tables and len(GROUPED_NUMBER.findall(page.text)) >= MIN_NUMBERS_FOR_A_TABLE


def collapsed(page: PageContent) -> bool:
    """True when a table of the page lost its structure and became a single cell."""
    return any(table["rows"] == 1 and table["columns"] == 1 for table in page.tables)


def box(bbox: BoundingBox | None, page_height: float) -> list[float] | None:
    """A Docling box as [left, top, right, bottom], origin at the top left."""
    if bbox is None:
        return None
    top_left = bbox.to_top_left_origin(page_height)
    return [round(value, 1) for value in (top_left.l, top_left.t, top_left.r, top_left.b)]


def table_to_dict(table: TableItem, page_height: float) -> dict:
    """A Docling table as a dict of cells, each with its row, column, text and position."""
    cells = [
        {
            "row": cell.start_row_offset_idx,
            "column": cell.start_col_offset_idx,
            "row_span": cell.row_span,
            "column_span": cell.col_span,
            "text": cell.text,
            "is_header": cell.column_header,
            "position": box(cell.bbox, page_height),
        }
        for cell in table.data.table_cells
    ]
    return {
        "position": box(table.prov[0].bbox, page_height),
        "rows": table.data.num_rows,
        "columns": table.data.num_cols,
        "cells": cells,
    }


def document_to_pages(document: DoclingDocument) -> dict[int, PageContent]:
    """Group the text and tables of a Docling document by page number."""
    pages = {
        number: PageContent(text=document.export_to_markdown(page_no=number))
        for number in document.pages
    }
    for table in document.tables:
        number = table.prov[0].page_no
        page_height = document.pages[number].size.height
        pages[number].tables.append(table_to_dict(table, page_height))
    return pages


def text_layer(pdf_path: str) -> list[str]:
    """The text of each page as the PDF holds it, in page order; empty on a scanned page."""
    pdf = pdfium.PdfDocument(pdf_path)
    try:
        return [page.get_textpage().get_text_range() for page in pdf]
    finally:
        pdf.close()


def consecutive_runs(numbers: Iterable[int]) -> list[tuple[int, int]]:
    """Group page numbers into (first, last) runs: [1, 2, 3, 7, 8] -> [(1, 3), (7, 8)]."""
    runs: list[tuple[int, int]] = []
    for number in sorted(set(numbers)):
        if runs and number == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], number)
        else:
            runs.append((number, number))
    return runs


def finish_page(pdf_path: str, number: int, page: PageContent) -> PageContent:
    """Repair what Docling missed on a page: no table found (by either layout model), a
    table collapsed into one cell, printed rows skipped, labels merged across two rows."""
    if needs_fallback(page):
        retry = get_converter("fallback").convert(pdf_path, page_range=(number, number))
        retried = document_to_pages(retry.document)[number]
        if retried.tables:
            page = retried
    characters = page_characters(pdf_path, number)
    unusable = collapsed(page) or needs_fallback(page) or holds_stuck_signs(page.tables)
    if unusable or loses_rows(page.tables, characters):
        rebuilt = table_from_characters(characters)
        if rebuilt:
            page.tables = [rebuilt]
    if page.tables:
        for table in page.tables:
            split_merged_rows(table, characters)
            split_merged_labels(table, characters)
        tidy_tables(page.tables, characters)
    return page


def read_pages(pdf_path: str, numbers: Iterable[int]) -> dict[int, PageContent]:
    """Read the text and tables of the given pages of a digital PDF, keyed by number."""
    pages: dict[int, PageContent] = {}
    for first, last in consecutive_runs(numbers):
        document = get_converter("default").convert(pdf_path, page_range=(first, last)).document
        pages.update(document_to_pages(document))
    return {number: finish_page(pdf_path, number, page) for number, page in pages.items()}


# An amount, a zero or the dash of an empty cell, in a row of a table.
ROW_AMOUNT = re.compile(
    r"[(<-]?\s?\d{1,3}(?:[ .\u202f\xa0]\d{3})+(?:[.,]\d+)?[)>]?|\b0(?:[.,]000?)?\b|(?<=\s)-(?=\s|$)"
)
WIDE = 4  # amounts in a row: a table of two years and their change reads well without columns


def has_wide_table(text: str) -> bool:
    return sum(len(ROW_AMOUNT.findall(line)) >= WIDE for line in text.splitlines()) >= 2


def save_upright(pdf_path: str, numbers: list[int], destination: str) -> None:
    """Copy these pages in a new PDF, the landscape ones turned upright. A wide table is often
    on a page stored in portrait with a rotation of 90 degrees, whose letters Docling reads
    one by one in the wrong direction."""
    source, copy = pdfium.PdfDocument(pdf_path), pdfium.PdfDocument.new()
    try:
        for number in numbers:
            page = source[number - 1]
            if not page.get_rotation():
                copy.import_pages(source, [number - 1])
                continue
            turned = copy.new_page(*page.get_size())  # the size as displayed
            turned.insert_obj(source.page_as_xobject(number - 1, copy).as_pageobject())
            turned.gen_content()
        copy.save(destination)
    finally:
        copy.close()
        source.close()


def read_note_tables(pdf_path: str, numbers: Iterable[int]) -> dict[int, list[dict]]:
    """The tables of these notes pages, by page number. The slow repairs of the statement
    pages are left out: where a table is missed, the agent still has the text. Positions are
    those of the page as displayed."""
    numbers = sorted(set(numbers))
    if not numbers:
        return {}
    with tempfile.TemporaryDirectory() as folder:
        copy = str(Path(folder) / "notes.pdf")
        save_upright(pdf_path, numbers, copy)
        pages = document_to_pages(get_converter("default").convert(copy).document)
        tables = {}
        for index, page in pages.items():
            characters = page_characters(copy, index)
            for table in page.tables:
                split_merged_rows(table, characters)
            tables[numbers[index - 1]] = [] if collapsed(page) else page.tables
    return tables


def read_pdf(pdf_path: str, first: int = 1, last: int = sys.maxsize) -> dict[int, PageContent]:
    """Read every page from `first` to `last` (all by default), keyed by page number."""
    document = get_converter("default").convert(pdf_path, page_range=(first, last)).document
    pages = document_to_pages(document)
    return {number: finish_page(pdf_path, number, page) for number, page in pages.items()}
