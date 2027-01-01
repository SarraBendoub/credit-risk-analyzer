"""Turn the rows of statement tables into values: a field, a column (date and type), a number.

The row label is matched to a field of the statement type with its wordings (label and
synonyms), after normalization. The amounts are read by the French amount parser and
attached to the columns found by metadata detection. Nothing is dropped silently: every
row that gives no value is kept with the reason, for the analyst and for the LLM step.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from credit_risk.pipeline.metadata import VARIATION, Column
from credit_risk.pipeline.numbers import AmountError, parse_amount
from credit_risk.statement_types import StatementType, normalize_label

# Reasons a row gives no value.
UNKNOWN_LABEL = "unknown label"
AMBIGUOUS_LABEL = "label in several sections"
NO_LABEL = "no label"
UNREADABLE_AMOUNT = "amount not readable"
DUPLICATE = "field already found with another value"
NO_COLUMNS = "amount columns not found"

NOTE_HEADER = re.compile(r"^notes?$")
# Note references: "3.1", "II.1", "AC01", "A - 4", "(B.1)", "II-1-2", "6 & 11", "1-1 & 1-2". A small
# whole number ("1", "12") is also a note when it sits in the note column.
NOTE_REFERENCE = re.compile(
    r"^\(?([a-z]{0,4}( ?[.\-] ?)?\d{1,3}([.\-]\d{1,3})*"
    r"|\d{1,3}([.\-]\d{1,3})? ?(&|et|,) ?\d{1,3}([.\-]\d{1,3})?)\s?\)?$"
)
# "Liquidités et équivalents de liquidités 11", "provisions 211 22": OCR stuck notes to the label.
STUCK_NOTE = re.compile(r"(?:\s+\d{1,3})+$")
MIN_AMOUNT_SHARE = 0.5  # share of a column's filled cells that must be amounts


@dataclass(frozen=True)
class Value:
    field: str
    column: Column
    value: Decimal
    raw_text: str
    page: int
    label: str
    position: list[float] | None = None


@dataclass(frozen=True)
class UnmatchedRow:
    page: int
    label: str
    amounts: list[str]
    reason: str
    section: str | None = None  # the section the row sits in, when known
    # Where each amount is on the page, kept for the values the LLM step may confirm.
    positions: tuple[list[float] | None, ...] = ()

    def as_json(self) -> dict:
        row = {"label": self.label, "amounts": self.amounts, "reason": self.reason}
        if self.section:
            row["section"] = self.section
        return row


@dataclass(frozen=True)
class MappedRow:
    """The start of a group of rows, where its results begin in the mapping lists: they
    are taken back when the group turns out to be gross amounts."""

    field: str | None
    label: str
    values_from: int
    unmatched_from: int


@dataclass
class Mapping:
    values: list[Value] = field(default_factory=list)
    unmatched: list[UnmatchedRow] = field(default_factory=list)


@dataclass(frozen=True)
class Cell:
    text: str
    position: list[float] | None


def table_rows(table: dict) -> list[list[Cell]]:
    """The cells of a Docling table as rows; a cell spanning columns sits in its first one."""
    rows = [[Cell("", None) for _ in range(table["columns"])] for _ in range(table["rows"])]
    for cell in table["cells"]:
        rows[cell["row"]][cell["column"]] = Cell(cell["text"].strip(), cell.get("position"))
    return rows


def is_amount(text: str) -> bool:
    try:
        parse_amount(text)
    except AmountError:
        return False
    return True


def is_note(text: str) -> bool:
    """A note number, or several read in one cell: "F-14 F-15" (MPBS)."""
    key = normalize_label(text)
    parts = key.split()
    return bool(NOTE_REFERENCE.match(key)) or (
        len(parts) > 1 and all(map(NOTE_REFERENCE.match, parts))
    )


def note_shaped(text: str) -> bool:
    """A note number for sure: letters ("II.1", "AC01") or decimals that are not millimes
    ("3.1", "2.1.2"). A whole number such as "12" could be a small amount, so it is not."""
    key = normalize_label(text)
    return bool(NOTE_REFERENCE.match(key)) and bool(
        re.search(r"[a-z]", key) or re.search(r"[.\-]\d{1,2}(?!\d)", key)
    )


def amount_columns(rows: list[list[Cell]]) -> list[int]:
    """The table columns that hold amounts: mostly amounts, and not the note column.

    The note column is the one headed "Notes", or one where at least half the cells are
    note numbers. When more columns remain than the page has, the extra ones on the left
    are dropped by the caller.
    """
    found = []
    for index in range(1, len(rows[0]) if rows else 0):
        texts = [row[index].text for row in rows if row[index].text]
        if not texts or any(NOTE_HEADER.match(normalize_label(text)) for text in texts[:3]):
            continue
        if sum(map(note_shaped, texts)) >= len(texts) / 2:
            continue
        amounts = [text for text in texts if is_amount(text)]
        if len(amounts) >= MIN_AMOUNT_SHARE * len(texts):
            found.append(index)
    return found


def holds_large_amounts(rows: list[list[Cell]], index: int) -> bool:
    """Whether a column holds money for sure: at least 3 amounts of 1,000 or more, which
    note numbers never are."""
    texts = [row[index].text for row in rows if is_amount(row[index].text)]
    return sum(abs(parse_amount(text)) >= 1000 for text in texts) >= 3


LONE_DASH = re.compile(r"^[-−–—]$")
# "3 063 371 -": a dash stuck after an amount belongs to the next column, as its sign or
# as its zero; the next amount of the row is then unclear.
STUCK_DASH = re.compile(r"\d\s+[-−–—]$")
DASHES = re.compile(r"^[-−–—](\s+[-−–—])*$")  # "- -": two merged rows of signs


def sign_columns(rows: list[list[Cell]], value_columns: list[int]) -> dict[int, int]:
    """Columns that hold only the minus signs of the amount column on their right.

    Apart from the dashes, such a column only holds its header ("décembre").

    Some statements print the sign apart from the amount: "-   3 063 371". A column of
    lone dashes reads as amounts (a lone dash is zero), so it is told apart here:
    {amount column: its sign column}. In other statements a lone dash sits among the
    amounts of its column and means zero; such a column is not a sign column.
    """
    signs = {}
    for index in value_columns:
        texts = [row[index].text for row in rows if row[index].text]
        dashes = [text for text in texts if DASHES.match(text)]
        others = [text for text in texts if not DASHES.match(text)]
        if index + 1 in value_columns and dashes and all(map(is_header_text, others)):
            signs[index + 1] = index
    return signs


def join_signs(table: dict, columns: list[Column]) -> dict:
    """The table with the signs printed in a column of their own written with their amount:
    "- | 3 063 371" becomes "- 3 063 371". The same table when it has no such column, or when
    a sign is unclear."""
    rows = table_rows(table)
    value_columns = amount_columns(rows)
    signs = sign_columns(rows, value_columns) if len(value_columns) > len(columns) else {}
    if not signs or len(value_columns) - len(signs) < len(columns):
        return table
    cells = {(cell["row"], cell["column"]): dict(cell) for cell in table["cells"]}
    for amount_column, sign_column in signs.items():
        for index, row in enumerate(rows):
            sign, amount = row[sign_column].text, row[amount_column].text
            if not sign:
                continue
            header = not DASHES.match(sign)
            text = f"{sign} {amount}".strip() if header else signed_text(amount, sign)
            if text is None or not (header or is_amount(text)):
                return table
            moved = cells.pop((index, sign_column))
            target = cells.get((index, amount_column), moved)
            cells[index, amount_column] = {**target, "column": amount_column, "text": text}
    removed = set(signs.values())
    return {
        **table,
        "columns": table["columns"] - len(removed),
        "cells": [
            {**cell, "column": column - sum(sign < column for sign in removed)}
            for (_, column), cell in sorted(cells.items())
            if column not in removed
        ],
    }


def look_alike(key: str) -> str:
    """The label without what is easily misread or misprinted: i, l and 1, apostrophes
    ("lexercice") and the s of a plural ("activités ordinaire")."""
    words = re.sub(r"[i1|]", "l", key.replace("'", "")).split()
    return " ".join(word.removesuffix("s") if len(word) > 3 else word for word in words)


class FieldFinder:
    """Finds the field of a row label in one statement, keeping track of the section."""

    def __init__(self, statement_type: StatementType, statement_id: str) -> None:
        self.fields: dict[str, list[tuple[str, str]]] = defaultdict(list)
        self.look_alikes: dict[str, list[tuple[str, str]]] = defaultdict(list)
        self.section_titles: dict[str, str] = {}
        self.deductions: list[str] = []
        for statement in statement_type.statements:
            if statement.id != statement_id:
                continue
            self.deductions = [normalize_label(word) for word in statement.deductions]
            for section in statement.sections:
                for title in section.titles:
                    self.section_titles[normalize_label(title)] = section.id
                for item in section.fields:
                    for wording in (item.label, *item.synonyms):
                        key = normalize_label(wording)
                        self.fields[key].append((section.id, item.id))
                        alike = self.look_alikes[look_alike(key)]
                        if (section.id, item.id) not in alike:  # two synonyms can look alike
                            alike.append((section.id, item.id))
        self.section: str | None = None

    def knows(self, label: str) -> bool:
        return bool(self.fields_of(label))

    def fields_of(self, label: str) -> list[tuple[str, str]]:
        """The (section, field) pairs a label can stand for. The OCR takes i, l and 1 for one
        another ("trésorerle", "Fiux"), and a plural can miss its s: a label unknown as read is
        compared without them."""
        key = normalize_label(label)
        return self.fields.get(key) or self.look_alikes.get(look_alike(key), [])

    def is_deduction(self, label: str) -> bool:
        """A row that deducts from the row above: "Moins : Amortissements"."""
        key = normalize_label(label)
        return not self.knows(label) and any(
            re.match(rf"{re.escape(word)}\b", key) for word in self.deductions
        )

    def find(self, label: str) -> tuple[str | None, str | None]:
        """(field id, None) when found, else (None, the reason)."""
        candidates = self.fields_of(label)
        if len(candidates) > 1:
            candidates = [c for c in candidates if c[0] == self.section] or candidates
        if len(candidates) == 1:
            self.section = candidates[0][0]
            return candidates[0][1], None
        if candidates:
            return None, AMBIGUOUS_LABEL
        self.note_section(label)
        return None, UNKNOWN_LABEL

    def without_title(self, label: str) -> str:
        """The label without the section title read in front of it: "Passifs non courants
        Emprunts" (Air Liquide, scanned) is the first row of its section. Only when the
        whole is unknown and the rest is a known label."""
        words = label.split()
        if self.knows(label):
            return label
        for count in range(len(words) - 1, 0, -1):
            title, rest = " ".join(words[:count]), " ".join(words[count:])
            if normalize_label(title) in self.section_titles and self.knows(rest):
                self.note_section(title)
                return rest
        return label

    def note_section(self, text: str) -> None:
        """When the text is a section title, the next rows are in that section."""
        key = normalize_label(text)
        if key in self.section_titles:
            self.section = self.section_titles[key]


def map_table(
    table: dict, columns: list[Column], finder: FieldFinder, page: int, mapping: Mapping
) -> None:
    """Add the values and the unmatched rows of one statement table to `mapping`."""
    rows = table_rows(table)
    value_columns = amount_columns(rows)
    signs = {}
    if len(value_columns) > len(columns):  # sign columns, or notes on the left
        signs = sign_columns(rows, value_columns)
        value_columns = [index for index in value_columns if index not in signs.values()]
    if len(value_columns) > len(columns):
        extra = value_columns[: -len(columns)]
        if any(holds_large_amounts(rows, index) for index in extra):
            # Not notes but a period the header reading missed: dropping it would give
            # every amount to the wrong year (Cellcom). No value rather than a wrong one.
            mapping.unmatched.append(UnmatchedRow(page, "", [], NO_COLUMNS))
            return
        value_columns = value_columns[-len(columns) :]
    if len(value_columns) != len(columns):
        mapping.unmatched.append(UnmatchedRow(page, "", [], NO_COLUMNS))
        return

    # A group starts at a row with a field; the unknown rows after it belong to it
    # ("Titres mis en équivalence" under "Immobilisations financières").
    group: MappedRow | None = None
    gross: MappedRow | None = None  # a group followed by deductions: its net row comes next
    deductions: list[UnmatchedRow] = []  # kept back until we know a net row follows
    row_above = ""  # the label of the last row with amounts that is not a deduction
    deducted = ""  # the label of the row the deductions follow
    # A field split over rows: a heading names it, its rows are parts, and a row without
    # label prints their total ("Immobilisations financières" then "Autres ...").
    heading_field: str | None = None  # the field the heading just above names
    parts: list[list[Decimal | None]] | None = None  # the amounts of a group so headed
    first_line = ""  # the row just above, when it has no amount: it can start a label
    for row in rows:
        cells = [row[index] for index in value_columns]
        if not any(cell.text for cell in cells):
            # A title or a section header: it may tell where we are.
            title = first_line = " ".join(cell.text for cell in row if cell.text)
            heading_field = finder.find(title)[0] if title else None
            group, parts = None, None
            continue
        before = [
            cell.text
            for index, cell in enumerate(row[: value_columns[0]])
            if cell.text and index not in signs.values()
        ]
        words = [text for text in before if not is_note(text)]
        # OCR tables can put the section in a column of its own, left of the label:
        # "ACTIFS COURANTS | Stocks". The label is then the last text cell.
        for text in words[:-1]:
            finder.note_section(text)
        label = words[-1] if words and finder.knows(words[-1]) else " ".join(words)
        label = finder.without_title(label)
        without_note = STUCK_NOTE.sub("", label)
        if not finder.knows(label) and finder.knows(without_note):
            label = without_note
        # A label on two lines read as two rows: "Total des capitaux propres avant", then
        # "résultat de l'exercice" with the amounts, which alone names another field (Elbene).
        whole = f"{first_line} {label}"
        if first_line and normalize_label(label) and finder.knows(whole):
            label = whole
        first_line = ""
        printed_signs = [row[signs[i]].text if i in signs else "" for i in value_columns]
        # As printed, sign included, for the analyst: "- 3 063 371".
        texts = [
            f"{sign} {cell.text}".strip() for sign, cell in zip(printed_signs, cells, strict=True)
        ]
        if all(is_header_text(text) for text in texts if text) and not finder.knows(label):
            continue  # the header row: dates, years and column names

        # Gross, "Moins : amortissements", net: the deductions are details of the net
        # amount, and the field takes the net row instead of the gross rows.
        if (gross or group) and finder.is_deduction(label):
            if not gross:
                deducted = row_above
            gross, group, parts = gross or group, None, None
            positions = tuple(cell.position for cell in cells)
            deductions.append(
                UnmatchedRow(page, label, texts, UNKNOWN_LABEL, finder.section, positions)
            )
            continue
        net_of, gross = gross, None
        forced_field = None
        took_net = False
        if net_of:
            own_field = finder.find(label)[0] if normalize_label(label) else None
            # "Autres actifs courants", "Placements courants", "Moins : provisions",
            # "Placements courants nets": the net row names the unknown row, not the field.
            of_the_row_above = (
                own_field is None
                and normalize_label(deducted) not in ("", normalize_label(net_of.label))
                and normalize_label(label).startswith(normalize_label(deducted))
            )
            # The net row has no field of its own, or the gross row's, or the gross row had
            # none ("Clients et comptes rattachés AV" then "... nets").
            if not of_the_row_above and (own_field is None or net_of.field in (None, own_field)):
                del mapping.values[net_of.values_from :]
                del mapping.unmatched[net_of.unmatched_from :]
                forced_field = net_of.field or own_field
                took_net = True
                if not normalize_label(label):  # the net row often has no label
                    label = net_of.label
            else:  # no net row after the deductions: they stay rows without a value
                mapping.unmatched.extend(deductions)
            deductions = []
        row_above = label
        start = MappedRow(None, label, len(mapping.values), len(mapping.unmatched))

        headed, heading_field = heading_field, None
        if not normalize_label(label):
            total = row_amounts(texts, columns)
            if group and group.field and parts and adds_up(parts, total):
                # The printed total of the field's parts: it is the field's value.
                del mapping.values[group.values_from :]
                del mapping.unmatched[group.unmatched_from :]
                add_values(mapping, group.field, group.label, cells, printed_signs, columns, page)
                group, parts = None, None
                continue
            mapping.unmatched.append(UnmatchedRow(page, " ".join(before), texts, NO_LABEL))
            group, parts = group or start, None
            continue
        field_id, reason = (forced_field, None) if forced_field else finder.find(label)
        if took_net:
            group, parts = None, None  # the net row closes its group
        elif field_id is not None and (group is None or group.field != field_id):
            group = MappedRow(field_id, label, start.values_from, start.unmatched_from)
            parts = [row_amounts(texts, columns)] if field_id == headed else None
        elif group is None:
            group, parts = start, None
        elif parts is not None:
            parts.append(row_amounts(texts, columns))
        if field_id is None:
            positions = tuple(cell.position for cell in cells)
            mapping.unmatched.append(
                UnmatchedRow(page, label, texts, reason, finder.section, positions)
            )
            continue
        add_values(mapping, field_id, label, cells, printed_signs, columns, page)
    mapping.unmatched.extend(deductions)  # deductions that ended the table


def add_values(
    mapping: Mapping,
    field_id: str,
    label: str,
    cells: list[Cell],
    printed_signs: list[str],
    columns: list[Column],
    page: int,
) -> None:
    """The values of one row for the field. Each cell on its own: one misread amount does
    not lose the others of the row."""
    unreadable = False
    unclear_sign = False
    for sign, cell, column in zip(printed_signs, cells, columns, strict=True):
        after_stuck_dash, unclear_sign = unclear_sign, bool(STUCK_DASH.search(cell.text))
        if not cell.text or column.type == VARIATION:
            continue
        text = None if after_stuck_dash else signed_text(cell.text, sign)
        if text is None or not is_amount(text):
            unreadable = True
            continue
        mapping.values.append(
            Value(field_id, column, parse_amount(text), text, page, label, cell.position)
        )
    if unreadable:
        texts = [
            f"{sign} {cell.text}".strip() for sign, cell in zip(printed_signs, cells, strict=True)
        ]
        mapping.unmatched.append(UnmatchedRow(page, label, texts, UNREADABLE_AMOUNT))


def row_amounts(texts: list[str], columns: list[Column]) -> list[Decimal | None]:
    """The amounts of a row, one per column; None where there is none or it is unreadable,
    and for a variation column."""
    amounts = []
    for text, column in zip(texts, columns, strict=True):
        amount = None
        if text and column.type != VARIATION and is_amount(text):
            amount = parse_amount(text)
        amounts.append(amount)
    return amounts


def adds_up(parts: list[list[Decimal | None]], total: list[Decimal | None]) -> bool:
    """True when the total is printed in every column where a part has an amount, and
    equals their sum: a total is printed, never calculated. Each printed amount is rounded
    to the unit, so the sum may be off by one unit per part added (Poulina: 626 361 589 +
    10 589 403 printed as 636 950 993)."""
    compared = False
    for column, printed in enumerate(total):
        amounts = [part[column] for part in parts if part[column] is not None]
        if not amounts:
            continue
        if printed is None or abs(sum(amounts) - printed) > len(amounts) - 1:
            return False
        compared = True
    return compared


def signed_text(amount: str, sign: str) -> str | None:
    """The amount with the sign printed in its sign column; None when the sign is unclear.

    A lone dash in the amount column is zero and keeps no sign. An amount with a sign of
    its own as well ("- - 1 000") is refused by the parser.
    """
    if not sign or LONE_DASH.match(amount):
        return amount
    if not LONE_DASH.match(sign):  # "- -": two merged rows
        return None
    return f"- {amount}"


HEADER_TEXT = re.compile(
    r"\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}|^(19|20)\d\d$|^2 0\d\d$|[a-z]{3}", re.IGNORECASE
)


def is_header_text(text: str) -> bool:
    """Column header words, dates or years: "31/12/2024", "2024", "Au 31/12/2024 Pro Forma"."""
    return bool(HEADER_TEXT.search(text))


# "Résultat net consolidé (part revenant au groupe)", under the result of the whole (Délice).
GROUP_PART = re.compile(r"\bpart (du|revenant au) groupe\b")


def remove_duplicates(mapping: Mapping) -> Mapping:
    """Keep the first value of a field in a column; a different later value is unmatched. The
    group's own part, when printed, comes before the amount with the minority interests."""
    kept: dict[tuple, Value] = {}
    result = Mapping(unmatched=list(mapping.unmatched))
    values = sorted(mapping.values, key=lambda v: not GROUP_PART.search(normalize_label(v.label)))
    for value in values:
        key = (value.field, value.column)
        first = kept.get(key)
        if first is None:
            kept[key] = value
            result.values.append(value)
        elif first.value != value.value:
            result.unmatched.append(
                UnmatchedRow(value.page, value.label, [value.raw_text], DUPLICATE)
            )
    return result


def map_statements(
    pages: list[tuple[int, str, list[dict], list[Column] | None]],
    statement_type: StatementType,
) -> Mapping:
    """Map the tables of the statement pages of a document, in page order.

    `pages` holds (page number, statement id, tables, columns) for each statement page.
    A statement that continues on the next page keeps its section.
    """
    mapping = Mapping()
    finders: dict[str, FieldFinder] = {}
    for number, statement_id, tables, columns in pages:
        finder = finders.setdefault(statement_id, FieldFinder(statement_type, statement_id))
        if not columns:
            mapping.unmatched.append(UnmatchedRow(number, "", [], NO_COLUMNS))
            continue
        for table in tables:
            map_table(table, columns, finder, number, mapping)
    return remove_duplicates(mapping)
