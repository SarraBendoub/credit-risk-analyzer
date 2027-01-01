from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pypdfium2 as pdfium
import pytest

from credit_risk.report.content import (
    NEGATIVE_EQUITY,
    NET_LOSS,
    NOT_CALCULABLE,
    NOT_VERIFIED,
    STRONG_FALL,
    STRONG_RISE,
    VERIFIED,
    FigureIn,
    OutOfScope,
    build_report,
)
from credit_risk.report.pdf import render_pdf
from credit_risk.report.summary import (
    SummaryWriter,
    alerts_mentioned,
    contradictions,
    facts,
    fill,
    problems,
    values_named,
)
from credit_risk.statement_types import get_statement_type

STATEMENT_TYPE = get_statement_type("non_financial")
NOW, BEFORE = date(2024, 12, 31), date(2023, 12, 31)


def figures(accepted: bool = True, **values) -> dict[str, FigureIn]:
    return {
        name: FigureIn(Decimal(value), str(value), 2, accepted) for name, value in values.items()
    }


def report(now: dict | None = None, before: dict | None = None, **changes):
    now = now or figures(
        current_assets_total=200,
        current_liabilities_total=160,
        total_equity=400,
        total_equity_and_liabilities=1000,
        total_assets=1000,
        revenue=500,
        net_income=40,
    )
    before = before or figures(
        current_assets_total=150,
        current_liabilities_total=160,
        total_equity=380,
        total_equity_and_liabilities=950,
        total_assets=950,
        revenue=480,
        net_income=38,
    )
    arguments = {"company": "SOCIETE X", "unit": "dinar", "warnings": []} | changes
    return build_report(STATEMENT_TYPE, figures={NOW: now, BEFORE: before}, **arguments)


def ratio(found, ratio_id):
    return next(line for line in found.ratios if line.id == ratio_id)


def test_ratios_and_their_change_come_from_accepted_figures():
    found = report()
    assert (found.period_end, found.previous_period) == (NOW, BEFORE)
    current = ratio(found, "current_ratio")
    assert current.status == VERIFIED
    assert (current.value, current.previous) == (1.25, 0.9375)
    assert current.change == pytest.approx(1 / 3)
    # Financial debt lines are optional: missing, they count as zero, as in the pipeline.
    assert ratio(found, "net_debt_to_ebitda").status == NOT_CALCULABLE


def test_a_figure_not_accepted_leaves_its_ratios_not_verified():
    now = figures(current_assets_total=200, current_liabilities_total=160, total_equity=400)
    now |= figures(False, inventories=50)  # optional: missing, it would count as zero
    found = report(now)
    assert ratio(found, "quick_ratio").status == NOT_VERIFIED
    assert ratio(found, "quick_ratio").value is None
    assert ratio(found, "current_ratio").status == VERIFIED


def test_a_net_income_not_accepted_is_not_replaced_by_profit_after_tax():
    now = figures(total_equity=400, profit_after_tax=30) | figures(False, net_income=30)
    found = report(now)
    assert ratio(found, "return_on_equity").status == NOT_VERIFIED
    assert "net_income" not in {figure.field for figure in found.figures}
    without_line = figures(total_equity=400, profit_after_tax=30)
    assert ratio(report(without_line), "return_on_equity").value == 0.075


def test_key_figures_are_in_dinars_with_their_source():
    found = report(unit="thousand_dinars")
    revenue = next(figure for figure in found.figures if figure.field == "revenue")
    assert (revenue.value, revenue.previous, revenue.page_number) == (500000, 480000, 2)


def test_alerts_state_facts_only():
    now = figures(
        current_assets_total=100,  # current ratio 0.625 after 0.9375: -33 %
        current_liabilities_total=160,
        total_equity=-10,
        total_equity_and_liabilities=1000,
        total_assets=1000,
        net_income=-5,
    )
    codes = {(alert.code, alert.subject) for alert in report(now).alerts}
    assert {(NEGATIVE_EQUITY, "total_equity"), (NET_LOSS, "net_income")} <= codes
    assert (STRONG_FALL, "current_ratio") in codes
    assert ("negative_divisor", "return_on_equity") in codes
    # A loss over negative equity is a positive return: the alert on its divisor says so.
    assert {code for code in codes if code[0] == STRONG_RISE} == {(STRONG_RISE, "return_on_equity")}


