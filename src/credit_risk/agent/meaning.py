"""What an amount of the notes is, beyond its value: a guarantee given or received, a debt to
the banks or to the State, an event or the absence of information.

A small LLM copies the right number and says the wrong thing about it: the discounted bills
of a company given as its mortgages, a guarantee received given as granted. The code reads
the side of each commitment in the note, writes it beside the line for the LLM, and refuses
an answer that says the contrary.
"""

import json
import re

from credit_risk.agent.sources import (
    ANY_NUMBER,
    PAGE,
    SENTENCE,
    digits_of,
    is_amount,
    numbers_of,
)

OVERDRAFTS = "bank_overdrafts_and_other_financial_liabilities"
GIVEN, RECEIVED, MUTUAL = "engagement donné", "engagement reçu", "engagement réciproque"
SIDES = [
    (re.compile(r"engagements?\s+(?:hors bilan\s+)?donn", re.IGNORECASE), GIVEN),
    (re.compile(r"engagements?\s+(?:hors bilan\s+)?re[cç]u", re.IGNORECASE), RECEIVED),
    (re.compile(r"engagements?\s+r[ée]ciproque", re.IGNORECASE), MUTUAL),
]
NOTHING = re.compile(r"\bn[ée]ant\b", re.IGNORECASE)
NOTHING_TWICE = re.compile(r"\bn[ée]ant\b(?:\s+n[ée]ant\b)+", re.IGNORECASE)
# "Néant." on a line of its own, maybe with words but no number: "Engagements reçus : Néant"
# is not one.
SAID_NOTHING = re.compile(r"^[ \t*\-•]*n[ée]ant\b[^\d\n]*$", re.IGNORECASE | re.MULTILINE)
ESCOMPTE = re.compile(r"escompt", re.IGNORECASE)
SAID_RECEIVED = re.compile(r"\bre[cç]ue?s?\b|\breceived\b|bénéfici|en faveur de la société", re.I)
ASKED_GIVEN = re.compile(r"\bdonn|accord|\bgive|\bgave\b|\bgiven\b", re.IGNORECASE)
SAID_DISCOUNTED = re.compile(r"escompt|discounted", re.IGNORECASE)
GUARANTEE = re.compile(r"garanti|hypoth|nantissement|guarantee|mortgage", re.IGNORECASE)
STATE_DEBT = re.compile(
    r"dettes?\s+(?:envers|fiscales?)[^\n]*(?:[ée]tat|fiscal)|reconnaissances? de dettes? fiscales?"
    r"|\bcnss\b",
    re.IGNORECASE,
)
SAID_STATE = re.compile(r"\b[ée]tat\b|\bcnss\b|fiscal|\bstate\b|\btax", re.IGNORECASE)
NOT_REFLECTED = re.compile(r"ne\s+refl[èe]tent\s+pas\s+les\s+[ée]v[èée]nements", re.IGNORECASE)
NO_EVENT = re.compile(
    r"\baucun(?:e)?\s+(?:fait|[ée]v[èée]nement)|pas (?:d'|d.)[ée]v[èée]nement"
    r"|no (?:significant )?event|(?:^|\n)\s*non\b",
    re.IGNORECASE,
)
SAID_NOTHING_HAPPENED = re.compile(
    r"\baucun|n['’]a pas (?:enregistr|connu)|n['’]ont pas|pas (?:eu|surven)|sans [ée]v[èée]nement",
    re.IGNORECASE,
)
LATER = re.compile(r"post[ée]rieur", re.IGNORECASE)
ABOUT_LATER = re.compile(
    r"apr[èe]s\s+la\s+(?:fin|cl[ôo]ture)|post[ée]rieur|surven|after the", re.IGNORECASE
)


def is_commitments(text: str) -> bool:
    """Whether the note has the table of commitments, with at least two of its sides."""
    return len({side for wording, side in SIDES if wording.search(text)}) >= 2


def side_of(text: str) -> str | None:
    return next((side for wording, side in SIDES if wording.search(text)), None)


def with_sides(text: str, heading: str | None = None) -> str:
    """The note with the side of each commitment beside its line: "Cautions 248 250
    [engagement reçu]", and "Néant" written once per line. A note can hold one side only,
    told by its heading ("Engagements reçus")."""
    side = side_of(heading or "")
    if side is None and not is_commitments(text):
        return text
    lines = []
    for line in text.split("\n"):
        line = NOTHING_TWICE.sub("Néant", line)
        found = side_of(line)
        if found:
            side = found
        elif side and (NOTHING.search(line) or any(map(is_amount, numbers_of(line)))):
            line = f"{line.rstrip()} [{side}]"
        lines.append(line)
    return "\n".join(lines)


