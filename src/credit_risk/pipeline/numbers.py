"""Read amounts written the French way, as printed in Tunisian financial statements.

Formats found in the documents (docs/data-audit.md):

    6 086 550        spaces between thousands
    5 577 515,245    decimal comma (the dinar has 3 decimals, the millimes)
    90 176.200       decimal point
    12.130.800,000   points between thousands and a decimal comma, in the same table
    (4 020 398)      negative in parentheses
    <1 470 834>      negative in angle brackets
    -13, - 937 119   negative with a minus sign, sometimes followed by a space
    -                zero

A separator that appears once is the decimal separator: in every document seen, a single
point or comma followed by 3 digits is millimes, never thousands. Thousands are separated
by spaces, or by repeated points or commas.

The parser reads one cell. Deciding whether a cell is an amount or a note number ("3.1")
is the job of the code that knows which column the cell is in.
"""

import re
from decimal import Decimal

SPACES = re.compile(r"\s+")  # \s also matches non-breaking and narrow spaces
MINUS_SIGNS = "-−–—"  # hyphen, minus sign, en dash, em dash
# Digits in groups separated by spaces, points or commas; no space next to a point or comma.
AMOUNT_SHAPE = re.compile(r"\d+( \d+)*([.,]\d+)*")
# No company figure reaches ten thousand billion dinars: a number this large is two amounts that
# ended up in one cell, with well-formed groups ("149 458 965 138 358 240", Air Liquide scan;
# "21 718 975 561 292", One Tech).
TOO_LARGE = Decimal(10) ** 13


class AmountError(ValueError):
    """The text is not an amount."""

    def __init__(self, text: str, reason: str) -> None:
        super().__init__(f"Not an amount: {text!r} ({reason})")
        self.text = text


def parse_amount(text: str) -> Decimal:
    """The value of an amount written in a table cell. Raises AmountError otherwise."""
    body = text.strip()
    if not body:
        raise AmountError(text, "empty")

    negative = False
    if body[0] + body[-1] in ("()", "<>"):
        body, negative = body[1:-1].strip(), True
    if body and body[0] in MINUS_SIGNS:
        if negative:
            raise AmountError(text, "two negative signs")
        body, negative = body[1:].strip(), True
    if not body:
        if negative and text.strip() in MINUS_SIGNS:
            return Decimal(0)  # a dash alone means zero
        raise AmountError(text, "no digits")

    body = SPACES.sub(" ", body)
    if not AMOUNT_SHAPE.fullmatch(body):
        raise AmountError(text, "unexpected characters")
    integer_part = re.split(r"[.,]", body)[0] if " " in body else ""
    if integer_part:  # "1 177 318 8 860" is two amounts in one cell, not one
        check_thousands(integer_part, " ", text)
    compact = body.replace(" ", "")

    value = Decimal(standard_form(compact, text))
    if value >= TOO_LARGE:
        raise AmountError(text, "too large, probably two amounts")
    return -value if negative else value


def standard_form(compact: str, text: str) -> str:
    """Digits with only "." as decimal separator: "12.130.800,000" -> "12130800.000"."""
    points, commas = compact.count("."), compact.count(",")
    if points and commas:
        decimal = "," if compact.rfind(",") > compact.rfind(".") else "."
        thousands = "." if decimal == "," else ","
        if compact.count(decimal) > 1:
            raise AmountError(text, "two decimal separators")
        check_thousands(compact.split(decimal)[0], thousands, text)
        return compact.replace(thousands, "").replace(decimal, ".")
    separator = "." if points else "," if commas else ""
    if not separator:
        return compact
    if compact.count(separator) == 1:
        return compact.replace(separator, ".")
    check_thousands(compact, separator, text)
    return compact.replace(separator, "")


def check_thousands(integer_part: str, separator: str, text: str) -> None:
    """Groups after the first have 3 digits, the first 1 to 3: "12.130.800", not "12.13.800"."""
    groups = integer_part.split(separator)
    if len(groups[0]) > 3 or any(len(group) != 3 for group in groups[1:]):
        raise AmountError(text, "thousands groups are not 3 digits")
