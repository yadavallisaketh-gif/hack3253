"""Match the words of a question to rows, columns and linked notes. No company rules here."""

import re

from core.models import UNKNOWN, Cell
from core.vocabulary import EXCEPTIONAL, EXPENSES, metrics_in, normalise
from engine.filing import Filing
from engine.question_words import GOES

_COMMON_TEXT = """
    a an and any are as at be been but by came come comes company compared did do does due
    during each end ended ending ex excluding exclude financial fiscal for from give had has have
    how in into is it its made make many march me much of on or our out over per please s say show
    so tell than that the their them then there these this to up us was we were what when where
    which who why will with year years you about after all before between whole
    impact effect charge charges cost costs item expense expenses amount amounts value values
    change changes changed grow grew growth rise rose increase increased decrease decreased fall
    fell share percent percentage proportion part much crore inr rs total net recurring non one
    off offs time exceptional without fy refer note
"""
_COMMON = frozenset(_COMMON_TEXT.split())
_ANY_COST = re.compile(r"\b(?:costs?|expenses?)\b")


def content_words(text: str) -> set[str]:
    """Return the words that carry meaning, in the singular, without numbers."""
    words = re.findall(r"[^\W\d_]+", normalise(text))
    return {singular(w) for w in words if w not in _COMMON}


def singular(word: str) -> str:
    """Drop a plural s: `items` gives `item`, `gross` stays."""
    return word[:-1] if len(word) > 3 and word.endswith("s") and word[-2] != "s" else word


def plain_label(label: str) -> str:
    """Drop "(Refer to note 2.1)" from a row label."""
    return re.sub(r"\s*\((?:refer|see)\b[^)]*\)", "", label, flags=re.IGNORECASE).strip()


def best_exceptional_row(text: str, filing: Filing, year: str) -> list[Cell] | None:
    """Return the cells of the exceptional item that the text names, or None.

    At least half of the row's own words must be there, and no other row may match as well.
    """
    asked = content_words(text)
    rows: dict[tuple[str, int], list[Cell]] = {}
    for cell in filing.cells:
        if cell.metric == EXCEPTIONAL:
            rows.setdefault((cell.table_id, cell.row), []).append(cell)
    scored = []
    for cells in rows.values():
        words = content_words(cells[0].row_label)
        shared = len(words & asked)
        if words and shared * 2 >= len(words):
            scored.append((shared / len(words), cells))
    scored.sort(key=lambda pair: -pair[0])
    if not scored or (len(scored) > 1 and scored[0][0] == scored[1][0]):
        return None
    return scored[0][1]


def linked_cell(
    words: str, items: list[Cell], filing: Filing, year: str, inside: list[Cell] | None = None
) -> Cell | None:
    """Return the cell that shares a note with one of `items` and fits the words.

    `inside` limits the search to one column of one table; then the note link is enough.
    """
    notes = {note for item in items for note in filing.notes_of(item.id)}
    linked = [
        c for c in (filing.cells if inside is None else inside)
        if c.period == year and c.value is not None and c.metric not in (UNKNOWN, EXCEPTIONAL)
        and filing.notes_of(c.id) & notes
    ]  # fmt: skip
    if inside is not None:
        return linked[0] if len(linked) == 1 else None
    asked = content_words(words) - {
        word for item in items for word in content_words(item.row_label)
    }
    scores = [
        (len(asked & content_words(f"{c.section} {c.row_label} {c.col_path}")), c) for c in linked
    ]
    best = max((score for score, _ in scores), default=0)
    fits = [cell for score, cell in scores if score == best]
    return fits[0] if best and len(fits) == 1 else None


def plan_columns(filing: Filing) -> list[tuple[str, str]]:
    """Return (table id, first heading) of every column with an opening and closing balance."""
    seen: dict[tuple[str, str], set[str]] = {}
    for cell in filing.cells:
        if cell.metric in ("obligation_opening", "obligation_closing"):
            place = (cell.table_id, cell.col_path.split(" > ")[0])
            seen.setdefault(place, set()).add(cell.metric)
    return [place for place, ends in seen.items() if len(ends) == 2]


def cost_rows(text: str, filing: Filing, year: str) -> list[Cell]:
    """Return the expense rows, total first, when the text says only "costs" or "expenses"."""
    bare = GOES.sub(" ", normalise(text))
    if not _ANY_COST.search(bare) or content_words(bare) - content_words(filing.document.company):
        return []
    rows: dict[str, Cell] = {}
    for cell in filing.cells:
        if cell.metric in EXPENSES | {"total_expenses"} and cell.period == year and cell.row_label:
            rows.setdefault(cell.metric, cell)
    return sorted(rows.values(), key=lambda c: c.metric != "total_expenses")


def closest_rows(text: str, filing: Filing, year: str) -> list[Cell]:
    """Return one cell for each row that shares words with the text, closest first."""
    asked = content_words(text) - content_words(filing.document.company)
    scored = []
    for order, cell in enumerate(filing.cells):
        if cell.period != year or not cell.row_label:
            continue
        shared = len(asked & content_words(cell.row_label))
        if shared:
            known = bool(metrics_in(normalise(cell.row_label)))
            size = len(content_words(cell.row_label))
            scored.append((-shared, size, not known, order, cell))
    scored.sort(key=lambda row: row[:4])
    unique: dict[str, Cell] = {}
    for *_, cell in scored:
        unique.setdefault(normalise(cell.row_label), cell)
    return list(unique.values())[:12]
