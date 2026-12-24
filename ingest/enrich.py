"""Turn a parsed grid into cells that carry their labels, year, unit and position.

Values always come from the parser's own text. Column headings are rebuilt from the
printed words, because parsers often mix up stacked headings. If the two readings name
different years, the period becomes `unknown` instead of being guessed.
"""

import logging
import re

from pydantic import BaseModel

from core import ids
from core.models import UNKNOWN, BBox, Cell, LinkType, Table, Unit
from core.numbers import is_dash, parse_number, split_markers
from core.vocabulary import (
    EXCEPTIONAL,
    PROFIT_LINES,
    cell_metric,
    is_exceptional_heading,
    label_metric,
    normalise,
    period_of,
    statement_of,
    unit_of,
    years_in,
)
from ingest.columns import column_paths, is_bold, split_phrases, text_of, title_above
from ingest.parse import (
    ParsedCell,
    ParsedTable,
    Word,
    group_lines,
    snap_to_words,
    union,
    words_in,
)

log = logging.getLogger(__name__)

_NOTE_HEAD = re.compile(r"notes?(?: (?:no|nos|number|ref|reference))?")
_NOTE_LABEL = re.compile(r"\d+(?:\.\d+)*")
_REFER = re.compile(
    r"\b(?:refer|see)\s+(?:to\s+)?(?:the\s+)?notes?\s+(?:nos?\.?\s*)?"
    r"((?:\d+(?:\.\d+)*(?:\s*(?:,|and|&)\s*)?)+)", re.IGNORECASE,
)  # fmt: skip


class NoteRef(BaseModel):
    """A note a cell points at. For a marker, `label` is the marker itself."""

    cell_id: str
    label: str
    link_type: LinkType


class Layout(BaseModel):
    """Where the parts of a table are, for the second read."""

    header_top: float
    header_bottom: float
    value_left: float
    note_band: tuple[float, float] | None = None


class EnrichedTable(BaseModel):
    table: Table
    cells: list[Cell]
    refs: list[NoteRef]
    layout: Layout


class _Heading(BaseModel):
    text: str
    rank: int
    indent: float
    has_items: bool = False
    has_indented_items: bool = False


def _cell_unit(
    raw: str, label: str, headings: list[str], col_path: str, table: Table
) -> tuple[Unit, str]:
    if raw.rstrip().endswith("%") or re.search(
        r"\(\s*(?:in\s*)?%\s*\)", f"{label} {col_path}"
    ):
        return "percent", UNKNOWN
    # The nearest text wins, so a share count is not mistaken for earnings per share.
    for text in [label, *reversed(headings)]:
        plain = normalise(text)
        if re.search(
            r"\bin shares\b|\bnumber of (?:equity )?shares\b|\bweighted average\b.*\bshares\b",
            plain,
        ):
            return "shares", UNKNOWN
        if re.search(r"\bper (?:equity )?share\b", plain):
            rupees = table.currency == "INR"
            return ("INR per share", "INR") if rupees else (UNKNOWN, table.currency)
    return table.unit, table.currency


# ---- Rows and sections ----------------------------------------------------------------------


def _open_heading(
    stack: list[_Heading], new: _Heading, after_heading: bool, sibling: int | None
) -> None:
    """Add a heading. It nests under a heading directly above it; otherwise it replaces its equals."""
    if not after_heading and sibling != new.rank:
        while stack and stack[-1].rank >= new.rank:
            stack.pop()
    stack.append(new)


def _close_for_item(stack: list[_Heading], label: str, indent: float | None) -> None:
    """Close headings that end before this row."""
    if label_metric(label) in PROFIT_LINES and any(
        h.has_items or is_exceptional_heading(h.text) for h in stack
    ):
        stack.clear()
    while indent is not None and stack and stack[-1].has_indented_items:
        if indent > stack[-1].indent + 0.004:
            break
        stack.pop()
    total = _totalled(stack, label)
    if total is not None:
        del stack[total + 1 :]
    for h in stack:
        h.has_items = True
    if stack and indent is not None and indent > stack[-1].indent + 0.004:
        stack[-1].has_indented_items = True


def _totalled(stack: list[_Heading], label: str) -> int | None:
    """Return the position of the heading that a "Total ..." row adds up."""
    name = re.match(r"total\s+([^/(,]+)", label, re.IGNORECASE)
    if name is None:
        return None
    wanted = normalise(name[1])
    return next((i for i, h in enumerate(stack) if normalise(h.text) == wanted), None)


def _close_after_total(stack: list[_Heading], label: str) -> int | None:
    """Close a heading after its total. Return its rank, so that its equal can follow it."""
    total = _totalled(stack, label)
    if total is None:
        return None
    rank = stack[total].rank
    del stack[total:]
    return rank


