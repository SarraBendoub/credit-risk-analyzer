"""Compare the amounts of an answer with where the tools give them: the page, the year and
the unit. A number can be in the document and still be wrong in the answer: "32 036 485 kDT"
for an amount in dinars of the year before (Unimed) passed the check on the number alone.
"""

import json
import re
from dataclasses import dataclass, field

from credit_risk.agent.dated import years_of

GROUPED = r"\d{1,3}(?:[\u202f\xa0 .]\d{3})+(?:,\d+)?(?!\d)"
ANY_NUMBER = rf"{GROUPED}|\d+(?:[.,]\d+)?"
SCALE = re.compile(rf"({ANY_NUMBER})\s*(kdt|ktnd|mdt|mtnd|milliers?\b|millions?\b)", re.IGNORECASE)
DINARS = re.compile(rf"({ANY_NUMBER})\s*(?:dt|tnd|dinars?)\b", re.IGNORECASE)
# A table whose title gives its scale: "Chiffre d'affaires (En kDT)".
SCALED_TABLE = re.compile(
    r"\ben\s+(?:kdt|ktnd|mdt|milliers|millions)|montants?\s*\((?:en\s+)?[km]dt\)", re.IGNORECASE
)
OTHER_CURRENCY = re.compile(r"\b(DZD|DA|MAD|EUR|USD|euros?|dollars?)\b|€|\$", re.IGNORECASE)
YEAR = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")
PAGE = re.compile(r"\bpages?\s+(\d+(?:\s*(?:,|et|and|-|à)\s*\d+)*)", re.IGNORECASE)
MIN_DIGITS = 4  # shorter numbers (rates, counts) are on many pages for other reasons


def digits_of(number: str) -> str:
    """The number to compare, without separators nor sign: "(1 234,5)" gives "1234.5"."""
    number = re.sub(r"[^\d.,\u202f\xa0 ]", "", number).strip()
    if re.search(r"\d[\u202f\xa0 .]\d{3}(?:\D|$)", number):
        number = re.sub(r"[\u202f\xa0 .]", "", number)
    return number.replace(",", ".")


def is_amount(number: str) -> bool:
    return len(number.split(".")[0]) >= MIN_DIGITS and not YEAR.fullmatch(number)


RUN = re.compile(r"\d{1,3}(?:[\u202f\xa0 .]\d{3})+(?!\d)(?:,\d+)?")


def numbers_of(text: str) -> set[str]:
    """The numbers a source text can hold. Two amounts side by side in a table look like one
    ("104 593 532 104 593 531"): every amount of up to nine digits, or ten, that the
    groups can make is taken, never the whole run."""
    found = set()
    for match in re.findall(ANY_NUMBER, text):
        if not RUN.fullmatch(match):
            found.add(digits_of(match))
            continue
        whole, _, decimals = match.partition(",")
        groups = re.split(r"[\u202f\xa0 .]", whole)
        if re.fullmatch(r"\d{1,3}\.\d{3}", whole):
            found.add(whole)  # "2.450 MDT" can be 2,450 million
        if len(set(re.sub(r"\d", "", whole))) > 1:
            # Telnet: "25 921 638.521", the point before the millimes.
            found |= {"".join(groups), "".join(groups[:-1]) + "." + groups[-1]}
        for start, first in enumerate(groups):
            if first.startswith("0") and first != "0":
                continue
            for size in range(1, 5 if len(first) == 1 else 4):
                if start + size > len(groups):
                    break
                number = "".join(groups[start : start + size])
                found.add(number)
                if decimals and start + size == len(groups):
                    found.add(f"{number}.{decimals}")
    return found


@dataclass
class Sources:
    """What the tool results say of each number."""

    pages: dict[str, set[int]] = field(default_factory=dict)
    years: dict[str, set[str]] = field(default_factory=dict)
    scaled: set[str] = field(default_factory=set)  # given in thousands or millions
    plain: set[str] = field(default_factory=set)  # given in dinars, or without a unit
    text: str = ""

    def add_figure(self, item: dict) -> None:
        for key in ("printed", "dinars"):
            if not item.get(key):
                continue
            number = digits_of(str(item[key]))
            self.pages.setdefault(number, set()).add(item["page"])
            if item.get("period_end"):
                self.years.setdefault(number, set()).add(str(item["period_end"])[:4])
            in_dinars = key == "dinars" or item.get("unit") in (None, "dinar")
            (self.plain if in_dinars else self.scaled).add(number)

    def add_passage(self, item: dict) -> None:
        text = item["text"]
        for number in numbers_of(text):
            self.pages.setdefault(number, set()).add(item["page"])
        scaled = {digits_of(number) for number, _ in SCALE.findall(text)}
        self.scaled |= numbers_of(text) if SCALED_TABLE.search(text) else scaled
        self.plain |= numbers_of(text) - scaled
        dated = years_of([text])
        for amount, year in dated:
            self.years.setdefault(digits_of(amount), set()).add(year)
        # The same number elsewhere in the note has no year the code can tell.
        undated = numbers_of(re.sub(r"[^\n;:]*\[\d{4}\]", " ", text))
        for number in undated:
            self.years.setdefault(number, set()).add("?")


