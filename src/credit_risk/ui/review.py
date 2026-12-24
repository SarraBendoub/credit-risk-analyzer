"""What the review screen shows, as plain functions testable without Streamlit.

A statement page is shown twice, side by side: the PDF page with a frame around every
amount, and the table as extracted. Both use the same colour for a cell: the check
status of the value read from it, or "not read" when the pipeline could not use it.
"""

from decimal import Decimal
from io import BytesIO

import pandas as pd
from pandas.io.formats.style import Styler
from PIL import Image, ImageDraw

from credit_risk.ui.texts import ENGLISH, text, word

TO_VERIFY = "failed"  # the check status of a value flagged by a check
NOT_READ = "not_read"
# Only the cells that need the analyst are coloured, in the table and on the page image;
# every other value is shown plainly. The checks keep running: they flag the red cells.
FRAMES = {
    TO_VERIFY: (220, 38, 38),
    NOT_READ: (234, 88, 12),
}
BACKGROUNDS = {
    TO_VERIFY: "#fecaca",
    NOT_READ: "#fed7aa",
}
SELECTED = (37, 99, 235)
# Docling's own reading: one frame colour per table column, to see how it split them.
COLUMN_COLOURS = [(31, 119, 180), (214, 39, 40), (44, 160, 44), (148, 103, 189), (255, 127, 14)]


# The document lists of the sidebar: scanned pages are read by OCR, so they are reviewed
# apart. A document whose pages are not read yet (kind None) is in both lists.
DIGITAL_DOCUMENTS = "digital"
SCANNED_DOCUMENTS = "scanned"
GROUPS = {DIGITAL_DOCUMENTS: {"digital"}, SCANNED_DOCUMENTS: {"scanned", "mixed"}}


def group_of(document: dict) -> str:
    """The list a document is shown in first."""
    return SCANNED_DOCUMENTS if document["kind"] in GROUPS[SCANNED_DOCUMENTS] else DIGITAL_DOCUMENTS


def documents_in(documents: list[dict], group: str) -> list[dict]:
    return [d for d in documents if d["kind"] is None or d["kind"] in GROUPS[group]]


def progress_text(progress: dict | None, language: str = ENGLISH) -> tuple[float, str]:
    """The share of the work done and what is happening now, for a progress bar."""
    if progress is None or progress["job_status"] == "queued":
        before = progress["waiting_before"] if progress else 0
        waiting = (
            text(language, "documents_before", count=before)
            if before
            else text(language, "next_in_line")
        )
        return 0.0, text(language, "waiting", waiting=waiting)
    if progress["step"] is None:
        return 0.0, text(language, "starting")
    number, count = progress["step_number"], progress["step_count"]
    label = word(language, "step", progress["step"])
    return (number - 1) / count, text(language, "step", number=number, count=count, label=label)


def day(iso_date: str | None) -> str | None:
    """A date as written in the statements: "2025-12-31" -> "31/12/2025"."""
    if not iso_date:
        return None
    year, month, number = iso_date[:10].split("-")
    return f"{number}/{month}/{year}"


def columns_text(columns: list[dict], language: str = ENGLISH) -> str:
    """The columns of amounts of a page, in order: "31/12/2025 real · 31/12/2024 real"."""
    return " · ".join(
        " ".join(
            part
            for part in (day(column["period_end"]), word(language, "column_type", column["type"]))
            if part
        )
        for column in columns
    )


def document_details(document: dict, language: str = ENGLISH) -> list[tuple[str, str]]:
    """What the pipeline found about the document, as (what, value) lines."""
    missing = text(language, "not_found")
    warnings = [word(language, "warning", warning) for warning in document["warnings"]]
    found = [
        ("company", document["company"]),
        ("period_end", day(document["period_end"])),
        ("fiscal_year", document["fiscal_year"] and str(document["fiscal_year"])),
        ("unit", document["unit"] and word(language, "unit", document["unit"])),
        ("kind", document["kind"] and word(language, "doc_kind", document["kind"])),
        ("pages", str(document["page_count"])),
        ("status", word(language, "status", document["status"])),
        ("uploaded", day(document["uploaded_at"])),
        ("warnings", ", ".join(warnings) or text(language, "none")),
    ]
    return [(text(language, f"detail.{key}"), value or missing) for key, value in found]


