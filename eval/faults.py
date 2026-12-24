"""A test with faults we chose: break correct programs, and count how many the gates catch.

Run it from the repository root:  python -m eval.faults
No model is called. The result is separate from the main results, because we chose the faults.

The correct programs are the stored answers to the demo questions, which a model wrote, and
programs that the fixed rules write for the plain questions below. Each fault is made in every
place where it fits, by a rule that does not look at what the gates say.
"""

import re
import sys
from collections.abc import Iterable, Iterator

from pydantic import BaseModel

from core.models import Cell
from core.numbers import parse_number
from core.vocabulary import EXCEPTIONAL
from engine.filing import Filing, load_filing
from engine.intent import read_intent
from engine.rule_program import write_program
from engine.saved_answers import load_saved
from eval.systems import replay

NAME = "a test with faults we chose"
PLAIN_QUESTIONS = (
    "By how much did profit before tax grow in {year} excluding exceptional items?",
    "What was the profit before tax margin in {year} excluding exceptional items?",
    "How much did free cash flow change in {year}?",
    "By how much did revenue grow in {year}?",
)
KINDS = (
    "wrong row", "swapped ratio", "wrong year", "one-off ignored", "item counted twice",
    "shifted cell",
)  # fmt: skip
_CELL = re.compile(r'cell\("([^"]+)"\)')
_RATIO = re.compile(r"(share_pct|margin_pct)\((\w+)=(.+), (\w+)=(.+)\)")
_ADD_BACK = re.compile(r'^(\w+) = add_back\(base=(cell\("[^"]+"\)), items=\[(.+)\]\)$', re.MULTILINE)
_ITEMS = re.compile(r"items=\[(.+)\]")


class Fault(BaseModel):
    kind: str
    question: str
    what: str
    program: str
    changed_cell: Cell | None = None  # for a fault in the stored numbers, not in the program


class FaultResult(BaseModel):
    kind: str
    question: str
    what: str
    caught_by: str | None  # the gate, or None when the wrong answer would be shown


class FaultReport(BaseModel):
    description: str = NAME
    programs: int
    results: list[FaultResult]

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def caught(self) -> int:
        return sum(result.caught_by is not None for result in self.results)


def correct_programs(filing: Filing) -> list[tuple[str, str]]:
    """Return (question, program) pairs that pass every gate as they are."""
    found = {
        entry.question: entry.answer.program for entry in load_saved()
        if entry.doc_id == filing.document.id and entry.answer.program
    }  # fmt: skip
    for text in PLAIN_QUESTIONS:
        question = text.format(year=filing.years[-1])
        if program := write_program(read_intent(question, filing), filing):
            found.setdefault(question, program)
    return [
        (question, program) for question, program in found.items()
        if replay(question, filing, [program]).status == "calculated"
    ]  # fmt: skip


def _swap_cell(program: str, old: str, new: str) -> str:
    return program.replace(f'cell("{old}")', f'cell("{new}")')


def _wrong_row(cell: Cell, filing: Filing, seen: set[str]) -> Cell | None:
    """The nearest other row of the same column. Rows that the model could see come first."""
    others = [
        c for c in filing.cells
        if (c.table_id, c.col) == (cell.table_id, cell.col) and c.row != cell.row
        and c.value is not None
    ]  # fmt: skip
    return min(others, key=lambda c: (c.id not in seen, abs(c.row - cell.row), c.row), default=None)


def _wrong_year(cell: Cell, filing: Filing) -> Cell | None:
    """The same row and column group in the other year."""
    group = cell.col_path.split(" > ")[0] if cell.col_path.count(" > ") > 1 else ""
    return next(
        (c for c in filing.cells
         if (c.table_id, c.row) == (cell.table_id, cell.row) and c.period != cell.period
         and c.value is not None and c.col_path.startswith(group)),
        None,
    )  # fmt: skip


