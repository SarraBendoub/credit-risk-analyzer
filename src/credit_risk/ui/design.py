"""How the screen looks: navy and amber, and one idea, the highlighter.

Amber marks where a figure comes from, as an analyst does on paper: the amount on the PDF
page when its row is pointed at, and the printed lines a ratio is made of, cut out of the
page. Everything here returns HTML or images; nothing calls Streamlit or the API.
"""

import ast
import base64
import math
import re
from html import escape
from io import BytesIO
from statistics import median

from PIL import Image, ImageChops, ImageDraw

from credit_risk.ui.review import FailedRule, cell_state, shown_text
from credit_risk.ui.texts import text, word

NAVY = "#041d5d"
AMBER = "#fbbf05"
CUT_SCALE = 1.36  # CSS pixels per PDF point for the lines cut out of a page
MIN_ANGLE, MIN_PAIRS = 0.15, 5  # degrees, amounts side by side: below, a page is straight
TALL_TABLE = 260  # points: of a taller table, only the rows around an amount are shown
PAPER = "#e9edf6"  # between two cuts of a table
FIGURES = "Bahnschrift, 'DIN Alternate', 'Segoe UI', sans-serif"

CSS = f"""<style>
[data-testid="stHeader"] {{ background: transparent; }}
[data-testid="stMainBlockContainer"] {{ padding: 0 0 4rem; max-width: none; }}
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] {{ gap: 0; }}
.st-key-top {{ background: {NAVY}; padding: 26px max(32px, calc(50vw - 660px)) 22px; }}
.st-key-top h1 {{ color: #fff; font: 600 38px/1.15 {FIGURES}; padding: 0; margin: 0; }}
.cr-sub, .cr-kf {{ color: #c6d1ec; }}
.cr-kf {{ display: flex; flex-wrap: wrap; gap: 4px 36px; margin-top: 6px; }}
.cr-kf b {{ font: 600 21px {FIGURES}; color: #fff; margin-left: 8px; }}
.st-key-top [data-testid="stPopover"] button,
.st-key-top .stButton button {{ background: transparent; color: #fff;
  border: 1px solid #8fa3d3; }}
.st-key-top [data-testid="stPopover"] button:hover,
.st-key-top .stButton button:hover {{ border-color: {AMBER}; }}
.st-key-body {{ padding: 28px max(32px, calc(50vw - 660px)); }}
[role="tablist"] {{ background: {NAVY}; padding: 0 max(32px, calc(50vw - 660px)); gap: 4px;
  border: 0; }}
[role="tablist"] [role="tab"] {{ flex: 1; justify-content: center; height: 52px;
  background: #1c3a86; border-radius: 9px 9px 0 0; margin: 0; }}
[role="tab"] .react-aria-SelectionIndicator, [role="tablist"]::after {{ display: none; }}
[data-testid="stTabs"] > div {{ border: 0; }}
[role="tab"] p {{ font: 600 18px {FIGURES}; color: #dbe3f6; }}
[role="tab"][aria-selected="true"] {{ background: #e9edf6; }}
[role="tab"][aria-selected="true"] p {{ color: #0b1533; padding: 0 4px;
  box-shadow: inset 0 -.5em {AMBER}; }}
[role="tab"]:focus-visible {{ outline: 3px solid {AMBER}; outline-offset: -3px; }}
[role="tabpanel"] {{ padding: 28px max(32px, calc(50vw - 660px)) 0; }}
.st-key-sheet, .st-key-report_sheet {{ background: #fff; padding: 26px 30px; }}
.cr-points {{ color: #a8231b; display: flex; flex-wrap: wrap; gap: 2px 26px; }}
.cr-points.cr-better {{ color: #1b6b3a; }}
.cr-points b {{ font-family: {FIGURES}; }}
.cr-rules {{ border: 1px solid #b9c3da; background: #fff; padding: 12px 18px; margin: 4px 0 12px; }}
.cr-rules-title {{ font-family: {FIGURES}; font-size: 1.1rem; }}
.cr-rules p {{ margin: 2px 0 6px; }}
.cr-rules ul {{ margin: 0; padding-left: 20px; }}
.cr-rules li {{ margin: 8px 0; }}
.cr-rules summary {{ cursor: pointer; }}
.cr-rules td {{ padding: 2px 18px 2px 0; }}
.cr-rules td:nth-child(2) {{ text-align: right; white-space: nowrap; }}
.cr-note {{ color: #4d5877; font-size: 14px; }}
.cr-verify {{ display: grid; grid-template-columns: minmax(0, 46fr) minmax(0, 54fr); gap: 32px;
  align-items: start; }}
.cr-page {{ position: sticky; top: 16px; background: #fff;
  box-shadow: 0 1px 2px #041d5d33, 0 10px 28px #041d5d1f; }}
.cr-page img {{ display: block; width: 100%; }}
.cr-page i {{ position: absolute; background: {AMBER}; mix-blend-mode: multiply; opacity: 0;
  border-radius: 2px 7px 3px 6px; }}
.cr-table {{ background: #fff; overflow-x: auto; margin-bottom: 20px; }}
.cr-table table {{ width: 100%; border-collapse: collapse; font-size: 15px;
  font-variant-numeric: tabular-nums; }}
.cr-table td {{ padding: 5px 14px; border: 0; vertical-align: top; }}
.cr-table .n {{ text-align: right; white-space: nowrap; }}
.cr-table .head td {{ font-family: {FIGURES}; font-weight: 600; }}
.cr-table .section td {{ font-family: {FIGURES}; font-weight: 600; color: #1c3a86;
  padding-top: 14px; }}
.cr-table .total td {{ font-weight: 650; border-top: 1px solid {NAVY}; }}
.cr-table tr[tabindex]:hover td, .cr-table tr[tabindex]:focus td {{ background: #fdeeb8; }}
.cr-table tr[tabindex]:focus {{ outline: 2px solid {NAVY}; outline-offset: -2px; }}
.cr-unused {{ color: #4d5877; text-decoration: underline dotted 1.5px;
  text-underline-offset: 4px; }}
.cr-corrected {{ font-weight: 650; box-shadow: inset 0 -2px #1b7f4b; }}
.cr-added {{ font-style: italic; color: #4d5877; }}
.cr-ratio {{ display: flex; align-items: flex-end; flex-wrap: wrap; gap: 14px 40px;
  margin: 2px 0 14px; }}
.cr-ratio strong {{ font: 600 58px/1 {FIGURES}; color: {NAVY}; }}
.cr-bars {{ display: grid; gap: 3px; font-size: 14px; font-variant-numeric: tabular-nums; }}
.cr-bars div {{ display: flex; align-items: center; gap: 8px; line-height: 18px; }}
.cr-bars i {{ height: 12px; border-radius: 0 4px 4px 0; }}
.cr-name {{ font: 600 18px {FIGURES}; }}
.cr-op {{ display: grid; grid-template-columns: 22px minmax(0, 1fr) 46px; gap: 8px;
  align-items: center; margin: 6px 0; }}
.cr-op > b {{ font: 600 23px {FIGURES}; color: {NAVY}; }}
.cr-op > div {{ overflow-x: auto; }}
.cr-op img {{ display: block; max-width: 100%; height: auto; }}
.cr-unnamed {{ display: flex; align-items: center; gap: 14px; color: #4d5877; }}
.cr-line {{ height: 4px; background: {NAVY}; margin: 14px 54px 14px 30px; }}
[class*="st-key-ratio_list"] label {{ width: 100%; padding: 9px 12px;
  border-top: 1px solid #d3daea; margin: 0; }}
[class*="st-key-ratio_list"] div:has([role="radiogroup"]),
[class*="st-key-ratio_list"] [role="radiogroup"] {{ gap: 0; width: 100%; }}
[class*="st-key-ratio_list"] [role="radiogroup"] > * {{ width: 100%; }}
[class*="st-key-ratio_list"] label:hover {{ background: #fff; }}
[class*="st-key-ratio_list"] label:has(input:checked) {{ background: #fff;
  box-shadow: inset 6px 0 {AMBER}; }}
[data-testid^="stChatMessageAvatar"] {{ display: none; }}
[data-testid="stChatMessage"] {{ background: #fff; padding: 14px 22px; border-radius: 0; }}
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {{
  background: transparent; padding: 10px 0 0; }}
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) p {{
  font: 600 18px {FIGURES}; }}
.cr-indicators {{ display: grid; gap: 16px;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); }}
.cr-indicators > div {{ background: #fff; padding: 16px 20px; }}
.cr-indicators strong {{ font: 600 38px/1.3 {FIGURES}; color: {NAVY}; }}
.cr-family {{ font: 600 22px {FIGURES}; color: {NAVY}; margin: 22px 0 10px; }}
.cr-trends {{ display: grid; gap: 16px;
  grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); }}
.cr-trends > div {{ background: #fff; padding: 16px 20px 10px; overflow-x: auto; }}
.cr-trend {{ display: block; margin-top: 8px; max-width: 100%; height: auto; }}
@media (max-width: 900px) {{
  .cr-verify {{ grid-template-columns: minmax(0, 1fr); }}
  .cr-page {{ position: relative; top: 0; }}
  [role="tablist"] [role="tab"] {{ flex: none; padding: 0 12px; }}
}}
</style>"""


