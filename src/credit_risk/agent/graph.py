"""The agent: a local LLM that answers an analyst's question on one document with the three
tools (figures, ratios, notes), built with LangGraph.

    question -> LLM -> tool calls -> LLM -> ... (at most MAX_TOOL_ROUNDS) -> answer -> checks

The checks are code, not the LLM: every number of the answer must be in the tool results
(or in the question), a negative amount or ratio is given as negative, the answer cites a
page, its amounts have the page, the year and the unit of their source (sources.py), and
it recommends no loan decision. A
refused answer is asked again once with the reasons; refused again, the analyst gets a
plain message that no checked answer could be written, never an unchecked one.
"""

import json
import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import date
from decimal import Decimal
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages
from sqlalchemy.orm import Session

from credit_risk.agent import tools
from credit_risk.agent.meaning import (
    OVERDRAFTS,
    denial_problems,
    meaning_problems,
    nothing_problems,
    quoted_commitments,
    with_state_debts,
    with_wide_overdrafts,
    without_nothing,
    without_program_words,
)
from credit_risk.agent.sources import SENTENCE, corrected, numbers_of, source_problems
from credit_risk.agent.vocabulary import for_the_llm, for_the_search, topics_of
from credit_risk.db.models import Company, Document
from credit_risk.pipeline.steps import statement_type_of
from credit_risk.report.summary import answer_text
from credit_risk.tracing import llm_span

MAX_TOOL_ROUNDS = 2  # rounds of tool calls before the LLM must answer
# The two parts of the debt to banks, always given together.
BANK_DEBT = {"long_term_borrowings", OVERDRAFTS}
ATTEMPTS = 2  # the answer, and one more after a refusal by the checks

# A loan decision taken by the agent; "je ne recommande pas" and "la décision revient à
# l'analyste" are not one.
RECOMMENDS = re.compile(
    r"\b(?:je (?:vous )?(?:recommande|conseille|préconise)|nous (?:recommandons|conseillons)|"
    r"il (?:faut|faudrait|convient d'|est (?:recommandé|conseillé) d')\s*(?:accorder|octroyer|"
    r"refuser|rejeter|approuver)|avis (?:dé)?favorable|"
    r"(?:crédit|prêt|financement)\s+(?:peut|pourrait|devrait|doit)\s+(?:être\s+)?"
    r"(?:accordé|octroyé|refusé|rejeté|approuvé)|"
    r"(?:recommend|advise) (?:to )?(?:grant|approve|refuse|reject|lend))",
    re.IGNORECASE,
)
# A question that asks for the credit decision itself.
DECISION = re.compile(
    r"\b(?:accorder|octroyer|refuser|approuver|rejeter|prêter|grant|approve|reject|lend)\b"
    r".*\b(?:crédits?|prêts?|financement|loan|credit|société|company)\b",
    re.IGNORECASE,
)
# A number: digits grouped by thousands ("483 387 130", "1.351.492", "14 680 107,717"), or
# plain digits with a decimal part ("15,6", "1.20").
NUMBER = re.compile(r"\d{1,3}(?:[\u202f\xa0 .]\d{3})+(?:,\d+)?(?!\d)|\d+(?:[.,]\d+)?")
YEAR = re.compile(r"(?:19|20)\d\d")
# Two amounts copied as one: "2 441 1397".
JOINED = re.compile(r"(?<!\d)\d{1,3}(?: \d{3})+ (?!(?:19|20)\d\d\b)\d{4,}\b")
# A date is not a figure: "aucun chiffre au 31 décembre 2010" needs no page.
DATE = re.compile(
    r"\b\d{1,2}[/.\-]\d{1,2}[/.\-]\d{4}\b|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}(?:er)?\s+(?:janvier|février|"
    r"mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre|january|"
    r"february|march|april|may|june|july|august|september|october|november|december)\b",
    re.IGNORECASE,
)
MINUS_BEFORE = re.compile(r"(?<![\w)])[-\u2212\u2013]\s?$")
POINTS = re.compile(rf"({NUMBER.pattern})\s*points?\b", re.IGNORECASE)
SAID_NEGATIVE = re.compile(r"\bpertes?\b|déficit|négati|\bloss|negative|deficit", re.IGNORECASE)
PAGE = re.compile(r"\bpages?\s+(\d+(?:\s*(?:,|et|and|-|à)\s*\d+)*)", re.IGNORECASE)
NO_ANSWER = {
    "fr": "Je n'ai pas pu écrire une réponse vérifiable à partir du document. "
    "Reformulez la question ou consultez les onglets Chiffres et Ratios.",
    "en": "I could not write an answer that can be checked against the document. "
    "Rephrase the question or look at the Figures and Ratios tabs.",
}

