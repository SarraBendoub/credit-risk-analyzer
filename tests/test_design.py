"""The highlighter and the lines cut out of the PDF."""

from io import BytesIO

from PIL import Image, ImageDraw

from credit_risk.ui.design import (
    bars_html,
    cut_line,
    cut_table,
    figures_html,
    formula_parts,
    header_html,
    page_angle,
    row_label,
    term_html,
    verify_html,
)


def cell(text: str, box=None, value_id=None, not_read=None) -> dict:
    return {"text": text, "box": box, "value_id": value_id, "value": None, "not_read": not_read}


def leaning_rows(drop: float, count: int = 6) -> list[list[dict]]:
    """Rows whose second amount is printed `drop` points lower than the first."""
    return [
        [
            cell(f"Ligne {n}", [60, 100 + 20 * n, 200, 110 + 20 * n]),
            cell("1 000", [300, 100 + 20 * n, 340, 110 + 20 * n], n + 1),
            cell("2 000", [400, 100 + 20 * n + drop, 440, 110 + 20 * n + drop], n + 100),
        ]
        for n in range(count)
    ]


def test_the_lean_of_a_scan_is_read_from_its_amounts():
    assert page_angle([leaning_rows(0)]) == 0
    assert round(page_angle([leaning_rows(1.75)]), 1) == 1.0
    assert page_angle([leaning_rows(1.75, count=3)]) == 0  # too few to tell


def test_a_line_is_cut_from_its_label_to_its_highlighted_amount():
    page = Image.new("RGB", (1190, 1684), "white")
    ImageDraw.Draw(page).rectangle((640, 205, 650, 215), fill="black")  # ink on the amount
    [row] = leaning_rows(0, count=1)
    line = cut_line(page, row, row[1], scale=2)
    # From 5 points before the label to 7 after the amount, one point above and below.
    assert line.size == ((347 - 55) * 2, 12 * 2)
    assert line.getpixel((10, 12)) == (255, 255, 255)
    assert line.getpixel(((310 - 55) * 2, 12)) == (251, 191, 5)
    assert line.getpixel((645 - 110, 12)) == (0, 0, 0)  # the ink stays readable


def test_a_line_printed_without_a_name_gets_one():
    [row] = leaning_rows(0, count=1)
    row[0] = cell("")
    assert row_label(row, row[1]) is None
    page = Image.new("RGB", (1190, 1684), "white")
    line = cut_line(page, row, row[1], scale=2)
    assert line.size == ((347 - 290) * 2, 12 * 2)  # the amount only, no piece of another row
    assert "Stocks (net)" in term_html("+", line, "words", 2, 2, "Stocks (net)")
    assert "Emprunts : 5" in term_html("", None, "Emprunts : 5", None, 2)


def term(name: str, formula=None, found=True) -> dict:
    return {"name": name, "formula": formula, "found": found}


def test_a_formula_is_split_above_and_below_its_line():
    terms = [
        term("net_debt", "debt - cash"),
        term("debt", "loans + other"),
        term("loans"),
        term("other", found=False),  # counted as zero: no line to show
        term("cash"),
        term("equity"),
    ]
    above, below = formula_parts({"formula": "net_debt / equity", "terms": terms})
    assert [(sign, t["name"]) for sign, t in above] == [(1, "loans"), (-1, "cash")]
    assert [(sign, t["name"]) for sign, t in below] == [(1, "equity")]
    assert formula_parts({"formula": "cash - equity", "terms": terms})[1] == []
    assert formula_parts({"formula": "cash * equity", "terms": terms}) is None


def test_each_row_with_amounts_has_its_mark_on_the_page():
    buffer = BytesIO()
    Image.new("RGB", (1190, 1684), "white").save(buffer, format="PNG")
    rows = [
        [cell(""), cell("2024", [300, 80, 340, 90]), cell("2023", [400, 80, 440, 90])],
        [cell("Capitaux <propres>"), cell(""), cell("")],
        *leaning_rows(0, count=2),
    ]
    html = verify_html(buffer.getvalue(), [rows], 2, "en", "Page 3")
    assert html.count("<i class=") == 4  # two rows, two amounts each; not the years
    assert html.count("tabindex") == 2  # reachable without a mouse
    assert "Capitaux &lt;propres&gt;" in html  # what a PDF says is never run as HTML


def test_what_a_pdf_says_is_never_run_as_html():
    written = header_html("<script>", "<script>") + figures_html([("<script>", "<script>")])
    assert "<script>" not in written


def test_negative_values_are_written_without_a_bar():
    assert "<i " in bars_html([("2024", "3,2 %", 3.2), ("2023", "7,9 %", 7.9)])
    assert "<i " not in bars_html([("2024", "-3,2 %", -3.2), ("2023", "7,9 %", 7.9)])


def test_of_a_long_table_the_titles_and_the_rows_of_the_amount_are_cut():
    page = Image.new("RGB", (600, 800), "white")
    place = {
        "area": [50, 100, 500, 700],
        "titles": 120,
        "rows": [480, 560],
        "amounts": [[300, 510, 360, 520]],
        "lean": 0.0,
    }
    cut = cut_table(page, place, 1)
    assert cut.height == (120 - 100 + 5) + 10 + (560 - 480 + 2)
    assert cut.getpixel((330 - 44, 25 + 10 + 1 + 35)) == (251, 191, 5)  # the amount is amber
    short = cut_table(page, {**place, "area": [50, 400, 500, 600]}, 1)
    assert short.height == 208  # a short table is shown whole
