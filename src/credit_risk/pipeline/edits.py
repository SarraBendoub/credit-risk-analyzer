"""The tables as the analyst corrects them.

The reading can be wrong: a digit the OCR misread, a label cut in two. The analyst corrects
the text of a cell; the text read from the PDF is kept beside it ("printed"), so that every
correction stays visible. The rows are then read again by the same rules as in the
pipeline, without the LLM: only what the correction changes is changed, and a corrected
figure is not accepted until the analyst accepts it.
"""

import re
from copy import deepcopy

from sqlalchemy import select
from sqlalchemy.orm import Session

from credit_risk.db.models import Correction, Document, ExtractedValue, Page
from credit_risk.pipeline.checks import ANALYST
from credit_risk.pipeline.numbers import AmountError, parse_amount
from credit_risk.pipeline.statements import NOTES, OTHER
from credit_risk.pipeline.steps import columns_of, run_checks, statement_type_of
from credit_risk.pipeline.values import Mapping, map_statements

REASON = "table corrected by the analyst"


class EditError(ValueError):
    """A correction that cannot be saved; the message is for the analyst."""


def amount_in(text: str):
    """The amount a text holds, None when it holds none."""
    try:
        return parse_amount(text)
    except AmountError:
        return None


def place_of(table: dict, row: int, column: int) -> list[float] | None:
    """Where a cell that was read empty is on the page: the height of its row, the width of
    its column."""
    placed = [cell for cell in table["cells"] if cell.get("position")]
    across = [cell["position"] for cell in placed if cell["row"] == row]
    down = [cell["position"] for cell in placed if cell["column"] == column]
    if not across or not down:
        return None
    return [
        min(box[0] for box in down),
        min(box[1] for box in across),
        max(box[2] for box in down),
        max(box[3] for box in across),
    ]


def edited(table: dict, changes: dict[tuple[int, int], str]) -> dict:
    """The table with the new texts; each changed cell keeps the text read from the PDF."""
    table = deepcopy(table)
    cells = {(cell["row"], cell["column"]): cell for cell in table["cells"]}
    for (row, column), text in changes.items():
        if not (0 <= row < table["rows"] and 0 <= column < table["columns"]):
            raise EditError(f"The table has no cell at row {row + 1}, column {column + 1}.")
        text = " ".join(text.split())
        cell = cells.get((row, column))
        if cell is None:
            cell = {"row": row, "column": column, "text": "", "position": None}
            cell["position"] = place_of(table, row, column)
            table["cells"].append(cell)
        printed = cell.get("printed", cell["text"])
        if text and amount_in(printed) is not None and amount_in(text) is None:
            raise EditError(f"{text!r} is not an amount: write it as in the PDF, 1 234 567.")
        cell["text"] = text
        cell["printed"] = printed
        if text == printed:  # back to the text of the PDF
            del cell["printed"]
    return table


def edit_table(
    session: Session,
    document: Document,
    page: Page,
    index: int,
    changes: dict[tuple[int, int], str],
) -> None:
    """Save the corrected cells of a statement table, then read the statements again."""
    pages = session.scalars(
        select(Page)
        .where(Page.document_id == document.id, Page.statement_type.not_in([OTHER, NOTES]))
        .order_by(Page.number)
    ).all()

    def read() -> Mapping:
        inputs = [(p.number, p.statement_type, p.raw_tables or [], columns_of(p)) for p in pages]
        return map_statements(inputs, statement_type_of(session, document))

    before = read()
    tables = list(page.raw_tables)
    texts = {(cell["row"], cell["column"]): cell["text"] for cell in tables[index]["cells"]}
    tables[index] = edited(tables[index], changes)
    page.raw_tables = tables
    after = read()
    cells = {  # the changed cells by position, with their text before the correction
        tuple(cell["position"]): (cell, texts.get((cell["row"], cell["column"]), ""))
        for cell in tables[index]["cells"]
        if (cell["row"], cell["column"]) in changes and cell.get("position")
    }
    save_values(session, document, page, cells, before, after)
    for other in pages:
        other.unmatched_rows = unmatched_of(other, before, after)
    session.flush()
    run_checks(session, document)


