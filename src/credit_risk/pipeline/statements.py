"""Find which statement each page holds: a financial statement, the notes, or something else.

The rule uses the statement type configuration. A statement page is the page
where most of the statement's row labels appear: a balance sheet page shows
10 to 20 of them, a note page that details one line shows 1 to 5. Titles alone
are not enough, because the notes reuse the statement titles ("Actifs", "Etat
de résultat") and some statements have no title at the top of the page.
"""

import re
from collections import Counter
from itertools import pairwise

from credit_risk.statement_types import StatementType, normalize_label

NOTES = "notes"
OTHER = "other"

# A statement page shows at least this many of the statement's fields.
MIN_FIELDS = 4
# A line repeated on at least this share of the pages is a running header or footer.
REPEATED_LINE_SHARE = 0.5
# The auditor's report starts with a title line beginning with one of these.
AUDIT_TITLE = re.compile(
    r"^(rapports? (general|special|du commissaire|des (co-)?commissaires|d'audit|d'examen limite)"
    r"|avis des auditeurs"
    r"|(mesdames,? (et )?)?messieurs les actionnaires)"
)
AUDIT_TITLE_LINES = 8
# "2- Fondement de l'opinion avec réserve": a heading only an auditor's report has. It finds
# a report whose title is damaged by the OCR or printed in the middle of a page.
AUDIT_BASIS = re.compile(
    r"^\W*(?:(?:\d{1,2}|[IVX]{1,4})\W+)?fondement\s+de\s+l\W?\s*opinion.{0,30}$", re.IGNORECASE
)
# Notes printed again after the auditor's report.
MORE_NOTES = re.compile(r"^\W*notes? compl[ée]mentaires?\b", re.IGNORECASE)
# "X. EVENEMENTS POSTERIEURS": the last note, printed above the title of the auditor's report.
NOTE_TITLE = re.compile(r"^[IVX]{1,5}\s*[.\-–)]\s*\S")

TOKEN_WITH_A_DIGIT = re.compile(r"\s+\S*\d.*$")


def text_lines(text: str) -> list[str]:
    """Split page text into lines and table cells (Markdown tables use "|")."""
    return [part.strip() for line in text.splitlines() for part in line.split("|") if part.strip()]


def row_label(line: str) -> str:
    """Return the label at the start of a line, without the note reference and the amounts."""
    return normalize_label(TOKEN_WITH_A_DIGIT.sub("", line))


def repeat_key(line: str) -> str:
    """Compare lines without their numbers, so "page 3" and "page 4" are the same line."""
    return re.sub(r"\d+", "", normalize_label(line))


def running_lines(texts: list[str]) -> set[str]:
    """Lines printed on most pages: headers and footers, which say nothing about the page."""
    if len(texts) < 4:
        return set()
    counts = Counter(key for text in texts for key in {repeat_key(x) for x in text_lines(text)})
    return {
        key for key, count in counts.items() if key and count >= len(texts) * REPEATED_LINE_SHARE
    }


def shows(label: str, wording: str) -> bool:
    """Say whether a row label is a wording, or starts or ends with it.

    OCR sometimes joins two rows in one cell ("Trésorerie au début de l'exercice
    Trésorerie à la clôture de l'exercice"), so a whole-word match at either end
    also counts.
    """
    return label == wording or label.startswith(wording + " ") or label.endswith(" " + wording)


def row_labels(lines: list[str]) -> set[str]:
    """Return the labels of the rows, also those printed on two lines.

    A line without any number may be the start of the next line's label ("Flux de
    trésorerie liés aux activités de", then "financement C.3 1 200").
    """
    labels = {row_label(line) for line in lines}
    for line, following in pairwise(lines):
        if not any(character.isdigit() for character in line):
            labels.add(row_label(f"{line} {following}"))
    return labels


def field_counts(lines: list[str], statement_type: StatementType) -> dict[str, int]:
    """Count, for each statement, how many of its fields appear as a row label."""
    labels = row_labels(lines)
    counts = {}
    for statement in statement_type.statements:
        found = {
            field.id
            for section in statement.sections
            for field in section.fields
            if any(
                shows(label, normalize_label(wording))
                for wording in field.wordings
                for label in labels
            )
        }
        counts[statement.id] = len(found)
    return counts


def is_audit_report(lines: list[str]) -> bool:
    """Say whether one of the first lines is a title of the auditor's report.

    The title must start the line: notes may mention "aucun rapport spécial" in a sentence.
    """
    return any(AUDIT_TITLE.match(normalize_label(line)) for line in lines[:AUDIT_TITLE_LINES])


def basis_line(lines: list[str]) -> int | None:
    """The line of the page with the heading "Fondement de l'opinion"."""
    return next((n for n, line in enumerate(lines) if AUDIT_BASIS.match(line)), None)


def starts_with_a_note(lines: list[str]) -> bool:
    """Say whether the page opens with the title of a note."""
    return bool(lines) and bool(NOTE_TITLE.match(lines[0])) and "rapport" not in lines[0].lower()


def classify_pages(texts: list[str], statement_type: StatementType) -> list[str]:
    """Return what each page holds: a statement id, "notes" or "other".

    1. Each statement is on the page that shows most of its fields (at least
       MIN_FIELDS), and on the following pages that continue it.
    2. The auditor's report, which starts with recognizable words, runs until
       the next statement page or the end: "other". A page that opens with the last
       note and holds the start of the report stays with the notes, as a page where
       the report starts after its first lines. Notes printed after the report are notes.
    3. Pages before the first statement (cover, contents) are "other"; the
       remaining pages after it are "notes".
    """
    repeated = running_lines(texts)
    pages = [[x for x in text_lines(text) if repeat_key(x) not in repeated] for text in texts]
    counts = [field_counts(lines, statement_type) for lines in pages]
    kinds: list[str | None] = [None] * len(texts)

    for statement in statement_type.statements:
        best = max(range(len(pages)), key=lambda p: counts[p][statement.id], default=None)
        if best is None or counts[best][statement.id] < MIN_FIELDS:
            continue  # statement not in the document
        if kinds[best] is None or counts[best][statement.id] > counts[best][kinds[best]]:
            kinds[best] = statement.id

    statement_ids = {statement.id for statement in statement_type.statements}
    for number in range(1, len(pages)):
        before = kinds[number - 1]
        page_counts = counts[number]
        if (
            kinds[number] is None
            and before in statement_ids
            and page_counts[before] > 0
            and page_counts[before] == max(page_counts.values())
        ):
            kinds[number] = before  # a statement that continues on the next page

    first_statement = next((p for p, kind in enumerate(kinds) if kind), len(pages))
    in_audit_report = False
    for number, lines in enumerate(pages):
        if kinds[number] is not None:
            in_audit_report = False
            continue
        if lines and MORE_NOTES.match(lines[0]):
            in_audit_report = False
        basis = basis_line(lines)
        late = not is_audit_report(lines) and basis is not None and basis >= AUDIT_TITLE_LINES
        shared = not in_audit_report and (starts_with_a_note(lines) or late)
        in_audit_report = in_audit_report or is_audit_report(lines) or basis is not None
        other = (in_audit_report and not shared) or number < first_statement
        kinds[number] = OTHER if other else NOTES
    return kinds
