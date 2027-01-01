"""The agent's tools: the only way it reads a document. Each returns facts with their source
(document and page), so that every answer can cite it, and says whether the analyst
accepted each figure: the agent may use a figure not accepted yet, and must say so.

The numbers are given as text already written by code (amounts as printed, ratios and
changes formatted), so that the LLM copies them and never calculates (decision 003).
A wrong argument raises ToolError, whose message is given back to the LLM.
"""

import html
import re
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from credit_risk.agent import search
from credit_risk.agent.columns import with_columns_named, with_header
from credit_risk.agent.dated import split_row, with_years
from credit_risk.agent.meaning import with_sides
from credit_risk.agent.note_tables import with_tables
from credit_risk.agent.rows import by_rows
from credit_risk.db.models import Document, ExtractedValue, NoteChunk, Page
from credit_risk.figures import ratio_fields, real_figures
from credit_risk.pipeline.ratios import calculate_ratios, relative_change, to_dinars
from credit_risk.pipeline.statements import NOTES, OTHER
from credit_risk.pipeline.steps import statement_type_of
from credit_risk.report.texts import amount_text, change_text, ratio_text
from credit_risk.ui.texts import FRENCH

PASSAGES = 5  # note passages found by a search, all cited by page
ROWS = 2  # passages with a row the question names, before those found by meaning
NAME_COLUMNS = True  # write the name of its column beside each amount of a table
MAX_NOTE = 3500  # characters of one note given to the LLM, about a full page
MAX_NAMED = 4  # notes given for their heading, before the others found
MAX_LINES = 10  # lines given for their words
MAX_LINE = 200  # characters of one of them
LINES = "Lignes du document sur ce sujet"  # the heading of those lines
MAX_NOTES = 9000  # characters of a whole search result, to stay within the LLM's context


class ToolError(ValueError):
    """A wrong tool argument; the message says the LLM what to ask instead."""


@dataclass(frozen=True)
class Figure:
    document_id: int
    field: str
    label: str
    period_end: date
    printed: str  # as printed in the PDF, in the document's unit
    unit: str | None  # dinar, thousand_dinars or million_dinars; None when not found
    dinars: str | None  # the amount in dinars, None when the unit is unknown
    page: int
    accepted: bool  # False: not verified by the analyst yet


@dataclass(frozen=True)
class Values:
    figures: list[Figure]
    # Asked fields the pipeline did not read for the latest period asked.
    missing: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Ratio:
    document_id: int
    ratio: str
    name: str
    meaning: str
    formula: str
    period_end: date
    value: str | None  # None: not calculable, see reason and missing
    reason: str | None  # why there is no value
    previous_period: date | None
    previous_value: str | None
    # From the previous period: in points for a percentage ("-2,9 points"), else relative.
    change: str | None
    missing: list[str]
    warnings: list[str]
    figures: list[Figure]  # the figures the ratio uses, with their page
    accepted: bool  # every figure accepted by the analyst


@dataclass(frozen=True)
class Passage:
    document_id: int
    page: int
    heading: str | None
    text: str


def document_of(session: Session, document_id: int) -> Document:
    document = session.get(Document, document_id)
    if document is None:
        raise ToolError(f"There is no document {document_id}.")
    return document


def figure_of(value: ExtractedValue, label: str, unit: str | None) -> Figure:
    return Figure(
        document_id=value.document_id,
        field=value.field,
        label=label,
        period_end=value.period_end,
        printed=value.raw_text,
        unit=unit,
        dinars=amount_text(to_dinars(value.value, unit)) if unit else None,
        page=value.page_number,
        accepted=value.accepted,
    )


def get_values(
    session: Session,
    document_id: int,
    fields: list[str] | None = None,
    period_end: date | None = None,
) -> Values:
    """The figures of the document's real columns (pro forma left out), latest period
    first; only the given fields and period when they are given."""
    document = document_of(session, document_id)
    statement_type = statement_type_of(session, document)
    unknown = sorted(set(fields or []) - set(statement_type.fields))
    if unknown:
        raise ToolError(
            f"Unknown fields: {', '.join(unknown)}. Known fields: "
            + ", ".join(sorted(statement_type.fields))
        )
    figures = real_figures(session, document)
    if period_end is not None and period_end not in figures:
        raise ToolError(
            f"No period {period_end} in the document. Periods: "
            + ", ".join(str(period) for period in sorted(figures, reverse=True))
        )
    periods = [period_end] if period_end else sorted(figures, reverse=True)
    found = [
        figure_of(value, statement_type.fields[name].label, document.unit)
        for period in periods
        for name, value in sorted(figures[period].items())
        if fields is None or name in fields
    ]
    latest = {figure.field for figure in found if figure.period_end == periods[0]}
    missing = sorted(set(fields or []) - latest)
    return Values(found, missing)


