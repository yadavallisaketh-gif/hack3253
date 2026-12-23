"""Gate G6: footnotes, exceptional items, restated years and figures that do not agree.

It runs after the sums are done. A problem marked `final` cannot be mended by another
program, so the model is not asked again.
"""

import re
from collections.abc import Iterable

from pydantic import BaseModel

from core.models import UNKNOWN, Cell, Note
from core.numbers import split_markers
from core.vocabulary import EXCEPTIONAL, metrics_in, normalise
from engine.calculator import Step
from engine.filing import Filing
from engine.functions import (
    AFTER_EXCEPTIONAL,
    BEFORE_EXCEPTIONAL,
    excludes_every_exceptional_item,
    shows_nothing,
)
from engine.gates import Amount
from engine.intent import ADJUSTABLE
from engine.intent_models import Intent
from engine.matching import content_words, plain_label
from engine.question_words import year_before

ONE_OFF_CUES = {"non-recurring", "one-time"}
COMPARES = ("growth_pct", "change")
_BLOCKS_GROWTH = {"not comparable", "change in accounting policy"}
_DENIED = re.compile(r"\b(?:no|not any|without)\s+(?:\w+\s+){0,3}changes?\s+in\b", re.IGNORECASE)
_RESTATED = re.compile(r"\brestate(?:d|ment)\b", re.IGNORECASE)
# The main statement wins over the notes, and the statement that owns a figure comes first.
_RANK = {"profit_and_loss": 0, "balance_sheet": 0, "cash_flow": 1, "changes_in_equity": 2}
_NOTE_RANK = 3


class Findings(BaseModel):
    """What G6 found. `problems` holds pairs of (sentence, final)."""

    problems: list[tuple[str, bool]] = []
    warnings: list[str] = []
    facts: list[str] = []
    note_ids: list[str] = []

    def cite(self, notes: Iterable[Note]) -> None:
        self.note_ids += [n.id for n in notes if n.id not in self.note_ids]

    def warn(self, sentence: str) -> None:
        if sentence not in self.warnings:
            self.warnings.append(sentence)


def check_notes(
    intent: Intent, steps: list[Step], matched: list[Step], filing: Filing
) -> Findings:
    """Run every G6 rule. `matched` holds the steps that answer a part of the question."""
    found = Findings()
    cells = list({c.id: c for s in steps for c in s.result.cells}.values())
    for cell in cells:
        _markers(cell, filing, found)
        _note_amounts(cell, filing, found)
        _two_values(cell, filing, found)
        _restated(cell, filing, found)
    for step in matched:
        _adjustments(intent, step, filing, found)
        if step.function in COMPARES:
            _comparable(step, filing, found)
    for step in steps:
        _printed_line(step.result, filing, found)
    return found


# Notes ------------------------------------------------------------------------------------


def linked_notes(cell_id: str, filing: Filing) -> list[Note]:
    linked = filing.links.get(cell_id, set())
    return [note for note in filing.notes if note.id in linked]


def _markers(cell: Cell, filing: Filing, found: Findings) -> None:
    marks = filing.markers.get(cell.id, set()) | set(split_markers(cell.raw_text)[1])
    for mark in sorted(marks):
        texts = [n for n in linked_notes(cell.id, filing) if n.label == mark and n.text.strip()]
        if texts:
            found.cite(texts)
            found.facts.append(f'The footnote "{mark}" on "{cell.row_label}" was found.')
        else:
            found.problems.append(
                (f'"{cell.row_label}" has the footnote mark "{mark}", but its text was not found.', True)
            )


def _note_amounts(cell: Cell, filing: Filing, found: Findings) -> None:
    """The note of an exceptional item must name its amount, alone or as a sum of parts."""
    if cell.metric != EXCEPTIONAL or cell.value is None:
        return
    linked = filing.links.get(cell.id, set())
    amounts = [a for a in filing.amounts if a.note_id in linked and a.unit == cell.unit]
    values = [abs(a.value) for a in amounts]
    if values and abs(cell.value) not in {*values, sum(values)}:
        said = " and ".join(a.raw_text for a in amounts)
        found.problems.append(
            (f'The table shows {cell.raw_text} for "{cell.row_label}", but its note says {said}.', True)
        )