def test_a_change_of_25_percent_is_not_an_alert():
    now = figures(current_assets_total=125, current_liabilities_total=100)
    before = figures(current_assets_total=100, current_liabilities_total=100)
    assert not report(now, before).alerts


@pytest.mark.parametrize("warning", ["interim", "consolidated", "financial_sector"])
def test_documents_out_of_scope_get_no_report(warning):
    with pytest.raises(OutOfScope):
        report(warnings=[warning, "pro_forma"])
    assert report(warnings=["pro_forma"]).warnings == ("pro_forma",)  # labelled, accepted


GOOD = (
    "La liquidité générale est en hausse, à {current_ratio} contre {current_ratio.previous}. "
    "Les capitaux propres atteignent {total_equity}."
)


def test_a_summary_with_placeholders_only_is_kept_and_filled_by_code():
    found = report()
    assert problems(GOOD, found, "fr") == []
    assert fill(GOOD, found, "fr") == (
        "La liquidité générale est en hausse, à 1,25x contre 0,94x. "
        "Les capitaux propres atteignent 400 TND."
    )


@pytest.mark.parametrize(
    ("summary", "problem"),
    [
        ("La liquidité générale est de 1,25.", "digit outside a placeholder"),
        ("Le ratio {gearing_ratio} est bas.", "unknown placeholder {gearing_ratio}"),
        ("Nous recommandons d'accorder le crédit.", "recommendation: recommandons"),
        ("The loan should be granted.", "recommendation: should be granted"),
        ("La liquidité générale baisse à {current_ratio}.", "contradiction: current_ratio"),
        ("", "empty summary"),
        ("Le chiffre d'affaires est en baisse, à {revenue}.", "contradiction: revenue"),
        (
            "La liquidité générale passe de {current_ratio} à {current_ratio.previous}.",
            "wrong order: current_ratio",
        ),
    ],
)
def test_a_summary_that_breaks_a_rule_is_refused(summary, problem):
    assert problem in problems(summary, report(), "fr")


def test_purchases_are_not_a_recommendation():
    assert problems("Les achats d'approvisionnements consommés pèsent.", report(), "fr") == []


def test_contradictions_are_read_in_sentences_about_one_ratio():
    found = report()
    two = "La liquidité générale monte et le ROE {return_on_equity} baisse, {current_ratio}."
    assert contradictions(two, found) == []  # two ratios: the direction is not attributed
    assert contradictions("{current_ratio} : en baisse.", found) == ["current_ratio"]


def test_alerts_mentioned_is_the_share_of_alert_subjects_named():
    now = figures(total_equity=-10, net_income=-5, total_assets=100)
    found = report(now, figures(revenue=1))  # no previous ratio: no change alert
    # Negative equity, net loss, and the negative divisor of the return on equity.
    assert len(found.alerts) == 3
    assert alerts_mentioned("Les capitaux propres sont de {total_equity}.", found) == 1 / 3
    calm = figures(current_assets_total=100, current_liabilities_total=100)
    assert alerts_mentioned("Rien.", report(calm, calm)) is None  # no alert


class FakeLLM:
    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.questions = []

    def chat(self, model, messages, options, think):
        self.questions.append(list(messages))
        return SimpleNamespace(message=SimpleNamespace(content=self.answers.pop(0)))


def test_a_refused_draft_is_asked_again_once_with_its_problems():
    llm = FakeLLM("La liquidité générale est de 1,25.", GOOD)
    draft = SummaryWriter("model", llm).write(report(), "fr")
    assert (draft.attempts, draft.problems) == (2, [])
    assert draft.text.startswith("La liquidité générale est en hausse, à 1,25x")
    assert "digit outside a placeholder" in llm.questions[1][-1]["content"]
    assert "{current_ratio}" in llm.questions[0][1]["content"]  # the facts, as placeholders


def test_the_analyst_writes_the_summary_when_every_draft_is_refused():
    draft = SummaryWriter("model", FakeLLM("12", "Accorder le crédit.")).write(report(), "fr")
    assert draft.text is None
    assert draft.attempts == 2
    assert draft.problems == ["recommendation: Accorder le crédit"]