def _style(cell: ParsedCell, words: list[Word]) -> tuple[int, float]:
    inside = words_in(cell.bbox, words) if cell.bbox else []
    if not inside:
        return 1, cell.bbox.x0 if cell.bbox else 0
    bold = is_bold(inside)
    rank = (
        0
        if bold and cell.text.isupper()
        else 1
        if bold
        else 2
        if inside[0].italic
        else 3
    )
    return rank, min(w.box.x0 for w in inside)


# ---- Whole table ----------------------------------------------------------------------------


def _is_value(text: str) -> bool:
    return parse_number(text) is not None or is_dash(text)


def _first_body_row(grid: ParsedTable) -> int:
    for row in range(grid.rows):
        cells = [c for c in grid.cells if c.row == row]
        beside = [c for c in cells if c.col > 0 and c.text]
        if any(_is_value(c.text) and not years_in(c.text) for c in beside):
            return row
        if any(c.row_section for c in cells) and not beside:
            return row
    return grid.rows


def _headings_stuck_to_years(cells: list[ParsedCell], body: int) -> list[ParsedCell]:
    """Find first headings that the parser put in the same row as the years above them."""
    years = [
        c.bbox.y1
        for c in cells
        if c.row < body and c.col > 0 and c.bbox and years_in(c.text)
    ]
    return [
        c for c in cells
        if years and c.row < body and c.col == 0 and c.text and c.bbox and c.bbox.y0 >= max(years) - 0.002
    ]  # fmt: skip


def note_labels(text: str) -> list[str]:
    """Return the note numbers named in text such as "(Refer to note 2.20.1)"."""
    return [
        label for found in _REFER.findall(text) for label in _NOTE_LABEL.findall(found)
    ]


def enrich_table(
    grid: ParsedTable,
    words: list[Word],
    floor: float,
    *,
    doc_id: str,
    pdf_page: int,
    printed_page: int,
    number: int,
    parser: str,
    filing_currency: str = UNKNOWN,
) -> EnrichedTable | None:
    """Return the table with full cells, or None when it holds no numbers.

    `floor` is the bottom of the table above, or 0.
    """
    cells = [
        c.model_copy(update={"bbox": snap_to_words(c.bbox, words) if c.bbox else None})
        for c in grid.cells
    ]
    body = _first_body_row(grid)
    values = [
        c for c in cells if c.row >= body and c.col > 0 and c.bbox and _is_value(c.text)
    ]
    if not any(parse_number(c.text) is not None for c in values):
        return None
    early = _headings_stuck_to_years(cells, body)
    body_top = min(
        c.bbox.y0 for c in [*early, *cells] if (c in early or c.row == body) and c.bbox
    )
    header = [
        w
        for w in words_in(grid.bbox, words, 0.003)
        if w.mid_y < body_top and w.mid_y > floor
    ]
    note_cols = {
        c.col for c in cells
        if 0 < c.col and c.row < body and _NOTE_HEAD.fullmatch(normalise(c.text))
    }  # fmt: skip
    extents = {
        col: union(
            [
                c.bbox
                for c in cells
                if c.col == col and c.row >= body and c.bbox and c.col_span == 1
            ]
        )
        for col in sorted({c.col for c in values if c.col_span == 1} | note_cols)
        if any(
            c.col == col and c.row >= body and c.bbox and c.col_span == 1 for c in cells
        )
    }
    spans = [c for c in cells if c.row < body]
    paths = column_paths(header, extents, spans)
    notes = [
        c
        for c, path in paths.items()
        if path and _NOTE_HEAD.fullmatch(normalise(path[-1]))
    ]
    if notes:
        # Rebuild without the note column, so merged headings are shared out correctly.
        note_band = (extents[notes[0]].x0, extents[notes[0]].x1)
        extents = {c: e for c, e in extents.items() if c not in notes}
        note_words = [
            w
            for w in header
            if _NOTE_HEAD.fullmatch(normalise(w.text)) or normalise(w.text) == "no"
        ]
        paths = column_paths([w for w in header if w not in note_words], extents, spans)
    else:
        note_band = None
    if not extents:
        return None
    value_left = min(e.x0 for e in extents.values())

    left = min([c.bbox.x0 for c in cells if c.col == 0 and c.bbox], default=0) + 0.05
    label_head = " ".join(
        text_of(p)
        for line in group_lines(header)
        for p in split_phrases(line)
        if p[0].box.x0 <= left
    )
    generic = normalise(label_head) in {"", "particulars"}
    title = title_above(words, min([grid.bbox.y0, *(w.box.y0 for w in header)]), floor)
    if not generic:
        title = label_head
    near = text_of(w for w in words if floor < w.mid_y < body_top)
    unit, currency = unit_of(near, filing_currency)
    table = Table(
        id=ids.table_id(doc_id, pdf_page, number), doc_id=doc_id, pdf_page=pdf_page,
        printed_page=printed_page, title=title, statement=statement_of(title),
        unit=unit, currency=currency, parser=parser,
    )  # fmt: skip
    periods = {}
    for col, path in paths.items():
        period = period_of(" ".join(path), title)
        seen = years_in(
            " ".join(s.text for s in spans if s.col <= col < s.col + s.col_span)
        )
        if period != UNKNOWN and seen and period[2:] not in seen:
            log.warning(
                "%s column %d: the two readings of its year differ.", table.id, col + 1
            )
            period = UNKNOWN
        periods[col] = period

    out, refs = _rows(
        grid, cells, words, body, early, extents, notes, paths, periods, table
    )
    layout = Layout(
        header_top=min([body_top, *(w.box.y0 for w in header)]), header_bottom=body_top,
        value_left=value_left, note_band=note_band,
    )  # fmt: skip
    return EnrichedTable(table=table, cells=out, refs=refs, layout=layout)