def _shifted(cell: Cell, filing: Filing) -> Cell | None:
    """The stored number slips by one row, as when a table is misread. The label stays.

    The second read is then done again. The PDF is not in the repository, so the text first
    stored for this box stands in for the words printed there.
    """
    below = [
        c for c in filing.cells
        if (c.table_id, c.col) == (cell.table_id, cell.col) and c.row > cell.row
        and c.value is not None
    ]  # fmt: skip
    if not below:
        return None
    taken = min(below, key=lambda c: c.row)
    same = parse_number(cell.raw_text) == taken.value
    return cell.model_copy(
        update={"raw_text": taken.raw_text, "value": taken.value, "value_ok": same}
    )


def make_faults(question: str, program: str, filing: Filing) -> Iterator[Fault]:
    """Yield every fault that fits this program."""
    by_id = {cell.id: cell for cell in filing.cells}
    seen = replay(question, filing, [program]).retrieved.ids

    def fault(kind: str, what: str, changed: str, cell: Cell | None = None) -> Fault:
        return Fault(kind=kind, question=question, what=what, program=changed, changed_cell=cell)

    for cell_id in dict.fromkeys(_CELL.findall(program)):
        cell = by_id[cell_id]
        name = f'"{cell.row_label}" ({cell.period})'
        if other := _wrong_row(cell, filing, seen):
            what = f'{name} replaced by "{other.row_label}"'
            yield fault("wrong row", what, _swap_cell(program, cell_id, other.id))
        if other := _wrong_year(cell, filing):
            what = f"{name} replaced by {other.period}"
            yield fault("wrong year", what, _swap_cell(program, cell_id, other.id))
        if moved := _shifted(cell, filing):
            yield fault("shifted cell", f"{name} holds {moved.raw_text}", program, moved)
    for match in _RATIO.finditer(program):
        function, top, a, bottom, b = match.groups()
        swapped = f"{function}({top}={b}, {bottom}={a})"
        yield fault("swapped ratio", match.group(), program.replace(match.group(), swapped))
    for match in _ADD_BACK.finditer(program):
        name, base, _ = match.groups()
        if name == "answer":
            changed = program.replace(match.group(), f"answer = value(of={base})")
        else:
            changed = program.replace(f"{match.group()}\n", "")
            changed = re.sub(rf"(=){name}\b", lambda m, base=base: m.group(1) + base, changed)
        yield fault("one-off ignored", f"{name} uses the reported profit", changed)
    for match in _ITEMS.finditer(program):
        first = match.group(1).split(", ")[0]
        twice = f"items=[{match.group(1)}, {first}]"
        exceptional = by_id[_CELL.findall(first)[0]].metric == EXCEPTIONAL
        what = "an exceptional item is added twice" if exceptional else "an item is added twice"
        yield fault("item counted twice", what, program.replace(match.group(), twice))


def caught_by(fault: Fault, filing: Filing) -> str | None:
    """Run the broken program through every gate. There is no second try."""
    if fault.changed_cell:
        cells = [fault.changed_cell if c.id == fault.changed_cell.id else c for c in filing.cells]
        filing = filing.model_copy(update={"cells": cells})
    ran = replay(fault.question, filing, [fault.program])
    if ran.status == "calculated":
        return None
    if ran.first is None:
        return (ran.refusal and ran.refusal.gate) or "rules"
    return ran.first.failed_gate


def run_faults(filing: Filing) -> FaultReport:
    programs = correct_programs(filing)
    faults = [fault for pair in programs for fault in make_faults(*pair, filing)]
    results = [
        FaultResult(kind=f.kind, question=f.question, what=f.what, caught_by=caught_by(f, filing))
        for f in faults
    ]
    return FaultReport(programs=len(programs), results=results)


def describe(report: FaultReport) -> Iterable[str]:
    yield f"Planted faults ({report.description}): {report.caught} of {report.total} caught."
    yield f"They were made from {report.programs} correct programs."
    for kind in KINDS:
        mine = [r for r in report.results if r.kind == kind]
        gates = sorted({r.caught_by for r in mine if r.caught_by})
        caught = sum(r.caught_by is not None for r in mine)
        yield f"  {kind}: {caught} of {len(mine)}" + (f" (by {', '.join(gates)})" if gates else "")
    for result in report.results:
        if result.caught_by is None:
            yield f"  NOT caught, {result.kind}: {result.what}, in: {result.question}"


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for line in describe(run_faults(load_filing("infy26c"))):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