def ratio_change(now: float | None, before: float | None, unit: str, language: str) -> str | None:
    """The change of a ratio, as text. A percentage changes in points: from 46,7 % to
    43,8 % is -2,9 points; "-6,3 %" beside two percentages was read as points by the LLM.
    The points are the difference of the values shown, so that the answer adds up."""
    if now is None or before is None:
        return None
    if unit == "percent":
        points = f"{round(now * 100, 1) - round(before * 100, 1):+.1f} points"
        return points.replace(".", ",") if language == FRENCH else points
    change = relative_change(now, before)
    return None if change is None else change_text(change, language)


def get_ratios(
    session: Session,
    document_id: int,
    ratios: list[str] | None = None,
    language: str = FRENCH,
) -> list[Ratio]:
    """The ratios of each real period, calculated by code from the current figures, with
    the change from the previous period; latest period first."""
    document = document_of(session, document_id)
    statement_type = statement_type_of(session, document)
    described = {ratio.id: ratio for ratio in statement_type.ratios}
    unknown = sorted(set(ratios or []) - set(described))
    if unknown:
        raise ToolError(
            f"Unknown ratios: {', '.join(unknown)}. Known ratios: " + ", ".join(described)
        )
    figures = real_figures(session, document)
    periods = sorted(figures, reverse=True)
    values = {
        period: {
            ratio.id: ratio
            for ratio in calculate_ratios(
                statement_type,
                {name: value.value for name, value in figures[period].items()},
                document.unit,
            )
        }
        for period in periods
    }
    result = []
    for index, period in enumerate(periods):
        previous_period = periods[index + 1] if index + 1 < len(periods) else None
        for ratio_id, about in described.items():
            if ratios is not None and ratio_id not in ratios:
                continue
            calculated = values[period][ratio_id]
            before = values[previous_period][ratio_id].value if previous_period else None
            now = calculated.value
            used = [
                figure_of(value, statement_type.fields[name].label, document.unit)
                for name in ratio_fields(statement_type, about.formula, figures[period])
                if (value := figures[period].get(name))
            ]
            result.append(
                Ratio(
                    document_id=document.id,
                    ratio=ratio_id,
                    name=about.name,
                    meaning=about.meaning,
                    formula=about.formula,
                    period_end=period,
                    value=None if now is None else ratio_text(now, about.unit, language),
                    reason=calculated.reason,
                    previous_period=previous_period,
                    previous_value=(
                        None if before is None else ratio_text(before, about.unit, language)
                    ),
                    change=ratio_change(now, before, about.unit, language),
                    missing=list(calculated.missing),
                    warnings=list(calculated.warnings),
                    figures=used,
                    accepted=bool(used) and all(figure.accepted for figure in used),
                )
            )
    return result


def notes_indexed(session: Session, document_id: int) -> bool:
    """Whether the document has note passages to search: none when it was processed before
    the notes were indexed, or when no notes page was recognised."""
    found = select(NoteChunk.id).where(NoteChunk.document_id == document_id).limit(1)
    return session.scalar(found) is not None


def search_notes(
    session: Session,
    document_id: int,
    question: str,
    vector: list[float] | None,
    headings: str = "",
    lines: str = "",
    rows_question: str = "",
) -> list[Passage]:
    """The notes that best answer the question, with their page; `vector` is the question's
    embedding (None: search by words).

    The search finds passages, which can stop in the middle of a table, before its total or
    after its header. The LLM is given the whole note around each one, on its page, with the
    year written beside the amounts."""
    document_of(session, document_id)
    if not question.strip():
        raise ToolError("The question is empty.")
    if not notes_indexed(session, document_id):
        # An empty result would read as "nothing in the notes".
        raise ToolError(
            "The notes of this document were not indexed: say that they could not be searched, "
            "not that the information is missing."
        )
    found: dict[tuple[int, str | None], Passage] = {}
    if lines:
        found = {(p.page, p.heading): p for p in lines_about(session, document_id, lines)}
    size = sum(len(passage.text) for passage in found.values())
    hits = search.search_notes(session, document_id, question, vector, PASSAGES)
    named = named_notes(session, document_id, question, vector, headings) if headings else []
    if not named:
        # The notes of a known topic are enough: more tables made the LLM mix them up. The
        # analyst's own words name the rows; `question` may hold words added for the search.
        named = notes_with_rows(session, document_id, rows_question or question)
    hits = named + hits
    for hit in hits:
        place = (hit.page_number, hit.heading)
        if place in found:
            continue
        text = with_sides(with_years(whole_note(session, document_id, hit)), hit.heading)
        if found and size + len(text) > MAX_NOTES:
            continue
        size += len(text)
        found[place] = Passage(document_id, hit.page_number, hit.heading, text)
    return list(found.values())


