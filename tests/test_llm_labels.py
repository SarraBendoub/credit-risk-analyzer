"""Mapping unknown labels with the LLM, and confirming its proposals with the checks.

The LLM is replaced by a fake client that gives fixed answers: these tests check what the
code does with any answer, not how good a model is (evaluation/evaluate_llm_labels.py).
"""

import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from credit_risk.pipeline.llm_labels import (
    CONFIRMED,
    UNCHECKED,
    LabelMapper,
    Proposal,
    Row,
    confirm,
    map_unknown_rows,
)
from credit_risk.pipeline.metadata import REAL, Column
from credit_risk.pipeline.numbers import parse_amount
from credit_risk.pipeline.values import UNKNOWN_LABEL, UnmatchedRow, Value, map_statements
from credit_risk.statement_types import get_statement_type

NON_FINANCIAL = get_statement_type("non_financial")
CASH_FLOW = "cash_flow_statement"
YEAR = Column(REAL, date(2024, 12, 31))
LAST_YEAR = Column(REAL, date(2023, 12, 31))


class FakeClient:
    """Answers every question with `answer`, and keeps the questions asked."""

    def __init__(self, answer) -> None:
        self.answer = answer
        self.calls = []

    def chat(self, **request):
        self.calls.append(request)
        content = self.answer if isinstance(self.answer, str) else json.dumps(self.answer)
        return SimpleNamespace(message=SimpleNamespace(content=content))


def mapper(answer) -> LabelMapper:
    return LabelMapper(NON_FINANCIAL, "fake-model", FakeClient(answer))


def value(field_id: str, amount: str) -> Value:
    return Value(field_id, YEAR, parse_amount(amount), amount, 5, field_id)


def proposal(field_id: str, label: str, amount: str) -> Proposal:
    row = UnmatchedRow(5, label, [amount], UNKNOWN_LABEL)
    return Proposal(row, field_id, [value(field_id, amount)])


def test_the_answer_is_always_a_known_field_or_nothing():
    rows = [Row(None, "Trésorerie à la clôture"), Row(None, "Caisse"), Row(None, "Autre")]
    answer = mapper({"1": "cash_at_end", "2": "none", "3": "made_up_field"}).choose(
        CASH_FLOW, rows, frozenset()
    )
    assert answer.fields == ["cash_at_end", None, None]


def test_an_answer_that_is_not_json_maps_nothing():
    answer = mapper("cash_at_end").choose(CASH_FLOW, [Row(None, "Trésorerie")], frozenset())
    assert answer.fields == [None]


def test_fields_already_found_are_not_offered():
    fake = mapper({"1": "cash_at_end"})
    answer = fake.choose(
        CASH_FLOW, [Row(None, "Trésorerie à la clôture")], frozenset({"cash_at_end"})
    )
    offered = fake.client.calls[0]["format"]["properties"]["1"]["enum"]
    assert "cash_at_end" not in offered and "cash_at_beginning" in offered
    assert answer.fields == [None]


def test_the_llm_never_sees_the_amounts():
    rows = [Row(None, "Trésorerie à la clôture")]
    fake = mapper({"1": "none"})
    fake.choose(CASH_FLOW, rows, frozenset())
    assert "830 742" not in json.dumps(fake.client.calls[0]["messages"], ensure_ascii=False)


BALANCES = [value("cash_at_beginning", "100"), value("cash_change", "30")]


def test_a_proposal_that_makes_a_check_pass_is_confirmed():
    kept = confirm(NON_FINANCIAL, BALANCES, [proposal("cash_at_end", "Trésorerie à la fin", "130")])
    assert [(p.field, status) for p, status in kept] == [("cash_at_end", CONFIRMED)]


def test_a_proposal_that_makes_a_check_fail_is_rejected():
    kept = confirm(NON_FINANCIAL, BALANCES, [proposal("cash_at_end", "Encaissements", "75")])
    assert kept == []


def test_the_check_decides_between_two_rows_proposed_for_one_field():
    detail = proposal("cash_at_end", "Encaissements reçus des clients", "75")
    total = proposal("cash_at_end", "Trésorerie à la clôture", "130")
    kept = confirm(NON_FINANCIAL, BALANCES, [detail, total])
    assert [(p.row.label, status) for p, status in kept] == [("Trésorerie à la clôture", CONFIRMED)]


