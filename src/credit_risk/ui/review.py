"""What the review screen shows, as plain functions testable without Streamlit.

Amounts are written one way whatever the document prints; an amount the pipeline did not
use stays visible, marked apart. How the screen looks is in design.py.
"""

import re
from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO

import pandas as pd
from pandas.io.formats.style import Styler
from PIL import Image, ImageDraw

from credit_risk.pipeline.ratios import to_dinars
from credit_risk.report.content import (
    STRONG_FALL,
    STRONG_RISE,
    VERIFIED,
    KeyFigure,
    RatioLine,
    alerts_of,
)
from credit_risk.ui.texts import ENGLISH, FRENCH, text, word

NOT_READ = "not_read"
MAIN_FIGURES = ("total_assets", "revenue", "net_income", "total_equity")
UNUSED = "#6b7280"  # an amount no ratio or check needs, in the table to choose a cell from
SELECTED = (4, 29, 93)
# The line proposed for a figure: the whole row, its amount darker, as with a highlighter.
PROPOSED_ROW = "#fdeeb8"
PROPOSED = "#fbbf05"
# Docling's own reading: one frame colour per table column, to see how it split them.
COLUMN_COLOURS = [(31, 119, 180), (214, 39, 40), (44, 160, 44), (148, 103, 189), (255, 127, 14)]


# The document lists of the document menu: scanned pages are read by OCR, so they are reviewed
# apart. A document whose pages are not read yet (kind None) is in both lists.
DIGITAL_DOCUMENTS = "digital"
SCANNED_DOCUMENTS = "scanned"
GROUPS = {DIGITAL_DOCUMENTS: {"digital"}, SCANNED_DOCUMENTS: {"scanned", "mixed"}}


def group_of(document: dict) -> str:
    """The list a document is shown in first."""
    return SCANNED_DOCUMENTS if document["kind"] in GROUPS[SCANNED_DOCUMENTS] else DIGITAL_DOCUMENTS


def documents_in(documents: list[dict], group: str) -> list[dict]:
    return [d for d in documents if d["kind"] is None or d["kind"] in GROUPS[group]]


def progress_text(progress: dict | None, language: str = ENGLISH) -> tuple[float, str]:
    """The share of the work done and what is happening now, for a progress bar."""
    if progress is None or progress["job_status"] == "queued":
        before = progress["waiting_before"] if progress else 0
        waiting = (
            text(language, "documents_before", count=before)
            if before
            else text(language, "next_in_line")
        )
        return 0.0, text(language, "waiting", waiting=waiting)
    if progress["step"] is None:
        return 0.0, text(language, "starting")
    number, count = progress["step_number"], progress["step_count"]
    label = word(language, "step", progress["step"])
    return (number - 1) / count, text(language, "step", number=number, count=count, label=label)


def day(iso_date: str | None) -> str | None:
    """A date as written in the statements: "2025-12-31" -> "31/12/2025"."""
    if not iso_date:
        return None
    year, month, number = iso_date[:10].split("-")
    return f"{number}/{month}/{year}"


def columns_text(columns: list[dict], language: str = ENGLISH) -> str:
    """The columns of amounts of a page, in order: "31/12/2025 real · 31/12/2024 real"."""
    return " · ".join(
        " ".join(
            part
            for part in (day(column["period_end"]), word(language, "column_type", column["type"]))
            if part
        )
        for column in columns
    )


def document_details(document: dict, language: str = ENGLISH) -> list[tuple[str, str]]:
    """What the pipeline found about the document, as (what, value) lines."""
    missing = text(language, "not_found")
    warnings = [word(language, "warning", warning) for warning in document["warnings"]]
    found = [
        ("company", document["company"]),
        ("period_end", day(document["period_end"])),
        ("fiscal_year", document["fiscal_year"] and str(document["fiscal_year"])),
        ("unit", document["unit"] and word(language, "unit", document["unit"])),
        ("kind", document["kind"] and word(language, "doc_kind", document["kind"])),
        ("pages", str(document["page_count"])),
        ("status", word(language, "status", document["status"])),
        ("uploaded", day(document["uploaded_at"])),
        ("warnings", ", ".join(warnings) or text(language, "none")),
    ]
    return [(text(language, f"detail.{key}"), value or missing) for key, value in found]