def data_uri(image: Image.Image, kind: str = "JPEG") -> str:
    buffer = BytesIO()
    image.save(buffer, format=kind, quality=80)
    return f"data:image/{kind.lower()};base64,{base64.b64encode(buffer.getvalue()).decode()}"


def header_html(title: str, subtitle: str) -> str:
    """The top of the screen: the company and its period."""
    return f'<h1>{escape(title)}</h1><div class="cr-sub">{escape(subtitle)}</div>'


def figures_html(figures: list[tuple[str, str]]) -> str:
    """The main figures of the company, on one line under its name."""
    shown = "".join(f"<div>{escape(name)}<b>{escape(value)}</b></div>" for name, value in figures)
    return f'<div class="cr-kf">{shown}</div>'


def indicators_html(indicators: list[tuple[str, str, str]]) -> str:
    """Large figures side by side: name, value, and what it is counted on."""
    return (
        '<div class="cr-indicators">'
        + "".join(
            f'<div><div class="cr-name">{escape(name)}</div><strong>{escape(value)}</strong>'
            f'<div class="cr-note">{escape(detail)}</div></div>'
            for name, value, detail in indicators
        )
        + "</div>"
    )


def points_html(points: list[tuple[str, bool]], language: str) -> str:
    """The facts worth a look, the improvements apart, named by words and a sign, not by
    colour alone."""
    groups = []
    for better, sign, key in ((False, "▼", "to_look_at"), (True, "▲", "improving")):
        listed = "".join(f"<span>{escape(said)}</span>" for said, good in points if good is better)
        if listed:
            kind = " cr-better" if better else ""
            title = f"<b>{sign} {escape(text(language, key))}</b>"
            groups.append(f'<div class="cr-points{kind}">{title}{listed}</div>')
    return "".join(groups)


