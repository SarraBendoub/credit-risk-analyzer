"""Rebuild a statement table from the positions of the characters on a digital page.

Docling's table structure model sometimes loops on a table and never ends a row; Docling
then keeps the whole table as a single cell, and none of its rows can be read (Servicom's
income statement). The text layer of the PDF still holds every character with its box,
so the table is rebuilt from them:

- Rows: characters at the same height.
- Words: inside a row, characters closer than WORD_GAP. In the documents seen, characters
  of one number or one label are at most 2.5 points apart, and two numbers, or a number
  and its sign, at least 16 points.
- Amount columns: amounts are right-aligned, so the right edges of the numbers group into
  one edge per column. An amount goes to the nearest edge, only when it is clearly
  nearer to it than to the others.
- Each column of a row gets the number that ends at its edge, with the dash printed
  before it as its sign ("- 2 620 113"); a dash alone in the column is zero. Anything
  else is kept as printed, so the number parser refuses it and the row is listed for
  the analyst, rather than guessed.

The result is a table in the same format as Docling's, so the rest of the pipeline reads
it the same way.
"""

import re
from dataclasses import dataclass
from statistics import median

import pypdfium2

LINE_TOLERANCE = 3.0  # points between the middles of characters on one row
WORD_GAP = 6.0  # points between two characters of different words
SPACE_GAP = 1.0  # points between two characters with a space between them
EDGE_TOLERANCE = 6.0  # points between the right edges of amounts of one column
MIN_ROWS_PER_COLUMN = 3

DASH = re.compile(r"^[-−–—]$")
NUMBER = re.compile(r"^[-−–—(<]?\s*\d[\d\s.,]*[)>]?$")
NOTE = re.compile(r"^[A-Z]{0,3}[\d.\-]{1,6}$")  # "17", "3.1", "IV.2": not an amount


@dataclass(frozen=True)
class Box:
    """Text with its box in PDF points, origin at the top left of the page."""

    text: str
    left: float
    top: float
    right: float
    bottom: float

    @property
    def middle(self) -> float:
        return (self.top + self.bottom) / 2


def rows_of(characters: list[Box]) -> list[list[Box]]:
    """The characters grouped by row, top to bottom, each row left to right."""
    rows: list[list[Box]] = []
    for character in sorted(characters, key=lambda c: c.middle):
        if rows and character.middle - rows[-1][-1].middle <= LINE_TOLERANCE:
            rows[-1].append(character)
        else:
            rows.append([character])
    return [sorted(row, key=lambda c: c.left) for row in rows]


def words_of(row: list[Box]) -> list[Box]:
    """The words of a row: characters closer than WORD_GAP, with their spaces."""
    words: list[list[Box]] = []
    for character in row:
        if words and character.left - words[-1][-1].right <= WORD_GAP:
            words[-1].append(character)
        else:
            words.append([character])
    return [merge(word) for word in words]


def merge(characters: list[Box]) -> Box:
    text = characters[0].text
    for before, character in zip(characters, characters[1:], strict=False):
        text += (" " if character.left - before.right > SPACE_GAP else "") + character.text
    return Box(
        text,
        min(c.left for c in characters),
        min(c.top for c in characters),
        max(c.right for c in characters),
        max(c.bottom for c in characters),
    )


def is_amount_word(word: Box) -> bool:
    return bool(NUMBER.match(word.text)) and sum(ch.isdigit() for ch in word.text) >= 3


def column_edges(rows: list[list[Box]]) -> list[float]:
    """The right edge of each amount column, left to right."""
    edges = sorted(word.right for row in rows for word in row if is_amount_word(word))
    groups: list[list[float]] = []
    for edge in edges:
        if groups and edge - groups[-1][-1] <= EDGE_TOLERANCE:
            groups[-1].append(edge)
        else:
            groups.append([edge])
    return [median(group) for group in groups if len(group) >= MIN_ROWS_PER_COLUMN]


def column_of(word: Box, edges: list[float]) -> int | None:
    """The amount column a word falls in.

    An amount goes to the nearest column edge, when it is at least twice as close to it
    as to any other: a bold total row can be shifted to the right of its column. Another
    word (a dash, a header) goes to the first column whose edge it does not pass.
    """
    if is_amount_word(word):
        distances = sorted((abs(word.right - edge), index) for index, edge in enumerate(edges))
        nearest, index = distances[0]
        if len(distances) == 1 or 2 * nearest < distances[1][0]:
            return index
        return None
    for index, edge in enumerate(edges):
        if word.right <= edge + EDGE_TOLERANCE:
            return index
    return None