# Said when the code removed a sentence whose number is not in the document.
CUT = {
    "fr": "(Une partie de la réponse a été retirée : elle contenait un nombre qui n'est pas "
    "dans le document.)",
    "en": "(Part of the answer was removed: it held a number that is not in the document.)",
}
MIN_ANSWER = 25  # characters
MIN_KEPT = 80  # characters: a shorter rest answers nothing

# The LLM turns "the notes were not indexed" into "the notes do not mention it", which is
# false: the code gives this answer instead.
NOTES_NOT_READ = {
    "fr": "Je ne peux pas répondre : les notes de ce document ne sont pas indexées, je n'ai "
    "donc pas pu y chercher. L'information peut s'y trouver.",
    "en": "I cannot answer: the notes of this document are not indexed, so I could not search "
    "them. The information may be there.",
}

# The LLM reads the passages closest to the question, not every note, yet it concludes that
# the information "is not in the document". The code adds what was really read.
NOT_FOUND = re.compile(
    r"pas (?:\w+ment )?(?:mentionn|disponible|présent|précis|fourni|indiqu|donn|dans le document)"
    r"|ne (?:mentionn|contien|précis|fourni|donn|figur|indiqu)\w* pas"
    r"|not (?:\w+ly )?(?:mentioned|available|provided|given|stated|in the document)",
    re.IGNORECASE,
)
READ_IN_PART = {
    "fr": "(Je n'ai lu que les passages des notes les plus proches de la question : "
    "l'information peut être ailleurs dans le document, vérifiez dans le PDF.)",
    "en": "(I read only the passages of the notes closest to the question: the information may "
    "be elsewhere in the document, check the PDF.)",
}

# The LLM says a figure the pipeline did not read "is not in the document", though it can
# be printed there: the code gives this answer instead.
FIGURES_NOT_READ = {
    "fr": "Je ne peux pas donner ce chiffre : la lecture automatique n'a pas trouvé {fields}. "
    "Il peut être dans le document : vérifiez l'état financier dans le PDF.",
    "en": "I cannot give this figure: the automatic reading did not find {fields}. It may be in "
    "the document: check the statement in the PDF.",
}

