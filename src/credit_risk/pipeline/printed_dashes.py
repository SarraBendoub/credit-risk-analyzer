"""Find the dashes of a scanned table that the OCR leaves out.

Many statements print the minus sign at the left of the column, far from the amount
("-        3 063 371"), and a dash alone for zero. An OCR engine looks for words, and a dash
alone is too small for one: a loss is then read as a profit (Servicom). The dashes are
looked for on the page image, only in the rows of a table that were read, and only where
one can mean something: left of an amount, or alone in an empty cell. Digits are never
touched.
"""

from statistics import median

import cv2
import numpy as np
import pypdfium2 as pdfium

from credit_risk.pipeline.tidy import is_amount

DPI = 200
POINT = DPI / 72  # pixels in a PDF point
# A dash, compared with the height of the amounts of its table (points).
MIN_WIDTH, MAX_WIDTH = 0.12, 0.75
MAX_HEIGHT = 0.3
MIN_SHAPE = 1.3  # wider than it is high
OFF_CENTRE = 0.3  # how far from the middle of the amount, above or below
ALONE = 0.25  # nothing else printed this close to it
SIGNS = ("-", "−", "–", "—", "(", "<")

Dash = tuple[float, float, float]  # left, right, middle height, in points


def dashes_of(image: np.ndarray, height: float) -> list[Dash]:
    """The short level strokes of a grey page that stand alone, given the height of its
    amounts in points."""
    _, ink = cv2.threshold(image, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    _, _, boxes, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    found = []
    size, margin = height * POINT, max(1, round(ALONE * height * POINT))
    for left, top, width, high, _ in boxes[1:]:
        if not (MIN_WIDTH * size <= width <= MAX_WIDTH * size and high <= MAX_HEIGHT * size):
            continue
        if width < MIN_SHAPE * high:
            continue
        around = ink[
            max(0, top - margin) : top + high + margin,
            max(0, left - margin) : left + width + margin,
        ]
        own = ink[top : top + high, left : left + width]
        if np.count_nonzero(around) > np.count_nonzero(own):
            continue
        sides = (left, left + width, top + high / 2)
        found.append(tuple(float(side / POINT) for side in sides))
    return found


def add_dashes(table: dict, image: np.ndarray) -> int:
    """Write in a table the dashes printed on its page (a grey image at DPI), in place: "-"
    in front of an amount, or alone in an empty cell. Return how many were written."""
    placed = [cell for cell in table["cells"] if cell.get("position")]
    amounts = [cell for cell in placed if cell["column"] > 0 and is_amount(cell["text"])]
    if not amounts:
        return 0
    height = median(cell["position"][3] - cell["position"][1] for cell in amounts)
    # The notes are amounts for the parser; a column of amounts has longer ones.
    columns: dict[int, list[dict]] = {}
    for cell in amounts:
        columns.setdefault(cell["column"], []).append(cell)
    spans = {
        column: (
            min(cell["position"][0] for cell in cells),
            max(cell["position"][2] for cell in cells),
        )
        for column, cells in columns.items()
        if max(sum(ch.isdigit() for ch in cell["text"]) for cell in cells) >= 4
    }
    rows: dict[int, dict[int, dict]] = {}
    for cell in placed:
        rows.setdefault(cell["row"], {})[cell["column"]] = cell
    found, added = dashes_of(image, height), 0
    for index, row in rows.items():
        level = [c["position"] for c in row.values() if c["column"] in spans] or [
            c["position"] for c in row.values()
        ]
        middle = median((top + bottom) / 2 for _, top, _, bottom in level)
        printed = [dash for dash in found if abs(dash[2] - middle) <= OFF_CENTRE * height]
        for column, (start, end) in spans.items():
            cell = row.get(column)
            before = max([right for c, (_, right) in spans.items() if c < column], default=0.0)
            read = max([c["position"][2] for c in row.values() if c["column"] < column], default=0)
            if cell:
                left = cell["position"][0]
                signs = [d for d in printed if max(before, read) < d[0] and d[1] <= left + 1]
                if (
                    len(signs) == 1
                    and is_amount(cell["text"])
                    and not cell["text"].startswith(SIGNS)
                ):
                    cell["text"] = f"- {cell['text']}"
                    cell["position"] = [round(signs[0][0], 1), *cell["position"][1:]]
                    added += 1
                continue
            alone = [d for d in printed if start <= d[0] and d[1] <= end + 2 and d[0] > read]
            if len(alone) == 1:
                left, right, centre = alone[0]
                box = [left, centre - height / 2, right, centre + height / 2]
                position = [round(side, 1) for side in box]
                table["cells"].append(
                    {"row": index, "column": column, "text": "-", "position": position}
                )
                added += 1
    table["cells"].sort(key=lambda cell: (cell["row"], cell["column"]))
    return added


def grey_page(pdf_path: str, number: int) -> np.ndarray:
    """A page of a PDF as a grey image, at the resolution the dashes are looked for."""
    pdf = pdfium.PdfDocument(pdf_path)
    try:
        return np.asarray(pdf[number - 1].render(scale=POINT).to_pil().convert("L"))
    finally:
        pdf.close()
