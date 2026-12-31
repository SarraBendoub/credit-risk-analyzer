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
WRAPPED_LABEL_GAP = 9.0  # points between amounts and each half of a label on two lines
MIN_LOST_ROWS = 3  # printed rows of amounts missing from the tables for a page to be rebuilt
MIN_LOST_DIGITS = 5  # shorter numbers are years and notes

STUCK_SIGN = re.compile(r"\d\s+[-−–—]$")
DASH = re.compile(r"^[-−–—]$")
ZERO_OR_RULE = re.compile(r"^(?:0|_{3,})$")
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


def digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def loses_rows(tables: list[dict], characters: list[Box]) -> bool:
    """Whether several printed rows of amounts are in none of the tables. Docling can skip
    the rows whose label is on two lines, the totals above all (Sotipapier)."""
    read = " ".join(digits(cell["text"]) for table in tables for cell in table["cells"])
    lost = 0
    for row in rows_of(characters):
        amounts = [digits(word.text) for word in words_of(row) if is_amount_word(word)]
        amounts = [amount for amount in amounts if len(amount) >= MIN_LOST_DIGITS]
        lost += bool(amounts) and not any(amount in read for amount in amounts)
    return lost >= MIN_LOST_ROWS


def holds_stuck_signs(tables: list[dict]) -> bool:
    """Whether Docling put the minus sign of several amounts at the end of the column before
    ("- 32 857 030 -", then "29 893 471"): the sign of each is then unclear (Servicom)."""
    stuck = sum(bool(STUCK_SIGN.search(cell["text"])) for t in tables for cell in t["cells"])
    return stuck >= MIN_LOST_ROWS


def lines_in(place: list[float], characters: list[Box]) -> list[list[Box]]:
    """The printed lines of a cell, as words."""
    left, top, right, bottom = place
    inside = [
        c
        for c in characters
        if left - 1 <= (c.left + c.right) / 2 <= right + 1 and top - 1 <= c.middle <= bottom + 1
    ]
    return [words_of(line) for line in rows_of(inside)]


def split_merged_rows(table: dict, characters: list[Box]) -> int:
    """Split the rows Docling merged with their amounts ("Total des actifs courants Total des
    actifs", "81 194 997 126 860 050"); return how many were split. Two amounts of one cell
    printed at two heights are always two rows; the other cells of the row, on one line or
    two, go to the row at their height. Nothing is split when a line is at neither height."""

    def is_amount_or_zero(word: Box) -> bool:
        # A zero is too short for is_amount_word; a rule stands for an empty column (STIP).
        return is_amount_word(word) or bool(ZERO_OR_RULE.match(word.text))

    def only_amounts(words: list[Box]) -> bool:
        return all(is_amount_or_zero(word) or DASH.match(word.text) for word in words)

    split = 0
    row = 0
    while row < table["rows"]:
        cells = [c for c in table["cells"] if c["row"] == row and c["text"].strip()]
        lines = [lines_in(c["position"], characters) if c.get("position") else [] for c in cells]
        pairs = [
            found
            for item, found in zip(cells, lines, strict=True)
            if item["column"] > 0
            and len(found) == 2
            and all(only_amounts(words) and any(map(is_amount_or_zero, words)) for words in found)
            and any(is_amount_word(word) for words in found for word in words)
        ]
        heights = [words[0].middle for words in pairs[0]] if pairs else []
        placed = [
            {k: words for words in found for k, y in enumerate(heights) if near(words, y)}
            for found in lines
        ]
        if pairs and all(
            found and len(found) == len(at) for found, at in zip(lines, placed, strict=True)
        ):
            table["cells"] = [c for c in table["cells"] if c["row"] != row]
            for item in table["cells"]:
                item["row"] += item["row"] > row
            for item, at in zip(cells, placed, strict=True):
                for k, words in at.items():
                    new = cell(row + k, item["column"], cell_text(words), words)
                    table["cells"].append({**item, **new})
            table["cells"].sort(key=lambda c: (c["row"], c["column"]))
            table["rows"] += 1
            split += 1
            row += 1
        row += 1
    if split:
        place_by_height(table, characters)
    return split


def place_by_height(table: dict, characters: list[Box]) -> None:
    """Move the cells, or the lines of a cell, printed at the height of the row above or below
    to that row: next to merged rows, Docling also puts a label or a sign on the wrong row
    ("Moins : amortissements" with the net amount, Siphat). The amounts give the height of a
    row; a cell moves only to an empty place, and only when each of its lines has a row."""
    lines = [
        lines_in(c["position"], characters) if c.get("position") else [] for c in table["cells"]
    ]
    found_at: dict[int, list[float]] = {}
    for item, found in zip(table["cells"], lines, strict=True):
        if item["column"] > 0 and len(found) == 1 and any(map(is_amount_word, found[0])):
            found_at.setdefault(item["row"], []).append(found[0][0].middle)
    heights = {
        row: middles[0]
        for row, middles in found_at.items()
        if max(middles) - min(middles) <= LINE_TOLERANCE
    }
    taken = {(c["row"], c["column"]) for c in table["cells"] if c["text"].strip()}
    placed = []
    for item, found in zip(table["cells"], lines, strict=True):
        row, column = item["row"], item["column"]
        rows = [
            next((r for r in (row, row - 1, row + 1) if r in heights and near(w, heights[r])), None)
            for w in found
        ]
        moves = [r for r in rows if r != row]
        if not moves or None in rows or len(set(rows)) < len(rows):
            placed.append(item)
        elif any((r, column) in taken for r in moves):
            placed.append(item)
        else:
            for r, words in zip(rows, found, strict=True):
                placed.append({**item, **cell(r, column, cell_text(words), words)})
                taken.add((r, column))
    table["cells"] = sorted(placed, key=lambda c: (c["row"], c["column"]))


def near(words: list[Box], height: float) -> bool:
    return abs(words[0].middle - height) <= LINE_TOLERANCE


def join_wrapped_labels(rows: list[list[Box]]) -> list[list[Box]]:
    """The rows with each label printed on two lines, its amounts at mid-height, on the row
    of the amounts:

        Total des capitaux propres avant
                                            V.9   59 250 392   68 889 298
        affectation
    """

    def only_words(row: list[Box]) -> bool:
        return not any(is_amount_word(w) or NOTE.match(w.text) or DASH.match(w.text) for w in row)

    joined, index = [], 0
    while index < len(rows):
        three = rows[index : index + 3]
        if len(three) == 3 and only_words(three[0]) and only_words(three[2]):
            above, amounts, below = three
            no_label = not any(only_words([word]) for word in amounts)
            near = (
                amounts[0].middle - above[0].middle <= WRAPPED_LABEL_GAP
                and below[0].middle - amounts[0].middle <= WRAPPED_LABEL_GAP
            )
            if no_label and near and any(map(is_amount_word, amounts)):
                joined.append([*above, *below, *amounts])
                index += 3
                continue
        joined.append(rows[index])
        index += 1
    return joined


def table_from_characters(characters: list[Box]) -> dict | None:
    """A table in Docling's format, or None when no amount column is found."""
    rows = join_wrapped_labels([words_of(row) for row in rows_of(characters)])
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