def rules_html(rules: list[FailedRule], language: str) -> str:
    """The calculations of a page that do not match, above its table. No red: the figures can
    be right, when the PDF itself holds the difference."""
    items = []
    for rule in rules:
        figures = "".join(
            f"<tr><td>{escape(label)}</td><td>{escape(amount)}</td>"
            f"<td>{escape(text(language, 'rules.page', number=page))}</td></tr>"
            for label, amount, page in rule.figures
        )
        amounts = f"<p>{escape(rule.amounts)}</p>" if rule.amounts else ""
        items.append(
            f"<li><b>{escape(rule.rule)}</b> ({escape(rule.period)}){amounts}"
            f"<details><summary>{escape(text(language, 'rules.figures'))}</summary>"
            f"<table>{figures}</table></details></li>"
        )
    title = escape(text(language, "rules.title", count=len(rules)))
    explained = escape(text(language, "rules.explained"))
    return (
        f'<div class="cr-rules"><b class="cr-rules-title">{title}</b><p>{explained}</p>'
        f"<ul>{''.join(items)}</ul></div>"
    )


# --- The statement table next to its page -----------------------------------------------
def is_amount(cell: dict) -> bool:
    return bool(re.fullmatch(r"[-(<]?\s*\d[\d\s.,]*[)>]?\s*%?", shown_text(cell).strip()))


def row_kind(row: list[dict]) -> str:
    """How a row is written: a column header, a section title, a total, or a plain line."""
    filled = [bool(shown_text(cell).strip()) for cell in row]
    if not filled[0]:
        # A row without a label is a header unless it holds amounts, not years or dates.
        values = [cell for cell in row if cell["value_id"] or cell["not_read"]]
        return "" if values else "head"
    if sum(filled) == 1:
        return "section"
    return "total" if shown_text(row[0]).strip().lower().startswith("total") else ""


