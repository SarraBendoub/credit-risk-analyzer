"""Tidy the statement tables once read, so that each printed row is one row of the table:
its label, its note and its amounts, each in its own cell.

The table models leave small faults that do not stop the reading but make a table hard to
review: the end of a label at the start of the next one, a label on two lines read as two
rows, a note in the amount's cell, a section title in a column of its own. Each repair
follows what is printed (the positions of the characters on a digital page, the shape of the
texts on a scanned one). No digit is ever added, removed or changed. Spaces inside an amount
move only when the sums of the table confirm it, and a digit read on the next row goes back
to its own only when both amounts are then those printed on the page.
"""

import re
from decimal import Decimal
from statistics import median

from credit_risk.pipeline.numbers import AmountError, parse_amount
from credit_risk.pipeline.word_tables import NOTE, Box, cell_text, digits, is_amount_word, lines_in

Row = dict[int, dict]  # the cells of a row that hold a text, by column

RULE = re.compile(r"\s*_{3,}\s*")  # a line printed under the amounts of a column
WORDS = re.compile(r"[^\W\d_]{3}")
# The end of a label: "taxes)", "d'exploitation et du personnel"; not "- stocks" nor "a) ...".
CONTINUATION = re.compile(r"[a-zà-ÿ](?![).])")
# A label that starts a row of its own; not the next line of a title in capitals.
NEW_LABEL = re.compile(r"[A-ZÀ-Ý][a-zà-ÿ]")
# A line that ends with one of these goes on with the next line.
LINKING_WORD = re.compile(r"(?:\b(?:de|du|des|la|le|les|et|ou|à|au|aux|en|sur|par|avant|après)|')$")
OPEN_AMOUNT = re.compile(r"([<(])\s*\d[\d ]*")
CLOSED_AMOUNT = re.compile(r"\d[\d ]*([>)])")
NOTE_LIST = re.compile(r"[\d.\-]+(?: ?[&,] ?[\d.\-]+)*")
LOST_SPACE = re.compile(r"([-−–—(<]?\s*)(\d+(?: \d+)+)(\s*[)>]?)")
MIN_CONFIRMED = 1000  # a sum of smaller amounts can be right by chance
MIN_NOT_A_NOTE = 100
MIN_SECTION_LABELS = 3
MIN_STUCK_NOTES = 3
STUCK_NOTE = re.compile(r"(\d{1,2}) (\d{1,3}(?: \d{3})*)")  # "13 3 936 920"


def tidy_tables(tables: list[dict], characters: list[Box] | None = None) -> None:
    """Tidy tables in the Docling format, in place. `characters` are those of the page, when
    it is digital."""
    for table in tables:
        rows = rows_of_cells(table)
        if characters:
            return_digits(rows, characters)
            swap_label_pieces(rows, characters)
            move_label_ends(rows, characters)
            rows = split_labels(rows, characters)
            rows = part_notes(rows, characters)
        else:
            rows = part_stuck_notes(rows)
        for row in rows:
            for cell in row.values():
                cell["text"] = RULE.sub(" ", cell["text"]).strip()
        rows = join_wrapped_rows(join_split_amounts(rows))
        rows = titles_on_their_row(rows)
        respace_amounts(rows)
        save_rows(table, rows)


def rows_of_cells(table: dict) -> list[Row]:
    rows: list[Row] = [{} for _ in range(table["rows"])]
    for cell in table["cells"]:
        if cell["text"].strip():
            rows[cell["row"]][cell["column"]] = cell
    return rows


def save_rows(table: dict, rows: list[Row]) -> None:
    """Write the rows back, without the rows and columns left empty."""
    rows = [{column: cell for column, cell in row.items() if cell["text"].strip()} for row in rows]
    rows = [row for row in rows if row]
    used = sorted({column for row in rows for column in row} | {0})
    place = {column: index for index, column in enumerate(used)}
    table["cells"] = [
        {**cell, "row": index, "column": place[column]}
        for index, row in enumerate(rows)
        for column, cell in sorted(row.items())
    ]
    table["rows"], table["columns"] = len(rows), len(used)