def pages_table(
    pages: list[dict], language: str = ENGLISH, statements_only: bool = False
) -> pd.DataFrame:
    """What each page holds, how it was read, and the columns of the statement pages."""
    shown = [page for page in pages if not statements_only or page["columns"]]
    return pd.DataFrame(
        [
            [
                page["number"],
                word(language, "kind", page["kind"]),
                text(language, "read.scanned" if page["is_scanned"] else "read.digital"),
                page["table_count"],
                columns_text(page["columns"], language),
            ]
            for page in shown
        ],
        columns=[
            text(language, f"column.{key}")
            for key in ("page", "holds", "read", "tables", "columns")
        ],
    )


def cell_state(cell: dict) -> str | None:
    """NOT_READ for an amount the pipeline could not use; None for every other cell."""
    return NOT_READ if cell["value_id"] is None and cell["not_read"] else None


def amount_text(value: str) -> str:
    """An amount as the pipeline read it, written one way for every document: minus sign,
    spaces between thousands, millimes after a comma only when there are some.
    "-150229.000" -> "-150 229"; "5577515.245" -> "5 577 515,245"."""
    amount = Decimal(value)
    text = f"{abs(amount):,.3f}".replace(",", " ").replace(".", ",").removesuffix(",000")
    return f"-{text}" if amount < 0 else text


def short_amount(value: Decimal, language: str = ENGLISH) -> str:
    """An amount in dinars for the top of the screen: "149,5 M", or in full below a million."""
    if abs(value) < 1_000_000:
        return amount_text(str(round(value)))
    shown = f"{value / 1_000_000:,.1f}".replace(",", " ") + " M"
    return shown.replace(".", ",") if language == FRENCH else shown


def period_figures(document: dict, values: list[dict], period: str | None) -> dict[str, Decimal]:
    """The real figures of a period, in dinars."""
    return {
        value["field"]: to_dinars(Decimal(value["value"]), document["unit"])
        if document["unit"]
        else Decimal(value["value"])
        for value in values
        if value["column_type"] == "real" and value["period_end"] == period
    }


def period_before(period: str, periods: list[str]) -> str | None:
    """The period to compare with: the same day a year before when the statements print it
    (six months compare with six months), else the latest one before."""
    earlier = sorted((p for p in periods if p < period), reverse=True)
    same_day = f"{int(period[:4]) - 1}{period[4:]}"
    return same_day if same_day in earlier else next(iter(earlier), None)


def main_figures(figures: dict[str, Decimal], language: str = ENGLISH) -> list[tuple[str, str]]:
    """The figures that give the size of the company, for the top of the screen."""
    return [
        (word(language, "field", name), short_amount(figures[name], language))
        for name in MAIN_FIGURES
        if name in figures
    ]


@dataclass(frozen=True)
class FailedRule:
    """A calculation that does not match, with the figures the analyst compares."""

    rule: str
    period: str
    amounts: str | None  # both sides and their difference, for an accounting rule
    figures: list[tuple[str, str, int]]  # the line as printed, its amount and its page
    pages: frozenset[int]


def printed_labels(statements: list[dict]) -> dict[int, str]:
    """The label of the row each value was read from, in the words of the PDF."""
    found = {}
    for statement in statements:
        for row in (row for rows in statement["tables"] for row in rows):
            label = row[0].get("added_label") or row[0]["text"].strip()
            for cell in row:
                if cell["value_id"] is not None and label:
                    found[cell["value_id"]] = label
    return found