INSTRUCTIONS = """Tu es l'assistant d'un analyste crédit d'une banque. Tu réponds à ses
questions sur un seul document : les états financiers de {company}, exercice clos le
{period}. Tu n'utilises que les résultats des outils.

Règles :
1. Appelle toujours au moins un outil avant de répondre : les chiffres (get_values), les
   ratios (get_ratios), les notes (search_notes). N'invente aucune information.
   Une question sur une méthode, une politique, un engagement, un événement, une
   opération ou une explication porte sur les notes : appelle search_notes.
2. Recopie chaque nombre exactement comme un outil le donne. Ne calcule jamais rien :
   les ratios et leurs évolutions sont déjà calculés par get_ratios.
   Les montants des notes sont suivis de leur année entre crochets, « 1 000 [2023] » :
   donne d'abord le montant de l'exercice, dis de quelle année est chaque montant et
   n'écris pas les crochets. Recopie l'unité (kDT, mDT) seulement si elle suit le nombre
   dans le document ; sinon les montants sont en dinars tunisiens (DT).
3. Cite la page de chaque fait, sous la forme (page N), avec une page donnée par un outil.
4. Un chiffre dont "accepted" vaut false n'est pas encore vérifié par l'analyste :
   écris « non vérifié » à côté.
5. Si les outils ne donnent pas l'information, dis simplement qu'elle n'est pas dans le
   document. Ne dis jamais « aucun » si un passage en parle : décris ce qu'il dit.
   La dette envers les banques a deux parties, les emprunts et les concours bancaires :
   donne les deux montants, sans les additionner.
6. Tu décris la situation ; tu ne recommandes jamais d'accorder ou de refuser un crédit.
   Si on te le demande, réponds que la décision revient à l'analyste et propose les
   éléments utiles (ratios, notes).
Réponds en {language}. Si on te demande une décision de crédit, la première phrase dit que la
décision revient à l'analyste. Sinon, la première phrase répond à la question. Donne ensuite les
éléments les plus importants (types de garanties et banques, sociétés et opérations, totaux
et échéances), en huit lignes au plus, sans commenter les outils. Pour un tableau, donne le
total et les plus grands montants, pas chaque ligne. Un tableau vide ou « Néant » est une
information : dis-le avec sa page."""
LANGUAGES = {"fr": "français", "en": "anglais"}


def normalized(number: str) -> str:
    """A number without its thousands separators, with a decimal point:
    "1 234,5" -> "1234.5", "1.351.492" -> "1351492", "15,6" -> "15.6"."""
    if re.search(r"\d[\u202f\xa0 .]\d{3}(?:\D|$)", number):
        number = re.sub(r"[\u202f\xa0 .]", "", number)
    return number.replace(",", ".")


def numbers_in(text: str) -> set[str]:
    return {normalized(match) for match in NUMBER.findall(text)}


def known_numbers(texts: list[str]) -> set[str]:
    """The numbers the answer may use: those of the tool results, the instructions and the
    question, without their separators ("483387130" for "483 387 130"), and their parts
    ("2024-12-31" gives 2024, 12 and 31)."""
    known = set()
    for text in texts:
        for number in numbers_of(text):
            known |= {number, *re.findall(r"\d+", number)}
    return known


def cited_pages(text: str) -> set[int]:
    return {int(n) for match in PAGE.findall(text) for n in re.findall(r"\d+", match)}


def pages_given(results: list[str]) -> set[int]:
    """The pages the tool results come from, the only ones an answer may cite."""
    return {int(n) for result in results for n in re.findall(r'"page": (\d+)', result)}


def fields_not_read(results: list[str]) -> list[str]:
    """The fields asked to get_values or needed by a ratio that the pipeline did not find."""
    found: list[str] = []
    for result in results:
        try:
            items = json.loads(result)
        except ValueError:  # an error message, not facts
            continue
        for item in items if isinstance(items, list) else [items]:
            found += item.get("missing") or []
    return list(dict.fromkeys(found))


def negative_numbers(results: list[str], expenses: frozenset[str]) -> set[str]:
    """The amounts and ratios the tools give as negative only, without their sign. Charges
    are left out: a document may print them negative, and "charges de 5 000" is right."""
    signs: dict[str, set[bool]] = {}

    def read(item) -> None:
        if isinstance(item, list):
            for one in item:
                read(one)
        elif isinstance(item, dict):
            if item.get("field") not in expenses:
                for key in ("dinars", "value", "previous_value"):
                    text = item.get(key)
                    if isinstance(text, str) and (match := NUMBER.search(text)):
                        negative = bool(MINUS_BEFORE.search(text[: match.start()]))
                        signs.setdefault(normalized(match.group()), set()).add(negative)
            for value in item.values():
                read(value)

    for result in results:
        try:
            read(json.loads(result))
        except ValueError:  # an error message, not facts
            continue
    return {number for number, seen in signs.items() if seen == {True}}


