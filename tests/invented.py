"""An invented filing with three exceptional items. No figure here comes from a real company."""

from decimal import Decimal

from core.models import BBox, Cell, Note, NoteAmount
from engine.filing import Filing
from tests.saved_client import typed_filing
from tests.typed_cells import typed

P3 = "demo26c:p3:t1"
OK = {"value_ok": True, "row_ok": True, "col_ok": True}
FLOOD, FIRE, MOVE = (f"{P3}:r{row}" for row in (16, 17, 18))
PROFIT, REVENUE = f"{P3}:r20", f"{P3}:r3"
BOX = BBox(x0=0.1, y0=0.1, x1=0.9, y1=0.2)


def cell(cell_id: str, metric: str, text: str | None, **changes) -> Cell:
    """Make a cell that passed the second read, unless the changes say otherwise."""
    return typed(cell_id, metric, text, **OK | changes)


def note(number: int, text: str, cues: tuple[str, ...] = (), label: str | None = None) -> Note:
    return Note(id=f"demo26c:p9:n{number}:s1", doc_id="demo26c", pdf_page=9,
                label=label or f"2.{number}", sentence_no=1, text=text, bbox=BOX, cues=list(cues))  # fmt: skip


def rows(row: str, metric: str, now: str | None, before: str | None, **changes) -> list[Cell]:
    return [cell(f"{row}:c1", metric, now, **changes), cell(f"{row}:c2", metric, before, **changes)]


def three_items(described: tuple[int, ...] = (1,), **changes) -> Filing:
    """Profit 700 after items of 100, 50 and 30. The year before is 800 with none.

    `described` says which items (1 to 3) their notes call non-recurring.
    """
    cells = rows(REVENUE, "revenue", "5000", "4000")
    cells += rows(f"{P3}:r5", "total_income", "5500", "4400")
    names = {FLOOD: ("Flood repairs", "100"), FIRE: ("Factory fire", "50"),
             MOVE: ("Office relocation", "30")}  # fmt: skip
    notes, links, amounts = [], {}, []
    for number, (row, (label, amount)) in enumerate(names.items(), start=1):
        cells += rows(row, "exceptional_item", amount, None, row_label=label)
        cues = ("non-recurring",) if number in described else ()
        said = "is of a non-recurring nature" if cues else "was recorded"
        notes.append(note(number, f"The cost of {amount} {said}.", cues))
        links |= {f"{row}:c1": {notes[-1].id}, f"{row}:c2": {notes[-1].id}}
        amounts.append(NoteAmount(
            id=f"{notes[-1].id}:a1", note_id=notes[-1].id, raw_text=f"\u20b9{amount} crore",
            value=Decimal(amount), unit="INR crore", currency="INR",
        ))  # fmt: skip
    cells += rows(PROFIT, "profit_before_tax", "700", "800")
    fields = {"company": "Example", "notes": notes, "links": links, "amounts": amounts}
    return typed_filing(cells, **fields | changes)


def more(filing: Filing, *cells: Cell, **changes) -> Filing:
    """Add cells, which may be in a new table, and change other fields."""
    from tests.saved_client import typed_filing as build

    tables = {**build(list(cells)).tables, **filing.tables} if cells else filing.tables
    fields = {"cells": [*filing.cells, *cells], "tables": tables}
    return filing.model_copy(update=fields | changes)


def edited(filing: Filing, cell_id: str, **changes) -> Filing:
    cells = [c.model_copy(update=changes) if c.id == cell_id else c for c in filing.cells]
    return filing.model_copy(update={"cells": cells})