def save_values(
    session: Session,
    document: Document,
    page: Page,
    cells: dict[tuple, tuple[dict, str]],
    before: Mapping,
    after: Mapping,
) -> None:
    """Change the values the correction changes, and no other: those of the LLM and the
    lines the analyst chose stay, unless their own cell was corrected."""
    saved = {
        (value.field, value.period_end, value.column_type): value
        for value in session.scalars(
            select(ExtractedValue).where(ExtractedValue.document_id == document.id)
        )
    }
    old = {(v.field, v.column.period_end, v.column.type): v for v in before.values}
    new = {(v.field, v.column.period_end, v.column.type): v for v in after.values}
    nothing = (None, "")

    def corrected(number: int, box) -> tuple[dict | None, str]:
        return cells.get(tuple(box), nothing) if box and number == page.number else nothing

    for key in old.keys() - new.keys():  # the row no longer gives this field
        value = saved.get(key)
        if value is not None and (value.source == "rule" or "printed" in (value.position or {})):
            session.delete(value)
            del saved[key]
    session.flush()
    read_again = set()
    for key, found in new.items():
        same = key in old and (old[key].value, old[key].position, old[key].page) == (
            found.value,
            found.position,
            found.page,
        )
        value = saved.get(key)
        if same or (value is not None and value.source == ANALYST):
            continue
        cell, _ = corrected(found.page, found.position)
        read_again.add(key)
        if value is None:
            value = ExtractedValue(document_id=document.id, field=key[0])
            value.period_end, value.column_type = key[1], key[2]
            session.add(value)
            saved[key] = value
        write(session, value, found.value, found.raw_text, found.page, found.position, cell)
    # The cells the LLM or the analyst had linked to a field keep that field, unless the
    # corrected label now gives another one.
    taken = {(new[key].page, tuple(new[key].position or ())) for key in read_again}
    for key, value in saved.items():
        box = (value.position or {}).get("box")
        if key in read_again:
            continue
        if box and value.source == "llm" and (value.page_number, tuple(box)) in taken:
            session.delete(value)
            continue
        cell, text_before = corrected(value.page_number, box)
        if cell is None or cell["text"] == text_before:
            continue
        # A sign printed in a column of its own: "-" then "3 063 371".
        sign = value.raw_text.removesuffix(text_before) if text_before else ""
        text = f"{sign}{cell['text']}" if re.fullmatch(r"\s*[-−–—]\s*", sign) else cell["text"]
        amount = amount_in(text)
        if amount is None:
            session.delete(value)
        else:
            write(session, value, amount, text, page.number, box, cell)


def write(
    session: Session, value: ExtractedValue, amount, raw_text: str, number: int, box, cell
) -> None:
    """Give a value its corrected amount, to be accepted by the analyst, and keep the change."""
    old = value.value
    value.value, value.raw_text, value.page_number = amount, raw_text, number
    value.position = {"box": box} if box else None
    if cell is not None and "printed" in cell:
        value.position = {"box": box, "printed": cell["printed"]}
        value.source = ANALYST
    else:
        value.source = "rule"
    value.accepted = False
    session.flush()
    session.add(
        Correction(extracted_value_id=value.id, old_value=old, new_value=amount, reason=REASON)
    )


def unmatched_of(page: Page, before: Mapping, after: Mapping) -> list[dict]:
    """The rows of a page without a value: the saved ones the correction does not touch (some
    carry the field the LLM suggested), then the new ones."""

    def rows(mapping: Mapping) -> dict[tuple, dict]:
        return {
            (row.label, tuple(row.amounts)): row.as_json()
            for row in mapping.unmatched
            if row.page == page.number
        }

    old, new = rows(before), rows(after)
    kept = [
        row
        for row in page.unmatched_rows or []
        if (key := (row["label"], tuple(row["amounts"]))) in new or key not in old
    ]
    return kept + [row for key, row in new.items() if key not in old]