def uses_not_accepted(answer: str, results: list[str]) -> bool:
    """Whether the answer gives a figure or a ratio the analyst has not accepted. Told by
    code, as the LLM sometimes forgets to say it."""
    waiting: set[str] = set()

    def read(item) -> None:
        if isinstance(item, list):
            for one in item:
                read(one)
        elif isinstance(item, dict):
            if item.get("accepted") is False:
                for key in ("printed", "dinars", "value", "previous_value"):
                    waiting.update(numbers_in(str(item.get(key) or "")))
            for value in item.values():
                read(value)

    for result in results:
        try:
            read(json.loads(result))
        except ValueError:  # an error message, not facts
            continue
    return bool(numbers_in(DATE.sub("", PAGE.sub("", answer))) & waiting)


def without_their_sign(answer: str, negative: set[str]) -> list[str]:
    """The negative numbers an answer gives as if they were positive: no minus sign before
    them, and no word such as "perte" or "négatif" in their sentence."""
    found = set()
    for sentence in re.split(r"[.;](?=\s)|\n", answer):
        if SAID_NEGATIVE.search(sentence):
            continue
        for match in NUMBER.finditer(sentence):
            number = normalized(match.group())
            if number in negative and not MINUS_BEFORE.search(sentence[: match.start()]):
                found.add(number)
    return sorted(found)


def problems_of(
    answer: str,
    known: set[str],
    results: list[str] | None = None,
    expenses: frozenset[str] = frozenset(),
) -> list[str]:
    """Why an answer cannot be given to the analyst: numbers or pages that no tool gave, an
    answer with figures but no page cited, a negative number given as positive, or a loan
    recommendation. (An answer without figures, such as "not in the document", needs no
    page.)"""
    if not answer.strip():
        return ["La réponse est vide : réponds à la question avec les résultats des outils."]
    if "<tool_call" in answer or '"arguments"' in answer:
        return ["N'appelle plus d'outil : écris la réponse avec les résultats déjà donnés."]
    if len(answer.strip()) < MIN_ANSWER and not re.search(r"\d", answer):
        return ["Réponds par une phrase complète, avec la page."]  # "Néant.", "Non vérifié."
    problems = []
    given = pages_given(results or [])
    cited = cited_pages(answer)
    without_pages = PAGE.sub("", answer)  # page numbers are cited, not figures
    figures = [n for n in numbers_in(DATE.sub("", without_pages)) if not YEAR.fullmatch(n)]
    if figures and not cited:
        problems.append("Cite la page de chaque fait, sous la forme (page N).")
    if cited - given:
        problems.append(
            "Ces pages ne viennent d'aucun outil : "
            + ", ".join(str(page) for page in sorted(cited - given))
            + ". Cite seulement les pages données par les outils."
        )
    invented = sorted(n for n in numbers_in(without_pages) if n not in known)
    invented += JOINED.findall(without_pages)
    if invented:
        problems.append(
            "Ces nombres ne viennent d'aucun outil : " + ", ".join(invented)
            + ". Recopie les nombres des outils, ne calcule pas."
        )  # fmt: skip
    given_points = {normalized(n) for result in results or [] for n in POINTS.findall(result)}
    points = sorted({normalized(n) for n in POINTS.findall(answer)} - given_points)
    if points and not invented:
        problems.append(
            "Ces évolutions ne sont pas en points : " + ", ".join(points)
            + ". Recopie l'évolution avec son unité."
        )  # fmt: skip
    unsigned = without_their_sign(without_pages, negative_numbers(results or [], expenses))
    if unsigned:
        problems.append(
            "Ces nombres sont négatifs : " + ", ".join(unsigned)
            + ". Recopie leur signe moins."
        )  # fmt: skip
    if not invented:
        problems += source_problems(answer, results or [])
        problems += meaning_problems(answer, results or [])
        problems += nothing_problems(answer, results or [])
    if RECOMMENDS.search(answer):
        problems.append(
            "La réponse recommande une décision de crédit : décris la situation, la décision "
            "revient à l'analyste."
        )
    return problems


