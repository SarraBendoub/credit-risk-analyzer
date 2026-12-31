"""What the review screen shows, as plain functions testable without Streamlit.

A statement page is shown twice, side by side: the PDF page with a frame around every
amount, and the table as extracted, as printed. Only the amounts the pipeline could not
use are coloured, in both; the analyst compares every other amount with the page.
"""

import re
from decimal import Decimal
from io import BytesIO

import pandas as pd
from pandas.io.formats.style import Styler
from PIL import Image, ImageDraw

from credit_risk.ui.texts import ENGLISH, FRENCH, text, word

NOT_READ = "not_read"
# Only the amounts not read are coloured, in the table and on the page image. The checks
# run in the pipeline (they confirm the LLM's proposals) but are not shown: a value is
# shown as read, and the analyst compares it with the PDF.
FRAMES = {NOT_READ: (234, 88, 12)}
CORRECTED = "corrected"  # the analyst corrected the text of the cell
BACKGROUNDS = {NOT_READ: "#fed7aa", CORRECTED: "#bbf7d0"}
ADDED_LABEL = "font-style: italic; color: #6b7280"  # a name that is not in the PDF
SELECTED = (37, 99, 235)
# The line proposed for a figure, in the ratios tab: the whole row, its amount darker.
PROPOSED_ROW = "#dbeafe"
PROPOSED = "#93c5fd"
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
    """NOT_READ for an amount the pipeline could not use; None for every other cell."""
    return NOT_READ if cell["value_id"] is None and cell["not_read"] else None


def amount_text(value: str) -> str:
    """An amount as the pipeline read it, written one way for every document: minus sign,
    spaces between thousands, millimes after a comma only when there are some.
    "-150229.000" -> "-150 229"; "5577515.245" -> "5 577 515,245"."""
    amount = Decimal(value)
    text = f"{abs(amount):,.3f}".replace(",", " ").replace(".", ",").removesuffix(",000")
    return f"-{text}" if amount < 0 else text


def ratio_text(value: str | None, unit: str, language: str = ENGLISH) -> str:
    """A ratio as an analyst reads it: "1.33x", "12.5 %", or dinars like the amounts."""
    if value is None:
        return text(language, "not_calculable")
    number = Decimal(value)
    if unit == "amount":
        return f"{amount_text(str(round(number)))} TND"
    shown = f"{number:.2f}x" if unit == "ratio" else f"{number * 100:.1f} %"
    return shown.replace(".", ",") if language == FRENCH else shown


def ratio_figures(inputs: list[dict], language: str = ENGLISH) -> pd.DataFrame:
    """The figures a ratio uses, as printed, with the page to check them on and whether
    the analyst accepted them."""
    return pd.DataFrame(
        [
            [figure["label"], figure["raw_text"], figure["page_number"], figure["accepted"]]
            for figure in inputs
        ],
        columns=[
            text(language, f"column.{key}") for key in ("figure", "amount", "on_page", "accepted")
        ],
    )


def figure_table(rows: list[list[dict]], value_id: int | None) -> Styler:
    """A statement table with the line proposed for a figure in blue (its amount darker),
    and the amounts the pipeline did not read in orange."""
    names = column_names(len(rows[0]) if rows else 0)
    texts = pd.DataFrame([[shown_text(cell) for cell in row] for row in rows], columns=names)

    def css(cell: dict, proposed_row: bool) -> str:
        if value_id is not None and cell["value_id"] == value_id:
            return f"background-color: {PROPOSED}; color: #111827; font-weight: bold"
        if proposed_row:
            return f"background-color: {PROPOSED_ROW}; color: #111827"
        state = cell_state(cell)
        return f"background-color: {BACKGROUNDS[state]}; color: #111827" if state else ""

    styles = pd.DataFrame(
        [
            [css(cell, any(c["value_id"] == value_id for c in row)) for cell in row]
            if value_id is not None
            else [css(cell, False) for cell in row]
            for row in rows
        ],
        columns=names,
    )
    return texts.style.apply(lambda _: styles, axis=None)


def split_ratios(ratios: list[dict]) -> tuple[list[dict], list[dict]]:
    """The ratios the statement tables give, and those they do not."""
    return (
        [ratio for ratio in ratios if ratio["value"] is not None],
        [ratio for ratio in ratios if ratio["value"] is None],
    )


def term_name(ratio: dict, name: str, language: str = ENGLISH) -> str:
    """The general name of a term of a formula: "Financial debt", "Total equity"."""
    term = next((term for term in ratio.get("terms", []) if term["name"] == name), None)
    return word(language, "derived" if term and term["formula"] else "field", name)


def in_words(ratio: dict, formula: str, language: str = ENGLISH) -> str:
    """A formula in general words: "Financial debt ÷ Total equity"."""
    named = re.sub(r"[a-z_]+", lambda found: term_name(ratio, found.group(), language), formula)
    return named.replace(" / ", " ÷ ")


