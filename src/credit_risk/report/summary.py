"""The summary of the report, written by the local LLM, with no number written by it.

The LLM gets the facts of the report, each value behind a placeholder such as
{return_on_equity} or {return_on_equity.previous}, and writes its text with placeholders
only. The code then puts the accepted values in (decision 003: the LLM never gives a
number). A draft is refused when it has a digit outside a placeholder, a placeholder that
does not exist, or words that recommend a loan decision; the LLM is asked once more with
the problems, then the analyst writes the summary.

A sentence about one ratio or key figure that says "increase" when it went down, or the
reverse, is a contradiction, and "from {revenue} to {revenue.previous}" puts the periods in
the wrong order: both are refused too. The words checked are directions only ("hausse",
"baisse"), not judgements ("amélioration"): a lower gearing is an improvement.

When the previous figures are not accepted, a draft that says there is no alert, or that a
ratio not compared rose or fell, is refused as well.
"""

import hashlib
import re
import time
from dataclasses import dataclass

from credit_risk.report.content import KEY_FIGURES, VERIFIED, Alert, Report
from credit_risk.report.texts import amount_text, ratio_text
from credit_risk.tracing import llm_span
from credit_risk.ui.texts import ENGLISH, FRENCH, word

PLACEHOLDER = re.compile(r"\{([a-z_]+)(\.previous)?\}")
DIGIT = re.compile(r"\d")
RECOMMENDATION = re.compile(
    r"\b(recommand\w*|recommend\w*|préconis\w*|octroi\w*|octroy\w*|accord\w*\s+(?:le|un|du|ce)"
    r"\s+(?:crédit|prêt|financement)|grant\w*|approuv\w*|approv(?:e|ed|al|ing)\b|rejet\w*|"
    r"reject\w*|refus\w*|avis (?:dé)?favorable|décision de crédit|credit decision|"
    r"should (?:lend|be granted|be refused))",
    re.IGNORECASE,
)
UP = re.compile(
    r"\b(hausse\w*|augment\w*|mont(?:e|ent|é|ée|és|ées)|progress\w*|accru\w*|accroiss\w*|increas\w*|rise[sn]?|rose|grew|"
    r"higher)\b",
    re.IGNORECASE,
)
DOWN = re.compile(
    r"\b(baisse\w*|diminu\w*|recul\w*|chut\w*|décroiss\w*|decreas\w*|declin\w*|fell|fall\w*|"
    r"drop\w*|lower)\b",
    re.IGNORECASE,
)
SENTENCE_END = re.compile(r"(?<=[.!?;])\s+")
# "from {revenue} to {revenue.previous}": the current value given as the starting point.
WRONG_ORDER = re.compile(
    r"\b(?:de|from)\s+\{([a-z_]+)\}[^.;]{0,120}?\b(?:à|to)\s+\{\1\.previous\}", re.IGNORECASE
)
NO_ALERT = re.compile(r"\b(?:aucune|pas d['’]|sans|no|without(?: any)?)\s*alert\w*", re.IGNORECASE)
THINKING_END = "</think>"
# A value written in the place of its name: "une forte hausse du {working_capital}".
ARTICLE = re.compile(r"(\bde la |\bde l['’]|\bdu |\ble |\bla |\bl['’]|\bthe )$", re.IGNORECASE)
CHANGE_OF = re.compile(
    r"\b(?:hausse|baisse|augmentation|diminution|recul|progression|rise|fall|increase|decrease"
    r"|drop) (?:de|of|in) $",
    re.IGNORECASE,
)
VOWEL = re.compile(r"[aeiouyéèêh]", re.IGNORECASE)
FEMININE = re.compile(r"(?:dette|marge|liquidit|couverture|capacit|rentabilit)", re.IGNORECASE)
NAME_WINDOW = 80  # characters before a value where its name is looked for
COMMON_WORDS = {"total", "ratio", "taux", "and", "with", "dans", "avec"}
FIGURE_NAMES = set(KEY_FIGURES)
ATTEMPTS = 2
COLON = {ENGLISH: ": ", FRENCH: " : "}