def notes_with_rows(session: Session, document_id: int, question: str) -> list[search.Hit]:
    """The notes with a row of amounts that the question names."""
    chunks = {
        chunk.id: chunk
        for chunk in session.scalars(
            select(NoteChunk).where(NoteChunk.document_id == document_id).order_by(NoteChunk.id)
        )
    }
    whole = []
    parts: dict[tuple[int, str | None], list[str]] = {}  # the passages of each note so far
    for chunk in chunks.values():
        before = parts.setdefault((chunk.page_number, chunk.heading), [])
        whole.append((chunk.id, chunk.heading, with_header(chunk.text, before)))
        before.append(chunk.text)
    found = by_rows(whole, question)
    return [
        search.Hit(chunk_id, chunks[chunk_id].page_number, chunks[chunk_id].heading,
                   chunks[chunk_id].text, 0.0)
        for chunk_id in found[:ROWS]
    ]  # fmt: skip


def named_notes(
    session: Session, document_id: int, question: str, vector: list[float] | None, headings: str
) -> list[search.Hit]:
    """The notes whose heading names the topic, the closest to the question first. The
    search by meaning alone missed the short note "Stocks" that holds the provision."""
    ranked = search.search_notes(session, document_id, question, vector, search.CANDIDATES)
    seen = {hit.chunk_id for hit in ranked}
    others = session.scalars(
        select(NoteChunk).where(NoteChunk.document_id == document_id).order_by(NoteChunk.id)
    )
    ranked += [
        search.Hit(chunk.id, chunk.page_number, chunk.heading, chunk.text, 0.0)
        for chunk in others
        if chunk.id not in seen
    ]
    named: dict[tuple[int, str], search.Hit] = {}
    for hit in ranked:
        if hit.heading and re.search(headings, hit.heading, re.IGNORECASE):
            named.setdefault((hit.page_number, hit.heading), hit)
    return list(named.values())[:MAX_NAMED]


def plain_line(line: str, words: str) -> str:
    """A line of a page without the marks of a table. The OCR can join a whole table in one
    line: only what follows the words is then kept."""
    line = re.sub(r"[\s|]+", " ", html.unescape(line)).strip()
    line = re.sub(r"<\s*(\d[\d .,]*?)\s*>", r"(\1)", line)  # "<240 000>" is negative
    found = re.search(words, line, re.IGNORECASE)
    if len(line) <= MAX_LINE or found is None:
        return line[:MAX_LINE]
    return line[found.start() : found.start() + MAX_LINE]


def with_columns(line: str, years: list[str]) -> str:
    """A row of a statement with the year of each amount, when it has one per column."""
    row = split_row(line, len(years))
    if row is None or len(set(years)) != len(years):
        return f"{line} (colonnes dans l'ordre : {', '.join(years)})"
    label, amounts = row
    return f"{label} : " + " ; ".join(f"{a} [{y}]" for a, y in zip(amounts, years, strict=True))


def lines_about(session: Session, document_id: int, words: str) -> list[Passage]:
    """The lines of the statements, then of the notes, with these words: the dividends paid
    are a line of the cash flow statement, which no note repeats."""
    pages = session.scalars(
        select(Page).where(Page.document_id == document_id).order_by(Page.number)
    ).all()
    pages = [page for page in pages if page.text and page.statement_type not in (None, OTHER)]
    pages.sort(key=lambda page: page.statement_type == NOTES)
    left, passages = MAX_LINES, []
    for page in pages:
        text = page.text.replace("\r", "")
        named = set()  # rows with the names of their columns: given whole
        if NAME_COLUMNS and page.statement_type == NOTES:
            printed, text = set(text.split("\n")), with_tables(text, page.raw_tables or [])
            named = set(text.split("\n")) - printed
        kept = [
            line if line in named else plain_line(line, words)
            for line in with_years(text).split("\n")
            if re.search(words, line, re.IGNORECASE)
        ][:left]
        if kept:
            left -= len(kept)
            years = [str(column["period_end"])[:4] for column in page.columns or []]
            if len(years) > 1:
                kept = [with_columns(line, years) for line in kept]
            passages.append(Passage(document_id, page.number, LINES, "\n".join(kept)))
    return passages


def whole_note(session: Session, document_id: int, hit: search.Hit) -> str:
    """The text of the note around a passage, on the same page; the passage alone when the
    note is too long."""
    parts = session.execute(
        select(NoteChunk.id, NoteChunk.text)
        .where(
            NoteChunk.document_id == document_id,
            NoteChunk.page_number == hit.page_number,
            NoteChunk.heading.is_not_distinct_from(hit.heading),
        )
        .order_by(NoteChunk.id)
    ).all()
    text = "\n".join(part for _, part in parts)
    if not NAME_COLUMNS:
        return text if len(text) <= MAX_NOTE else hit.text
    tables = session.scalar(
        select(Page.raw_tables).where(
            Page.document_id == document_id,
            Page.number == hit.page_number,
            Page.is_scanned.is_(False),
        )
    )
    if tables:
        text = with_tables(text, tables)
        return text if len(text) <= MAX_NOTE else with_tables(hit.text, tables)
    for whole in (with_columns_named(text), text):  # the first is often shorter: no padding
        if len(whole) <= MAX_NOTE:
            return whole
    before = [part for chunk_id, part in parts if chunk_id < hit.chunk_id]
    return with_columns_named(with_header(hit.text, before))
