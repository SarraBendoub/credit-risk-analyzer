"""Read the text and tables of digital pages with Docling.

The output is our own small format (plain dicts saved as JSON), so the rest of the
pipeline does not depend on Docling. Numbers stay as text: they are parsed later by
the French number parser (decision 003).

Positions are in PDF points with the origin at the top left of the page, as
[left, top, right, bottom], so the review screen can highlight a cell.
"""

from dataclasses import dataclass, field
from functools import cache

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import BoundingBox, DoclingDocument, TableItem


@dataclass
class PageContent:
    """What was read on one page."""

    text: str = ""
    tables: list[dict] = field(default_factory=list)


@cache
def get_converter() -> DocumentConverter:
    """Create the Docling converter once: loading its models takes several seconds."""
    options = PdfPipelineOptions(do_ocr=False, do_table_structure=True)
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )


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


def read_pdf(pdf_path: str) -> dict[int, PageContent]:
    """Read every page of a digital PDF, keyed by page number (from 1)."""
    result = get_converter().convert(pdf_path)
    return document_to_pages(result.document)