INSTRUCTIONS = {
    FRENCH: """\
Tu écris le résumé d'un rapport d'analyse financière pour un comité de crédit, en français,
en 4 à 6 phrases. Tu décris et tu expliques la situation de l'entreprise à partir des faits
donnés : liquidité, endettement, rentabilité, et leur évolution. Tu cites chaque alerte.

Règles strictes :
- N'écris JAMAIS de chiffre. Pour une valeur, écris son repère exactement comme donné,
  entre accolades, par exemple {current_ratio} ou {current_ratio.previous}.
- Écris toujours le nom d'une valeur juste avant son repère : « la liquidité générale est
  de {current_ratio} », jamais « le ratio {current_ratio} » seul.
- Une évolution va de la période précédente à la période actuelle : « la liquidité
  générale passe de {current_ratio.previous} à {current_ratio} ».
- N'utilise que les repères de la liste.
- Ne recommande jamais d'accorder ou de refuser un crédit, et ne donne aucun avis sur la
  décision : le comité décide.
- Écris du texte simple, sans titre ni liste.""",
    ENGLISH: """\
You write the summary of a financial analysis report for a credit committee, in English,
in 4 to 6 sentences. You describe and explain the company's position from the facts given:
liquidity, debt, profitability, and how they changed. You mention every alert.

Strict rules:
- NEVER write a digit. For a value, write its placeholder exactly as given, in braces,
  for example {current_ratio} or {current_ratio.previous}.
- Always write the name of a value just before its placeholder: "the current ratio is
  {current_ratio}", never "the ratio {current_ratio}" alone.
- A change goes from the previous period to the current one: "the current ratio went
  from {current_ratio.previous} to {current_ratio}".
- Use only the placeholders of the list.
- Never recommend granting or refusing a loan, and give no opinion on the decision: the
  committee decides.
- Write plain text, with no title and no list.""",
}


def prompt_version() -> str:
    """A short fingerprint of the instructions: it changes when they change, so each
    measured run says which prompt it measured."""
    text = "\n".join(INSTRUCTIONS[language] for language in sorted(INSTRUCTIONS))
    return hashlib.sha256(text.encode()).hexdigest()[:8]


def placeholder_values(report: Report, language: str) -> dict[str, str]:
    """Each placeholder the LLM may write, with the text the code puts in its place."""
    values = {}
    for figure in report.figures:
        values[figure.field] = f"{amount_text(figure.value)} TND"
        if figure.previous is not None:
            values[f"{figure.field}.previous"] = f"{amount_text(figure.previous)} TND"
    for ratio in report.ratios:
        if ratio.status != VERIFIED:
            continue
        values[ratio.id] = ratio_text(ratio.value, ratio.unit, language)
        if ratio.previous is not None:
            values[f"{ratio.id}.previous"] = ratio_text(ratio.previous, ratio.unit, language)
    return values


def direction(change: float | None) -> str:
    if change is None:
        return "no previous value"
    if change > 0:
        return "up"
    return "down" if change < 0 else "unchanged"


def facts(report: Report, language: str) -> str:
    """The question: the facts of the report, every value behind its placeholder. The
    values are shown too, so that the LLM can describe them, but it writes placeholders."""
    values = placeholder_values(report, language)
    lines = ["Key figures:"]
    for figure in report.figures:
        line = f"- {word(language, 'field', figure.field)}: {{{figure.field}}} = "
        line += values[figure.field]
        if figure.previous is not None:
            line += f"; previous period {{{figure.field}.previous}} = "
            line += values[f"{figure.field}.previous"]
        lines.append(line)
    lines.append("Ratios:")
    for ratio in report.ratios:
        if ratio.status != VERIFIED:
            continue
        line = f"- {word(language, 'ratio', ratio.id)}: {{{ratio.id}}} = {values[ratio.id]}"
        if ratio.previous is not None:
            line += f"; previous period {{{ratio.id}.previous}} = {values[ratio.id + '.previous']}"
            line += f"; {direction(ratio.change)}"
        lines.append(line)
    lines.append("Alerts:")
    alerts = [alert_fact(alert, language) for alert in report.alerts]
    if report.not_compared:
        alerts.append(
            "- comparison with the previous period impossible: its figures are not accepted by "
            "the analyst, so no change can be described"
        )
    lines += alerts or ["- none"]
    return "\n".join(lines)


def alert_fact(alert: Alert, language: str) -> str:
    kind = "field" if alert.subject in FIGURE_NAMES else "ratio"
    line = f"- {word(language, kind, alert.subject)} {{{alert.subject}}}: "
    line += alert.code.replace("_", " ")
    if alert.improved is None:
        return line
    return f"{line}, the position {'improves' if alert.improved else 'weakens'}"


