"""Tests of the conversion of Docling results into our page format.

The Docling models are not run here: the tests build a small Docling document by hand.
"""

import ctypes

import pypdfium2 as pdfium
from docling_core.types.doc import (
    BoundingBox,
    CoordOrigin,
    DoclingDocument,
    ProvenanceItem,
    Size,
    TableCell,
    TableData,
)

from credit_risk.pipeline import digital
from credit_risk.pipeline.digital import PageContent, document_to_pages, needs_fallback

PAGE_HEIGHT = 842


def cell(row: int, column: int, text: str, left: float) -> TableCell:
    """One table cell on the line 640 to 630 points from the bottom of the page."""
    return TableCell(
        start_row_offset_idx=row,
        end_row_offset_idx=row + 1,
        start_col_offset_idx=column,
        end_col_offset_idx=column + 1,
        text=text,
        bbox=BoundingBox(l=left, t=640, r=left + 50, b=630, coord_origin=CoordOrigin.BOTTOMLEFT),
    )


def make_document() -> DoclingDocument:
    """A two-page document with one balance sheet row in a table on page 2."""
    document = DoclingDocument(name="sample")
    document.add_page(page_no=1, size=Size(width=595, height=PAGE_HEIGHT))
    document.add_page(page_no=2, size=Size(width=595, height=PAGE_HEIGHT))
    cells = [
        cell(0, 0, "Immobilisations incorporelles", left=70),
        cell(0, 1, "5 577 515,245", left=380),
        cell(0, 2, "5 239 053,395", left=460),
    ]
    document.add_table(
        data=TableData(num_rows=1, num_cols=3, table_cells=cells),
        prov=ProvenanceItem(
            page_no=2,
            bbox=BoundingBox(l=70, t=700, r=520, b=600, coord_origin=CoordOrigin.BOTTOMLEFT),
            charspan=(0, 0),
        ),
    )
    return document


def test_every_page_is_returned():
    pages = document_to_pages(make_document())
    assert sorted(pages) == [1, 2]
    assert pages[1].tables == []


def test_table_cells_keep_their_row_column_and_text():
    table = document_to_pages(make_document())[2].tables[0]
    assert (table["rows"], table["columns"]) == (1, 3)
    assert [(c["row"], c["column"], c["text"]) for c in table["cells"]] == [
        (0, 0, "Immobilisations incorporelles"),
        (0, 1, "5 577 515,245"),
        (0, 2, "5 239 053,395"),
    ]


def test_positions_are_measured_from_the_top_of_the_page():
    table = document_to_pages(make_document())[2].tables[0]
    # 640 points from the bottom of an 842-point page is 202 points from the top.
    assert table["cells"][1]["position"] == [380, 202, 430, 212]
    assert table["position"] == [70, 142, 520, 242]


def test_page_text_includes_the_table():
    pages = document_to_pages(make_document())
    assert "5 577 515,245" in pages[2].text


BALANCE_SHEET_TEXT = "\n".join(f"Ligne {i} 5 577 515 5 239 053" for i in range(5))


def test_page_full_of_numbers_without_a_table_needs_the_fallback():
    # 5 lines with 2 numbers each, like the SAH balance sheet read as plain text.
    assert needs_fallback(PageContent(text=BALANCE_SHEET_TEXT))


def test_page_with_a_table_does_not_need_the_fallback():
    assert not needs_fallback(PageContent(text=BALANCE_SHEET_TEXT, tables=[{"cells": []}]))


def test_page_of_text_does_not_need_the_fallback():
    text = "Notes aux états financiers. Le capital social s'élève à 268 125 000 dinars."
    assert not needs_fallback(PageContent(text=text))


def test_a_page_where_no_layout_model_finds_a_table_is_rebuilt(monkeypatch):
    class NoTable:
        def convert(self, path, page_range):
            return type("Result", (), {"document": None})

    rebuilt = {"rows": 0, "columns": 0, "cells": []}
    page = PageContent(text=BALANCE_SHEET_TEXT)
    monkeypatch.setattr(digital, "get_converter", lambda layout: NoTable())
    monkeypatch.setattr(digital, "document_to_pages", lambda document: {4: page})
    monkeypatch.setattr(digital, "page_characters", lambda path, number: [])
    monkeypatch.setattr(digital, "table_from_characters", lambda characters: rebuilt)
    assert digital.finish_page("statement.pdf", 4, page).tables == [rebuilt]


def test_only_rows_of_many_amounts_make_a_wide_table():
    wide = "BH 50 427 229 46 654 353 3 772 876 - 0\nATB 7 255 814 6 325 581 0 -1 744 186"
    assert digital.has_wide_table(wide)
    assert not digital.has_wide_table("Clients 28 519 027 24 032 843 4 486 184\n" * 5)
    assert not digital.has_wide_table(wide.split("\n")[0])  # one row is not a table


def test_a_page_stored_turned_is_copied_upright(tmp_path):
    path, copy = str(tmp_path / "turned.pdf"), str(tmp_path / "upright.pdf")
    pdf = pdfium.PdfDocument.new()
    pdf.new_page(595, 842)
    page = pdf.new_page(595, 842)
    text = pdfium.raw.FPDFPageObj_NewTextObj(pdf, b"Helvetica", 12)
    pdfium.raw.FPDFText_SetText(text, (ctypes.c_ushort * 8)(*b"Clients", 0))
    # Written upwards, as in a landscape table on a portrait page shown turned by 90 degrees.
    pdfium.raw.FPDFPageObj_Transform(text, 0, 1, -1, 0, 300, 400)
    pdfium.raw.FPDFPage_InsertObject(page, text)
    page.gen_content()
    page.set_rotation(90)
    pdf.save(path)

    digital.save_upright(path, [2], copy)

    upright = pdfium.PdfDocument(copy)
    assert len(upright) == 1
    assert upright[0].get_rotation() == 0
    assert upright[0].get_size() == (842, 595)
    words = upright[0].get_textpage()
    assert words.get_text_range().strip() == "Clients"
    left, bottom, _, _ = words.get_charbox(0)
    last_left, last_bottom, _, _ = words.get_charbox(6)
    assert last_left > left + 20  # the letters follow each other along the line
    assert abs(last_bottom - bottom) < 5