def words_key(text: str) -> list[str]:
    return text.replace("’", "'").split()


def amounts_height(row: Row, characters: list[Box]) -> float | None:
    """The height the amounts of a row are printed at; None when it is not clear."""
    heights = []
    for column, cell in row.items():
        if column > 0 and cell.get("position") and is_amount(cell["text"]):
            lines = lines_in(cell["position"], characters)
            if len(lines) != 1:
                return None
            heights.append(lines[0][0].middle)
    return heights[0] if heights and max(heights) - min(heights) <= 3 else None


def is_amount(text: str) -> bool:
    return amount_of(text) is not None


def amount_of(text: str) -> Decimal | None:
    try:
        return parse_amount(text)
    except AmountError:
        return None


def return_digits(rows: list[Row], characters: list[Box]) -> None:
    """Put back on its row the first digit of an amount that was read on the next one:
    "699" above "1 101 621", printed "1 699" above "101 621" (Office Plast)."""
    for above, below in zip(rows, rows[1:], strict=False):
        for column in set(above) & set(below) - {0}:
            pair = (above[column], below[column])
            if not all(cell.get("position") and is_amount(cell["text"]) for cell in pair):
                continue
            lefts, tops, rights, bottoms = zip(*(cell["position"] for cell in pair), strict=True)
            place = [min(lefts), min(tops), max(rights), max(bottoms)]
            lines = lines_in(place, characters)
            if len(lines) != 2 or not all(
                len(line) == 1 and is_amount_word(line[0]) for line in lines
            ):
                continue
            read = [digits(cell["text"]) for cell in pair]
            printed = [digits(line[0].text) for line in lines]
            if read != printed and sorted("".join(read)) == sorted("".join(printed)):
                for cell, line in zip(pair, lines, strict=True):
                    cell["text"], cell["position"] = cell_text(line), box_of(line)


def label_lines(row: Row, characters: list[Box]) -> list[list[Box]]:
    """The printed lines of a row's label."""
    label = row.get(0)
    if not label or not label.get("position"):
        return []
    return lines_in(label["position"], characters)


def swap_label_pieces(rows: list[Row], characters: list[Box]) -> None:
    """Give back to a label the words that Docling put at the end of another one: "Total des
    actifs non courants Autres actifs" and, rows below, "courants" (Siphat). The words move
    only when both labels are then exactly the printed lines."""
    printed = {}
    for index, row in enumerate(rows):
        height = amounts_height(row, characters)
        if height is None or 0 not in row:
            continue
        if any(column and WORDS.search(cell["text"]) for column, cell in row.items()):
            continue  # a second column of labels
        # The label's line runs from the left of the page to the first note or amount.
        end = min(c["position"][0] for col, c in row.items() if col > 0 and c.get("position"))
        line = [
            word
            for words in lines_in([0, height - 1, end, height + 1], characters)
            for word in words
        ]
        while line and (NOTE.match(line[-1].text) or is_amount_word(line[-1])):
            line.pop()
        if line:
            printed[index] = (words_key(cell_text(line)), line)
    for index, (line, words) in printed.items():
        read = words_key(rows[index][0]["text"])
        extra = read[len(line) :]
        if not extra or read[: len(line)] != line:
            continue
        for other, (other_line, other_words) in printed.items():
            if other != index and other_line == extra + words_key(rows[other][0]["text"]):
                put_label(rows[index], words)
                put_label(rows[other], other_words)
                break


def put_label(row: Row, *lines: list[Box]) -> None:
    words = [word for line in lines for word in line]
    row[0] = {
        **row[0],
        "text": " ".join(cell_text(line) for line in lines),
        "position": box_of(words),
    }


