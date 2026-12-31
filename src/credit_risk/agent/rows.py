"""Search of the notes by the names of their rows, next to the search by meaning.

An embedding tells well what a paragraph is about, and badly what a small table of amounts
holds: "Titres de placement 44 002 178 18 002 178" looks like any other table. An analyst
looks for the name of the row instead, and so does this search: the words of the question
are compared with the name of each row and the heading of its note. A word found in few
rows ("emballages") counts more than one found everywhere ("provision"). The names of the
columns help to choose between two tables with the same row: the one of the balances and the
one of the acquisitions and depreciation.
"""

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from credit_risk.agent.columns import is_separator

# An amount with thousands ("48 672 008", "<868 897>"), a long number or a percentage.
AMOUNT = re.compile(
    r"[(<\-\u2010-\u2013\u2212]?\s?\d{1,3}(?:[ .\u202f\xa0]\d{3})+|\b\d{4,}\b|\d+(?:[.,]\d+)?\s?%"
)
MAX_NAME = 100  # characters: a longer text before an amount is a sentence, not a row
HEADING_WEIGHT = 0.5  # the heading and the columns choose between rows with the same name
# A row of percentages only ("Matériel de transport 20 %", a depreciation rate) answers only a
# question on a share or a rate.
SHARE_ASKED = re.compile(r"%|\bpourcentage|\bpart\b|\btaux\b|\bshare\b|\brate\b", re.IGNORECASE)
PERCENTAGE = re.compile(r"\d+(?:[.,]\d+)?\s?%")
MIN_COVER = 0.5  # share of the name of the row that the question must say
# Words of a question that name nothing, and words that are in every table.
EMPTY_WORDS = frozenset(
    "quel quelle quels quelles quoi combien comment est sont ont ete etait etaient les des une "
    "dans pour par sur avec sans entre elle elles ils que qui aux son ses leur leurs cette ces "
    "montant valeur solde societe annee exercice fin decembre janvier note notes the and what "
    "how much many was were are for from with".split()
)


@dataclass(frozen=True)
class Row:
    chunk_id: int
    name: frozenset[str]
    heading: frozenset[str]  # words of the heading of the note and of the columns
    share: bool  # percentages only


def words(text: str) -> frozenset[str]:
    """The words that name something, without accents nor plural."""
    plain = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    found = re.findall(r"[a-z]{3,}", plain)
    return frozenset(w.rstrip("sx") for w in found if w not in EMPTY_WORDS)


def row_name(line: str) -> str | None:
    """The name of a row of amounts, in a table ("| Emballages | 48 672 008 |") or in the
    text of a page ("Emballages 48 672 008"); None for any other line."""
    amount = AMOUNT.search(line)
    if amount is None:
        return None
    if line.lstrip().startswith("|"):
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        name = next((cell for cell in cells if re.search(r"[^\W\d]{3}", cell)), "")
    else:
        name = line[: amount.start()].strip()
    return name if name and len(name) <= MAX_NAME else None


def rows_of(chunks: Iterable[tuple[int, str | None, str]]) -> list[Row]:
    """The rows of amounts of the passages, given as (id, heading, text)."""
    rows = []
    for chunk_id, heading, text in chunks:
        lines, columns = text.splitlines(), frozenset()
        for line, following in zip(lines, [*lines[1:], ""], strict=True):
            if line.lstrip().startswith("|") and is_separator(following):
                columns = words(line)
                continue
            if not line.lstrip().startswith("|"):
                columns = frozenset()
            name = row_name(line)
            if name and words(name):
                share = AMOUNT.search(PERCENTAGE.sub("", line)) is None
                rows.append(Row(chunk_id, words(name), words(heading or "") | columns, share))
    return rows


def by_rows(chunks: Iterable[tuple[int, str | None, str]], question: str) -> list[int]:
    """The passages with a row the question names, the best first."""
    asked = words(question)
    share_asked = SHARE_ASKED.search(question) is not None
    rows = [row for row in rows_of(chunks) if share_asked or not row.share]
    holding = Counter(word for row in rows for word in row.name | row.heading)

    def weight(found: frozenset[str]) -> float:
        return sum(math.log(1 + len(rows) / holding[word]) for word in found)

    scores: dict[int, float] = {}
    for row in rows:
        said = weight(row.name & asked)
        cover = said / weight(row.name)
        if cover >= MIN_COVER:
            score = said * cover + HEADING_WEIGHT * weight(row.heading & asked)
            scores[row.chunk_id] = max(score, scores.get(row.chunk_id, 0.0))
    return sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))
