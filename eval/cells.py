"""Find the cell that a person named by page, row, year and column group."""

from difflib import SequenceMatcher

from core.models import Cell
from core.numbers import split_markers
from core.vocabulary import normalise
from engine.filing import Filing
from engine.matching import plain_label
from eval.schema import CellName, Question

CLOSEST = 3


class CellNotFound(Exception):
    """No cell, or more than one, fits the name. The message says what to change."""


def _name(text: str) -> str:
    return normalise(split_markers(plain_label(text))[0])


def _describe(cell: Cell) -> str:
    """Show a row the way it can be typed in the spreadsheet. Never show its value."""
    heading = cell.col_path.split(" > ")[0]
    section = cell.section.split(" > ")[-1]
    where = "; ".join(part for part in (f'under "{section}"' if section else "", heading) if part)
    return f'"{cell.row_label or "(a row with no name)"}" [{where}]'


def _group_fits(cell: Cell, group: str) -> bool:
    """The bracket may name a part of the column heading or of the section above the row."""
    parts = f"{cell.col_path} > {cell.section}".split(" > ")
    return normalise(group) in {normalise(part) for part in parts if part}


def _closest(name: CellName, cells: list[Cell]) -> str:
    wanted = _name(name.row)
    best: dict[str, float] = {}
    for cell in cells:
        score = SequenceMatcher(None, wanted, _name(cell.row_label)).ratio()
        shown = _describe(cell)
        best[shown] = max(score, best.get(shown, 0))
    return " or ".join(sorted(best, key=lambda shown: -best[shown])[:CLOSEST])


def resolve(name: CellName, filing: Filing) -> Cell:
    """Return the one cell with this name, or raise `CellNotFound`. Nothing is guessed."""
    on_page = [c for c in filing.cells if filing.tables[c.table_id].pdf_page == name.page]
    if not on_page:
        pages = sorted({t.pdf_page for t in filing.tables.values()})
        raise CellNotFound(
            f'"{name}": the database holds no table from PDF page {name.page} of '
            f"{filing.document.company}. It holds pages {', '.join(map(str, pages))}."
        )
    in_year = [c for c in on_page if c.period == name.year]
    if not in_year:
        raise CellNotFound(f'"{name}": PDF page {name.page} has no column for {name.year}.')
    # Some row names end in a bracket of their own, such as "Basic (₹)". Try that first.
    found = []
    if name.column_group:
        whole = plain_label(f"{name.row} ({name.column_group})").casefold()
        found = [c for c in in_year if plain_label(c.row_label).casefold() == whole]
    if not found:
        found = [c for c in in_year if c.row_label and _name(c.row_label) == _name(name.row)]
        if name.column_group:
            found = [c for c in found if _group_fits(c, name.column_group)]
    if len(found) == 1:
        return found[0]
    if found:
        options = " or ".join(dict.fromkeys(_describe(c) for c in found))
        raise CellNotFound(
            f'"{name}" fits more than one cell: {options}. '
            "Add the column or section in brackets after the row name."
        )
    raise CellNotFound(f'"{name}" was not found. The closest rows are {_closest(name, in_year)}.')


def cell_problems(question: Question, filing: Filing) -> tuple[list[str], list[str]]:
    """Return (problems, notices) about the cells and notes that a question names."""
    problems, notices = [], []
    for name in dict.fromkeys(n for names in question.cell_sets for n in names):
        try:
            cell = resolve(name, filing)
        except CellNotFound as error:
            problems.append(f"{question.id}: {error}")
            continue
        if cell.value is None:
            notices.append(
                f'{question.id}: "{name}" is a dash or empty in the filing. No program can cite an '
                "empty cell, so this question can never have complete evidence."
            )
    labels = {(note.pdf_page, note.label) for note in filing.notes}
    for note in question.required_notes:
        if (note.page, note.label) not in labels:
            known = ", ".join(f"{label} (page {page})" for page, label in sorted(labels)) or "none"
            problems.append(
                f"{question.id}: note {note.label} on page {note.page} is not in the database. "
                f"It holds: {known}."
            )
    return problems, notices


def cell_id_sets(question: Question, filing: Filing) -> list[set[str]]:
    """Return the ids of each acceptable set of cells: the required one, then the others."""
    return [{resolve(name, filing).id for name in names} for names in question.cell_sets]