def box_of(words: list[Box]) -> list[float]:
    return [
        round(value, 1)
        for value in (
            min(w.left for w in words),
            min(w.top for w in words),
            max(w.right for w in words),
            max(w.bottom for w in words),
        )
    ]


def move_label_ends(rows: list[Row], characters: list[Box]) -> None:
    """Give back to a label its last line, read at the start of the next label: "corporelles
    et" then "incorporelles Encaissements provenant de" (AMS). Its line is nearer to the
    amounts of the row above."""
    for above, row in zip(rows, rows[1:], strict=False):
        lines = label_lines(row, characters)
        before = label_lines(above, characters)
        if len(lines) < 2 or not before or not CONTINUATION.match(cell_text(lines[0])):
            continue
        if words_key(" ".join(map(cell_text, lines))) != words_key(row[0]["text"]):
            continue
        own, other = amounts_height(row, characters), amounts_height(above, characters)
        line = lines[0][0].middle
        if own is not None and other is not None and abs(line - other) < abs(line - own):
            put_label(above, *before, lines[0])
            put_label(row, *lines[1:])


def split_labels(rows: list[Row], characters: list[Box]) -> list[Row]:
    """Split two labels read as one when only one of them has amounts (Eurocycles): each
    printed line starts like a label, and the amounts are at the height of one line."""
    result = []
    for row in rows:
        lines = label_lines(row, characters)
        height = amounts_height(row, characters)
        texts = [cell_text(line) for line in lines]
        at = [abs(line[0].middle - height) <= 3 for line in lines] if height is not None else []
        if (
            sorted(at) == [False, True]
            and words_key(" ".join(texts)) == words_key(row[0]["text"])
            and all(map(NEW_LABEL.match, texts))
            and not LINKING_WORD.search(texts[0])
        ):
            alone = {0: dict(row[0])}
            put_label(alone, lines[at.index(False)])
            put_label(row, lines[at.index(True)])
            result += [alone, row] if at[1] else [row, alone]
            continue
        result.append(row)
    return result


def part_notes(rows: list[Row], characters: list[Box]) -> list[Row]:
    """Put the note read with an amount in a column of its own: "1-1 & 1-2 (497 124)". The
    table had no note column, so the other notes, read with the labels, go there too."""
    found = []
    for row in rows:
        for column, cell in row.items():
            if column == 0 or is_amount(cell["text"]) or not cell.get("position"):
                continue
            lines = lines_in(cell["position"], characters)
            if len(lines) != 1 or len(lines[0]) != 2:
                continue
            note, amount = lines[0]
            if NOTE_LIST.fullmatch(note.text) and is_amount_word(amount) and column == 1:
                found.append((row, cell, note, amount))
    if not found:
        return rows
    parted = [{column + (column > 0): cell for column, cell in row.items()} for row in rows]
    for row, moved in zip(rows, parted, strict=True):
        for owner, cell, note, amount in found:
            if owner is row:
                moved[1] = {**cell, "text": note.text, "position": box_of([note])}
                moved[2] = {**cell, "text": amount.text, "position": box_of([amount])}
        lines = label_lines(row, characters)
        if 1 not in moved and len(lines) == 1 and len(lines[0]) > 1:
            *label, note = lines[0]
            if NOTE_LIST.fullmatch(note.text):
                put_label(moved, label)
                moved[1] = {**row[0], "text": note.text, "position": box_of([note])}
    return parted