def sources_of(results: list[str]) -> Sources:
    sources = Sources(text=" ".join(results))

    def read(item) -> None:
        if isinstance(item, list):
            for one in item:
                read(one)
        elif isinstance(item, dict):
            if "printed" in item:
                sources.add_figure(item)
            elif "text" in item and "page" in item:
                sources.add_passage(item)
            else:
                for value in item.values():
                    read(value)

    for result in results:
        try:
            read(json.loads(result))
        except ValueError:  # an error message, not facts
            continue
    return sources


# The end of a sentence or of a list line; the end is kept to rebuild the text.
SENTENCE = re.compile(r"((?<=[a-zà-ÿ\])»\d])[.;](?=\s)|\n)", re.IGNORECASE)
AFTER_NUMBER = r"(?:\s*(?:DT|TND|dinars?|[km]DT)\b)?"


def cited_in(text: str) -> set[int]:
    return {int(n) for pages in PAGE.findall(text) for n in re.findall(r"\d+", pages)}


def corrected(answer: str, results: list[str]) -> str:
    """The answer with the unit and the page of its amounts as their source gives them.

    The code knows both for sure, so it writes them instead of refusing a right amount: an
    amount printed in dinars and given in "kDT" or "DZD" gets "DT", and an amount that is on
    none of the pages cited in its sentence gets its own page."""
    sources = sources_of(results)

    def in_dinars(match: re.Match) -> str:
        number = digits_of(match[1])
        plain = number in sources.plain and number not in sources.scaled
        return f"{match[1]} DT" if plain and is_amount(number) else match.group()

    answer = SCALE.sub(in_dinars, answer)
    if not re.search(r"\b(?:DZD|DA)\b", sources.text):
        answer = re.sub(r"(?<=\d )(?:DZD|DA)\b", "DT", answer)
    parts = SENTENCE.split(answer)
    for index in range(0, len(parts), 2):
        cited = cited_in(parts[index])
        text = PAGE.sub(" ", parts[index])
        for printed in dict.fromkeys(re.findall(ANY_NUMBER, text)):
            pages = sources.pages.get(digits_of(printed))
            if cited and pages and is_amount(digits_of(printed)) and not cited & pages:
                place = rf"(?<![\d.,]){re.escape(printed)}{AFTER_NUMBER}"
                found = re.search(place, parts[index])
                if found:
                    end = found.end()
                    page = f" (page {min(pages)})"
                    parts[index] = parts[index][:end] + page + parts[index][end:]
    return "".join(parts)


def source_problems(answer: str, results: list[str]) -> list[str]:
    """Why the amounts of an answer do not say what their source says, for what the code
    cannot correct: the unit of a scaled amount, the currency and the year."""
    sources = sources_of(results)
    problems = []
    for match in DINARS.finditer(answer):
        number = digits_of(match[1])
        if number in sources.scaled and number not in sources.plain:
            problems.append(f"{match[1]} est en milliers ou millions : recopie son unité.")
    for match in OTHER_CURRENCY.finditer(answer):
        currency = match.group()
        end = r"(?!\w)" if currency.isupper() and len(currency) == 2 else ""  # "DA", not "date"
        wording = re.escape(currency.lower().removesuffix("s"))
        if not re.search(rf"(?<!\w){wording}{end}", sources.text, re.IGNORECASE):
            problems.append(f"La monnaie est le dinar tunisien (DT), pas « {currency} ».")
    latest = max((y for years in sources.years.values() for y in years if y != "?"), default="")
    whole = set(YEAR.findall(PAGE.sub(" ", answer)))
    for sentence in SENTENCE.split(answer)[::2]:
        text = PAGE.sub(" ", sentence)
        said = set(YEAR.findall(text))
        for printed in re.findall(ANY_NUMBER, text):
            number = digits_of(printed)
            if not is_amount(number):
                continue
            years = sources.years.get(number, set())
            if not years or "?" in years:
                continue
            given = ", ".join(sorted(years))
            if (len(said) == 1 and not said & years) or (
                not said and latest not in years and not whole & years
            ):
                problems.append(f"{printed} est le montant de {given} : écris la bonne année.")
    return list(dict.fromkeys(problems))
