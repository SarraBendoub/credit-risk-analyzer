"""Write the names of the columns in the rows of the wide tables of digital PDFs.

The text of a digital page holds a table as lines of numbers, without columns:

    BH 50 427 229 46 654 353 3 772 876 -3 794 272 - 3 794 272 -3 470 560 46 956 669 ...

The pipeline keeps the wide tables of the notes as Docling read them (step read_note_tables).
Here each printed line that holds a whole row of such a table is replaced by the row in
words, as columns.py does for scans:

    BH : Solde - Total 50 427 229 [2022] ; ... Solde - Echéances à -1 an 4 096 588 [2023]

A line that matches no row of a table stays as printed, so no amount is ever lost.
"""

import re

from credit_risk.agent.columns import named_rows
from credit_risk.agent.dated import HEADER_DATE, ONE_AMOUNT

LETTERS = re.compile(r"[^\W\d_]{2,}")
AMOUNT_SIGNS = re.compile(r"[\d\s.,()<>%\-\u2010-\u2013\u2212]+")
DECIMALS = re.compile(
    r"[-\u2010-\u2013\u2212]?\d{1,3}(?:[ .]\d{3})*[.,]\d{1,3}"
)  # "0.000", "33.593,800"
DASH = re.compile(r"[-\u2010-\u2013\u2212]")  # an empty cell
MIN_DIGITS = 6  # of a row, for the end of a printed line to identify it


def squashed(text: str) -> str:
    return re.sub(r"\s+", "", text)


def is_number(text: str) -> bool:
    return bool(re.search(r"\d", text) and AMOUNT_SIGNS.fullmatch(text))


def is_one_number(text: str) -> bool:
    """False for the amounts of several printed rows that Docling put in one cell."""
    bare = re.sub(r"[<(]\s*([^<>()]*?)\s*[)>]|%", r"\1", text).strip()
    return bool(ONE_AMOUNT.fullmatch(bare) or DECIMALS.fullmatch(bare))


def grids(raw: dict) -> tuple[list[list[str]], list[list[str]]]:
    """The cells of a table; and the same with a title written on each column it covers."""
    grid = [[""] * raw["columns"] for _ in range(raw["rows"])]
    spread = [[""] * raw["columns"] for _ in range(raw["rows"])]
    for cell in raw["cells"]:
        row, column, text = cell["row"], cell["column"], re.sub(r"\s+", " ", cell["text"]).strip()
        grid[row][column] = text
        for covered in range(column, min(column + cell.get("column_span", 1), raw["columns"])):
            spread[row][covered] = text
    return grid, spread


def first_row(grid: list[list[str]]) -> int:
    """The first row of amounts, after the titles of the columns."""
    for index, row in enumerate(grid):
        if any(is_number(cell) and not HEADER_DATE.fullmatch(cell) for cell in row[1:]):
            return index
    return len(grid)


def rows_of_table(raw: dict) -> dict[str, str]:
    """Each row in words, by the text of its cells after the label; empty when the columns
    cannot be told apart."""
    grid, spread = grids(raw)
    start = first_row(grid)
    # A title across the whole table ("Immobilisations corporelles") names no column.
    titles = [row for row, cells in zip(spread, grid, strict=True) if sum(map(bool, cells)) > 1]
    titles = titles[: sum(sum(map(bool, cells)) > 1 for cells in grid[:start])]
    body = grid[start:]
    if not titles or not body:
        return {}
    header = [
        " - ".join(dict.fromkeys(row[column] for row in titles if row[column]))
        for column in range(raw["columns"])
    ]
    wordy = [
        column
        for column in range(raw["columns"])
        if sum(bool(LETTERS.search(row[column])) for row in body)
        > sum(bool(row[column]) for row in body) / 2
    ]
    if not wordy:
        return {}
    label = wordy[0]
    shown = [["" if DASH.fullmatch(cell) else cell for cell in row] for row in body]
    named = named_rows(header[label:], [row[label:] for row in shown])
    if named is None and len(wordy) > 1:
        # Two or three tables side by side: "Produits 2024 2023 | Charges 2024 2023".
        parts = [
            named_rows(header[first:last], [row[first:last] for row in shown])
            for first, last in zip(wordy, [*wordy[1:], raw["columns"]], strict=True)
        ]
        if None not in parts:
            named = ["\n".join(filter(None, lines)) for lines in zip(*parts, strict=True)]
    if named is None:
        return {}
    found: dict[str, str] = {}
    for row, line in zip(body, named, strict=True):
        cells = [cell for cell in row[label + 1 :] if cell]
        if any(is_number(cell) and not is_one_number(cell) for cell in cells):
            continue
        key = squashed("".join(cells))
        if line and len(re.sub(r"\D", "", key)) >= MIN_DIGITS:
            found[key] = "" if key in found else line  # two rows with the same amounts
    return {key: line for key, line in found.items() if line}


def with_tables(text: str, tables: list[dict]) -> str:
    """The text with the printed rows of these tables written in words. A line that
    fits two different rows stays as printed."""
    rows = [row for raw in tables for row in rows_of_table(raw).items()]
    if not rows:
        return text
    lines = []
    for line in text.split("\n"):
        printed = squashed(line)
        matches = {words for key, words in rows if printed.endswith(key)}
        lines.append(matches.pop() if len(matches) == 1 else line)
    return "\n".join(lines)