def calculation(ratio: dict, language: str = ENGLISH) -> str | None:
    """The formula with its amounts: "10 557 460 ÷ 102 992 808 = 0,10x"."""
    if ratio["value"] is None:
        return None
    amounts = {term["name"]: term["value"] for term in ratio["terms"]}
    if any(amounts[name] is None for name in re.findall(r"[a-z_]+", ratio["formula"])):
        return None

    def amount(found: re.Match) -> str:
        shown = amount_text(amounts[found.group()])
        return f"({shown})" if shown.startswith("-") else shown

    numbers = re.sub(r"[a-z_]+", amount, ratio["formula"]).replace(" / ", " ÷ ")
    return f"{numbers} = {ratio_text(ratio['value'], ratio['unit'], language)}"


# Companies often print these two on one line, "Concours bancaires et autres passifs
# financiers": the second one is then already counted with the first.
GROUPED_WITH = {
    "other_current_financial_liabilities": "bank_overdrafts_and_other_financial_liabilities"
}


def terms_table(ratio: dict, language: str = ENGLISH) -> pd.DataFrame:
    """Each term of the formula: the line of the statement it comes from, its amount and its
    page. A calculated value gives the terms it is made of. A term that is not in the tables
    gives the closest line, to understand it only: its amount is not used."""
    rows = []
    for term in ratio["terms"]:
        if term["formula"]:
            line, where = f"= {in_words(ratio, term['formula'], language)}", ""
        else:
            line, where = f"« {term['label']} »", word(language, "kind", term["statement"])
            closest = word(language, "closest", term["name"])
            grouped = GROUPED_WITH.get(term["name"])
            if not term["found"] and any(
                other["name"] == grouped and other["found"] for other in ratio["terms"]
            ):
                name = next(o["label"] for o in ratio["terms"] if o["name"] == grouped)
                line, where = text(language, "already_in", line=name), ""
            elif not term["found"] and closest != word(language, "", term["name"]):
                line, where = text(language, "closest_line", line=closest), ""
        if term["value"] is None:
            amount = text(language, "not_found")
        elif not term["found"]:
            amount = text(language, "counted_as_zero")
        else:
            amount = amount_text(term["value"])
        page = "" if term["page_number"] is None else str(term["page_number"])
        rows.append([term_name(ratio, term["name"], language), line, where, amount, page])
    return pd.DataFrame(
        rows,
        columns=[
            text(language, f"column.{key}")
            for key in ("term", "table_line", "statement", "used_amount", "on_page")
        ],
    )


def why_not_calculable(ratio: dict, language: str = ENGLISH) -> str:
    """Why a ratio has no value, in the analyst's words."""
    if ratio["missing"]:
        fields = ", ".join(term_name(ratio, field, language) for field in ratio["missing"])
        return text(language, "missing_figures", fields=fields)
    if ratio["ratio"] == "interest_coverage":
        return text(language, "no_financial_expenses")
    return text(language, "division_by_zero")


def ratio_badge(ratio: dict) -> str:
    """❓ not calculable, ✅ every figure accepted, ⏳ a figure still to accept."""
    if ratio["value"] is None:
        return "❓"
    return "✅" if ratio["accepted"] else "⏳"


def shown_text(cell: dict) -> str:
    """What a cell shows after processing: the amount read from it, written the same way
    whether or not it gave a value, else its printed text; for a row printed without a
    label, the name of its figure."""
    amount = cell["value"] if cell["value"] is not None else cell.get("amount")
    if amount is not None:
        return amount_text(amount)
    return cell["text"] or cell.get("added_label") or ""


def table_changes(rows: list[list[dict]], corrected: pd.DataFrame) -> list[dict]:
    """The cells whose text the analyst changed in the editable table."""
    corrected = corrected.fillna("")  # an emptied cell
    return [
        {"row": r, "column": c, "text": text}
        for r, row in enumerate(rows)
        for c, cell in enumerate(row)
        if (text := str(corrected.iat[r, c]).strip()) != cell["text"].strip()
    ]


def column_names(count: int) -> list[str]:
    """Columns are numbered: the table's own header is one of its rows, as printed."""
    return [str(number) for number in range(1, count + 1)]


def styled_table(rows: list[list[dict]]) -> Styler:
    """The table as extracted, each cell coloured by its state; green when corrected."""
    names = column_names(len(rows[0]) if rows else 0)
    texts = pd.DataFrame([[shown_text(cell) for cell in row] for row in rows], columns=names)
    css = pd.DataFrame(
        [
            [
                f"background-color: {BACKGROUNDS[state]}; color: #111827"
                if (state := CORRECTED if cell.get("printed") is not None else cell_state(cell))
                else ADDED_LABEL
                if cell.get("added_label") and not cell["text"]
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