def failed_rules(
    values: list[dict], statements: list[dict], language: str = ENGLISH
) -> list[FailedRule]:
    """The rules that fail, each once for its column, with every figure they use: the rule
    says that something is wrong, not which figure."""
    labels = printed_labels(statements)
    groups: dict[tuple, list[tuple[dict, dict]]] = {}
    for value in values:
        for failed in value["failed_checks"]:
            key = (failed["check"], value["period_end"], value["column_type"])
            if "left" not in failed["detail"]:  # a check of one value, not of a column
                key += (value["id"],)
            groups.setdefault(key, []).append((value, failed["detail"]))
    rules = []
    for (check, period_end, column_type, *_), used in groups.items():
        detail = used[0][1]
        amounts = None
        if "left" in detail:
            left, right = Decimal(str(detail["left"])), Decimal(str(detail["right"]))
            sides = {"left": left, "right": right, "gap": abs(left - right)}
            shown = {side: amount_text(str(amount)) for side, amount in sides.items()}
            amounts = text(language, "rules.amounts", **shown)
        kind = "" if column_type == "real" else f" {word(language, 'column_type', column_type)}"
        figures = [
            (
                labels.get(value["id"]) or word(language, "field", value["field"]),
                amount_text(value["value"]),
                value["page_number"],
            )
            for value, _ in used
        ]
        rules.append(
            FailedRule(
                word(language, "rule", check),
                f"{day(period_end)}{kind}",
                amounts,
                figures,
                frozenset(page for *_, page in figures),
            )
        )
    return rules


def points_to_look_at(
    figures: dict[str, Decimal], ratios: list[dict], before: list[dict], language: str = ENGLISH
) -> list[tuple[str, bool]]:
    """The facts the report calls alerts, told while the analyst reviews: same rules, on
    every figure read, accepted or not. Each with whether it is an improvement."""
    earlier = {ratio["ratio"]: ratio["value"] for ratio in before}
    earlier_warnings = {ratio["ratio"]: tuple(ratio["warnings"]) for ratio in before}
    texts = {
        ratio["ratio"]: [
            ratio_text(value, ratio["unit"], language)
            for value in (earlier.get(ratio["ratio"]), ratio["value"])
        ]
        for ratio in ratios
    }
    key_figures = [KeyFigure(name, value, None, "", 0) for name, value in figures.items()]
    lines = [
        RatioLine(
            ratio["ratio"],
            ratio["name"],
            ratio["family"],
            ratio["unit"],
            VERIFIED,
            None if ratio["value"] is None else float(ratio["value"]),
            None if (value := earlier.get(ratio["ratio"])) is None else float(value),
            tuple(ratio["warnings"]),
            better=ratio["better"],
            previous_warnings=earlier_warnings.get(ratio["ratio"], ()),
        )
        for ratio in ratios
    ]
    points = []
    for alert in alerts_of(key_figures, lines):
        if alert.code in (STRONG_RISE, STRONG_FALL):
            name = word(language, "ratio", alert.subject)
            change = f"{name} : {' → '.join(texts[alert.subject])}"
            points.append((change, alert.improved is True))
        else:
            kind = "ratio" if alert.subject in texts else "field"
            subject = word(language, kind, alert.subject)
            points.append((text(language, f"report.alert.{alert.code}", subject=subject), False))
    return points


def trend_lines(trends: list[dict], language: str = ENGLISH) -> list[tuple[str, list]]:
    """The ratios of a company over the years, by family, as the charts take them: for each
    year, its name, the value as written, the value, and whether its figures are accepted."""
    families: dict[str, list] = {}
    for trend in trends:
        points = []
        for point in trend["points"]:
            value = None if point["value"] is None else Decimal(point["value"])
            if value is not None and trend["unit"] == "amount":
                shown = short_amount(value, language)
            else:
                shown = ratio_text(point["value"], trend["unit"], language)
            number = None if value is None else float(value)
            points.append((point["period_end"][:4], shown, number, point["accepted"]))
        name = word(language, "ratio", trend["ratio"])
        families.setdefault(trend["family"], []).append((name, points))
    return [(word(language, "family", family), ratios) for family, ratios in families.items()]


def ratio_text(value: str | None, unit: str, language: str = ENGLISH) -> str:
    """A ratio as an analyst reads it: "1.33x", "12.5 %", or dinars like the amounts."""
    if value is None:
        return text(language, "not_calculable")
    number = Decimal(value)
    if unit == "amount":
        return f"{amount_text(str(round(number)))} TND"
    shown = f"{number:.2f}x" if unit == "ratio" else f"{number * 100:.1f} %"
    return shown.replace(".", ",") if language == FRENCH else shown