def as_json(value) -> str:
    def plain(item):
        if is_dataclass(item):
            return {key: plain(v) for key, v in asdict(item).items()}
        if isinstance(item, list | tuple):
            return [plain(v) for v in item]
        if isinstance(item, dict):
            return {key: plain(v) for key, v in item.items()}
        if isinstance(item, date | Decimal):
            return str(item)
        return item

    return json.dumps(plain(value), ensure_ascii=False)


def without_invented(answer: str, known: set[str]) -> str | None:
    """The answer without the sentences that hold a number no tool gave; None when too
    little is left, or when nothing left cites a page."""
    parts = SENTENCE.split(answer) + [""]
    kept = ""
    for sentence, end in zip(parts[::2], parts[1::2], strict=True):
        numbers = numbers_in(PAGE.sub("", sentence))
        if numbers <= known and not JOINED.search(sentence):
            kept += sentence + end
    kept = kept.strip()
    return kept if len(kept) >= MIN_KEPT and cited_pages(kept) else None


def written(content: str, results: list[str]) -> str:
    """The answer as the analyst reads it: "21 825 890 [2023]" becomes "21 825 890 (2023)",
    and the amounts get the unit and the page of their source."""
    text = re.sub(r"\[((?:19|20)\d\d)\]", r"(\1)", answer_text(content))
    text = without_nothing(text)
    return with_state_debts(corrected(with_wide_overdrafts(text, results), results), results)


def with_signs(answer: str, negative: set[str]) -> str:
    """The answer with a minus before the negative numbers given as positive."""
    parts = SENTENCE.split(answer)
    for index in range(0, len(parts), 2):
        for number in without_their_sign(parts[index], negative):
            parts[index] = NUMBER.sub(
                lambda match, number=number: (
                    f"-{match.group()}" if normalized(match.group()) == number else match.group()
                ),
                parts[index],
            )
    return "".join(parts)


def passages_in(results: list[str]) -> list[tuple]:
    """The note passages of the tool results, as (page, heading)."""
    found = []
    for result in results:
        try:
            items = json.loads(result)
        except ValueError:  # an error message
            continue
        if isinstance(items, list):
            found += [(i["page"], i["heading"]) for i in items if "heading" in i]
    return found


def without_repeats(result: str, given: set[tuple]) -> str:
    """A search result without the passages already given, which would fill the context."""
    places = passages_in([result])
    if not places:
        return result
    new = [i for i in json.loads(result) if (i["page"], i["heading"]) not in given]
    given.update(places)
    return json.dumps(new, ensure_ascii=False) if new else "Mêmes passages que ci-dessus."


def in_short(ratio: tools.Ratio) -> dict:
    """A ratio with the pages of its figures only."""
    pages = sorted({figure.page for figure in ratio.figures})
    return {
        "name": ratio.name,
        "period_end": ratio.period_end,
        "value": ratio.value,
        "previous_value": ratio.previous_value,
        "change": ratio.change,
        "accepted": ratio.accepted,
        "sources": [{"page": page} for page in pages],
    }


