"""Write the name of its column beside each amount of the tables read on scanned pages.

A long table is cut into several passages, and only the first one keeps the names of the
columns. The LLM then reads "| Emballages | 48 672 008 | 2 943 697 | 53 149 583 |" and cannot
tell the acquisitions from the balances. Here the code finds the header the row belongs to
and writes the row in words, the year in the form the checks of the answer read (dated.py):

    Emballages : Valeurs brutes 48 672 008 [2023] ; Acquisitions 2 943 697 ; ...

A table whose columns cannot be told apart is left as printed.
"""

import re
from collections.abc import Iterable

from credit_risk.agent.dated import HEADER_DATE

SEPARATOR = re.compile(r"\|[-:| ]+")
SPLIT_YEAR = re.compile(r"\b(20)?(2 0\d\d)\b")  # "2 024", as the OCR reads "2024"
# What is left of "Solde au 31/12/2023" once its date is written beside the amounts.
DATE_WORDS = re.compile(r"\b(?:au|le|en|du)\s*(?=$|-)", re.IGNORECASE)
NUMBER = re.compile(r"[(<\-\u2010-\u2013\u2212%]?\s?\d[\d .,\u202f\xa0]*[)>%]?")
NEGATIVE = re.compile(r"<\s*(\d[\d .,]*?)\s*>")
NO_NAME = "(ligne sans nom)"


def cells_of(line: str) -> list[str]:
    inner = line.strip().removeprefix("|").removesuffix("|")
    return [re.sub(r"\s+", " ", cell).strip() for cell in inner.split("|")]


def is_separator(line: str) -> bool:
    return bool(SEPARATOR.fullmatch(line.strip()))


def last_header(texts: Iterable[str], count: int) -> list[str] | None:
    """The header of the last table of these passages, when it has `count` columns."""
    header = None
    for text in texts:
        lines = text.split("\n")
        for line, following in zip(lines, [*lines[1:], ""], strict=True):
            if line.lstrip().startswith("|") and is_separator(following):
                header = cells_of(line)
            elif not line.lstrip().startswith("|"):
                header = None  # the table ended: its header is not the one of the next rows
    return header if header and len(header) == count else None


def with_header(text: str, before: Iterable[str]) -> str:
    """The passage with the header of its first table, when the cut left it in one of the
    passages `before` it, given in their order."""
    lines = text.split("\n")
    first = lines[0].lstrip()
    if not first.startswith("|") or (len(lines) > 1 and is_separator(lines[1])):
        return text
    header = last_header(before, len(cells_of(first)))
    if header is None:
        return text
    return "\n".join([f"| {' | '.join(header)} |", "|" + "---|" * len(header), *lines])


def column_of(title: str) -> tuple[str, str | None] | None:
    """The name and the year of a column; None when it holds two years."""
    title = SPLIT_YEAR.sub(lambda m: m[2].replace(" ", ""), title)
    years = {m["a"] or m["b"] or m["c"] for m in HEADER_DATE.finditer(title)}
    years = {year if len(year) == 4 else f"20{year}" for year in years}
    if len(years) > 1:
        return None
    name = DATE_WORDS.sub("", HEADER_DATE.sub("", title))
    if years:
        name = re.sub(r"^\s*(?:au|an)\b", "", name, flags=re.IGNORECASE)  # "An 31/12 Valeur"
    name = re.sub(r"\s+", " ", name).strip(" -:")
    return name, next(iter(years), None)


def named_rows(header: list[str], rows: list[list[str]]) -> list[str] | None:
    """Each row with the name and year of the column of each cell ("" for an empty row);
    None when the columns cannot be told apart, or when the table has no numbers."""
    used = [i for i in range(1, len(header)) if any(row[i] for row in rows)]
    columns = {i: column_of(header[i]) for i in used}
    if not used or None in columns.values() or ("", None) in columns.values():
        return None
    names = list(columns.values())
    for i in used:
        if names.count(columns[i]) > 1:  # opening and closing balance of the same year
            columns[i] = (header[i], columns[i][1])
    if len(set(columns.values())) < len(used):
        return None
    if not any(NUMBER.fullmatch(row[i]) for row in rows for i in used):
        return None
    named = len({name for name, _ in columns.values()}) > 1
    lines = []
    for row in rows:
        parts = []
        for i in used:
            if row[i]:
                name, year = columns[i]
                shown = f"{name} " if name and named else ""
                parts.append(
                    f"{shown}{NEGATIVE.sub(r'(\1)', row[i])}{f' [{year}]' if year else ''}"
                )
        if parts:
            lines.append(f"{row[0] or NO_NAME} : {' ; '.join(parts)}")
        else:
            lines.append(row[0])
    return lines


def with_columns_named(text: str) -> str:
    """The text with the rows of its tables written in words."""
    lines, written, at = text.split("\n"), [], 0
    while at < len(lines):
        end = at
        while end < len(lines) and lines[end].lstrip().startswith("|"):
            end += 1
        if end == at:
            written.append(lines[at])
            at += 1
            continue
        table = lines[at:end]
        rows = [cells_of(line) for line in table[2:]]
        header = cells_of(table[0])
        if len(table) > 2 and is_separator(table[1]) and all(len(r) == len(header) for r in rows):
            table = [row for row in named_rows(header, rows) or [] if row] or table
        written += table
        at = end
    return "\n".join(written)
