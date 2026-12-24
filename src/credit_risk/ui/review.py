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
# What the checks found, in the details of a selected value.
CHECK_WORDS = {
    "failed": "to verify, flagged by a check",
    "passed": "no problem found by the checks",
    "unchecked": "no check could test it",
}
SELECTED = (37, 99, 235)
# Docling's own reading: one frame colour per table column, to see how it split them.
COLUMN_COLOURS = [(31, 119, 180), (214, 39, 40), (44, 160, 44), (148, 103, 189), (255, 127, 14)]
LEGEND = (
    "Red: to verify, flagged by a check · Orange: amount the pipeline did not read · "
    "Other amounts: read, no problem found"
)


# The document lists of the sidebar: scanned pages are read by OCR, so they are reviewed
# apart. A document whose pages are not read yet (kind None) is in both lists.
DIGITAL_DOCUMENTS = "Digital PDFs"
SCANNED_DOCUMENTS = "Scanned documents"
GROUPS = {DIGITAL_DOCUMENTS: {"digital"}, SCANNED_DOCUMENTS: {"scanned", "mixed"}}


def group_of(document: dict) -> str:
    """The list a document is shown in first."""
    return SCANNED_DOCUMENTS if document["kind"] in GROUPS[SCANNED_DOCUMENTS] else DIGITAL_DOCUMENTS


def documents_in(documents: list[dict], group: str) -> list[dict]:
    return [d for d in documents if d["kind"] is None or d["kind"] in GROUPS[group]]


# What each pipeline step does, in the analyst's words.
STEP_LABELS = {
    "check_file": "Checking the file",
    "detect_pages": "Finding the scanned pages",
    "read_digital_pages": "Reading the digital pages (Docling)",
    "read_scanned_pages": "Reading the scanned pages (Docling and OCR)",
    "detect_statements": "Finding the statements",
    "detect_metadata": "Reading the company, period and unit",
    "map_values": "Matching rows to fields (LLM for unknown labels)",
    "run_checks": "Running the checks",
}


def progress_text(progress: dict | None) -> tuple[float, str]:
    """The share of the work done and what is happening now, for a progress bar."""
    if progress is None or progress["job_status"] == "queued":
        before = progress["waiting_before"] if progress else 0
        waiting = f"{before} document(s) before it" if before else "next in line"
        return 0.0, f"Waiting for the worker: {waiting}"
    if progress["step"] is None:
        return 0.0, "Starting"
    number, count = progress["step_number"], progress["step_count"]
    label = STEP_LABELS.get(progress["step"], progress["step"])
    return (number - 1) / count, f"Step {number} of {count}: {label}"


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