def cell_html(cell: dict, language: str) -> str:
    shown = escape(shown_text(cell))
    if cell.get("printed") is not None:
        title = escape(text(language, "corrected_from", printed=cell["printed"] or "—"))
        return f'<span class="cr-corrected" title="{title}">{shown}</span>'
    if cell_state(cell):
        title = escape(word(language, "reason", cell["not_read"]))
        return f'<span class="cr-unused" title="{title}">{shown}</span>'
    if cell.get("added_label") and not cell["text"]:
        return f'<span class="cr-added">{shown}</span>'
    return shown


def verify_html(
    png: bytes, tables: list[list[list[dict]]], scale: float, language: str, caption: str
) -> str:
    """The PDF page next to its tables: pointing at a row (mouse, or Tab key) highlights
    its amounts on the page. Done in CSS, so nothing is sent back to the server."""
    image = Image.open(BytesIO(png)).convert("RGB")
    width, height = image.width / scale, image.height / scale
    marks, rules, written, number = [], [], [], 0
    for rows in tables:
        lines = []
        for row in rows:
            boxes = [cell["box"] for cell in row[1:] if cell["box"] and is_amount(cell)]
            kind = row_kind(row)
            attributes = f'class="{kind}"'
            if boxes and kind != "head":
                number += 1
                attributes = f'class="{kind} cr-r{number}" tabindex="0"'
                rules.append(
                    f".cr-verify:has(.cr-r{number}:hover) .cr-m{number},"
                    f".cr-verify:has(.cr-r{number}:focus) .cr-m{number}{{opacity:1}}"
                )
                for left, top, right, bottom in boxes:
                    marks.append(
                        f'<i class="cr-m{number}" style="left:{(left - 3) / width:.3%};'
                        f"top:{(top - 1) / height:.3%};width:{(right - left + 6) / width:.3%};"
                        f'height:{(bottom - top + 2) / height:.3%}"></i>'
                    )
            cells = "".join(
                f"<td{' class=n' if column and is_amount(cell) else ''}>"
                f"{cell_html(cell, language)}</td>"
                for column, cell in enumerate(row)
            )
            lines.append(f"<tr {attributes}>{cells}</tr>")
        written.append(f'<div class="cr-table"><table>{"".join(lines)}</table></div>')
    return (
        f'<style>{"".join(rules)}</style><div class="cr-verify"><div class="cr-page">'
        f'<img alt="{escape(caption)}" src="{data_uri(image)}">{"".join(marks)}</div>'
        f"<div>{''.join(written)}</div></div>"
    )


# --- The lines a ratio is made of, cut out of the PDF ---------------------------------------
def page_angle(tables: list[list[list[dict]]]) -> float:
    """How much a scanned page leans, in degrees: the slope between the amounts printed
    side by side on one line. 0 when it is straight or cannot be told."""
    slopes = []
    for rows in tables:
        for row in rows:
            boxes = [cell["box"] for cell in row[1:] if cell["box"] and is_amount(cell)]
            for one, two in zip(boxes, boxes[1:], strict=False):
                across = (two[0] + two[2] - one[0] - one[2]) / 2
                down = (two[1] + two[3] - one[1] - one[3]) / 2
                if across > 0:
                    slopes.append(math.degrees(math.atan2(down, across)))
    if len(slopes) < MIN_PAIRS or abs(median(slopes)) < MIN_ANGLE:
        return 0.0
    return median(slopes)


def row_label(row: list[dict], cell: dict) -> dict | None:
    """The cell that names the row of an amount; none when the PDF prints no name."""
    first = row[0]
    named = first["box"] and first["text"] and not is_amount(first)
    return first if named and first["box"][0] < cell["box"][0] else None


