"""Rebuild table titles and column headings from the words printed above the numbers."""

import re
from collections.abc import Iterable

from core.models import BBox
from core.vocabulary import normalise
from ingest.parse import ParsedCell, Word, group_lines, union

PHRASE_GAP = (
    0.01  # Words further apart than this share of the page width are separate headings.
)
NEAR = 0.05  # A heading this close beside an unnamed column belongs to it.
_UNIT_NOTE = re.compile(
    r"^\(?\s*(?:all )?(?:amounts?\s+)?in\s+(?:\u20b9|rs|inr|us|usd|\$|crore)",
    re.IGNORECASE,
)
# The whole text is a unit, such as "( crore)", or a bracket that was split from one.
_ONLY_A_UNIT = re.compile(
    r"[(\s)]*(?:(?:in\s+)?(?:\u20b9|rs\.?|inr|usd|us\s?\$|\$)?\s*(?:in\s+)?"
    r"(?:crore|lakh|million|billion|thousand)s?[\s)]*)?",
    re.IGNORECASE,
)


# ---- Titles ---------------------------------------------------------------------------------


def title_above(words: list[Word], top: float, floor: float) -> str:
    """Return the nearest introduction or heading printed between `floor` and `top`."""
    paragraphs: list[list[Word]] = []
    last: list[Word] = []
    for line in group_lines([w for w in words if floor <= w.mid_y < top]):
        if is_unit_note(text_of(line)):
            continue
        close = last and line[0].box.y0 - last[0].box.y1 < 0.6 * line[0].height
        if close and is_bold(line) == is_bold(last):
            paragraphs[-1] += line
        else:
            paragraphs.append(list(line))
        last = line
    skip_heading = False
    for part in reversed(paragraphs):
        text = text_of(part)
        if is_bold(part) and not skip_heading:
            return text
        if text.endswith(":"):
            return text
        # A full paragraph belongs to the heading above it, so that heading is not the title.
        skip_heading = not is_bold(part)
    return text_of(paragraphs[0]) if paragraphs else ""


def is_unit_note(text: str) -> bool:
    """True for text such as "(In \u20b9 crore)" or "( crore)"."""
    return bool(_UNIT_NOTE.match(text) or _ONLY_A_UNIT.fullmatch(text))


def text_of(words: Iterable[Word]) -> str:
    return " ".join(w.text for w in words)


def is_bold(words: list[Word]) -> bool:
    return bool(words) and all(w.bold for w in words)


# ---- Column headings ------------------------------------------------------------------------


def split_phrases(line: list[Word]) -> list[list[Word]]:
    parts = [[line[0]]]
    for word in line[1:]:
        if word.box.x0 - parts[-1][-1].box.x1 > PHRASE_GAP:
            parts.append([])
        parts[-1].append(word)
    return parts


def _over(a: BBox, b: BBox) -> bool:
    return a.x0 <= b.x1 and a.x1 >= b.x0


def _spread(
    line: dict[int, str],
    boxes: dict[str, BBox],
    extents: dict[int, BBox],
    spans: list[ParsedCell],
) -> None:
    """Give a merged heading to the other columns it covers, only when there is evidence."""
    cols = sorted(extents)
    empty = [c for c in cols if c not in line]
    count = len(set(line.values()))
    if not empty or not count:
        return
    if len(cols) % count == 0:
        size = len(cols) // count
        blocks = [cols[i : i + size] for i in range(0, len(cols), size)]
        names = [{line[c] for c in block if c in line} for block in blocks]

        def reaches(block: list[int], name: str) -> bool:
            """True when the heading sticks out towards the unnamed columns of its block."""
            own = [c for c in block if line.get(c) == name]
            named = union([extents[c] for c in own])
            left, right = named.x0 - boxes[name].x0, boxes[name].x1 - named.x1
            before, after = block[0] < own[0], block[-1] > own[-1]
            if before and after:
                return min(left, right) > 0.005
            if before or after:
                towards, away = (left, right) if before else (right, left)
                return towards > max(0.005, away)
            return True

        if all(len(n) == 1 for n in names) and all(
            reaches(b, next(iter(n))) for b, n in zip(blocks, names, strict=True)
        ):
            line.update(
                {
                    c: next(iter(n))
                    for b, n in zip(blocks, names, strict=True)
                    for c in b
                }
            )
            return
    for cell in spans:
        covered = range(cell.col, cell.col + cell.col_span)
        names = {line[c] for c in covered if c in line}
        if (
            cell.col_span > 1
            and len(names) == 1
            and normalise(next(iter(names))) in normalise(cell.text)
        ):
            line.update({c: next(iter(names)) for c in covered if c in empty})


def column_paths(
    header: list[Word], extents: dict[int, BBox], spans: list[ParsedCell]
) -> dict[int, list[str]]:
    """Rebuild each column's headings, top level first, from the printed header words."""
    lines = []
    for printed in group_lines(header):
        kept = [p for p in split_phrases(printed) if not is_unit_note(text_of(p))]
        lines.append([(text_of(p), union([w.box for w in p])) for p in kept])
    wide = dict(extents)
    for line in lines:
        hits = [[c for c, e in extents.items() if _over(box, e)] for _, box in line]
        # A line with one heading for every column shows how wide the columns really are.
        if sorted(c for hit in hits for c in hit) == sorted(extents) and all(
            len(h) < 2 for h in hits
        ):
            for hit, (_, box) in zip(hits, line, strict=True):
                for c in hit:
                    wide[c] = union([wide[c], box])
    paths: dict[int, list[str]] = {c: [] for c in extents}
    for line in lines:
        found: dict[int, str] = {}
        for text, box in line:
            for c, e in wide.items():
                if _over(box, e):
                    found[c] = f"{found[c]} {text}" if c in found else text
        loose = [(t, b) for t, b in line if not any(_over(b, e) for e in wide.values())]
        for (
            text,
            box,
        ) in loose:  # Some headings are printed slightly beside their numbers.
            gaps = {
                c: max(e.x0 - box.x1, box.x0 - e.x1)
                for c, e in wide.items()
                if c not in found
            }
            nearest = min(gaps, key=gaps.__getitem__, default=None)
            if nearest is not None and gaps[nearest] <= NEAR:
                found[nearest] = text
        boxes = {text: box for text, box in line}
        if set(found.values()) <= set(boxes):
            _spread(found, boxes, wide, spans)
        for c, text in found.items():
            if not paths[c] or paths[c][-1] != text:
                paths[c].append(text)
    return paths