def problems(template: str, report: Report, language: str) -> list[str]:
    """What makes a draft unusable; an empty list when it can be kept."""
    values = placeholder_values(report, language)
    found = []
    if not template.strip():
        found.append("empty summary")
    unknown = sorted(
        {m.group(0) for m in PLACEHOLDER.finditer(template)} - {"{" + name + "}" for name in values}
    )
    found += [f"unknown placeholder {name}" for name in unknown]
    if DIGIT.search(PLACEHOLDER.sub("", template)):
        found.append("digit outside a placeholder")
    found += [f"recommendation: {m.group(0)}" for m in RECOMMENDATION.finditer(template)]
    found += [f"contradiction: {name}" for name in contradictions(template, report)]
    found += [f"wrong order: {m.group(1)}" for m in WRONG_ORDER.finditer(template)]
    if report.not_compared and NO_ALERT.search(template):
        found.append("says there is no alert, but the comparison is impossible")
    found += [f"change not known: {name}" for name in unknown_changes(template, report)]
    return found


def answer_text(content: str) -> str:
    """The answer without the reasoning some models print before it, ended by </think>,
    even when they are asked not to think."""
    return content.rsplit(THINKING_END, 1)[-1].strip()


def contradictions(template: str, report: Report) -> list[str]:
    """Ratios and key figures described in the opposite direction of their change, in
    sentences about one of them only."""
    changes = {ratio.id: ratio.change for ratio in report.ratios if ratio.status == VERIFIED}
    for figure in report.figures:
        if figure.previous:
            changes[figure.field] = float((figure.value - figure.previous) / abs(figure.previous))
    found = []
    for sentence in SENTENCE_END.split(template):
        named = {m.group(1) for m in PLACEHOLDER.finditer(sentence)} & set(changes)
        if len(named) != 1:
            continue
        (name,) = named
        change = changes[name]
        up, down = bool(UP.search(sentence)), bool(DOWN.search(sentence))
        if change is not None and up != down and (up and change < 0 or down and change > 0):
            found.append(name)
    return found


def unknown_changes(template: str, report: Report) -> list[str]:
    """Ratios not compared, yet said to rise or fall in a sentence about them alone."""
    not_compared = {ratio.id for ratio in report.not_compared}
    found = []
    for sentence in SENTENCE_END.split(template):
        named = {m.group(1) for m in PLACEHOLDER.finditer(sentence)}
        if len(named) == 1 and named <= not_compared:
            if UP.search(sentence) or DOWN.search(sentence):
                found += named
    return found


def name_words(name: str, language: str) -> set[str]:
    """The words of a ratio's or figure's name that tell it apart: "Liquidité générale"
    -> {"liquidité", "générale"}."""
    kind = "field" if name in FIGURE_NAMES else "ratio"
    words = re.findall(r"\w+", word(language, kind, name).lower())
    return {w for w in words if len(w) >= 4 and w not in COMMON_WORDS} | {
        w for w in words if w.isupper() or w in ("roe", "roa", "ebe", "ebitda")
    }


def own_words(name: str, report: Report, language: str) -> set[str]:
    """The words of its name that no other ratio of the report has: "générale", and not
    "liquidité", for the current ratio; all its words when it has none of its own."""
    words = name_words(name, language)
    others = [name_words(ratio.id, language) for ratio in report.ratios if ratio.id != name]
    return words.difference(*others) or words


def values_named(template: str, report: Report, language: str) -> float | None:
    """The share of the values the summary writes with a word of their name in the few
    words before them; None without a value. A bare "{quick_ratio}" tells the reader
    nothing."""
    found = list(PLACEHOLDER.finditer(template))
    if not found:
        return None
    named = 0
    for match in found:
        before = template[max(0, match.start() - NAME_WINDOW) : match.start()].lower()
        named += any(w in before for w in name_words(match.group(1), language))
    return named / len(found)


def alerts_mentioned(template: str, report: Report) -> float | None:
    """The share of the alerts whose subject the summary names; None without alerts."""
    if not report.alerts:
        return None
    named = {m.group(1) for m in PLACEHOLDER.finditer(template)}
    return sum(alert.subject in named for alert in report.alerts) / len(report.alerts)