def figure_table(rows: list[list[dict]], value_id: int | None) -> Styler:
    """A statement table with the line proposed for a figure highlighted (its amount
    darker), and the amounts the pipeline did not use in grey."""
    names = column_names(len(rows[0]) if rows else 0)
    texts = pd.DataFrame([[shown_text(cell) for cell in row] for row in rows], columns=names)

    def css(cell: dict, proposed_row: bool) -> str:
        if value_id is not None and cell["value_id"] == value_id:
            return f"background-color: {PROPOSED}; color: #111827; font-weight: bold"
        if proposed_row:
            return f"background-color: {PROPOSED_ROW}; color: #111827"
        return f"color: {UNUSED}" if cell_state(cell) else ""

    styles = pd.DataFrame(
        [
            [css(cell, any(c["value_id"] == value_id for c in row)) for cell in row]
            if value_id is not None
            else [css(cell, False) for cell in row]
            for row in rows
        ],
        columns=names,
    )
    return texts.style.apply(lambda _: styles, axis=None)


def split_ratios(ratios: list[dict]) -> tuple[list[dict], list[dict]]:
    """The ratios the statement tables give, and those they do not."""
    return (
        [ratio for ratio in ratios if ratio["value"] is not None],
        [ratio for ratio in ratios if ratio["value"] is None],
    )


def term_name(ratio: dict, name: str, language: str = ENGLISH) -> str:
    """The general name of a term of a formula: "Financial debt", "Total equity"."""
    term = next((term for term in ratio.get("terms", []) if term["name"] == name), None)
    return word(language, "derived" if term and term["formula"] else "field", name)


def in_words(ratio: dict, formula: str, language: str = ENGLISH) -> str:
    """A formula in general words: "Financial debt ÷ Total equity"."""
    named = re.sub(r"[a-z_]+", lambda found: term_name(ratio, found.group(), language), formula)
    return named.replace(" / ", " ÷ ")


def calculation(ratio: dict, language: str = ENGLISH) -> str | None:
    """The formula with its amounts: "10 557 460 ÷ 102 992 808 = 0,10x"."""
    if ratio["value"] is None:
        return None
    amounts = {term["name"]: term["value"] for term in ratio["terms"]}
    if any(amounts[name] is None for name in re.findall(r"[a-z_]+", ratio["formula"])):
        return None

    def amount(found: re.Match) -> str:
        shown = amount_text(amounts[found.group()])
        return f"({shown})" if shown.startswith("-") else shown

    numbers = re.sub(r"[a-z_]+", amount, ratio["formula"]).replace(" / ", " ÷ ")
    return f"{numbers} = {ratio_text(ratio['value'], ratio['unit'], language)}"


# Companies often print these two on one line, "Concours bancaires et autres passifs
# financiers": the second one is then already counted with the first.
GROUPED_WITH = {
    "other_current_financial_liabilities": "bank_overdrafts_and_other_financial_liabilities"
}


def terms_table(ratio: dict, language: str = ENGLISH) -> pd.DataFrame:
    """Each term of the formula: the line of the statement it comes from, its amount and its
    page. A calculated value gives the terms it is made of. A term that is not in the tables
    gives the closest line, to understand it only: its amount is not used."""
    rows = []
    for term in ratio["terms"]:
        if term["formula"]:
            line, where = f"= {in_words(ratio, term['formula'], language)}", ""
        else:
            line, where = f"« {term['label']} »", word(language, "kind", term["statement"])
            closest = word(language, "closest", term["name"])
            grouped = GROUPED_WITH.get(term["name"])
            if not term["found"] and any(
                other["name"] == grouped and other["found"] for other in ratio["terms"]
            ):
                name = next(o["label"] for o in ratio["terms"] if o["name"] == grouped)
                line, where = text(language, "already_in", line=name), ""
            elif not term["found"] and closest != word(language, "", term["name"]):
                line, where = text(language, "closest_line", line=closest), ""
        if term["value"] is None:
            amount = text(language, "not_found")
        elif not term["found"]:
            amount = text(language, "counted_as_zero")
        else:
            amount = amount_text(term["value"])
        page = "" if term["page_number"] is None else str(term["page_number"])
        rows.append([term_name(ratio, term["name"], language), line, where, amount, page])
    return pd.DataFrame(
        rows,
        columns=[
            text(language, f"column.{key}")
            for key in ("term", "table_line", "statement", "used_amount", "on_page")
        ],
    )


