"""Finding the dashes of a scanned table on the page image."""

import numpy as np

from credit_risk.pipeline.printed_dashes import POINT, add_dashes

HEIGHT = 9.0  # of the amounts, in points


def page() -> np.ndarray:
    return np.full((round(300 * POINT), round(500 * POINT)), 235, dtype=np.uint8)


def ink(image: np.ndarray, left: float, top: float, right: float, bottom: float) -> None:
    left, top, right, bottom = (round(side * POINT) for side in (left, top, right, bottom))
    image[top:bottom, left:right] = 20


def dash(image: np.ndarray, left: float, row: int) -> None:
    middle = 100 + 20 * row + HEIGHT / 2
    ink(image, left, middle - 0.5, left + 3, middle + 0.5)


def cell(row: int, column: int, text: str, left: float, right: float) -> dict:
    top = 100.0 + 20 * row
    return {
        "row": row,
        "column": column,
        "text": text,
        "position": [left, top, right, top + HEIGHT],
    }


def table() -> dict:
    return {
        "rows": 3,
        "columns": 4,
        "cells": [
            cell(0, 0, "Résultat net", 50, 120),
            cell(0, 1, "12", 200, 210),
            cell(0, 2, "3 063 371", 300, 340),
            cell(0, 3, "3 299 345", 420, 460),
            cell(1, 0, "Revenus", 50, 100),
            cell(1, 2, "293 152", 308, 340),
            cell(1, 3, "(288 366)", 424, 462),
            cell(2, 0, "Stocks", 50, 90),
        ],
    }


def texts(read: dict) -> dict[tuple[int, int], str]:
    return {(c["row"], c["column"]): c["text"] for c in read["cells"] if c["column"] > 1}


def test_a_dash_far_from_its_amount_is_its_sign():
    image, read = page(), table()
    dash(image, 270, 0)
    dash(image, 390, 0)
    assert add_dashes(read, image) == 2
    assert texts(read)[0, 2] == "- 3 063 371"
    assert texts(read)[0, 3] == "- 3 299 345"
    assert texts(read)[1, 2] == "293 152"
    assert read["cells"][2]["position"][0] == 270.0  # the sign is in the box of the amount


def test_a_dash_alone_in_an_empty_cell_is_zero():
    image, read = page(), table()
    dash(image, 335, 2)
    assert add_dashes(read, image) == 1
    assert texts(read)[2, 2] == "-"
    assert (2, 3) not in texts(read)


def test_what_is_not_a_sign_is_left_alone():
    image, read = page(), table()
    before = texts(read)
    ink(image, 40, 96, 470, 97)  # the rule above the row
    ink(image, 268, 101, 271, 108)  # a letter or a vertical stroke
    dash(image, 30, 0)  # before the label
    dash(image, 204, 0)  # inside the note
    dash(image, 390, 1)  # beside an amount already between brackets
    ink(image, 270, 124, 273, 125)  # two strokes in a row: not clear which one is the sign
    ink(image, 285, 124, 288, 125)
    assert add_dashes(read, image) == 0
    assert texts(read) == before


def test_a_page_without_amounts_is_left_alone():
    read = {"rows": 1, "columns": 2, "cells": [cell(0, 0, "Notes", 50, 90)]}
    assert add_dashes(read, page()) == 0