def passages(results: list[str]) -> list[dict]:
    found = []
    for result in results:
        try:
            items = json.loads(result)
        except ValueError:  # an error message, not facts
            continue
        if isinstance(items, list):
            found += [item for item in items if isinstance(item, dict) and "text" in item]
    return found


def amounts_in(text: str) -> dict[str, str]:
    """The amounts as printed in a sentence of the answer, without page numbers."""
    printed = re.findall(ANY_NUMBER, PAGE.sub(" ", text))
    return {digits_of(number): number for number in printed if is_amount(digits_of(number))}


def meaning_problems(answer: str, results: list[str]) -> list[str]:
    """Why an answer says of its amounts what the notes do not say."""
    notes = passages(results)
    sides: dict[str, set[str]] = {}
    discounted, elsewhere = set(), set()
    for note in notes:
        for line in note["text"].split("\n"):
            numbers = {number for number in numbers_of(line) if is_amount(number)}
            side = next((s for s in (GIVEN, RECEIVED, MUTUAL) if f"[{s}]" in line), "")
            if re.match(r"\s*total\b", line, re.IGNORECASE):
                continue  # the total repeats the amount of its only line
            for number in numbers:
                sides.setdefault(number, set()).add(side)
            (discounted if ESCOMPTE.search(line) else elsewhere).update(numbers)
    discounted -= elsewhere
    problems = []
    heading = ""  # "Engagements reçus :" above a list says the side of its lines
    for sentence in SENTENCE.split(answer)[::2]:
        if sentence.strip().rstrip("*").endswith(":"):
            heading = sentence
        about = f"{heading} {sentence}"
        for number, printed in amounts_in(sentence).items():
            if sides.get(number) == {RECEIVED} and not SAID_RECEIVED.search(about):
                problems.append(
                    f"{printed} est un engagement reçu par la société, pas donné : dis-le."
                )
            if (
                number in discounted
                and GUARANTEE.search(about)
                and not SAID_DISCOUNTED.search(sentence)
            ):
                problems.append(
                    f"{printed} correspond à des effets escomptés, pas à une garantie : dis-le."
                )
    later = [note for note in notes if LATER.search(f"{note.get('heading')}")]
    if later and ABOUT_LATER.search(answer) and NO_EVENT.search(answer):
        text = " ".join(note["text"] for note in later)
        if NOT_REFLECTED.search(text):
            problems.append(
                "Le document ne dit pas qu'il n'y a aucun événement : il dit que les états "
                "financiers ne reflètent pas les événements postérieurs. Écris exactement cela."
            )
        elif not SAID_NOTHING_HAPPENED.search(text):
            problems.append(
                "La note sur les événements postérieurs décrit un fait : ne dis pas « aucun », "
                "donne sa date et ce qui a été décidé."
            )
    return list(dict.fromkeys(problems))


def without_nothing(answer: str) -> str:
    """The answer without a "Néant" left beside the amounts it gives: a small LLM ends a
    right list of guarantees with it, and the analyst reads that there are none."""
    if not amounts_in(answer) or not SAID_NOTHING.search(answer):
        return answer
    return re.sub(r"\n{3,}", "\n\n", SAID_NOTHING.sub("", answer)).strip()


def commitment_lines(results: list[str]) -> list[tuple[str, str, int]]:
    """The lines of commitments with an amount in the passages found: text, side, page."""
    found = []
    for note in passages(results):
        for line in note["text"].split("\n"):
            side = re.search(r"\s*\[(engagement \w+)\]", line)
            if side and any(map(is_amount, numbers_of(line))):
                found.append((line.replace(side.group(), "").strip(), side.group(1), note["page"]))
    return found


def nothing_problems(answer: str, results: list[str]) -> list[str]:
    """An answer that says only "Néant" when no passage found says it. The analyst would read
    that there are no guarantees, when the document gives them, maybe on a page not read."""
    if amounts_in(answer) or not SAID_NOTHING.search(PAGE.sub("", answer)):
        return []
    if any(NOTHING.search(note["text"]) for note in passages(results)):
        return []
    lines = commitment_lines(results)
    if not lines:
        return [
            "Aucun passage ne dit « Néant ». Ne l'écris pas : dis que l'information n'est pas "
            "dans les passages lus."
        ]
    # Some lines of each side: the received ones often come after many given ones.
    received = [f"{text} [{side}]" for text, side, _ in lines if side == RECEIVED]
    others = [f"{text} [{side}]" for text, side, _ in lines if side != RECEIVED]
    return [
        "Ce n'est pas « Néant ». Le document donne : " + " ; ".join(others[:4] + received[:8]) + "."
    ]