def part_stuck_notes(rows: list[Row]) -> list[Row]:
    """The same on a scanned page, without the positions of the characters: "13 3 936 920" is
    note 13 and 3 936 920 (Servicom). The notes of a statement follow one another, so several
    such cells in the first column, in growing order, are needed. "14 879 867" between notes
    13 and 15 is then note 14 as well, and not fourteen million."""
    stuck = {}  # row -> (note, amount), for the cells that cannot be an amount as they are
    for index, row in enumerate(rows):
        found = 1 in row and STUCK_NOTE.fullmatch(row[1]["text"])
        if found and not is_amount(row[1]["text"]):
            stuck[index] = (int(found[1]), found[2])
    notes = [note for note, _ in stuck.values()]
    if len(notes) < MIN_STUCK_NOTES or notes != sorted(set(notes)):
        return rows
    for index, row in enumerate(rows):
        found = 1 in row and STUCK_NOTE.fullmatch(row[1]["text"])
        if not found or index in stuck:
            continue
        above = [note for other, (note, _) in stuck.items() if other < index]
        below = [note for other, (note, _) in stuck.items() if other > index]
        if above and below and above[-1] < int(found[1]) < below[0]:
            stuck[index] = (int(found[1]), found[2])
    widths = [
        (row[1]["position"][2] - row[1]["position"][0]) / len(row[1]["text"])
        for index, row in enumerate(rows)
        if 1 in row and index not in stuck and row[1].get("position")
    ]
    parted = [{column + (column > 0): cell for column, cell in row.items()} for row in rows]
    for index, (note, amount) in stuck.items():
        cell, position = rows[index][1], rows[index][1].get("position")
        after = position
        if position and widths:  # where the amount starts, from the width of its characters
            left = position[2] - median(widths) * len(amount)
            after = [round(max(position[0], left), 1), *position[1:]]
        parted[index][1] = {
            **cell,
            "text": str(note),
            "position": position
            and [position[0], position[1], round((position[0] + after[0]) / 2, 1), position[3]],
        }
        parted[index][2] = {**cell, "text": amount, "position": after}
    return parted


def join_cells(first: dict, second: dict) -> dict:
    """One cell with the texts of two, and the box around both."""
    joined = {**first, "text": f"{first['text'].strip()} {second['text'].strip()}"}
    boxes = [cell["position"] for cell in (first, second) if cell.get("position")]
    if boxes:
        joined["position"] = [
            min(b[0] for b in boxes),
            min(b[1] for b in boxes),
            max(b[2] for b in boxes),
            max(b[3] for b in boxes),
        ]
    return joined


def join_split_amounts(rows: list[Row]) -> list[Row]:
    """Join an amount printed on two lines: "< 20 459" then "226>" (Air Liquide). The row
    above holds nothing else than the start of the label."""
    result: list[Row] = []
    for row in rows:
        above = result[-1] if result else {}
        opened = {c for c, cell in above.items() if c and OPEN_AMOUNT.fullmatch(cell["text"])}
        if (
            opened
            and set(above) <= opened | {0}
            and all(c in row and CLOSED_AMOUNT.fullmatch(row[c]["text"]) for c in opened)
            and all(is_amount(f"{above[c]['text']} {row[c]['text']}") for c in opened)
        ):
            for column in above:
                row[column] = (
                    join_cells(above[column], row[column]) if column in row else above[column]
                )
            result[-1] = row
            continue
        result.append(row)
    return result


def join_wrapped_rows(rows: list[Row]) -> list[Row]:
    """Join a label printed on two lines and read as two rows, only one of which has
    amounts: "Décaissements en faveur de l'Etat (impôts et" then "taxes)"."""

    def holds_amounts(row: Row) -> bool:
        # "(22)" beside a label is a note.
        amounts = [amount_of(cell["text"]) for column, cell in row.items() if column]
        return any(amount is not None and abs(amount) >= MIN_NOT_A_NOTE for amount in amounts)

    result: list[Row] = []
    for row in rows:
        above = result[-1] if result else {}
        if (
            0 in row
            and 0 in above
            and CONTINUATION.match(row[0]["text"])
            and WORDS.search(above[0]["text"])
            and not above[0]["text"].rstrip().endswith(":")
            and not (holds_amounts(row) and holds_amounts(above))
            and not set(row) & set(above) - {0}
        ):
            result[-1] = {**above, **row, 0: join_cells(above[0], row[0])}
            continue
        result.append(row)
    return result


