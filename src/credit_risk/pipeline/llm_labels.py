"""Map the row labels that the synonym dictionary does not know, with the local LLM.

The LLM only chooses, for each unknown row of a statement, among the fields of that statement
that the dictionary has not already found (a field is one line), or "none" (decision 003).
Its answer is constrained by a JSON schema and checked again here, so it can never give a
number or a field that does not exist. The amount is still read by the French parser.

A proposal is then checked with the accounting checks of the statement type: the LLM
proposes, the arithmetic confirms. A proposal that makes a check fail is rejected; when two
rows are proposed for one field, the one that makes the checks pass is kept; a proposal no
check can test is kept as unchecked, for the analyst to verify.
"""

import json
import time
from collections import defaultdict
from dataclasses import dataclass

from credit_risk.pipeline.metadata import VARIATION, Column
from credit_risk.pipeline.numbers import AmountError, parse_amount
from credit_risk.pipeline.values import AMBIGUOUS_LABEL, UNKNOWN_LABEL, Mapping, UnmatchedRow, Value
from credit_risk.statement_types import StatementType, evaluate, formula_names
from credit_risk.tracing import llm_span

NONE = "none"
CONFIRMED = "confirmed"  # a check that uses the field passes with the proposed value
UNCHECKED = "unchecked"  # no check can test the field: the analyst verifies it

INSTRUCTIONS = """\
You read the rows of Tunisian financial statements, written in French. You get the rows of
one statement that were not recognized, in their order, and the standard fields still to
find. For each row, choose the field that this row IS, or "none".

Choose a field only when the row is that very line, printed with other words, for example
"Clients nets" for "Clients et comptes rattachés", or "Charges du personnel" for "Charges de
personnel". Answer "none" when the row is:
- a detail or a part of a line: "Caisse", "Ventes locales", "Moins : provisions";
- in a cash flow statement, one receipt or payment ("Encaissements ...", "Décaissements ...",
  "Remboursement d'emprunts", "Variation des stocks"): it is a part of a flow total;
- a subtotal or a title whose meaning is not clear: "S/Total", "TOTAL";
- two lines merged into one label;
- a line that belongs to another statement.
A field is one line: never give the same field to two rows. A missing field is fixed by the
analyst; a wrong field gives a wrong amount. When unsure, answer "none"."""


@dataclass(frozen=True)
class Row:
    section: str | None  # section id, when known
    label: str


@dataclass(frozen=True)
class Answer:
    fields: list[str | None]  # one per row; None when no field
    seconds: float


def field_list(statement_type: StatementType, statement_id: str) -> dict[str, str]:
    """The fields of one statement, as "id" -> "label (section); also: synonyms"."""
    fields = {}
    for statement in statement_type.statements:
        if statement.id != statement_id:
            continue
        for section in statement.sections:
            for item in section.fields:
                text = f"{item.label} ({section.name})"
                if item.synonyms:
                    text += "; also: " + ", ".join(item.synonyms)
                fields[item.id] = text
    return fields


class LabelMapper:
    """Asks a model served by Ollama which field each unknown row of a statement is."""

    def __init__(self, statement_type: StatementType, model: str, client) -> None:
        self.statement_type = statement_type
        self.model = model
        self.client = client
        self.names = {s.id: s.name for s in statement_type.statements}
        self.sections = {
            section.id: section.name
            for statement in statement_type.statements
            for section in statement.sections
        }

    def question(self, statement_id: str, rows: list[Row], fields: dict[str, str]) -> str:
        lines = [f"Statement: {self.names[statement_id]}", "", "Fields still to find:"]
        lines += [f"- {field_id}: {text}" for field_id, text in fields.items()]
        lines += ["", "Rows (number, section when known, label):"]
        for number, row in enumerate(rows, 1):
            section = self.sections.get(row.section)
            lines.append(f"{number}. " + (f"[{section}] " if section else "") + f"«{row.label}»")
        return "\n".join(lines)

    def choose(self, statement_id: str, rows: list[Row], found: frozenset) -> Answer:
        """The field of each unknown row of one statement, among the fields not in `found`."""
        if not rows:
            return Answer([], 0.0)
        fields = {
            field_id: text
            for field_id, text in field_list(self.statement_type, statement_id).items()
            if field_id not in found
        }
        keys = [str(number) for number in range(1, len(rows) + 1)]
        schema = {
            "type": "object",
            "properties": {key: {"type": "string", "enum": [*fields, NONE]} for key in keys},
            "required": keys,
        }
        question = self.question(statement_id, rows, fields)
        with llm_span("map_labels", {"model": self.model, "question": question}) as span:
            start = time.perf_counter()
            response = self.client.chat(
                model=self.model,
                messages=[
                    {"role": "system", "content": INSTRUCTIONS},
                    {"role": "user", "content": question},
                ],
                format=schema,
                options={"temperature": 0},
                think=False,
            )
            seconds = time.perf_counter() - start
            try:
                answers = json.loads(response.message.content)
            except ValueError:
                answers = {}  # an answer that is not the expected JSON is no answer
            if not isinstance(answers, dict):
                answers = {}
            chosen = [answers.get(key) if answers.get(key) in fields else None for key in keys]
            if span:
                span.set_outputs({"answer": response.message.content, "fields": chosen})
                span.set_attributes({"seconds": seconds, "statement": statement_id})
        return Answer(chosen, seconds)