def fill(template: str, report: Report, language: str) -> str:
    """The summary with the accepted values in place of the placeholders. Where the LLM wrote
    a placeholder in the place of a name, the code writes the name as well: "une forte hausse
    du {working_capital}" gives "du fonds de roulement (-17 601 376 TND)". A value whose
    sentence does not name it gets its name too: a bare "0,02x" tells the reader nothing."""
    values = placeholder_values(report, language)
    written, end = "", 0
    named = set()  # (sentence, name) written by the code
    for match in PLACEHOLDER.finditer(template):
        written += template[end : match.start()]
        end = match.end()
        value = values.get(match.group(0)[1:-1], match.group(0))
        sentence = sentence_around(template, match.start())
        kind = "field" if match.group(1) in FIGURE_NAMES else "ratio"
        name = re.sub(r" \([^)]*\)", "", word(language, kind, match.group(1)))
        name = name if name[:2].isupper() else name[0].lower() + name[1:]
        if article := ARTICLE.search(written):
            written = written[: article.start()] + elided(article.group(0), name)
            written += f"{name} ({value})"
            named.add((sentence.start, match.group(1)))
        elif CHANGE_OF.search(written) and not match.group(2):
            written = written.rstrip().rsplit(" ", 1)[0]
            written += f" ({name}{COLON[language]}{value})"
            named.add((sentence.start, match.group(1)))
        elif (sentence.start, match.group(1)) in named or is_named(
            match.group(1), template[sentence], report, language
        ):
            written += value
        else:
            inside = written.endswith("(")
            written += f"{name}{COLON[language]}{value}" if inside else f"{value} ({name})"
            named.add((sentence.start, match.group(1)))
    return written + template[end:]


def is_named(name: str, sentence: str, report: Report, language: str) -> bool:
    said = PLACEHOLDER.sub("", sentence).lower()
    return any(own in said for own in own_words(name, report, language))


def sentence_around(template: str, position: int) -> slice:
    """The sentence of the template that holds a position."""
    start, end = 0, len(template)
    for gap in SENTENCE_END.finditer(template):
        if gap.end() <= position:
            start = gap.end()
        else:
            end = gap.start()
            break
    return slice(start, end)


def elided(article: str, name: str) -> str:
    """The article that goes with the name: "du " before "endettement" becomes "de l'", and
    before "dette nette" "de la "."""
    if article.lower() == "the ":
        return article
    of = article.lower().startswith("d")
    if VOWEL.match(name):
        right = "de l'" if of else "l'"
    elif FEMININE.match(name):
        right = "de la " if of else "la "
    else:
        right = "du " if of else "le "
    return right.capitalize() if article[0].isupper() else right


@dataclass(frozen=True)
class Draft:
    template: str  # as the LLM wrote it, with placeholders
    text: str | None  # filled in by the code; None when every attempt was refused
    problems: list[str]  # of the last attempt
    attempts: int
    seconds: float


class SummaryWriter:
    """Asks a model served by Ollama for the summary of a report."""

    def __init__(self, model: str, client) -> None:
        self.model = model
        self.client = client

    def write(self, report: Report, language: str = FRENCH) -> Draft:
        messages = [
            {"role": "system", "content": INSTRUCTIONS[language]},
            {"role": "user", "content": facts(report, language)},
        ]
        start = time.perf_counter()
        template, found = "", ["no answer"]
        for attempt in range(1, ATTEMPTS + 1):
            with llm_span("write_summary", {"model": self.model, "messages": messages}) as span:
                response = self.client.chat(
                    model=self.model,
                    messages=messages,
                    options={"temperature": 0},
                    think=False,
                )
                template = answer_text(response.message.content)
                found = problems(template, report, language)
                if span:
                    span.set_outputs({"summary": template, "problems": found})
                    span.set_attributes({"attempt": attempt})
            if not found:
                break
            messages += [
                {"role": "assistant", "content": template},
                {
                    "role": "user",
                    "content": "Rewrite it. Problems: " + "; ".join(found) + ". "
                    "Write no digit: only the placeholders of the list. A change goes from "
                    "the previous value to the current one.",
                },
            ]
        seconds = time.perf_counter() - start
        text = None if found else fill(template, report, language)
        return Draft(template, text, found, attempt, seconds)