def tool_set(session: Session, document: Document, embed_question) -> list[StructuredTool]:
    """The three tools, bound to the document; their descriptions list what can be asked."""
    statement_type = statement_type_of(session, document)
    fields = ", ".join(f"{f} ({about.label})" for f, about in statement_type.fields.items())
    ratios = ", ".join(f"{r.id} ({r.name})" for r in statement_type.ratios)

    def get_values(fields: list[str] | None = None, period_end: str | None = None) -> str:
        period = date.fromisoformat(period_end) if period_end else None
        if fields and BANK_DEBT & set(fields):  # one part alone understates the debt
            fields = [*fields, *sorted(BANK_DEBT & set(statement_type.fields) - set(fields))]
        return as_json(tools.get_values(session, document.id, fields, period))

    def get_ratios(ratios: list[str] | None = None) -> str:
        found = tools.get_ratios(session, document.id, ratios)
        if ratios is None:  # all of them, with every figure, would fill the LLM's context
            return as_json([in_short(ratio) for ratio in found])
        return as_json(found)

    def search_notes(question: str) -> str:
        return as_json(tools.search_notes(session, document.id, question, embed_question(question)))

    return [
        StructuredTool.from_function(
            get_values,
            description="Les chiffres du document (montant tel qu'imprimé, en dinars, page, "
            "accepted). fields : identifiants parmi " + fields + ". period_end : AAAA-MM-JJ.",
        ),
        StructuredTool.from_function(
            get_ratios,
            description="Les ratios calculés par période, avec l'évolution et les chiffres "
            "utilisés (page, accepted). ratios : identifiants parmi " + ratios + ".",
        ),
        StructuredTool.from_function(
            search_notes,
            description="Les notes aux états financiers les plus proches de la "
            "question, avec leur page (garanties, parties liées, stocks, emprunts...).",
        ),
    ]


@dataclass
class Answer:
    text: str
    pages: list[int]
    tool_calls: list[dict] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # of the last refused draft
    attempts: int = 0
    # False: no draft passed the checks (NO_ANSWER), the notes cannot be searched
    # (NOTES_NOT_READ) or the figure was not read (FIGURES_NOT_READ).
    checked: bool = True
    not_verified: bool = False  # it uses a figure or ratio the analyst has not accepted
    seconds: float = 0.0


# The steps told while an answer is prepared, with the names of the tools called.
CHOOSING = "choosing"  # the LLM chooses where to look
WRITING = "writing"  # it writes the answer from what was found
AGAIN = "again"  # the checks refused its answer: it writes another one


class State(TypedDict):
    question: str  # as the analyst wrote it
    language: str
    messages: Annotated[list, add_messages]
    rounds: int
    attempts: int
    results: list[str]
    calls: list[dict]
    problems: list[str]
    notes_only: bool


