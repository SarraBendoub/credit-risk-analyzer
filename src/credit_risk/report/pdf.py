"""The report as a PDF, made on the machine with ReportLab (no outside service)."""

from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from credit_risk.report.content import NOT_CALCULABLE, NOT_VERIFIED, VERIFIED, Report
from credit_risk.report.texts import amount_text, change_text, ratio_text
from credit_risk.ui.texts import text, word

FAMILIES = ("liquidity", "solvency", "profitability", "activity")
HEADER = colors.HexColor("#1e3a5f")
ALERT = colors.HexColor("#b45309")


def table(rows: list[list[str]], widths: list[float]) -> Table:
    grid = Table(rows, colWidths=[w * cm for w in widths], repeatRows=1)
    grid.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), HEADER),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f1f5f9")]),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    return grid


def render_pdf(report: Report, summary: str | None, summary_by: str, language: str) -> bytes:
    """The PDF of a report; `summary_by` says who wrote the summary: "llm" or "analyst"."""
    styles = getSampleStyleSheet()
    body, small = styles["BodyText"], styles["Italic"]

    def t(key: str, **values) -> str:
        return text(language, key, **values)

    def p(content: str, style=body) -> Paragraph:
        return Paragraph(escape(content), style)

    previous = str(report.previous_period) if report.previous_period else "—"
    story = [
        Paragraph(escape(t("report.title")), styles["Title"]),
        p(t("report.company", value=report.company or t("company_not_found"))),
        p(t("report.period", value=report.period_end, previous=previous)),
        p(t("report.unit", value=word(language, "unit", report.unit) if report.unit else "—")),
    ]
    if report.warnings:
        story.append(p(", ".join(word(language, "warning", w) for w in report.warnings)))
    story += [p(t("report.purpose"), small), Spacer(1, 0.4 * cm)]

    story.append(Paragraph(escape(t("report.summary")), styles["Heading2"]))
    if summary:
        story.append(p(summary))
        story.append(p(t(f"report.summary_by.{summary_by}"), small))
    else:
        story.append(p(t("report.no_summary"), small))

    story.append(Paragraph(escape(t("report.alerts")), styles["Heading2"]))
    if report.alerts:
        for alert in report.alerts:
            subject = word(language, "ratio", alert.subject)
            if alert.subject in {figure.field for figure in report.figures}:
                subject = word(language, "field", alert.subject)
            line = Paragraph(
                f'<font color="{ALERT.hexval().replace("0x", "#")}">■</font> '
                + escape(t(f"report.alert.{alert.code}", subject=subject)),
                body,
            )
            story.append(line)
    elif not report.not_compared:
        story.append(p(t("report.no_alert")))
    if report.not_compared:
        names = ", ".join(word(language, "ratio", ratio.id) for ratio in report.not_compared)
        year = report.previous_period.year
        story.append(p(t("report.not_compared", year=year, names=names)))

    story.append(Paragraph(escape(t("report.figures")), styles["Heading2"]))
    rows = [[t("report.figure"), str(report.period_end), previous, t("column.on_page")]]
    for figure in report.figures:
        rows.append(
            [
                word(language, "field", figure.field),
                amount_text(figure.value),
                amount_text(figure.previous) if figure.previous is not None else "—",
                f"{figure.page_number}{' *' if figure.corrected else ''}",
            ]
        )
    story.append(table(rows, [7, 3.6, 3.6, 1.6]))
    story.append(p(t("report.in_dinars"), small))
    if any(figure.corrected for figure in report.figures):
        story.append(p(t("report.corrected"), small))

    story.append(Paragraph(escape(t("report.ratios")), styles["Heading2"]))
    verified = [ratio for ratio in report.ratios if ratio.status == VERIFIED]
    for family in FAMILIES:
        lines = [ratio for ratio in verified if ratio.family == family]
        if not lines:
            continue
        story.append(Paragraph(escape(word(language, "family", family)), styles["Heading4"]))
        rows = [[t("ratio"), str(report.period_end), previous, t("report.change")]]
        for ratio in lines:
            rows.append(
                [
                    word(language, "ratio", ratio.id),
                    ratio_text(ratio.value, ratio.unit, language),
                    ratio_text(ratio.previous, ratio.unit, language)
                    if ratio.previous is not None
                    else "—",
                    change_text(ratio.change, language) or "—",
                ]
            )
        story.append(table(rows, [7, 3.6, 3.6, 2.4]))
    for status in (NOT_VERIFIED, NOT_CALCULABLE):
        names = [word(language, "ratio", r.id) for r in report.ratios if r.status == status]
        if names:
            story.append(Spacer(1, 0.2 * cm))
            story.append(p(t(f"report.{status}", names=", ".join(names))))

    story += [Spacer(1, 0.6 * cm), p(t("report.accepted_only"), small)]
    output = BytesIO()
    SimpleDocTemplate(
        output,
        pagesize=A4,
        title=t("report.title"),
        leftMargin=2 * cm,
        rightMargin=2 * cm,
        topMargin=1.8 * cm,
        bottomMargin=1.8 * cm,
    ).build(story)
    return output.getvalue()
