"""Split the notes into passages for search, and give each passage its embedding.

A passage stays on one page, so that an answer can cite the page. It starts at a note
heading ("II-1 Immobilisations incorporelles", "VII. STOCK ...", "Note 5 : Stocks") or when
the previous passage is full, and keeps the heading of the note it belongs to, even when
the note continues on the next page: "Moins : amortissements" alone means little, under
"II-2 Immobilisations corporelles" it is clear. The heading is put before the text that
is embedded and searched.
"""

import logging
import re
from dataclasses import dataclass

# A heading line: a note number ("Note 5", "Note N°31", "Note N°13-14", "5.", "3.1", "II-1",
# "VII.", "B)", "B.10", "B-10", "R6 –", "AC07 & AC08 :") followed by words, short, possibly
# as a Markdown heading. Long numbered lines are list items. Roman numerals and letters are
# capitals: "v" in "valeurs" is not a number.
HEADING = re.compile(
    r"^(?:#+\s*)?(?:(?i:note)\s+(?:[Nn]\s*[°o]\s*)?\d+(?:\s*-\s*\d+)?[\s.:\-–]*|"
    r"[IVX]+(?:\s*[-.]\s*\d+)*(?:\s*[-.):–]\s*|\s+)|"
    r"\d+(?:\.\d+)+\s+|\d+(?:\.\d+)*\s*[-.):–]\s*|[A-H]\s*[-.)]\s+|"
    r"[A-Z]\s?[.-]\s?\d+(?:\.\d+)*\s+|"
    r"[A-Z]{1,3}\d+(?:\s*[&,]\s*[A-Z]{1,3}\d+)*\s*[-–.:)]\s*)"
    r"[A-Za-zÀ-ÿ«\"]"
)
# An amount printed with thousands points ("41.666 DT", "1.351.492"): not a note number.
AMOUNT_START = re.compile(r"^\d{1,3}(?:[.,]\d{3})+\b")
LETTER = re.compile(r"[A-Za-zÀ-ÿ]")
AMOUNT = re.compile(r"\d{1,3}(?:[ .,\u202f\xa0]\d{3})+")
MARKDOWN_HEADING = re.compile(r"^#+\s+\S")
MAX_HEADING_LENGTH = 90
PASSAGE_SIZE = 1200  # characters: about a paragraph or a small table
MIN_PASSAGE = 80  # a shorter piece of the same note on the same page joins the passage before


@dataclass(frozen=True)
class Passage:
    page_number: int
    heading: str | None
    text: str

    @property
    def searchable(self) -> str:
        """What is embedded and searched: the heading, then the text."""
        return f"{self.heading}\n{self.text}" if self.heading else self.text


def is_heading(line: str) -> bool:
    line = line.strip()
    if not line or len(line) > MAX_HEADING_LENGTH or re.search(r"\d[\d ]{3,}", line[6:]):
        return False  # empty, a sentence, or a table row with amounts
    if AMOUNT_START.match(line):
        return False
    return bool(HEADING.match(line) or MARKDOWN_HEADING.match(line))


def clean_heading(line: str) -> str:
    return line.strip().lstrip("#").strip().rstrip(":").strip()


def add_passage(passages: list[Passage], number: int, heading: str | None, lines: list[str]):
    """Add the lines as a passage; a short piece of the same note on the same page joins
    the passage before it. A short passage under its own heading is kept: "Néant." is an
    answer. A text without a letter is a page number; a short text before any heading is a
    page title ("Notes aux États Financiers"): they say nothing, and some embedding models
    rank such short texts first."""
    body = "\n".join(lines).strip()
    if not LETTER.search(body) or (heading is None and len(body) < MIN_PASSAGE):
        return  # nothing, a page number, or a page title
    last = passages[-1] if passages else None
    if len(body) < MIN_PASSAGE and last and (last.page_number, last.heading) == (number, heading):
        passages[-1] = Passage(number, heading, f"{last.text}\n{body}")
    else:
        passages.append(Passage(number, heading, body))


EDGE_LINES = 3  # running headers and footers are among the first or last lines of a page


def edge_key(line: str) -> str:
    """A line without its digits: "13 | P a g e" and "14 | P a g e" are the same footer."""
    return re.sub(r"\d+", "#", line.strip().lower())


def running_lines(pages: list[tuple[int, str]]) -> set[str]:
    """The headers and footers repeated on most notes pages (at least 3): the company name,
    "Notes aux états financiers", "Rapport ... 13 | Page"."""
    counts: dict[str, int] = {}
    for _, text in pages:
        lines = [line for line in text.splitlines() if line.strip()]
        edges = lines[:EDGE_LINES] + lines[-EDGE_LINES:]
        # A line with an amount ("Total 12 345 678") is never a running line: no figure is
        # dropped.
        for key in {edge_key(line) for line in edges if not AMOUNT.search(line)}:
            if len(LETTER.findall(key)) >= 10:
                counts[key] = counts.get(key, 0) + 1
    least = max(3, len(pages) // 2)
    return {key for key, count in counts.items() if count >= least}


def split_notes(pages: list[tuple[int, str]], size: int = PASSAGE_SIZE) -> list[Passage]:
    """The passages of the notes pages, given as (page number, text) in page order; a
    passage is cut once it reaches `size` characters. Running headers and footers are left
    out."""
    passages: list[Passage] = []
    heading: str | None = None
    running = running_lines(pages)
    for number, text in pages:
        lines: list[str] = []
        for raw in text.splitlines():
            line = raw.rstrip()
            if edge_key(line) in running:
                continue
            if is_heading(line):
                add_passage(passages, number, heading, lines)
                lines = []
                heading = clean_heading(line)
                continue
            if line.strip():
                lines.append(line)
            if sum(len(x) + 1 for x in lines) >= size:
                add_passage(passages, number, heading, lines)
                lines = []
        add_passage(passages, number, heading, lines)
    return passages


EMBED_BATCH = 32
log = logging.getLogger(__name__)


def embed(texts: list[str], client, model: str) -> list[list[float]] | None:
    """The embedding of each text, computed by a local model served by Ollama; None when
    the model cannot be reached, so that the notes are still searched by their words."""
    vectors: list[list[float]] = []
    try:
        for start in range(0, len(texts), EMBED_BATCH):
            response = client.embed(model=model, input=texts[start : start + EMBED_BATCH])
            vectors.extend(list(vector) for vector in response.embeddings)
    except Exception as error:  # Ollama stopped, model missing: search by words only
        log.warning("Notes not embedded with %s: %s", model, error)
        return None
    return vectors
