"""Detect what a document is about: company, period, unit, columns, and what to warn about.

Everything here is read from text with rules, so each result can be traced to a line of the
document. The cover page of statements published by the Conseil du Marché Financier
follows one layout: a title ("ETATS FINANCIERS CONSOLIDES", "... INTERMEDIAIRES"), the
company name, its head office, then a sentence such as "... ses états financiers arrêtés
au 31 décembre 2024". The unit and the columns are read from the statement pages.
"""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from credit_risk.pipeline.statements import NOTES, OTHER

# Column types. Ratios use "real" values by default (decision 001).
REAL = "real"
ADJUSTMENT = "adjustment"
PRO_FORMA = "pro_forma"
VARIATION = "variation"  # the difference between two periods, not a period of its own

# Units, saved in document.unit.
DINAR = "dinar"
THOUSAND_DINARS = "thousand_dinars"
MILLION_DINARS = "million_dinars"
# Values are stored as printed; this turns them into dinars for checks and ratios.
UNIT_FACTORS = {DINAR: 1, THOUSAND_DINARS: 1_000, MILLION_DINARS: 1_000_000}

# Warning codes, saved in document.warnings.
INTERIM = "interim"
CONSOLIDATED = "consolidated"
PRO_FORMA_DOCUMENT = "pro_forma"
FINANCIAL_SECTOR = "financial_sector"
DRAFT = "draft"
COMPANY_NOT_FOUND = "company_not_found"
PERIOD_NOT_FOUND = "period_not_found"
UNIT_NOT_FOUND = "unit_not_found"
UNIT_UNCLEAR = "unit_unclear"
COLUMNS_NOT_FOUND = "columns_not_found"
COLUMN_DATES_REPEATED = "column_dates_repeated"

MONTHS = {
    "janvier": 1, "janv": 1, "jan": 1,
    "fevrier": 2, "fevr": 2, "fev": 2,
    "mars": 3, "mar": 3,
    "avril": 4, "avr": 4,
    "mai": 5,
    "juin": 6,
    "juillet": 7, "juil": 7,
    "aout": 8,
    "septembre": 9, "sept": 9, "sep": 9,
    "octobre": 10, "oct": 10,
    "novembre": 11, "nov": 11,
    "decembre": 12, "dec": 12,
}  # fmt: skip
MONTH_NAMES = "|".join(sorted(MONTHS, key=len, reverse=True))

# A date in a column header or a sentence, in the forms found in the documents:
# 31/12/2024, 31.12.2024, 31-déc-22, 31 décembre 2024, or a year alone (2024, "2 023").
DATE = (
    r"(?P<day>\d{1,2})[/.\-](?P<month>\d{1,2})[/.\-](?P<year>\d{4}|\d{2})\b"
    rf"|(?P<wday>\d{{1,2}})(?:er)?[\s\-]+(?P<wmonth>{MONTH_NAMES})\.?[\s\-]+(?P<wyear>\d{{4}}|\d{{2}})\b"
    r"|\b(?P<year_alone>(?:19|20)\d{2}|2 0\d{2})\b"
)
COLUMN_KEYWORD = (
    r"(?P<adjustment>ajustements?|retraitements?)"
    r"|(?P<pro_forma>pro[\s\-]?forma)"
    r"|(?P<variation>variations?|\bvar\b\.?)"  # "Var." (GIF Filter scan)
)
DATE_ALONE = re.compile(re.sub(r"\?P<\w+>", "?:", DATE))
HEADER_TOKEN = re.compile(rf"{DATE}|{COLUMN_KEYWORD}")
# "Exercice de 12 mois clos le 31 Décembre 2025" (Cellcom): a length, not an amount.
DURATION = re.compile(r"\b\d{1,2} mois\b")
# What is left of "au 31 Décembre" when the year is not beside it: the OCR of Alkimia puts the
# title of the year columns above "Notes" too ("au 31 Décembre - Notes").
DAY_WITHOUT_YEAR = re.compile(rf"\b\d{{1,2}}(?:er)?[\s\-]+(?:{MONTH_NAMES})\b")
PERIOD_RANGE = re.compile(r"\bdu\b.*\bau\b")  # "Période du 01/01/2025 au 31/12/2025"