def cell_text(words: list[Box]) -> str:
    """One column of one row, its words in order: "- 2 620 113" is an amount with its sign,
    "-" alone is zero; anything else ("- - 7 787") is refused by the number parser."""
    return " ".join(word.text for word in words)


def table_from_characters(characters: list[Box]) -> dict | None:
    """A table in Docling's format, or None when no amount column is found."""
    rows = [words_of(row) for row in rows_of(characters)]
    edges = column_edges(rows)
    if not edges:
        return None
    # Headers ("31/12/2024") sit above the amounts; labels and notes end before them.
    start = min(w.left for row in rows for w in row if column_of(w, edges) == 0
                and is_amount_word(w)) - WORD_GAP  # fmt: skip
    cells = []
    for index, row in enumerate(rows):
        label, notes, columns = [], [], {}
        for word in row:
            in_amounts = DASH.match(word.text) or is_amount_word(word) or word.left >= start
            column = column_of(word, edges) if in_amounts else None
            if column is not None:
                columns.setdefault(column, []).append(word)
            elif NOTE.match(word.text):
                notes.append(word)
            else:
                label.append(word)
        for position, words in ((0, label), (1, notes)):
            if words:
                cells.append(cell(index, position, " ".join(w.text for w in words), words))
        for column, words in columns.items():
            cells.append(cell(index, column + 2, cell_text(words), words))
    return {"position": None, "rows": len(rows), "columns": len(edges) + 2, "cells": cells}


def cell(row: int, column: int, text: str, words: list[Box]) -> dict:
    box = merge(sorted(words, key=lambda w: w.left))
    return {
        "row": row,
        "column": column,
        "row_span": 1,
        "column_span": 1,
        "text": text,
        "is_header": False,
        "position": [round(v, 1) for v in (box.left, box.top, box.right, box.bottom)],
    }


def page_characters(pdf_path: str, number: int) -> list[Box]:
    """The characters of a page with their boxes, spaces left out."""
    pdf = pypdfium2.PdfDocument(pdf_path)
    try:
        page = pdf[number - 1]
        height = page.get_height()
        text_page = page.get_textpage()
        characters = []
        for index in range(text_page.count_chars()):
            text = text_page.get_text_range(index, 1)
            if text.strip():
                left, bottom, right, top = text_page.get_charbox(index, loose=True)
                characters.append(Box(text, left, height - top, right, height - bottom))
        return characters
    finally:
        pdf.close()


def split_merged_labels(table: dict, characters: list[Box]) -> list[str]:
    """Split the labels Docling merged across two printed rows; return the new labels.

    Docling can put the labels of two rows in one tall cell ("Total des actifs courants
    TOTAL DES ACTIFS") while the amounts stay on two rows, the second without a label.
    When the amounts of a row without label sit inside the height of the label above,
    the printed lines of that label at the height of those amounts become their label.
    """
    by_place = {(cell["row"], cell["column"]): cell for cell in table["cells"]}
    added = []
    for row in range(1, table["rows"]):
        above = by_place.get((row - 1, 0))
        if (row, 0) in by_place or not above or not above.get("position"):
            continue
        amounts = [
            cell["position"]
            for (r, column), cell in by_place.items()
            if r == row and column > 0 and cell.get("position") and NUMBER.match(cell["text"])
        ]
        if not amounts:
            continue
        top, bottom = min(p[1] for p in amounts), max(p[3] for p in amounts)
        left, label_top, right, label_bottom = above["position"]
        # Only the lines of the label above count: amounts outside it find none.
        inside = [
            c
            for c in characters
            if c.left >= left - 1 and c.right <= right + 1
            and label_top - 1 <= c.middle <= label_bottom + 1
        ]  # fmt: skip
        lines = [" ".join(w.text for w in words_of(line)) for line in rows_of(inside)]
        mine = [
            text
            for text, line in zip(lines, rows_of(inside), strict=True)
            if top - LINE_TOLERANCE <= line[0].middle <= bottom + LINE_TOLERANCE
        ]
        rest = [text for text in lines if text not in mine]
        if not mine or not rest:
            continue
        above["text"] = " ".join(rest)
        new = {**above, "row": row, "text": " ".join(mine), "position": [left, top, right, bottom]}
        table["cells"].append(new)
        by_place[(row, 0)] = new
        added.append(new["text"])
    return added
