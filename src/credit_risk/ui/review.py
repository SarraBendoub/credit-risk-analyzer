"""What the review screen shows, as plain functions testable without Streamlit."""

from io import BytesIO

from PIL import Image, ImageDraw

FAILED = "failed"
STATUS_MARKS = {FAILED: "⚠ failed", "passed": "✓ passed", "unchecked": "· unchecked"}
HIGHLIGHT = (220, 38, 38)


def value_label(value: dict) -> str:
    """One line naming a value: what the analyst picks to review it."""
    column = "" if value["column_type"] == "real" else f" ({value['column_type']})"
    mark = "⚠ " if value["check_status"] == FAILED else ""
    return f"{mark}{value['label']} · {value['period_end']}{column} = {value['raw_text']}"


def flagged_first(values: list[dict]) -> list[dict]:
    """Failed values first, each group in page order."""
    return sorted(values, key=lambda value: value["check_status"] != FAILED)


def table_rows(values: list[dict]) -> list[dict]:
    """The values as the analyst reads them: amounts as printed in the PDF."""
    return [
        {
            "Check": STATUS_MARKS.get(value["check_status"], value["check_status"]),
            "Field": value["label"],
            "Period": value["period_end"],
            "Column": value["column_type"],
            "Amount": value["raw_text"],
            "Page": value["page_number"],
            "Source": value["source"],
        }
        for value in values
    ]


def highlight(png: bytes, box: list[float] | None, scale: float) -> Image.Image:
    """The page image with a frame around a value. The box is in PDF points from the top
    left corner; the image has `scale` pixels per point."""
    image = Image.open(BytesIO(png)).convert("RGB")
    if box:
        left, top, right, bottom = (coordinate * scale for coordinate in box)
        margin = 3 * scale
        ImageDraw.Draw(image).rectangle(
            (left - margin, top - margin, right + margin, bottom + margin),
            outline=HIGHLIGHT,
            width=max(2, round(scale)),
        )
    return image