COVER_PERIOD = re.compile(
    rf"\b(?:arretee?s?|close?s?|cloture|clotures?)\s+(?:le\s+|au\s+|a la date du\s+)?(?:{DATE})"
)
COVER_TITLE = re.compile(
    r"^(?:avis (?:des|de) societes|etats? financiers?\b.*|draft|page\b.*|\d+)$"
)
HEAD_OFFICE = re.compile(r"\s*[-–]?\s*\b(?:si[eè]ge|siege)\b.*$", re.IGNORECASE)
ADDRESS = re.compile(
    r"\bsiege\b|^\d+\s*[-–,]|\b(?:rue|avenue|route|boulevard|zone industrielle|z\.?i|b\.?p)\b"
)
PUBLISHER = re.compile(r"\b(?:la societe|le groupe|la compagnie)\s+(.{2,80}?),?\s+publie\b")

UNIT = re.compile(
    r"\ben\s+(?P<scale>milliers?|millions?|mille)?\s*(?:de\s+)?(?:dinars?|dt|tnd)\b"
    r"|\b(?P<short>kdt|ktnd)\b"
)

INTERIM_TITLE = re.compile(
    r"\b(?:etats financiers|bilan|etat de resultat)(?: \w+){0,3} intermediaires?\b"
)
CONSOLIDATED_TITLE = re.compile(
    r"\b(?:etats financiers|bilan|etat de resultat)(?: \w+){0,3} consolide"
)
PRO_FORMA_TITLE = re.compile(r"\bpro[\s\-]?forma\b")
FINANCIAL_SECTOR_NAME = re.compile(
    r"\b(?:banque|bank|leasing|assurances?|reassurance|sicav|factoring|microfinance"
    r"|etablissement de credit|intermediaire en bourse)\b"
)
DRAFT_LINE = re.compile(r"^(?:draft|projet)$")


@dataclass(frozen=True)
class Column:
    """One column of numbers in a statement: what it holds and the date it describes."""

    type: str
    period_end: date | None

    def as_json(self) -> dict:
        return {"type": self.type, "period_end": self.period_end and self.period_end.isoformat()}


@dataclass
class Metadata:
    company: str | None = None
    period_end: date | None = None
    unit: str | None = None
    columns: dict[int, list[Column]] = field(default_factory=dict)  # page number -> columns
    warnings: list[str] = field(default_factory=list)


def plain(text: str) -> str:
    """Lower case, without accents, markup or repeated spaces, to compare wordings."""
    text = text.replace("’", "'").replace("￾", " ")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"[#|*]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def lines_of(text: str) -> list[str]:
    """The non-empty lines of a page, as plain text."""
    return [line for line in (plain(raw) for raw in text.splitlines()) if line]


def to_date(match: re.Match, default: date | None = None) -> date | None:
    """Turn a DATE match into a date. A year alone takes its day and month from `default`."""
    try:
        if match["day"]:
            year, month, day = int(match["year"]), int(match["month"]), int(match["day"])
        elif match["wday"]:
            year, month, day = int(match["wyear"]), MONTHS[match["wmonth"]], int(match["wday"])
        else:
            year = int(match["year_alone"].replace(" ", ""))
            month, day = (default.month, default.day) if default else (12, 31)
        if year < 100:
            year += 2000
        return date(year, month, day)
    except ValueError:  # 31/02 or a misread number
        return None


def company_name(cover: str) -> str | None:
    """The company name on the cover page: the line after the titles, just above the head
    office ("Siège social") or the address. Without that layout, the name in the sentence
    "La société X publie ...". None when page 1 is not such a cover, rather than a wrong name.
    """
    lines = []
    for raw in cover.splitlines():
        line = re.sub(r"[#|*]|<!--.*?-->", " ", raw).replace("\ufffe", " ")
        line = re.sub(r"\s+", " ", line).strip()
        if line:
            lines.append(line)
    first = next((i for i, line in enumerate(lines) if not COVER_TITLE.match(plain(line))), None)
    if first is not None and any(ADDRESS.search(plain(line)) for line in lines[first : first + 3]):
        name = HEAD_OFFICE.sub("", lines[first]).strip(" -–,")
        if re.search(r"[A-Za-z]", name) and len(name) <= 120:
            return name
    publisher = PUBLISHER.search(plain(cover))
    return publisher.group(1).strip(" ,").upper() if publisher else None


def cover_period_end(cover: str) -> date | None:
    """The period end date in the cover sentence: "... arrêtés au 31 décembre 2024"."""
    match = COVER_PERIOD.search(plain(cover))
    return to_date(match) if match else None