def test_the_pdf_holds_the_identity_summary_and_ratios():
    content = render_pdf(report(), "Un résumé.", "llm", "fr")
    pdf = pdfium.PdfDocument(content)
    text = "".join(page.get_textpage().get_text_range() for page in pdf)
    pdf.close()
    assert "SOCIETE X" in text
    assert "Un résumé." in text
    assert "Liquidité générale" in text and "1,25x" in text and "+33,3 %" in text
    assert "Écrit par le LLM local" in text


def test_the_reasoning_printed_before_the_answer_is_left_out():
    llm = FakeLLM("Wait, 12 is wrong. Let me think.\n</think>\n\n" + GOOD)
    draft = SummaryWriter("model", llm).write(report(), "fr")
    assert (draft.attempts, draft.template) == (1, GOOD)


def test_a_change_told_in_the_right_order_is_kept():
    right = "La liquidité générale passe de {current_ratio.previous} à {current_ratio}."
    assert problems(right, report(), "fr") == []


def test_values_named_counts_the_values_written_after_their_name():
    found = report()
    assert values_named(GOOD, found, "fr") == 1  # liquidité générale, capitaux propres
    bare = "Une baisse du rapport {current_ratio} et une hausse de {total_equity}."
    assert values_named(bare, found, "fr") == 0
    assert values_named("Rien.", found, "fr") is None


def test_a_figure_the_analyst_corrected_is_marked():
    now = figures(revenue=500, net_income=40)
    assert "Corrigé par l'analyste" not in pdf_text(report(now=now))
    now["revenue"] = FigureIn(Decimal(500), "500", 2, True, corrected=True)
    built = report(now=now)
    assert [f.field for f in built.figures if f.corrected] == ["revenue"]
    assert "Corrigé par l'analyste" in pdf_text(built)


def not_compared():
    """A report whose previous figures are printed but not accepted."""
    return report(before=figures(False, current_assets_total=300, current_liabilities_total=160))


def test_a_previous_year_not_accepted_is_said_and_not_no_alert():
    found = not_compared()
    assert [line.id for line in found.not_compared] == ["current_ratio", "quick_ratio"]
    assert ratio(found, "current_ratio").previous is None
    text = " ".join(pdf_text(found).split())
    assert "Comparaison impossible : chiffres de 2023 non acceptés" in text
    assert "Aucune alerte" not in text
    assert not report().not_compared
    # Not printed at all: nothing to accept, so nothing is asked.
    assert not report(before=figures(revenue=1)).not_compared


def test_an_alert_is_kept_next_to_a_comparison_not_possible():
    now = figures(current_assets_total=200, current_liabilities_total=160, net_income=-5)
    before = figures(False, current_assets_total=300, current_liabilities_total=160)
    text = " ".join(pdf_text(report(now, before)).split())
    assert "Résultat net" in text and "perte" in text and "Comparaison impossible" in text


def test_an_optional_previous_figure_not_accepted_does_not_count_as_zero():
    now = figures(current_assets_total=200, current_liabilities_total=160, inventories=50)
    before = figures(current_assets_total=150, current_liabilities_total=160)
    before |= figures(False, inventories=70)
    quick = ratio(report(now, before), "quick_ratio")
    assert (quick.previous, quick.not_compared) == (None, True)
    assert ratio(report(now, before), "current_ratio").previous == 0.9375


@pytest.mark.parametrize(
    ("summary", "problem"),
    [
        (
            "Aucune alerte n'est signalée.",
            "says there is no alert, but the comparison is impossible",
        ),
        ("La liquidité générale est en hausse, à {current_ratio}.", "change not known"),
    ],
)
def test_a_summary_does_not_hide_a_comparison_not_possible(summary, problem):
    found = not_compared()
    assert "- none" not in facts(found, "fr")
    assert any(line.startswith(problem) for line in problems(summary, found, "fr"))
    assert problems("Aucune alerte.", report(), "fr") == []


def test_an_alert_gives_its_values_and_the_amounts_it_is_made_of():
    now = figures(revenue=1000, operating_profit=32)
    before = figures(revenue=1000, operating_profit=79)
    text = " ".join(pdf_text(report(now, before, unit="thousand_dinars")).split())
    assert "Marge opérationnelle : forte baisse, de 7,9 % (2023) à 3,2 % (2024)." in text
    assert "79 000 TND en 2023, 32 000 TND en 2024" in text
    assert "1 000 000 TND en 2023, 1 000 000 TND en 2024" in text
    assert "plus de 25 %" in text