def test_two_rows_for_one_field_that_no_check_separates_give_nothing():
    first = proposal("staff_costs", "Salaires", "40")
    second = proposal("staff_costs", "Charges sociales", "10")
    assert confirm(NON_FINANCIAL, [], [first, second]) == []


def test_a_proposal_no_check_can_test_is_kept_as_unchecked():
    kept = confirm(NON_FINANCIAL, [], [proposal("staff_costs", "Charges du personnel", "40")])
    assert [(p.field, status) for p, status in kept] == [("staff_costs", UNCHECKED)]


def test_proposals_that_need_each_other_are_confirmed_together():
    # The change in cash is the sum of the three flows: two of them come from the LLM.
    found = [value("cash_change", "30"), value("operating_cash_flow", "50")]
    investing = proposal("investing_cash_flow", "Flux d'investissement", "(40)")
    financing = proposal("financing_cash_flow", "Flux de financement", "20")
    kept = confirm(NON_FINANCIAL, found, [investing, financing])
    assert sorted((p.field, status) for p, status in kept) == [
        ("financing_cash_flow", CONFIRMED),
        ("investing_cash_flow", CONFIRMED),
    ]


def table(*rows: list[str]) -> dict:
    cells = [
        {"row": r, "column": c, "text": text}
        for r, row in enumerate(rows)
        for c, text in enumerate(row)
        if text
    ]
    return {"rows": len(rows), "columns": max(len(row) for row in rows), "cells": cells}


def test_unknown_rows_of_a_statement_are_asked_together_and_checked():
    cash_flow = table(
        ["", "2024"],
        ["Variation de trésorerie", "30"],
        ["Trésorerie au début de l'exercice", "100"],
        ["Remboursement d'emprunts", "(75)"],
        ["Trésorerie à la clôture", "130"],
    )
    pages = [(5, CASH_FLOW, [cash_flow], [YEAR])]
    mapping = map_statements(pages, NON_FINANCIAL)
    fake = mapper({"1": "cash_at_end", "2": "cash_at_end"})

    kept = map_unknown_rows(mapping, pages, NON_FINANCIAL, fake)

    assert len(fake.client.calls) == 1
    assert [(p.row.label, p.values[0].value, s) for p, s in kept] == [
        ("Trésorerie à la clôture", Decimal("130"), CONFIRMED)
    ]


def test_proposals_that_fail_together_are_both_rejected():
    found = [value("cash_change", "30"), value("operating_cash_flow", "50")]
    investing = proposal("investing_cash_flow", "Flux d'investissement", "(40)")
    wrong = proposal("financing_cash_flow", "Remboursement d'emprunts", "(75)")
    assert confirm(NON_FINANCIAL, found, [investing, wrong]) == []


def test_two_rows_that_both_pass_the_check_are_still_a_guess():
    first = proposal("cash_at_end", "Trésorerie à la clôture", "130")
    second = proposal("cash_at_end", "Liquidités en fin de période", "130")
    assert confirm(NON_FINANCIAL, BALANCES, [first, second]) == []


def test_a_rejected_row_does_not_compete_with_the_others():
    # The detail fails the check in 2024; the total has an amount only in 2023, where no
    # check can be calculated, so it is kept as unchecked.
    detail = proposal("cash_at_end", "Encaissements reçus des clients", "75")
    row = UnmatchedRow(5, "Trésorerie à la clôture", ["", "130"], UNKNOWN_LABEL)
    total = Proposal(
        row, "cash_at_end", [Value("cash_at_end", LAST_YEAR, Decimal("130"), "130", 5, "")]
    )
    kept = confirm(NON_FINANCIAL, BALANCES, [detail, total])
    assert [(p.row.label, status) for p, status in kept] == [("Trésorerie à la clôture", UNCHECKED)]


def test_a_zero_on_an_optional_line_is_never_confirmed():
    # A missing exchange rate effect already counts as 0, so the check passes without it.
    found = [
        value("cash_change", "30"),
        value("operating_cash_flow", "50"),
        value("investing_cash_flow", "(40)"),
        value("financing_cash_flow", "20"),
    ]
    kept = confirm(
        NON_FINANCIAL, found, [proposal("exchange_rate_effect", "ET ÉQUIVALENT", "0,000")]
    )
    assert [status for _, status in kept] == [UNCHECKED]