def without_spanning_title(line: str) -> str:
    """A table row whose cells all start with the same title, without that title.

    Docling writes a two-level header as "title - column". When the title above the columns
    is the page title, every cell repeats its date: "Bilan arrêté au 31 Décembre 2020 -
    31 décembre 2019" (SFBT-like scan). Only the column part must be read.
    """
    if not line.lstrip().startswith("|"):
        return line
    cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
    filled = [cell for cell in cells if cell]
    if len(filled) < 2:
        return line
    for title in (min(filled, key=len), filled[0].split(" - ")[0]):
        if all(cell == title or cell.startswith(f"{title} - ") for cell in filled):
            kept = [cell.removeprefix(title).removeprefix(" - ") for cell in cells]
            return "| " + " | ".join(kept) + " |"
    return line


def without_repeated_header(line: str) -> str:
    """A table row where the cell that holds all the dates is written once: a header read as
    one cell over two columns is repeated in each ("31/12/2024 31/12/2023", SIAME)."""
    if not line.lstrip().startswith("|"):
        return line
    kept: list[str] = []
    for cell in (cell.strip() for cell in line.strip().strip("|").split("|")):
        if kept and cell == kept[-1] and len(re.findall(DATE_ALONE, plain(cell))) > 1:
            continue
        kept.append(cell)
    return "| " + " | ".join(kept) + " |"


def merged_rows(page: str) -> str:
    """The table rows whose cells all hold the same text, each written once."""
    merged = []
    for line in page.splitlines():
        if line.lstrip().startswith("|"):
            cells = {cell.strip() for cell in line.strip().strip("|").split("|")}
            if len(cells) == 1:
                merged.append(cells.pop())
    return "\n".join(merged)


def without_repeated_years(tokens: list[re.Match], line: str) -> list[re.Match]:
    """The header tokens without a year that only announces the full date after it: one
    column titled "2022 Au 31/12/2022" (TPR) is one date, not two."""
    kept = []
    for index, token in enumerate(tokens):
        following = tokens[index + 1] if index + 1 < len(tokens) else None
        if token["year_alone"] and following and (following["day"] or following["wday"]):
            between = line[token.end() : following.start()]
            year, full = to_date(token), to_date(following)
            if re.fullmatch(r"\s*-?\s*(?:au|le)?\s*", between) and full and year.year == full.year:
                continue
        kept.append(token)
    return kept


def header_columns(page: str, default_period: date | None) -> list[Column] | None:
    """The columns of a statement page, read from its header line.

    The header is the first line with at least two dates and no other number. When the next
    line holds column words ("Pro Forma", "Ajustement"), it is part of the header. The column
    right after an adjustment column is the pro forma one: real + adjustment = pro forma.

    OCR can merge the whole header into one cell: "Exercices clos le Notes 31/12/2021
    31/12/2020" (Servicom scan). It looks like a page title, so it is read only when the
    page has no other header.

    A sentence above the table can hold two dates as well ("états financiers arrêtés au 31
    décembre 2020 ... en date du 26 décembre 2022", GIF Filter): the rows of the tables are
    read first.
    """
    lines = [without_repeated_header(without_spanning_title(line)) for line in page.splitlines()]
    in_tables = "\n".join(line for line in lines if line.lstrip().startswith("|"))
    return (
        columns_in(lines_of(in_tables), default_period)
        or columns_in(lines_of("\n".join(lines)), default_period)
        or columns_in(lines_of(merged_rows(page)), default_period)
    )


def columns_in(lines: list[str], default_period: date | None) -> list[Column] | None:
    """The columns of the first line that is a header, None when no line is."""
    for index, line in enumerate(lines):
        line = DURATION.sub(" ", line)
        if PERIOD_RANGE.search(line):
            continue
        tokens = without_repeated_years(list(HEADER_TOKEN.finditer(line)), line)
        dates = [token for token in tokens if token["adjustment"] is None
                 and token["pro_forma"] is None and token["variation"] is None]  # fmt: skip
        others = DAY_WITHOUT_YEAR.sub(" ", HEADER_TOKEN.sub(" ", line))
        if len(dates) < 2 or re.search(r"\d", others):
            continue
        following = lines[index + 1] if index + 1 < len(lines) else ""
        if re.search(COLUMN_KEYWORD, following):
            tokens += HEADER_TOKEN.finditer(following)
        return columns_from_tokens(tokens, default_period)
    return None