def test_a_loss_gives_its_amount_and_a_debt_its_general_name():
    now = figures(net_income=-5, total_equity=100, long_term_borrowings=50)
    before = figures(net_income=5, total_equity=100, long_term_borrowings=20)
    text = " ".join(pdf_text(report(now, before, unit=None)).split())
    assert "5 en 2023, -5 en 2024" in text  # the unit is not known: no TND
    # The debt lines not printed count as zero: the debt is told as one amount.
    assert "20 en 2023, 50 en 2024" in text


def pdf_text(built) -> str:
    pdf = pdfium.PdfDocument(render_pdf(built, "Un résumé.", "llm", "fr"))
    return "".join(page.get_textpage().get_text_range() for page in pdf)


def test_the_sign_of_the_charges_comes_from_every_figure_read():
    # Carthage Cement: the tax, printed negative, was not accepted, and the report gave an
    # interest coverage of -2.25 where the screen gave 2.25.
    def period(operating_profit: int, expenses: int, tax: int) -> dict[str, FigureIn]:
        accepted = figures(operating_profit=operating_profit, net_financial_expenses=expenses)
        return accepted | figures(False, income_tax=tax)

    found = report(
        period(102_647_689, -45_591_647, -1_010_457), period(81_784_217, -45_859_656, -851_906)
    )
    coverage = ratio(found, "interest_coverage")
    assert round(coverage.value, 2) == 2.25
    assert (round(coverage.previous, 2), coverage.warnings) == (1.78, ())
    assert [(alert.code, alert.improved) for alert in found.alerts] == [(STRONG_RISE, True)]


def test_a_lower_debt_is_an_improvement_but_not_over_negative_equity():
    def period(equity: int, borrowings: int) -> dict[str, FigureIn]:
        return figures(total_equity=equity, long_term_borrowings=borrowings)

    def improved(now: dict, before: dict) -> bool | None:
        return ratio(report(now, before), "gearing").improved

    assert improved(period(100, 50), period(100, 100)) is True
    assert improved(period(100, 100), period(100, 50)) is False
    assert improved(period(-100, 100), period(100, 100)) is None


@pytest.mark.parametrize(
    ("written", "start"),
    [
        ("Une forte baisse du {current_ratio}.", "Une forte baisse de la liquidité générale ("),
        ("Une baisse de la {current_ratio}.", "Une baisse de la liquidité générale ("),
        ("Une hausse de {current_ratio}.", "Une hausse (liquidité générale : "),
        ("Une baisse du {gearing}.", "Une baisse de l'endettement ("),
        ("La liquidité générale est de {current_ratio}.", "La liquidité générale est de 1,25x"),
    ],
)
def test_a_value_written_in_the_place_of_its_name_gets_its_name(written, start):
    now = figures(
        current_assets_total=200,
        current_liabilities_total=160,
        total_equity=100,
        long_term_borrowings=50,
    )
    assert fill(written, report(now, now), "fr").startswith(start)


def test_a_value_its_sentence_does_not_name_gets_its_name():
    now = figures(
        current_assets_total=200,
        current_liabilities_total=160,
        cash=16,
        total_equity=100,
        long_term_borrowings=50,
    )
    content = report(now, now)
    written = (
        "La liquidité générale est de {current_ratio}. Les alertes portent sur {cash_ratio} et "
        "{gearing} : {cash_ratio} est faible. La société a une dette ({gearing})."
    )
    assert fill(written, content, "fr") == (
        "La liquidité générale est de 1,25x. Les alertes portent sur 0,10x (liquidité immédiate) "
        "et 0,50x (endettement) : 0,10x est faible. La société a une dette (endettement : 0,50x)."
    )


def test_the_llm_reads_the_name_of_each_alert():
    now = figures(current_assets_total=100, current_liabilities_total=160)
    before = figures(current_assets_total=150, current_liabilities_total=160)
    assert "- Liquidité générale {current_ratio}: strong fall, the position weakens" in facts(
        report(now, before), "fr"
    )
