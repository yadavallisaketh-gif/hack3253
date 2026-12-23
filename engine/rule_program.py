"""Write a program with fixed rules, for the reported figure and for the choices.

These programs go through the same calculator and the same gates as a program from the model.
"""

from core.models import Cell
from core.vocabulary import EXCEPTIONAL
from engine.calculator import Calculation, Step, calculate
from engine.filing import Filing
from engine.functions import AFTER_EXCEPTIONAL, BEFORE_EXCEPTIONAL, shows_nothing
from engine.intent import read_intent
from engine.intent_models import Intent, Part
from engine.matching import plain_label
from engine.meaning_gates import Review, preflight, review, second_read_problem
from engine.note_gates import rank
from engine.question_words import year_before
from engine.retrieve import retrieve


class _Writer:
    """Writes the program for one part of a question. A missing cell raises `LookupError`."""

    def __init__(self, intent: Intent, part: Part, filing: Filing) -> None:
        self.intent, self.part, self.filing = intent, part, filing
        self.lines: list[str] = []

    def cell(self, metric: str, year: str) -> Cell:
        """Return the one best cell, from the main statement if there is one."""
        only = set(self.part.cell_ids)
        found = [
            c for c in self.filing.cells
            if c.metric == metric and c.period == year and c.value is not None
            and (not only or c.id in only)
        ]  # fmt: skip
        if not found:
            raise LookupError(metric)
        best = min(rank(c, self.filing) for c in found)
        found = [c for c in found if rank(c, self.filing) == best]
        if len(found) != 1:
            raise LookupError(f"{metric} is not clear")
        return found[0]

    def amount(self, metric: str, year: str) -> str:
        """Return the text of one argument, after writing any line it needs."""
        if metric == "free_cash_flow":
            cash, capex = self.cell("operating_cash", year), self.cell("capex", year)
            return self._line(
                f"cash_{year}", f"free_cash_flow(operating_cash={_ref(cash)}, capex={_ref(capex)})"
            )
        excluding = self.intent.adjustment != "none"
        if not excluding or metric not in (AFTER_EXCEPTIONAL, BEFORE_EXCEPTIONAL):
            return _ref(self.cell(metric, year))
        base = self.cell(AFTER_EXCEPTIONAL, year)
        items = [
            c for c in self.filing.cells
            if c.metric == EXCEPTIONAL and c.table_id == base.table_id and c.period == year
            and not shows_nothing(c)
            and (self.intent.adjustment != "exclude_named"
                 or plain_label(c.row_label) == self.intent.named_item)
        ]  # fmt: skip
        if not items:
            return _ref(base)
        listed = ", ".join(_ref(c) for c in items)
        return self._line(f"adjusted_{year}", f"add_back(base={_ref(base)}, items=[{listed}])")

    def _line(self, name: str, call: str) -> str:
        self.lines.append(f"{name} = {call}")
        return name

    def write(self) -> str:
        part, year = self.part, self.intent.year
        if part.operation in ("growth", "change"):
            function = "growth_pct" if part.operation == "growth" else "change"
            now = self.amount(part.metric, year)
            before = self.amount(part.metric, year_before(year))
            self._line("answer", f"{function}(current={now}, previous={before})")
        elif part.operation == "margin":
            profit, revenue = self.amount(part.metric, year), _ref(self.cell("revenue", year))
            self._line("answer", f"margin_pct(profit={profit}, revenue={revenue})")
        elif part.operation == "movement":
            ends = [_ref(self.cell(f"obligation_{end}", year)) for end in ("closing", "opening")]
            self._line("answer", f"movement(closing={ends[0]}, opening={ends[1]})")
        elif part.operation in ("lookup", "free_cash_flow"):
            amount = self.amount(part.metric, year)
            if amount.startswith("cell("):
                self._line("answer", f"value(of={amount})")
            else:  # the amount is a line of its own, so that line is the answer
                self.lines[-1] = self.lines[-1].replace(f"{amount} = ", "answer = ", 1)
        else:
            raise LookupError(part.operation)
        return "\n".join(self.lines)


def _ref(cell: Cell) -> str:
    return f'cell("{cell.id}")'


def write_program(intent: Intent, filing: Filing) -> str | None:
    """Return a program for a question with one part, or None when no rule fits."""
    if len(intent.parts) != 1:
        return None
    try:
        return _Writer(intent, intent.parts[0], filing).write()
    except LookupError:
        return None


def answer_by_rule(question: str, filing: Filing) -> tuple[Intent, Calculation, Review] | None:
    """Answer a question without the model. Return None unless every gate is satisfied."""
    intent = preflight(read_intent(question, filing), filing)
    if intent.status != "ready" or (program := write_program(intent, filing)) is None:
        return None
    ids = retrieve(intent, filing).ids
    calculation = calculate(program, filing.cells, ids, links=filing.links)
    if not calculation.ok:
        return None
    checked = review(intent, calculation, filing)
    return None if checked.problem else (intent, calculation, checked)


def reported(step: Step, filing: Filing) -> Calculation | None:
    """Work out the same comparison with nothing left out (Clarification 9).

    Returns None when a cell is missing, or when a gate would refuse it.
    """
    sides = [step.arguments[name][0] for name in ("current", "previous")]
    ids = []
    for side in sides:
        tables = {c.table_id for c in side.cells}
        found = [
            c.id for c in filing.cells
            if c.metric == AFTER_EXCEPTIONAL and c.period == side.period and c.table_id in tables
        ]  # fmt: skip
        if len(found) != 1:
            return None
        ids += found
    program = f'answer = {step.function}(current=cell("{ids[0]}"), previous=cell("{ids[1]}"))'
    outcome = calculate(program, filing.cells, ids, links=filing.links)
    return outcome if outcome.ok and not second_read_problem(outcome.operands) else None