@dataclass(frozen=True)
class Proposal:
    row: UnmatchedRow
    field: str
    values: list[Value]  # the readable amounts of the row, one per column


def row_values(row: UnmatchedRow, field_id: str, columns: list[Column]) -> list[Value]:
    """The amounts of an unmatched row as values of `field_id`, read by the French parser."""
    values = []
    positions = row.positions or (None,) * len(row.amounts)
    for text, column, position in zip(row.amounts, columns, positions, strict=False):
        if not text or column.type == VARIATION:
            continue
        try:
            amount = parse_amount(text)
        except AmountError:
            continue
        values.append(Value(field_id, column, amount, text, row.page, row.label, position))
    return values


def check_result(statement_type: StatementType, values: list[Value], field_id: str) -> bool | None:
    """True when the checks that use `field_id` pass in every column where they can be
    calculated, False when one fails, None when none can be calculated."""
    checks = [
        check
        for check in statement_type.checks
        if field_id in formula_names(check.left) | formula_names(check.right)
    ]
    columns: dict[Column, dict[str, float]] = defaultdict(dict)
    for value in values:
        columns[value.column].setdefault(value.field, float(value.value))  # the first one wins
    field = statement_type.fields[field_id]
    if field.optional and all(known.get(field_id, 0) == 0 for known in columns.values()):
        return None  # a missing optional line already counts as 0: a check cannot tell
    results = []
    for known in columns.values():
        if field_id not in known:
            continue
        known = statement_type.values_for_formulas(known)
        for check in checks:
            left, right = evaluate(check.left, known), evaluate(check.right, known)
            if left is not None and right is not None:
                results.append(abs(left - right) <= check.tolerance)
    return all(results) if results else None


def confirm(
    statement_type: StatementType, values: list[Value], proposals: list[Proposal]
) -> list[tuple[Proposal, str]]:
    """The proposals kept, with their status, given the values found by the dictionary."""
    known = list(values)
    kept: list[tuple[Proposal, str]] = []
    pending: dict[str, list[Proposal]] = defaultdict(list)
    for proposal in proposals:
        if proposal.values:
            pending[proposal.field].append(proposal)

    # One field at a time: a proposal that makes a check fail is dropped; a single proposal
    # that makes the checks pass is kept, and helps to test the next fields.
    progress = True
    while progress:
        progress = False
        for field_id in list(pending):
            results = [
                check_result(statement_type, known + p.values, field_id) for p in pending[field_id]
            ]
            candidates = [
                p for p, r in zip(pending[field_id], results, strict=True) if r is not False
            ]
            passed = [p for p, r in zip(pending[field_id], results, strict=True) if r]
            if len(passed) == 1:
                kept.append((passed[0], CONFIRMED))
                known += passed[0].values
                del pending[field_id]
                progress = True
            elif candidates:
                pending[field_id] = candidates
            else:
                del pending[field_id]

    # The fields left with one proposal, tested together: a check can need two of them
    # (operating, investing and financing flows add up to the change in cash).
    single = {f: proposals[0] for f, proposals in pending.items() if len(proposals) == 1}
    together = known + [value for proposal in single.values() for value in proposal.values]
    for field_id, proposal in single.items():
        result = check_result(statement_type, together, field_id)
        if result is not False:
            kept.append((proposal, CONFIRMED if result else UNCHECKED))
    # Several proposals for one field that no check can separate: the LLM is guessing.
    return kept


def map_unknown_rows(
    mapping: Mapping,
    pages: list[tuple[int, str, list[dict], list[Column] | None]],
    statement_type: StatementType,
    mapper: "LabelMapper",
) -> list[tuple[Proposal, str]]:
    """Ask the LLM about the unknown rows of each statement, then confirm its proposals.

    `pages` is the list given to map_statements; the values it found are in `mapping`.
    """
    statement_of = {number: statement_id for number, statement_id, _, _ in pages}
    columns_of = {number: columns for number, _, _, columns in pages}
    found = defaultdict(set)
    for value in mapping.values:
        found[statement_of[value.page]].add(value.field)
    unknown = defaultdict(list)
    for row in mapping.unmatched:
        if row.reason in (UNKNOWN_LABEL, AMBIGUOUS_LABEL):
            unknown[statement_of[row.page]].append(row)

    proposals = []
    for statement_id, rows in unknown.items():
        answer = mapper.choose(
            statement_id,
            [Row(row.section, row.label) for row in rows],
            frozenset(found[statement_id]),
        )
        for row, field_id in zip(rows, answer.fields, strict=True):
            if field_id:
                proposals.append(
                    Proposal(row, field_id, row_values(row, field_id, columns_of[row.page]))
                )
    return confirm(statement_type, mapping.values, proposals)