def cut_line(page: Image.Image, row: list[dict], cell: dict, scale: float, angle: float = 0.0):
    """The printed line of an amount, straightened, from its label to the amount, which is
    highlighted."""
    left, top, right, bottom = cell["box"]
    middle_x, middle_y = (left + right) / 2, (top + bottom) / 2
    high, low, start = top, bottom, left - 5
    if named := row_label(row, cell):
        label = named["box"]
        start = label[0]
        # The label turns with the page around the amount.
        drop = (middle_x - (label[0] + label[2]) / 2) * math.tan(math.radians(angle))
        if max(low, label[3] + drop) - min(high, label[1] + drop) <= 3.2 * (bottom - top):
            high, low = min(high, label[1] + drop), max(low, label[3] + drop)
    turned = page
    if angle:
        turned = page.rotate(
            angle,
            resample=Image.Resampling.BICUBIC,
            center=(middle_x * scale, middle_y * scale),
            fillcolor="white",
        )
    frame = [max(0, start - 5), max(0, high - 1), right + 7, low + 1]
    cut = turned.crop([round(side * scale) for side in frame])
    ink = Image.new("RGB", cut.size, "white")
    mark = [left - 4 - frame[0], top - frame[1], right + 4 - frame[0], bottom - frame[1]]
    ImageDraw.Draw(ink).rounded_rectangle(
        [side * scale for side in mark], radius=3 * scale, fill=AMBER
    )
    return ImageChops.multiply(cut, ink)


def cut_table(page: Image.Image, place: dict, scale: float) -> Image.Image:
    """The printed table that holds the amounts of an answer, which are highlighted. A page
    that leans is turned level first. Of a long table, the titles of the columns and the rows
    around the amounts are shown."""
    left, top, right, bottom = place["area"]
    left, right = max(0, left - 6), right + 8
    if place["lean"]:
        page = page.rotate(place["lean"], resample=Image.Resampling.BICUBIC, fillcolor="white")
    marked = Image.new("RGB", page.size, "white")
    draw = ImageDraw.Draw(marked)
    for mark in place["amounts"]:
        box = (mark[0] - 3, mark[1], mark[2] + 3, mark[3])
        draw.rounded_rectangle([side * scale for side in box], radius=3 * scale, fill=AMBER)
    page = ImageChops.multiply(page, marked)

    def cut(high: float, low: float) -> Image.Image:
        return page.crop([round(side * scale) for side in (left, max(0, high), right, low)])

    if bottom - top <= TALL_TABLE:
        return cut(top - 4, bottom + 4)
    (high, low), titles = place["rows"], place["titles"]
    if high <= titles:
        return cut(top - 4, low + 1)
    above, below = cut(top - 4, titles + 1), cut(high - 1, low + 1)
    gap = round(10 * scale)  # the rows left out
    joined = Image.new("RGB", (above.width, above.height + gap + below.height), PAPER)
    joined.paste(above, (0, 0))
    joined.paste(below, (0, above.height + gap))
    return joined


def formula_parts(ratio: dict) -> tuple[list, list] | None:
    """The terms above and below the line of a formula, each with its sign; a calculated
    term gives the terms it is made of, and one counted as zero is left out. None when the
    formula is more than sums and one division."""
    terms = {term["name"]: term for term in ratio["terms"]}

    def flat(node: ast.expr, sign: int) -> list[tuple[int, dict]]:
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Sub):
            after = -sign if isinstance(node.op, ast.Sub) else sign
            return flat(node.left, sign) + flat(node.right, after)
        if not isinstance(node, ast.Name) or node.id not in terms:
            raise ValueError(ast.dump(node))
        term = terms[node.id]
        if term["formula"]:
            return flat(ast.parse(term["formula"].strip(), mode="eval").body, sign)
        return [(sign, term)] if term["found"] else []

    formula = ast.parse(ratio["formula"].strip(), mode="eval").body
    try:
        if isinstance(formula, ast.BinOp) and isinstance(formula.op, ast.Div):
            return flat(formula.left, 1), flat(formula.right, 1)
        return flat(formula, 1), []
    except ValueError:
        return None


def term_html(
    sign: str,
    line: Image.Image | None,
    words: str,
    page: int | None,
    scale: float,
    name: str | None = None,
) -> str:
    """One printed line of a formula, or its words when it has no position on a page. `name`
    is written before a line the PDF prints without one."""
    if line is None:
        shown = escape(words)
    else:
        width = line.width / scale * CUT_SCALE
        shown = (
            f'<img alt="{escape(words)}" src="{data_uri(line, "PNG")}" style="width:{width:.0f}px">'
        )
        if name:
            shown = f'<span class="cr-unnamed"><em>{escape(name)}</em>{shown}</span>'
    where = "" if page is None else f"p. {page}"
    return (
        f'<div class="cr-op"><b>{sign}</b><div>{shown}</div>'
        f'<span class="cr-note">{where}</span></div>'
    )