def why_not_calculable(ratio: dict, language: str = ENGLISH) -> str:
    """Why a ratio has no value, in the analyst's words."""
    if ratio["missing"]:
        fields = ", ".join(term_name(ratio, field, language) for field in ratio["missing"])
        return text(language, "missing_figures", fields=fields)
    if ratio["ratio"] == "interest_coverage":
        return text(language, "no_financial_expenses")
    return text(language, "division_by_zero")


def ratio_badge(ratio: dict) -> str:
    """A tick once every figure of the ratio is accepted."""
    return "✓" if ratio["value"] is not None and ratio["accepted"] else ""


def shown_text(cell: dict) -> str:
    """What a cell shows after processing: the amount read from it, written the same way
    whether or not it gave a value, else its printed text; for a row printed without a
    label, the name of its figure."""
    amount = cell["value"] if cell["value"] is not None else cell.get("amount")
    if amount is not None:
        return amount_text(amount)
    return cell["text"] or cell.get("added_label") or ""


def printed_in(
    answer: str, pages: list[int], statements: list[dict], most: int = 3
) -> list[tuple[dict, list[dict], dict]]:
    """Where the amounts an answer gives are printed, on the pages it cites: the page, the
    row and the cell of each."""
    said = {re.sub(r"\s", "", found) for found in re.findall(r"\d[\d\s]*\d(?:,\d+)?", answer)}
    places, seen = [], set()
    for page in statements:
        for row in (row for rows in page["tables"] for row in rows):
            for cell in row:
                amount = re.sub(r"\s", "", shown_text(cell)).lstrip("-")
                if (
                    page["number"] in pages
                    and cell["box"]
                    and len(amount) > 4  # not a year or a note number
                    and amount in said - seen
                ):
                    seen.add(amount)
                    places.append((page, row, cell))
    return places[:most]


def table_changes(rows: list[list[dict]], corrected: pd.DataFrame) -> list[dict]:
    """The cells whose text the analyst changed in the editable table."""
    corrected = corrected.fillna("")  # an emptied cell
    return [
        {"row": r, "column": c, "text": text}
        for r, row in enumerate(rows)
        for c, cell in enumerate(row)
        if (text := str(corrected.iat[r, c]).strip()) != cell["text"].strip()
    ]


def column_names(count: int) -> list[str]:
    """Columns are numbered: the table's own header is one of its rows, as printed."""
    return [str(number) for number in range(1, count + 1)]


def plain_table(rows: list[list[dict]]) -> pd.DataFrame:
    """A table exactly as Docling read it: its cell texts, nothing added."""
    names = column_names(len(rows[0]) if rows else 0)
    return pd.DataFrame([[cell["text"] for cell in row] for row in rows], columns=names)


def docling_frames(tables: list[list[list[dict]]]) -> list[tuple[list[float], tuple, int]]:
    """A frame around every cell Docling read, coloured by its column."""
    return [
        (cell["box"], COLUMN_COLOURS[column % len(COLUMN_COLOURS)], 2)
        for rows in tables
        for row in rows
        for column, cell in enumerate(row)
        if cell["box"] and cell["text"]
    ]


def selected_frame(selected: dict | None) -> list[tuple[list[float], tuple, int]]:
    """The frame of the selected cell on the page (box, colour, width)."""
    return [(selected["box"], SELECTED, 4)] if selected and selected["box"] else []


def draw_frames(png: bytes, frames: list, scale: float) -> Image.Image:
    """The page image with the frames drawn. Boxes are in PDF points from the top left
    corner; the image has `scale` pixels per point."""
    image = Image.open(BytesIO(png)).convert("RGB")
    draw = ImageDraw.Draw(image)
    margin = 2 * scale
    for box, colour, width in frames:
        left, top, right, bottom = (coordinate * scale for coordinate in box)
        draw.rectangle(
            (left - margin, top - margin, right + margin, bottom + margin),
            outline=colour,
            width=width,
        )
    return image