class DocumentAgent:
    """Answers questions on one document; `llm` is a LangChain chat model with tool
    calling (ChatOllama), `embed_question` gives a question's embedding or None."""

    def __init__(self, session: Session, document_id: int, llm, embed_question) -> None:
        self.session = session
        self.document = tools.document_of(session, document_id)
        self.tools = {tool.name: tool for tool in tool_set(session, self.document, embed_question)}
        self.llm = llm
        self.embed_question = embed_question
        fields = statement_type_of(session, self.document).fields
        self.labels = {name: about.label for name, about in fields.items()}
        self.expenses = frozenset(name for name, about in fields.items() if about.expense)
        self.follow: Callable[[str], None] = lambda step: None
        self.with_tools = llm.bind_tools(list(self.tools.values()))
        self.graph = self.build()

    def build(self):
        graph = StateGraph(State)
        graph.add_node("think", self.think)
        graph.add_node("call_tools", self.call_tools)
        graph.add_node("check", self.check)
        graph.set_entry_point("think")
        graph.add_conditional_edges("think", self.after_think, ["call_tools", "check"])
        graph.add_edge("call_tools", "think")
        graph.add_conditional_edges("check", self.after_check, ["think", END])
        return graph.compile()

    def think(self, state: State) -> dict:
        if state["notes_only"] and not state["calls"]:
            return {"messages": [self.search_first(state)]}
        may_call = state["rounds"] < MAX_TOOL_ROUNDS and not state["notes_only"]
        if DECISION.search(state["question"]):
            if not state["calls"]:
                return {"messages": [self.search_first(state)]}
            may_call = False  # the ratios are the facts to describe
        model = self.with_tools if may_call else self.llm
        self.follow(AGAIN if state["attempts"] else WRITING if state["calls"] else CHOOSING)
        response = model.invoke(state["messages"])
        if not getattr(response, "tool_calls", None) and not state["calls"]:
            # An answer without consulting the document ("not mentioned", or a refusal with
            # nothing to support it): the code calls a tool first.
            response = self.search_first(state)
        elif (
            not state["calls"]
            and topics_of(state["question"])
            and tools.notes_indexed(self.session, self.document.id)
        ):
            # On a topic of the notes, the LLM words its own search or forgets the notes: the
            # analyst's own words are searched too. Not for the other questions: the LLM
            # took the revenue of a note instead of the one of the income statement.
            # So are the figures of the statements on this topic.
            fields = [name for topic in topics_of(state["question"]) for name in topic.fields]
            figures = {"name": "get_values", "args": {"fields": fields}, "id": "topic_figures"}
            response = AIMessage(
                response.content,
                tool_calls=[
                    # The search of the code finds what the one of the LLM does.
                    *(c for c in response.tool_calls if c["name"] != "search_notes"),
                    *([figures] if fields else []),
                    *self.search_first(state).tool_calls,
                ],
            )
        return {"messages": [response]}

    @staticmethod
    def search_first(state: State) -> AIMessage:
        """The tool call decided by the code: a search of the notes with the question, or
        the ratios when a credit decision is asked, as facts for the analyst's decision."""
        if DECISION.search(state["question"]) and not state["notes_only"]:
            return AIMessage("", tool_calls=[{"name": "get_ratios", "args": {}, "id": "ratios"}])
        question = for_the_search(state["question"])
        call = {"name": "search_notes", "args": {"question": question}, "id": "search_first"}
        return AIMessage("", tool_calls=[call])

    def search_topics(self, searched: str, question: str) -> str:
        """The notes found for the question, and those its topics name for sure."""
        topics = topics_of(question)
        return as_json(
            tools.search_notes(
                self.session,
                self.document.id,
                searched,
                self.embed_question(searched),
                "|".join(topic.headings for topic in topics if topic.headings),
                "|".join(topic.lines for topic in topics if topic.lines),
                question,
            )
        )

    @staticmethod
    def after_think(state: State) -> str:
        last = state["messages"][-1]
        return "call_tools" if getattr(last, "tool_calls", None) else "check"

    def call_tools(self, state: State) -> dict:
        messages, results, calls = [], [], []
        given = set(passages_in(state["results"]))
        for call in state["messages"][-1].tool_calls:
            calls.append({"name": call["name"], "args": call["args"]})
            self.follow(call["name"])
            try:
                if call["id"] == "search_first":
                    result = self.search_topics(call["args"]["question"], state["question"])
                else:
                    result = self.tools[call["name"]].invoke(call["args"])
            except tools.ToolError as error:
                result = f"Erreur : {error}"
            except Exception as error:  # a malformed call: the LLM is told and may retry
                result = f"Erreur dans l'appel de {call['name']} : {error}"
            result = without_repeats(result, given)
            results.append(result)
            messages.append(ToolMessage(result, tool_call_id=call["id"]))
        return {
            "messages": messages,
            "rounds": state["rounds"] + 1,
            "results": state["results"] + results,
            "calls": state["calls"] + calls,
        }

    def check(self, state: State) -> dict:
        draft = written(state["messages"][-1].content or "", state["results"])
        draft = without_program_words(draft, self.labels)
        asked = [m.content for m in state["messages"][:2]]  # the instructions and the question
        known = known_numbers([*state["results"], *asked])
        problems = problems_of(draft, known, state["results"], self.expenses)
        if state["attempts"] + 1 < ATTEMPTS:
            problems += denial_problems(draft, state["results"], tools.LINES)
        if problems and state["attempts"] + 1 >= ATTEMPTS:
            if nothing_problems(draft, state["results"]):
                quoted = quoted_commitments(state["question"], state["results"], state["language"])
                if quoted:
                    return {
                        "attempts": state["attempts"] + 1,
                        "problems": [],
                        "messages": [AIMessage(quoted)],
                    }
            signed = with_signs(draft, negative_numbers(state["results"], self.expenses))
            if not problems_of(signed, known, state["results"], self.expenses):
                return {
                    "attempts": state["attempts"] + 1,
                    "problems": [],
                    "messages": [AIMessage(signed)],
                }
            kept = without_invented(signed, known)
            if kept and not problems_of(kept, known, state["results"], self.expenses):
                note = CUT.get(state["language"], CUT["fr"])
                return {
                    "attempts": state["attempts"] + 1,
                    "problems": [],
                    "messages": [AIMessage(f"{kept}\n\n{note}")],
                }
        update = {"attempts": state["attempts"] + 1, "problems": problems}
        if problems and state["attempts"] + 1 < ATTEMPTS:
            update["messages"] = [HumanMessage("Réponse refusée. " + " ".join(problems))]
            update["rounds"] = MAX_TOOL_ROUNDS  # answer from the results already given
        return update

    @staticmethod
    def after_check(state: State) -> str:
        return "think" if state["problems"] and state["attempts"] < ATTEMPTS else END

    def ask(
        self,
        question: str,
        language: str = "fr",
        notes_only: bool = False,
        follow: Callable[[str], None] | None = None,
    ) -> Answer:
        """The checked answer to a question. With `notes_only` the code searches the notes
        with the question and the LLM answers from the passages found, without other tools.
        `follow` is told each step (one of the steps above, or the name of a tool)."""
        if follow is not None:
            self.follow = follow
        company_id = self.document.company_id
        company = self.session.get(Company, company_id) if company_id else None
        system = INSTRUCTIONS.format(
            company=company.name if company else "la société",
            period=self.document.period_end or "inconnue",
            language=LANGUAGES.get(language, "français"),
        )
        start = time.perf_counter()
        with llm_span("agent_answer", {"question": question, "document": self.document.id}) as span:
            state = self.graph.invoke(
                {
                    "messages": [SystemMessage(system), HumanMessage(for_the_llm(question))],
                    "question": question,
                    "language": language,
                    "rounds": 0,
                    "attempts": 0,
                    "results": [],
                    "calls": [],
                    "problems": [],
                    "notes_only": notes_only,
                },
                {"recursion_limit": 4 * (MAX_TOOL_ROUNDS + ATTEMPTS) + 4},
            )
            final = next(m for m in reversed(state["messages"]) if isinstance(m, AIMessage))
            checked = not state["problems"]
            refused = NO_ANSWER.get(language, NO_ANSWER["fr"])
            text = written(final.content or "", state["results"]) if checked else refused
            text = without_program_words(text, self.labels)
            searched = any(call["name"] == "search_notes" for call in state["calls"])
            if (
                searched
                and not cited_pages(text)
                and not tools.notes_indexed(self.session, self.document.id)
            ):
                checked, text = False, NOTES_NOT_READ.get(language, NOTES_NOT_READ["fr"])
            not_read = fields_not_read(state["results"])
            if checked and not searched and not_read and not cited_pages(text):
                names = ", ".join(f"« {self.labels.get(name, name)} »" for name in not_read)
                message = FIGURES_NOT_READ.get(language, FIGURES_NOT_READ["fr"])
                checked, text = False, message.format(fields=names)
            if checked and searched and NOT_FOUND.search(text):
                text = f"{text.rstrip()}\n\n{READ_IN_PART.get(language, READ_IN_PART['fr'])}"
            answer = Answer(
                text=text,
                pages=sorted(cited_pages(text)),
                tool_calls=state["calls"],
                problems=state["problems"],
                attempts=state["attempts"],
                checked=checked,
                not_verified=checked and uses_not_accepted(text, state["results"]),
                seconds=time.perf_counter() - start,
            )
            if span is not None:
                span.set_outputs(asdict(answer))
        return answer