def quoted_commitments(question: str, results: list[str], language: str = "fr") -> str | None:
    """The lines of the document on the commitments asked about, copied by code: the answer
    when the LLM insists that there are none. None when the passages have no such line."""
    lines = commitment_lines(results)
    received, given = SAID_RECEIVED.search(question), ASKED_GIVEN.search(question)
    if bool(received) != bool(given):
        lines = [line for line in lines if line[1] == (RECEIVED if received else GIVEN)]
    if not lines:
        return None
    intro = "The document gives:" if language == "en" else "Le document donne :"
    listed = dict.fromkeys(f"- {text} – {side} (page {page})" for text, side, page in lines)
    return "\n".join([intro, "", *listed])


DENIAL = re.compile(
    r"^\s*non\b|\baucune?\b|n.est pas (?:pr[ée]sent|pr[ée]cis|mentionn|disponible|fourni|indiqu)"
    r"|^\s*no\b",
    re.IGNORECASE,
)


def denial_problems(answer: str, results: list[str], lines_heading: str) -> list[str]:
    """An answer that finds nothing when lines of the document name the subject. The lines
    can be about something else: this is asked once, never a reason to refuse for good."""
    if not DENIAL.search(answer):
        return []
    notes = passages(results)
    lines = [note["text"] for note in notes if note.get("heading") == lines_heading]
    if re.search(r"re[cç]ue?s?\b", answer, re.IGNORECASE):
        lines += [
            line
            for note in notes
            for line in note["text"].split("\n")
            if f"[{RECEIVED}]" in line and any(map(is_amount, numbers_of(line)))
        ]
    if not lines:
        return []
    return [
        "Le document parle de ce sujet : « " + " » ; « ".join(lines)[:600] + " ». Relis ces lignes "
        "(un tiret veut dire zéro) et corrige la réponse si elles la contredisent."
    ]


def with_state_debts(answer: str, results: list[str]) -> str:
    """The answer on the loans with one more sentence, written by the code, when the note of
    the loans also holds debts to the State and the answer does not say it."""
    pages = [
        note["page"]
        for note in passages(results)
        if re.search(r"emprunt", f"{note.get('heading')}", re.IGNORECASE)
        and STATE_DEBT.search(note["text"])
    ]
    about_loans = re.search(r"emprunt", answer, re.IGNORECASE) and amounts_in(answer)
    if not pages or not about_loans or SAID_STATE.search(answer):
        return answer
    return (
        f"{answer.rstrip()}\n\nÀ noter : le poste Emprunts comprend aussi des dettes envers l'État "
        f"ou la CNSS, qui ne sont pas dues aux banques (page {min(pages)})."
    )


def with_wide_overdrafts(answer: str, results: list[str]) -> str:
    """The balance sheet total "Concours bancaires et autres passifs financiers" called by its
    whole name, when a note gives a smaller amount for the bank overdrafts alone."""
    totals: set[str] = set()
    for result in results:
        try:
            found = json.loads(result)
        except ValueError:
            continue
        figures = found.get("figures", []) if isinstance(found, dict) else []
        totals |= {digits_of(f["printed"]) for f in figures if f.get("field") == OVERDRAFTS}
    alone = {
        number
        for note in passages(results)
        for line in note["text"].split("\n")
        if re.match(r"\s*(?:total des )?concours bancaires\s*:?\s*[\d(-]", line, re.IGNORECASE)
        for number in numbers_of(line)
        if is_amount(number)
    }
    if not totals or not alone - totals:
        return answer
    parts = SENTENCE.split(answer)
    for index in range(0, len(parts), 2):
        amounts = amounts_in(parts[index]).keys()
        if amounts & totals and not amounts & (alone - totals):
            parts[index] = re.sub(
                r"(concours bancaires)(?! et autres)",
                r"\1 et autres passifs financiers",
                parts[index],
                flags=re.IGNORECASE,
            )
    return "".join(parts)


def without_program_words(answer: str, labels: dict[str, str]) -> str:
    """The answer without the names of the program: "(accepted: false)" is "(non vérifié)"
    and "total_equity" is its label."""
    answer = re.sub(
        r"[\"'`]?\baccepted\b[\"'`]?\s*[:=]\s*[\"'`]?false\b[\"'`]?", "non vérifié", answer
    )
    answer = re.sub(r"[\"'`]?\baccepted\b[\"'`]?\s*[:=]\s*[\"'`]?true\b[\"'`]?", "vérifié", answer)
    answer = re.sub(r"non vérifiée?s?\s*\(non vérifié\)", "non vérifié", answer)
    for name in sorted(labels, key=len, reverse=True):
        if "_" in name:
            answer = re.sub(rf"\s*\([`\"]?{name}[`\"]?\)", "", answer)  # beside its label
            answer = re.sub(rf"[`\"]?\b{name}\b[`\"]?", labels[name], answer)
    return answer
