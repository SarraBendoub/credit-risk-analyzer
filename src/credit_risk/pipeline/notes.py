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

# A heading line: a note number ("Note 5", "5.", "3.1", "II-1", "VII.", "B)") followed by
# words, short, possibly as a Markdown heading. Long numbered lines are list items.
# Roman numerals and letters are capitals: "v" in "valeurs" is not a number.
HEADING = re.compile(
    r"^(?:#+\s*)?(?:(?i:note)\s+\d+[\s.:\-–]*|[IVX]+(?:\s*[-.]\s*\d+)*(?:\s*[-.):–]\s*|\s+)|"
    r"\d+(?:\.\d+)+\s+|\d+(?:\.\d+)*\s*[-.):–]\s*|[A-H]\s*[-.)]\s+)[A-Za-zÀ-ÿ«\"]"
)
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
    return bool(HEADING.match(line) or MARKDOWN_HEADING.match(line))


def clean_heading(line: str) -> str:
    return line.strip().lstrip("#").strip().rstrip(":").strip()


def add_passage(passages: list[Passage], number: int, heading: str | None, lines: list[str]):
    """Add the lines as a passage; a short piece of the same note on the same page joins
    the passage before it. A short passage under its own heading is kept: "Néant." is an
    answer. A short text before any heading is a page title ("Notes aux États
    Financiers"): it says nothing, and some embedding models rank such short texts first."""
    body = "\n".join(lines).strip()
    if not body or (heading is None and len(body) < MIN_PASSAGE):
        return
    last = passages[-1] if passages else None
    if len(body) < MIN_PASSAGE and last and (last.page_number, last.heading) == (number, heading):
        passages[-1] = Passage(number, heading, f"{last.text}\n{body}")
    else:
        passages.append(Passage(number, heading, body))


def split_notes(pages: list[tuple[int, str]], size: int = PASSAGE_SIZE) -> list[Passage]:
    """The passages of the notes pages, given as (page number, text) in page order; a
    passage is cut once it reaches `size` characters."""
    passages: list[Passage] = []
    heading: str | None = None
    for number, text in pages:
        lines: list[str] = []
        for raw in text.splitlines():
            line = raw.rstrip()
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