def _restated(cell: Cell, filing: Filing, found: Findings) -> None:
    if _RESTATED.search(f"{cell.col_path} {cell.section} {cell.row_label}"):
        found.warn(f"The {cell.period} figures are marked as restated in the filing.")
    for note in linked_notes(cell.id, filing):
        if "restated" in note.cues:
            found.warn(f"Note {note.label} says that figures were restated.")
            found.cite([note])


def _comparable(step: Step, filing: Filing, found: Findings) -> None:
    """Refuse a comparison of two years when a note says the years do not compare."""
    linked = {n for c in step.result.cells for n in filing.links.get(c.id, ())}
    metrics = {c.metric for c in step.result.cells} - {UNKNOWN}
    for note in filing.notes:
        cues = _BLOCKS_GROWTH & set(note.cues)
        if not cues or _DENIED.search(note.text):
            continue
        if note.id in linked or metrics & {m for _, m in metrics_in(normalise(note.text))}:
            said = " and ".join(sorted(cues))
            found.cite([note])
            problem = (
                f'Note {note.label} speaks of "{said}", so the two years cannot be compared. '
                "Ask for one year at a time."
            )
            found.problems.append((problem, True))


# Two printed figures -------------------------------------------------------------------------


def rank(cell: Cell, filing: Filing) -> int:
    return _RANK.get(filing.tables[cell.table_id].statement, _NOTE_RANK)


def _same_figure(cell: Cell, other: Cell) -> bool:
    """True when both cells should show one figure: same measure, year, unit and heading."""
    if other.table_id == cell.table_id or other.value is None or cell.metric == UNKNOWN:
        return False
    same = (other.metric, other.period, other.unit) == (cell.metric, cell.period, cell.unit)
    names = cell.metric != EXCEPTIONAL or normalise(plain_label(cell.row_label)) == normalise(
        plain_label(other.row_label)
    )
    return same and names and content_words(cell.col_path) == content_words(other.col_path)


def _two_values(cell: Cell, filing: Filing, found: Findings) -> None:
    for other in filing.cells:
        if not _same_figure(cell, other) or other.value == cell.value:
            continue
        if cell.metric == "capex" and abs(other.value) == abs(cell.value):
            continue  # a note may print money spent without the minus sign
        pages = [filing.tables[c.table_id].pdf_page for c in (cell, other)]
        both = (
            f'"{plain_label(cell.row_label)}" ({cell.period}) is {cell.raw_text} on PDF page '
            f"{pages[0]} but {other.raw_text} on PDF page {pages[1]}."
        )
        mine, theirs = rank(cell, filing), rank(other, filing)
        if mine < theirs:
            found.warn(f"{both} The figure of the main statement is used.")
        elif mine > theirs:
            found.problems.append((f"{both} Use the cell of the main statement.", False))
        else:
            found.problems.append((f"{both} Neither can be preferred.", True))


# Exceptional items ---------------------------------------------------------------------------


def items_of(amount: Amount, filing: Filing, statement: str = "") -> list[Cell]:
    """Return the exceptional items of the amount's own table and year, and of `statement`.

    A figure that cannot be read is included, so it can never be overlooked.
    """
    tables = {cell.table_id for cell in amount.cells}
    tables |= {t.id for t in filing.tables.values() if t.statement == statement}
    return [
        c for c in filing.cells
        if c.metric == EXCEPTIONAL and c.period == amount.period
        and c.table_id in tables and not shows_nothing(c)
    ]  # fmt: skip


def _named(items: Iterable[Cell]) -> str:
    return " and ".join(dict.fromkeys(f'"{plain_label(c.row_label)}"' for c in items))


def profits_in(step: Step) -> list[Amount]:
    """Return the profits a step reports on: both years of a comparison, or one figure."""
    if step.function in COMPARES:
        return [*step.arguments["current"], *step.arguments["previous"]]
    if step.function == "margin_pct":
        return list(step.arguments["profit"])
    return [step.result]


