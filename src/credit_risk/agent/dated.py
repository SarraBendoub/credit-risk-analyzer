"""Write the year beside each amount of the tables in the notes.

The text of a table gives its dates once, above the columns:

    Désignation Déc. 2023 Déc. 2022
    Emprunt - AB 21 825 890 24 522 951

A small LLM then gives the balance of the wrong year. Here the code writes the year in each
row ("Emprunt - AB : 21 825 890 [2023] ; 24 522 951 [2022]"), and `years_of` lets the checks
refuse an amount given for another year. Only the rows with exactly one amount per date of
the header are changed: for any other table (movements, several levels of columns) the code
cannot tell, and leaves the text as printed.
"""

import re

MONTH = (
    r"(?:janv(?:ier)?|févr?(?:ier)?|mars|avr(?:il)?|mai|juin|juil(?:let)?|août|sept?(?:embre)?|"
    r"oct(?:obre)?|nov(?:embre)?|déc(?:embre)?)"
)
YEAR = r"(?:19|20)\d{2}"
HEADER_DATE = re.compile(
    rf"\d{{1,2}}[/.\-]\d{{1,2}}[/.\-](?P<a>{YEAR})|(?:\d{{1,2}}[\s\-]+)?{MONTH}\.?[\s\-]+"
    rf"(?P<b>{YEAR}|\d{{2}})\b|\b(?P<c>{YEAR})\b",
    re.IGNORECASE,
)
# An amount of a row: "21 825 890", "-6 719 746", "(33 218)", "1.351.492", "0,59", or a dash.
# Twelve digits are two amounts side by side, not one: "833 292 839 055".
DIGITS = (
    r"(?:[1-9]\d{0,2}(?:[ .\u202f\xa0]\d{3}){1,2}|[1-9](?:[ .\u202f\xa0]\d{3}){3}|\d+)(?:,\d+)?"
)
AMOUNT = rf"(?:\([-−–]?\s?{DIGITS}\)|[-−–]?{DIGITS}|[-−–])"
GROUPED = re.compile(r"\d[ .\u202f\xa0]\d{3}(?!\d)")
ONE_AMOUNT = re.compile(AMOUNT)
WORDS = re.compile(r"[a-zà-ÿ]{3,}", re.IGNORECASE)
NOT_A_DATE = re.compile(
    r"\b(?:var(?:iations?)?|écarts?|évolution|mouvements?|additions?|acquisitions?|cessions?|"
    r"dotations?|reprises?|taux)\b|%",
    re.IGNORECASE,
)
MAX_HEADER = 90  # characters: a longer line with two dates is a sentence, not a header


def header_years(line: str) -> list[str]:
    """The years of a line of column headers, none for a sentence or a row of amounts."""
    if len(line) > MAX_HEADER:
        return []
    rest = HEADER_DATE.sub(" ", line)
    if re.search(r"\d", rest) or len(WORDS.findall(rest)) > 6:
        return []
    years = [m["a"] or m["b"] or m["c"] for m in HEADER_DATE.finditer(line)]
    return [year if len(year) == 4 else f"20{year}" for year in years]


def cuts(words: list[str], count: int) -> list[list[str]]:
    """Every way to read the words as exactly `count` amounts."""
    if count == 0:
        return [[]] if not words else []
    found = []
    for size in range(1, len(words) - count + 2):
        first = " ".join(words[:size])
        if ONE_AMOUNT.fullmatch(first):
            found += [[first, *rest] for rest in cuts(words[size:], count - 1)]
    return found


def split_row(line: str, count: int) -> tuple[str, list[str]] | None:
    """The label and the amounts of a row that ends with exactly `count` amounts. None when
    its digits can be read in several ways: "260 726 672 813" is two amounts cut anywhere,
    and "-37 500" is one amount or two."""
    match = re.fullmatch(r"(?P<label>.*[^\s\d.,(\-−–])\s+(?P<amounts>[\d\s.,()\-−–]+)", line)
    if match is None:
        return None
    if GROUPED.search(match["label"]):
        return None  # more amounts in the row than the header has dates
    words = match["amounts"].split()
    exact = cuts(words, count)
    fewer = any(cuts(words, n) for n in range(1, count))
    return (match["label"].strip(), exact[0]) if len(exact) == 1 and not fewer else None


def with_years(text: str) -> str:
    """The text with the year of each amount, in the rows where the code can tell it."""
    lines, years, heading = [], [], []
    changes = False  # the header has a column that is not a date
    for line in text.split("\n"):
        found = header_years(line)
        if found:
            # "Solde au 31/12/2022" then "Solde au 31/12/2021": one header on several lines.
            changes = bool(NOT_A_DATE.search(line)) or (changes and bool(heading))
            heading += found
            lines.append(line)
            continue
        if heading and not re.search(r"\d", line):
            changes = changes or bool(NOT_A_DATE.search(line))
            lines.append(line)  # another line of the header, or a title in the table
            continue
        if heading:
            years, heading = [] if changes else heading, []
        row = None
        if len(years) > 1 and len(set(years)) == len(years):
            row = split_row(line, len(years))
        if row:
            label, amounts = row
            dated = " ; ".join(f"{a} [{y}]" for a, y in zip(amounts, years, strict=True))
            lines.append(f"{label} : {dated}")
        else:
            lines.append(line)
    return "\n".join(lines)


DATED = re.compile(rf"({AMOUNT}) \[({YEAR})\]")


def years_of(texts: list[str]) -> list[tuple[str, str]]:
    """The (amount as printed, year) pairs written by `with_years`."""
    return [pair for text in texts for pair in DATED.findall(text)]
