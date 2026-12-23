"""Check every numeric cell a second time, straight from the printed page.

The first read is the parser's. This one uses only pdfplumber's words and their places:

- value_ok: the words inside the cell's box give the same number
- row_ok:   the words to the left, on the same line, are the row label
- col_ok:   the heading above the cell shows the year that `period` claims
"""

import itertools
import re

from core.models import UNKNOWN, BBox, Cell
from core.numbers import parse_number, split_markers
from core.vocabulary import years_in
from ingest.enrich import Layout
from ingest.parse import Word, group_lines, words_in

SAME_LINE = 0.65  # How far apart a number and its label may sit, in line heights.
WRAPPED = 1.2  # The same, when the label takes two lines.


def _plain(text: str) -> str:
    """Keep letters and digits only, in lower case."""
    return re.sub(r"[\W_]+", "", split_markers(text)[0].casefold())


def _value_ok(cell: Cell, box: BBox, words: list[Word]) -> bool:
    text = " ".join(w.text for w in words_in(box, words))
    return cell.value is not None and parse_number(text) == cell.value


def _row_ok(cell: Cell, box: BBox, words: list[Word], layout: Layout) -> bool:
    right = min(layout.value_left, box.x0)
    if layout.note_band and layout.note_band[0] < right:
        right = layout.note_band[0]
    middle = (box.y0 + box.y1) / 2
    lines = group_lines(
        [w for w in words if w.mid_x < right and w.mid_y > layout.header_bottom]
    )
    near: list[tuple[float, str]] = []
    for line in lines:
        centre = sum(w.mid_y for w in line) / len(line)
        height = max(w.height for w in line)
        near.append(((centre - middle) / height, " ".join(w.text for w in line)))
    label = _plain(cell.row_label)
    same_line = [text for gap, text in near if abs(gap) <= SAME_LINE]
    if not label:
        return not same_line  # Unnamed subtotals: the page must show no label either.
    if any(_plain(text) == label for text in same_line):
        return True
    return any(
        min(abs(a), abs(b)) <= WRAPPED and _plain(f"{first} {second}") == label
        for (a, first), (b, second) in itertools.pairwise(near)
    )


def _col_ok(cell: Cell, box: BBox, words: list[Word], layout: Layout) -> bool:
    if cell.period == UNKNOWN:
        return False
    claimed = {cell.period.removeprefix("FY")}
    header = [
        w for w in words
        if layout.header_top - 0.002 <= w.mid_y < layout.header_bottom and years_in(w.text)
    ]  # fmt: skip
    if not header:
        return False
    # Use the lowest line of years, and on it the year printed nearest above the cell.
    lowest = group_lines(header)[-1]

    def gap(word: Word) -> float:
        return max(0.0, word.box.x0 - box.x1, box.x0 - word.box.x1)

    closest = min(gap(w) for w in lowest)
    return (
        set().union(*(years_in(w.text) for w in lowest if gap(w) == closest)) == claimed
    )


def second_read(cells: list[Cell], words: list[Word], layout: Layout) -> list[Cell]:
    """Return the cells with the three checks filled in. Cells without a number keep None."""
    return [
        cell.model_copy(
            update={
                "value_ok": _value_ok(cell, cell.bbox, words),
                "row_ok": _row_ok(cell, cell.bbox, words, layout),
                "col_ok": _col_ok(cell, cell.bbox, words, layout),
            }
        )
        if cell.value is not None and cell.bbox
        else cell
        for cell in cells
    ]


def missed_numbers(
    cells: list[Cell], words: list[Word], layout: Layout, table: BBox
) -> list[str]:
    """Return numbers printed in the value columns that are not inside any stored cell."""
    boxes = [c.bbox for c in cells if c.bbox]
    return [
        w.text for w in words_in(table, words)
        if w.mid_y > layout.header_bottom
        and w.mid_x > layout.value_left
        and parse_number(w.text) is not None
        and not any(words_in(box, [w]) for box in boxes)
    ]  # fmt: skip