def _adjustments(intent: Intent, step: Step, filing: Filing, found: Findings) -> None:
    profits = [p for p in profits_in(step) if p.metric in ADJUSTABLE]
    if intent.adjustment == "none":
        reported = [p for p in profits_in(step) if p.metric in ("profit_before_tax", "profit_for_year")]
        for profit in reported if step.function in COMPARES else ():
            # The cash flow statement prints the same profit but not the items inside it.
            if items := items_of(profit, filing, "profit_and_loss"):
                found.warn(
                    f"This is the reported figure. {profit.period} includes the exceptional "
                    f"item {_named(items)}."
                )
        return
    by_id = {cell.id: cell for cell in filing.cells}
    for profit in profits:
        items = items_of(profit, filing)
        left_out = (
            {c.id for c in items} if profit.metric == BEFORE_EXCEPTIONAL
            else set(profit.adjustments)
        )  # fmt: skip
        wanted = items
        if intent.adjustment == "exclude_named":
            wanted = [c for c in items if plain_label(c.row_label) == intent.named_item]
            complete = left_out == {c.id for c in wanted}
        else:
            complete = not items or excludes_every_exceptional_item(profit, by_id)
        if complete:
            if wanted:
                found.facts.append(f"{_named(wanted)} is left out of {profit.period}.")
            continue
        missing = [c for c in wanted if c.id not in left_out]
        extra = [by_id[i] for i in left_out - {c.id for c in wanted}]
        problem = (
            f"The question leaves out {_named(missing)}, but the program still includes it in "
            f"{profit.period}." if missing
            else f"The program also leaves out {_named(extra)}, which the question did not ask for."
        )  # fmt: skip
        found.problems.append((problem, False))


def printed_line(amount: Amount, filing: Filing) -> Cell | None:
    """Return the printed "profit before exceptional items" of the same statement and year."""
    tables = {cell.table_id for cell in amount.cells}
    return next(
        (c for c in filing.cells if c.metric == BEFORE_EXCEPTIONAL and c.table_id in tables
         and c.period == amount.period and c.value is not None and c.unit == amount.unit),
        None,
    )  # fmt: skip


def _printed_line(amount: Amount, filing: Filing, found: Findings) -> None:
    if amount.made_by != "add_back" or amount.metric != AFTER_EXCEPTIONAL:
        return
    if {c.id for c in items_of(amount, filing)} != set(amount.adjustments):
        return
    line = printed_line(amount, filing)
    if line is not None and line.value != amount.value:
        found.warn(
            f'The adjusted profit does not equal the printed line "{plain_label(line.row_label)}" '
            f"({line.raw_text}, {line.period})."
        )


# Before the model is called ----------------------------------------------------------------------


def described_as_one_off(item: Cell, items: list[Cell], filing: Filing) -> bool:
    """True when the item's own note calls it non-recurring or one-time.

    If several items share one note, the sentence must also name this item.
    """
    mine = filing.notes_of(item.id)
    shared = any(
        filing.notes_of(other.id) & mine for other in items
        if plain_label(other.row_label) != plain_label(item.row_label)
    )  # fmt: skip
    name = content_words(item.row_label)
    for note in linked_notes(item.id, filing):
        if ONE_OFF_CUES & set(note.cues):
            named = len(name & content_words(note.text)) * 2 >= len(name) if name else False
            if named or not shared:
                return True
    return False


def one_off_items(intent: Intent, filing: Filing) -> tuple[list[str], list[str]]:
    """Return the labels of the exceptional items: those called one-off, and the others."""
    years = {intent.year}
    if any(part.operation in ("growth", "change") for part in intent.parts):
        years.add(year_before(intent.year))
    items = [
        c for c in filing.cells
        if c.metric == EXCEPTIONAL and c.period in years and not shows_nothing(c)
    ]  # fmt: skip
    called = {c.id for c in items if described_as_one_off(c, items, filing)}
    yes = list(dict.fromkeys(plain_label(c.row_label) for c in items if c.id in called))
    no = list(dict.fromkeys(plain_label(c.row_label) for c in items if c.id not in called))
    return yes, no