def pages_table(
    pages: list[dict], language: str = ENGLISH, statements_only: bool = False
) -> pd.DataFrame:
    """What each page holds, how it was read, and the columns of the statement pages."""
    shown = [page for page in pages if not statements_only or page["columns"]]
    return pd.DataFrame(
        [
            [
                page["number"],
                word(language, "kind", page["kind"]),
                text(language, "read.scanned" if page["is_scanned"] else "read.digital"),
                page["table_count"],
                columns_text(page["columns"], language),
            ]
            for page in shown
        ],
        columns=[
            text(language, f"column.{key}")
            for key in ("page", "holds", "read", "tables", "columns")
        ],
    )


def cell_state(cell: dict) -> str | None:
    """The colour key of a cell that needs the analyst; None for every other cell."""
    if cell["value_id"] is not None:
        return TO_VERIFY if cell["check_status"] == TO_VERIFY else None
    return NOT_READ if cell["not_read"] else None


def amount_text(value: str) -> str:
    """An amount as the pipeline read it, written one way for every document: minus sign,
    spaces between thousands, millimes after a comma only when there are some.
    "-150229.000" -> "-150 229"; "5577515.245" -> "5 577 515,245"."""
    amount = Decimal(value)
    text = f"{abs(amount):,.3f}".replace(",", " ").replace(".", ",").removesuffix(",000")
    return f"-{text}" if amount < 0 else text


def shown_text(cell: dict) -> str:
    """What a cell shows after processing: the amount read from it, else its printed text."""
    return amount_text(cell["value"]) if cell["value"] is not None else cell["text"]


def column_names(count: int) -> list[str]:
    """Columns are numbered: the table's own header is one of its rows, as printed."""
    return [str(number) for number in range(1, count + 1)]


def styled_table(rows: list[list[dict]]) -> Styler:
    """The table as extracted, each cell coloured by its state."""
    names = column_names(len(rows[0]) if rows else 0)
    texts = pd.DataFrame([[shown_text(cell) for cell in row] for row in rows], columns=names)
    css = pd.DataFrame(
        [
            [
                f"background-color: {BACKGROUNDS[state]}; color: #111827"
                if (state := cell_state(cell))
                else ""
                for cell in row
            ]
            for row in rows
        ],
        columns=names,
    )
    return texts.style.apply(lambda _: css, axis=None)


def selected_cell(rows: list[list[dict]], selection: list) -> dict | None:
    """The cell picked in the table: Streamlit gives (row, column name)."""
    for row, column in selection:
        return rows[row][int(column) - 1]
    return None


def plain_table(rows: list[list[dict]]) -> pd.DataFrame:
    """A table exactly as Docling read it: its cell texts, nothing added."""
    names = column_names(len(rows[0]) if rows else 0)
    return pd.DataFrame([[cell["text"] for cell in row] for row in rows], columns=names)


def docling_frames(tables: list[list[list[dict]]]) -> list[tuple[list[float], tuple, int]]:
    """A frame around every cell Docling read, coloured by its column."""
    return [
        (cell["box"], COLUMN_COLOURS[column % len(COLUMN_COLOURS)], 2)
        for rows in tables
        for row in rows
        for column, cell in enumerate(row)
        if cell["box"] and cell["text"]
    ]


def page_frames(
    tables: list[list[list[dict]]], selected: dict | None
) -> list[tuple[list[float], tuple, int]]:
    """A frame per amount that needs the analyst (box, colour, width); the selected cell
    stands out."""
    frames = [
        (cell["box"], FRAMES[state], 2)
        for rows in tables
        for row in rows
        for cell in row
        if cell["box"] and (state := cell_state(cell))
    ]
    if selected and selected["box"]:
        frames.append((selected["box"], SELECTED, 5))
    return frames


def draw_frames(png: bytes, frames: list, scale: float) -> Image.Image:
    """The page image with the frames drawn. Boxes are in PDF points from the top left
    corner; the image has `scale` pixels per point."""
    image = Image.open(BytesIO(png)).convert("RGB")
    draw = ImageDraw.Draw(image)
    margin = 2 * scale
    for box, colour, width in frames:
        left, top, right, bottom = (coordinate * scale for coordinate in box)
        draw.rectangle(
            (left - margin, top - margin, right + margin, bottom + margin),
            outline=colour,
            width=width,
        )
    return image