def columns_from_tokens(tokens: list[re.Match], default_period: date | None) -> list[Column]:
    columns: list[Column] = []
    after_adjustment = False
    for token in tokens:
        if token["adjustment"]:
            previous = columns[-1].period_end if columns else default_period
            columns.append(Column(ADJUSTMENT, previous))
            after_adjustment = True
        elif token["variation"]:
            columns.append(Column(VARIATION, None))
        elif token["pro_forma"]:
            continue  # placed by the adjustment rule above
        else:
            column_type = PRO_FORMA if after_adjustment else REAL
            columns.append(Column(column_type, to_date(token, default_period)))
            after_adjustment = False
    return columns


def find_unit(pages: list[str]) -> tuple[str | None, bool]:
    """The unit written on the statement pages, and whether the pages disagree."""
    found: Counter[str] = Counter()
    for page in pages:
        for match in UNIT.finditer(plain(page)):
            scale = match["scale"] or ""
            if scale.startswith(("millier", "mille")) or match["short"]:
                found[THOUSAND_DINARS] += 1
            elif scale.startswith("million"):
                found[MILLION_DINARS] += 1
            else:
                found[DINAR] += 1
    if not found:
        return None, False
    return found.most_common(1)[0][0], len(found) > 1


def detect_metadata(texts: list[str], kinds: list[str]) -> Metadata:
    """Read the metadata of a document from its page texts and page kinds (classify_pages)."""
    cover = texts[0] if texts else ""
    statement_pages = [
        number for number, kind in enumerate(kinds, start=1) if kind not in (OTHER, NOTES)
    ]
    titles = (
        plain(cover)
        + " "
        + " ".join(" ".join(lines_of(texts[number - 1])[:12]) for number in statement_pages)
    )
    metadata = Metadata(company=company_name(cover), period_end=cover_period_end(cover))

    previous: dict[str, list[Column]] = {}
    repeated_dates = False
    for number in statement_pages:
        columns = header_columns(texts[number - 1], metadata.period_end)
        kind = kinds[number - 1]
        if columns and has_repeated_dates(columns):
            # A typing error in the header ("30/06/2024 30/06/2024 31/12/2024"): take the
            # columns of the statement page before, when they have the same number of columns.
            repeated_dates = True
            earlier = next(reversed(previous.values()), None)
            if earlier and len(earlier) == len(columns):
                columns = earlier
        # A continuation page or a page without a header has the columns seen before it.
        columns = columns or previous.get(kind) or next(iter(previous.values()), None)
        if columns:
            previous[kind] = columns
            metadata.columns[number] = columns

    if metadata.period_end is None:  # fall back on the first column of the first statement
        first = next(iter(metadata.columns.values()), [])
        metadata.period_end = next((c.period_end for c in first if c.type == REAL), None)

    metadata.unit, unclear = find_unit([texts[number - 1] for number in statement_pages])
    metadata.warnings = warnings_for(metadata, cover, titles, unclear, bool(statement_pages))
    if repeated_dates:
        metadata.warnings.append(COLUMN_DATES_REPEATED)
    return metadata


def has_repeated_dates(columns: list[Column]) -> bool:
    dates = [column.period_end for column in columns if column.type == REAL]
    return len(dates) != len(set(dates))


def warnings_for(
    metadata: Metadata, cover: str, titles: str, unit_unclear: bool, has_statements: bool
) -> list[str]:
    warnings = []
    if INTERIM_TITLE.search(titles):
        warnings.append(INTERIM)
    if CONSOLIDATED_TITLE.search(titles):
        warnings.append(CONSOLIDATED)
    has_pro_forma_column = any(
        column.type == PRO_FORMA for columns in metadata.columns.values() for column in columns
    )
    if PRO_FORMA_TITLE.search(titles) or has_pro_forma_column:
        warnings.append(PRO_FORMA_DOCUMENT)
    if FINANCIAL_SECTOR_NAME.search(plain(metadata.company or "")):
        warnings.append(FINANCIAL_SECTOR)
    if any(DRAFT_LINE.match(line) for line in lines_of(cover)[:5]):
        warnings.append(DRAFT)
    if metadata.company is None:
        warnings.append(COMPANY_NOT_FOUND)
    if metadata.period_end is None:
        warnings.append(PERIOD_NOT_FOUND)
    if metadata.unit is None:
        warnings.append(UNIT_NOT_FOUND)
    elif unit_unclear:
        warnings.append(UNIT_UNCLEAR)
    if has_statements and not metadata.columns:
        warnings.append(COLUMNS_NOT_FOUND)
    return warnings