def titles_on_their_row(rows: list[Row]) -> list[Row]:
    """Put the section titles read in a column of their own ("ACTIFS COURANTS | Stocks",
    scanned Essoukna) on a row above, as in the other statements, and drop the column."""
    labels = [row for row in rows if 1 in row and WORDS.search(row[1]["text"])]
    alone = [row for row in labels if 0 not in row]
    both = [row for row in labels if 0 in row]
    if len(alone) < MIN_SECTION_LABELS or len(alone) <= len(both):
        return rows
    if any(not WORDS.search(row[0]["text"]) or not row[1]["text"][0].isupper() for row in both):
        return rows
    # An amount in the label column, or a label with amounts in the title column: not this.
    if any(1 in row and is_amount(row[1]["text"]) for row in rows):
        return rows
    result: list[Row] = []
    last_title: Row | None = None
    for row in rows:
        moved = {max(column - 1, 0): cell for column, cell in row.items() if column}
        if 0 in row and 1 in row:
            title = last_title
            if title and LINKING_WORD.search(title[0]["text"].lower()):  # a title on two lines
                title[0] = join_cells(title[0], row[0])
            else:
                last_title = {0: row[0]}
                result.append(last_title)
        elif 0 in row:
            moved[0] = row[0]
        result.append(moved)
    return result


def respaced(text: str) -> str | None:
    """An amount with its lost spaces put back ("29794 950" -> "29 794 950"); None when the
    text is not one, or when a printed space is not between two thousands ("696 48")."""
    match = LOST_SPACE.fullmatch(text.strip())
    if not match or is_amount(text):
        return None
    sign, body, end = match.groups()
    if any(len(group) % 3 for group in body.split()[1:]):
        return None
    candidate = f"{sign}{int(body.replace(' ', '')):,}{end}".replace(",", " ")
    return candidate if is_amount(candidate) else None


def respace_amounts(rows: list[Row]) -> None:
    """Put back the lost spaces of the amounts that the table confirms. The parser refuses
    "29794 950" because a space can also be a lost decimal point: Telnet prints "-1 375600"
    for -1 375.600. The amount is taken only when, read so, it is in a printed sum: the rows
    above it add up to it, or it is one of the rows that add up to a total."""
    columns = {column for row in rows for column in row if column}
    for column in columns:
        cells = [row[column] for row in rows if column in row]
        candidates = {
            index: candidate
            for index, cell in enumerate(cells)
            if (candidate := respaced(cell["text"]))
            and abs(parse_amount(candidate)) >= MIN_CONFIRMED
        }
        if not candidates:
            continue
        amounts = [
            amount_of(candidates.get(index, cell["text"])) for index, cell in enumerate(cells)
        ]
        for index in confirmed(amounts) & set(candidates):
            cells[index]["text"] = candidates[index]


def confirmed(amounts: list[Decimal | None]) -> set[int]:
    """The amounts that are in a sum of the column: rows that follow each other and their
    total just below, or two totals and the total of both."""
    found: set[int] = set()
    for start, first in enumerate(amounts):
        if first is None:
            continue
        total, count = first, 1
        for index in range(start + 1, len(amounts)):
            amount = amounts[index]
            if amount is None:
                break
            if count > 1 and abs(amount) >= MIN_CONFIRMED and abs(total - amount) < count:
                found.update(range(start, index + 1))
            total, count = total + amount, count + 1
    subtotals = sorted(i for i in found if amounts[i] is not None)
    for index, amount in enumerate(amounts):
        if amount is None or abs(amount) < MIN_CONFIRMED:
            continue
        before = [i for i in subtotals if i < index]
        for one in before:
            for other in before:
                if one < other and abs(amounts[one] + amounts[other] - amount) <= 1:
                    found.update((one, other, index))
    return found