def bars_html(bars: list[tuple[str, str, float]]) -> str:
    """The ratio over its periods, the latest first: a bar each, with its value written."""
    largest = max((abs(value) for _, _, value in bars), default=0) or 1
    if any(value < 0 for _, _, value in bars):  # a length cannot show a sign
        return "".join(
            f'<div class="cr-note">{escape(name)} : {escape(shown)}</div>'
            for name, shown, _ in bars[1:]
        )
    colours = [NAVY, "#9fb0d6"]
    return (
        '<div class="cr-bars">'
        + "".join(
            f'<div>{escape(name)}<i style="width:{value / largest * 130:.0f}px;'
            f'background:{colours[min(index, 1)]}"></i>{escape(shown)}</div>'
            for index, (name, shown, value) in enumerate(bars)
        )
        + "</div>"
    )


# Inside the drawing: an image does not see the styles of the page.
TREND_STYLE = f"""<style>
text {{ font: 13px 'Segoe UI', sans-serif; fill: #0b1533; text-anchor: middle; }}
.year {{ fill: #4d5877; }}
line {{ stroke: {NAVY}; }}
.accepted {{ fill: {NAVY}; }}
.read {{ fill: #cfd8ee; stroke: #5f78b4; stroke-dasharray: 3 2; }}
</style>"""


def trend_svg(points: list[tuple[str, str, float | None, bool]]) -> str:
    """A ratio over the years, one column each with its value written: (year, value as
    written, value, accepted). A year without the ratio keeps its place, with a dash."""
    step, width, high, top = 56, 36, 84, 20
    values = [value for _, _, value, _ in points if value is not None]
    highest, lowest = max([0.0, *values]), min([0.0, *values])
    scale = high / ((highest - lowest) or 1)
    zero = top + highest * scale
    bottom = top + high + (16 if lowest < 0 else 0)
    drawn = []
    for index, (year, shown, value, accepted) in enumerate(points):
        middle = index * step + step / 2
        drawn.append(f'<text x="{middle}" y="{bottom + 18}" class="year">{escape(year)}</text>')
        if value is None:
            drawn.append(f'<text x="{middle}" y="{zero - 6:.1f}">–</text>')
            continue
        length = max(abs(value) * scale, 1)
        start = zero - length if value >= 0 else zero
        said = zero - length - 6 if value >= 0 else zero + length + 14
        drawn.append(
            f'<rect x="{middle - width / 2}" y="{start:.1f}" width="{width}" '
            f'height="{length:.1f}" class="{"accepted" if accepted else "read"}"/>'
            f'<text x="{middle}" y="{said:.1f}">{escape(shown)}</text>'
        )
    total = step * len(points)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total}" height="{bottom + 24}" '
        f'viewBox="0 0 {total} {bottom + 24}">{TREND_STYLE}{"".join(drawn)}'
        f'<line x1="0" x2="{total}" y1="{zero:.1f}" y2="{zero:.1f}"/></svg>'
    )


def trend_image(points: list[tuple[str, str, float | None, bool]], name: str) -> str:
    """The chart as an image, because the page removes drawings written in its HTML; the
    values are its text for whoever does not see it."""
    drawing = base64.b64encode(trend_svg(points).encode()).decode()
    values = ", ".join(f"{year} {shown}" for year, shown, _, _ in points)
    return (
        f'<img class="cr-trend" src="data:image/svg+xml;base64,{drawing}" '
        f'alt="{escape(name)} : {escape(values)}">'
    )


def trends_html(
    families: list[tuple[str, list[tuple[str, list[tuple[str, str, float | None, bool]]]]]],
) -> str:
    """The ratios over the years, one small chart each, family by family."""
    return "".join(
        f'<div class="cr-family">{escape(family)}</div><div class="cr-trends">'
        + "".join(
            f'<div><div class="cr-name">{escape(name)}</div>{trend_image(points, name)}</div>'
            for name, points in ratios
        )
        + "</div>"
        for family, ratios in families
    )


def ratio_html(name: str, value: str, bars: list[tuple[str, str, float]]) -> str:
    return (
        f'<div class="cr-name">{escape(name)}</div><div class="cr-ratio">'
        f"<strong>{escape(value)}</strong>{bars_html(bars)}</div>"
    )
