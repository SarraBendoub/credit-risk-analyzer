"""Find where the amounts of an answer are printed on a notes page.

The analyst must see at a glance whether the agent took the right row and the right column.
Each place is the part of the page to show: the table that holds the amounts, its column
titles, and the boxes of the amounts. In a page without a saved table (a small table of a
digital PDF), the positions of the characters give the printed lines around the amount.

Positions are in PDF points from the top left of the page as displayed. A scanned page that
leans is shown level, or the label printed beside an amount looks like the one of another
row: the place gives the angle to turn the page by, and its positions are on the turned page.
"""

import math
import re
import tempfile
from dataclasses import dataclass, replace
from itertools import takewhile
from pathlib import Path
from statistics import median

from credit_risk.pipeline.digital import save_upright
from credit_risk.pipeline.straighten import MIN_LEAN, on_the_leaning_page
from credit_risk.pipeline.word_tables import Box, digits, page_characters, rows_of, words_of

Area = tuple[float, float, float, float]  # left, top, right, bottom

DATE = re.compile(r"\b\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}\b")
NUMBER = re.compile(r"\d{1,3}(?:[ .\u202f\xa0]\d{3})+(?:[.,]\d+)?(?!\d)|\d+(?:[.,]\d+)?")
SHORT = 5  # digits: a shorter number without a separator is a year, a page or a note number
LINES_ABOVE, LINES_BELOW = 12, 2  # printed lines shown around an amount without a table
ROWS_AROUND = 3  # rows of a table shown before and after the amounts
MIN_PAIRS = 5  # amounts side by side needed to tell how a page leans
LINE_BREAK = 30.0  # points between two lines: farther apart, they are not the same table


@dataclass(frozen=True)
class Place:
    area: Area  # the table, or the printed lines
    titles: float  # where the titles of its columns end
    rows: tuple[float, float]  # top and bottom of the rows around the amounts
    amounts: list[Area]
    lean: float = 0.0  # degrees to turn the page by, counter-clockwise, to see it level


def displayed_characters(pdf_path: str, number: int) -> list[Box]:
    """The characters of a page with their boxes as displayed, for a page stored turned too."""
    with tempfile.TemporaryDirectory() as folder:
        copy = str(Path(folder) / "page.pdf")
        save_upright(pdf_path, [number], copy)
        return page_characters(copy, 1)


def forms(text: str) -> set[str]:
    """The digits of an amount, with and without its decimals: an answer may round them."""
    text = text.strip(" ()<>-\u2010\u2011\u2012\u2013\u2212%")
    if not re.fullmatch(r"[\d .,\u202f\xa0]+", text):
        return set()
    whole = re.fullmatch(r"(.*\d)[.,]\d+", text)
    found = {digits(text)}
    if whole and len(digits(whole[1])) >= SHORT:
        found.add(digits(whole[1]))
    return found


def amounts_of(answer: str) -> set[str]:
    """The amounts an answer gives, as digits; dates, years and page numbers are left out."""
    found = set()
    for number in NUMBER.findall(DATE.sub(" ", answer)):
        size = len(digits(number))
        if size >= SHORT or (size >= 3 and re.search(r"\D", number)):
            found |= forms(number)
    return found


def around(boxes: list[Area]) -> Area:
    left, top, right, bottom = zip(*boxes, strict=True)
    return min(left), min(top), max(right), max(bottom)


def in_table(table: dict, asked: set[str]) -> tuple[Place, set[str]] | None:
    cells = [cell for cell in table["cells"] if cell.get("position")]
    found = {id(cell): forms(cell["text"]) & asked for cell in cells}
    amounts = [cell for cell in cells if found[id(cell)]]
    if not amounts:
        return None
    # The first row of amounts: a title can hold a date, never a full amount.
    numbers = [c for c in cells if c["column"] > 0 and len(digits(c["text"])) >= SHORT]
    rows = [c["row"] for c in numbers if forms(c["text"])] or [amounts[0]["row"]]
    titles = [cell["position"][3] for cell in cells if cell["row"] < min(rows)]
    area = around([tuple(cell["position"]) for cell in cells])
    first = min(cell["row"] for cell in amounts) - ROWS_AROUND
    last = max(cell["row"] for cell in amounts) + ROWS_AROUND
    near = around([tuple(cell["position"]) for cell in cells if first <= cell["row"] <= last])
    marks = [tuple(cell["position"]) for cell in amounts]
    place = Place(area, max(titles, default=area[1]), (near[1], near[3]), marks)
    return place, set().union(*found.values())


def in_lines(characters: list[Box], asked: set[str]) -> tuple[Place, set[str]] | None:
    lines = [words_of(row) for row in rows_of([c for c in characters if c.text.strip()])]
    best: tuple[Place, set[str]] | None = None
    for index, line in enumerate(lines):
        amounts = [(word, forms(word.text) & asked) for word in line]
        amounts = [(word, found) for word, found in amounts if found]
        if not amounts:
            continue
        said = set().union(*(found for _, found in amounts))
        if best and len(said) <= len(best[1]):
            continue
        above = lines[max(0, index - LINES_ABOVE) : index + 1][::-1]
        near = takewhile(
            lambda pair: pair[0][0].top - pair[1][0].bottom < LINE_BREAK,
            zip(above, above[1:], strict=False),
        )
        shown = [line, *(upper for _, upper in near), *lines[index + 1 : index + 1 + LINES_BELOW]]
        boxes = [(w.left, w.top, w.right, w.bottom) for words in shown for w in words]
        marks = [(w.left, w.top, w.right, w.bottom) for w, _ in amounts]
        area = around(boxes)
        best = Place(area, area[1], (area[1], area[3]), marks), said
    return best


def lean_of_tables(tables: list[dict]) -> float:
    """How much a page leans: the slope between the amounts printed side by side in a row."""
    slopes = []
    for table in tables:
        rows: dict[int, list[list[float]]] = {}
        for cell in sorted(table["cells"], key=lambda cell: cell["column"]):
            if cell["column"] > 0 and cell.get("position") and forms(cell["text"]):
                rows.setdefault(cell["row"], []).append(cell["position"])
        for boxes in rows.values():
            for one, two in zip(boxes, boxes[1:], strict=False):
                across, down = two[0] + two[2] - one[0] - one[2], two[1] + two[3] - one[1] - one[3]
                if across > 0:
                    slopes.append(math.degrees(math.atan2(down, across)))
    lean = median(slopes) if len(slopes) >= MIN_PAIRS else 0.0
    return lean if abs(lean) >= MIN_LEAN else 0.0


def level(table: dict, lean: float, size: tuple[float, float]) -> dict:
    """The table with its positions on the page once turned level."""
    cells = [
        {**cell, "position": on_the_leaning_page(cell["position"], -lean, size)}
        if cell.get("position")
        else cell
        for cell in table["cells"]
    ]
    return {**table, "cells": cells}


def place_of(
    answer: str,
    tables: list[dict],
    characters: list[Box],
    scan_size: tuple[float, float] | None = None,
) -> Place | None:
    """The table, else the printed lines, with the most amounts of the answer. `scan_size`:
    the width and height of a scanned page, which can lean."""
    asked = amounts_of(answer)
    if not asked:
        return None
    lean = lean_of_tables(tables) if scan_size else 0.0
    if lean:
        tables = [level(table, lean, scan_size) for table in tables]
    found = [place for table in tables if (place := in_table(table, asked))]
    if not found and (lines := in_lines(characters, asked)):
        found = [lines]
    return replace(max(found, key=lambda place: len(place[1]))[0], lean=lean) if found else None