def _rows(
    grid: ParsedTable, cells: list[ParsedCell], words: list[Word], body: int,
    early: list[ParsedCell], extents: dict[int, BBox], notes: list[int], paths: dict[int, list[str]],
    periods: dict[int, str], table: Table,
) -> tuple[list[Cell], list[NoteRef]]:  # fmt: skip
    doc_id, pdf_page, number = (
        table.doc_id,
        table.pdf_page,
        int(table.id.rsplit(":t", 1)[1]),
    )
    first_value = min([*extents, *notes])
    out: list[Cell] = []
    refs: list[NoteRef] = []
    stack: list[_Heading] = []
    for cell in early:
        rank, indent = _style(cell, words)
        stack.append(_Heading(text=cell.text, rank=rank, indent=indent))
    after_heading, sibling = bool(early), None
    for row in range(body, grid.rows):
        here = {c.col: c for c in cells if c.row == row}
        label_cells = [
            c for col, c in sorted(here.items()) if col < first_value and c.text
        ]
        raw_label = " ".join(c.text for c in label_cells)
        row_values = {c: here[c] for c in extents if c in here and here[c].text}
        rank, indent = _style(label_cells[0], words) if label_cells else (1, None)
        if not row_values:
            if raw_label:
                heading = _Heading(
                    text=split_markers(raw_label)[0], rank=rank, indent=indent or 0
                )
                _open_heading(stack, heading, after_heading, sibling)
                after_heading, sibling = True, None
            continue
        after_heading = False
        label, markers = split_markers(raw_label)
        _close_for_item(stack, label, indent)
        headings = [h.text for h in stack]
        note_text = " ".join(here[c].text for c in notes if c in here)
        labels = list(
            dict.fromkeys(_NOTE_LABEL.findall(note_text) + note_labels(raw_label))
        )
        row_box = union([c.bbox for c in here.values() if c.bbox])
        for col, extent in extents.items():
            found = row_values.get(col)
            raw = found.text if found else ""
            path = " > ".join(paths[col])
            metric = cell_metric(label, headings, path)
            unit, currency = _cell_unit(raw, label, headings, path, table)
            blank = BBox(x0=extent.x0, x1=extent.x1, y0=row_box.y0, y1=row_box.y1)
            cell = Cell(
                id=ids.cell_id(doc_id, pdf_page, number, row + 1, col + 1), table_id=table.id,
                row=row + 1, col=col + 1, section=" > ".join(headings), row_label=label,
                col_path=path, raw_text=raw, value=parse_number(raw), unit=unit, currency=currency,
                period=periods[col], metric=metric, bbox=found.bbox if found else blank,
            )  # fmt: skip
            if cell.value is None and re.search(r"\d", raw):
                log.warning(
                    "%s: could not read %r as a number. Its value is empty.",
                    cell.id,
                    raw,
                )
            out.append(cell)
            refs += [
                NoteRef(cell_id=cell.id, label=n, link_type="reference") for n in labels
            ]
            if metric == EXCEPTIONAL:
                refs += [
                    NoteRef(cell_id=cell.id, label=n, link_type="exceptional")
                    for n in labels
                ]
            own = split_markers(raw)[1]
            refs += [
                NoteRef(cell_id=cell.id, label=m, link_type="marker")
                for m in dict.fromkeys(markers + own)
            ]
        sibling = _close_after_total(stack, label)
    return out, refs
