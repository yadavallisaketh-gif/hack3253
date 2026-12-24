"""The nine functions a program may use. Every rule names the gate it belongs to.

Checks run in the order G4, G5, G8, G6, then impossible arithmetic. A broken rule raises
`RuleBroken`, unless its gate is switched off: then it is only written down.
Results are never rounded here.
"""

import re
from collections.abc import Callable, Collection, Mapping, Sequence
from decimal import Context, Decimal, localcontext

from core.models import UNKNOWN, Cell
from core.numbers import is_dash
from core.vocabulary import EXCEPTIONAL, EXPENSES, normalise
from engine.gates import (
    ALL_GATES,
    ALWAYS_ON,
    Amount,
    Gate,
    Problem,
    RuleBroken,
    RuleGate,
    next_year_problem,
    one_period_problem,
    run_check,
    units_problem,
)

DIGITS = 28
HUNDRED = Decimal(100)
AFTER_EXCEPTIONAL = "profit_before_tax"
BEFORE_EXCEPTIONAL = "profit_before_exceptional"
PROFITS = {AFTER_EXCEPTIONAL, BEFORE_EXCEPTIONAL, "profit_for_year"}
SHARE_PAIRS = {
    ("free_cash_flow", "revenue"),
    ("operating_cash", "revenue"),
    ("revenue", "total_income"),
    ("other_income", "total_income"),
    ("trade_receivables", "total_current_assets"),
    ("goodwill", "total_assets"),
    ("total_current_assets", "total_assets"),
} | {(expense, whole) for expense in EXPENSES for whole in ("total_expenses", "revenue")}
# These results finish a calculation. Using one inside another would change its meaning.
FINISHED = {"growth_pct", "change", "share_pct", "margin_pct"}


class Rules:
    """What the functions need to check their rules, and a record of the rules that broke."""

    def __init__(
        self,
        cells: Mapping[str, Cell],
        links: Mapping[str, Collection[str]] | None = None,
        enabled: Collection[Gate] = ALL_GATES,
    ) -> None:
        self.cells = cells
        self.links = links or {}
        self.enabled = enabled
        self.recorded: list[Problem] = []

    def need(self, gate: RuleGate, ok: bool, message: str) -> None:
        """Stop the run if a rule is broken, or only record it if its gate is off."""
        if ok:
            return
        if gate in ALWAYS_ON or gate in self.enabled:
            raise RuleBroken(gate, message)
        self.recorded.append(Problem(gate=gate, message=message))

    def ask(self, gate: RuleGate, check: Callable[..., str | None], *args) -> None:
        """Run a check that returns a sentence when something is wrong."""
        problem = run_check(check, *args)
        self.need(gate, problem is None, problem or "")


def _result(
    made_by: str, value: Decimal, like: Amount, others: Sequence[Amount] = (), **changes
) -> Amount:
    """Build a result that keeps the unit, period and metric of `like`."""
    parts = [like, *others]
    kept = {
        "value": value,
        "made_by": made_by,
        "adjustments": tuple(i for part in parts for i in part.adjustments),
        "cells": tuple(cell for part in parts for cell in part.cells),
    }
    return like.model_copy(update=kept | changes)


# Shared rules -----------------------------------------------------------------------------


def _basics(
    rules: Rules, amounts: Sequence[Amount], *, one_period: bool = True
) -> None:
    """The rules of every function: units agree, periods fit, and each measure is known."""
    rules.ask("G4", units_problem, amounts)
    rules.ask("G5", one_period_problem if one_period else next_year_problem, amounts)
    for amount in amounts:
        unclear = f"It is not clear what {amount.label} measures."
        rules.need("G8", amount.metric != UNKNOWN, unclear)
        finished = (
            f"A result of {amount.made_by} cannot be used in another calculation."
        )
        rules.need("G8", amount.made_by not in FINISHED, finished)


def _role(rules: Rules, amount: Amount, metric: str, words: str) -> None:
    rules.need("G8", amount.metric == metric, f"{amount.label} is not {words}.")


def _no_repeats(rules: Rules, amounts: Sequence[Amount]) -> None:
    """Refuse the same cell twice, and the same number printed again in another table."""
    ids: set[str] = set()
    tables: dict[tuple[str, str, Decimal | None], str] = {}
    for cell in (cell for amount in amounts for cell in amount.cells):
        name = normalise(cell.row_label) if cell.metric == EXCEPTIONAL else cell.metric
        table = tables.setdefault((name, cell.period, cell.value), cell.table_id)
        repeated = cell.id in ids or table != cell.table_id
        twice = f'"{cell.row_label}" ({cell.period}) is counted twice.'
        rules.need("G6", not repeated, twice)
        ids.add(cell.id)


def _one_column(amounts: Sequence[Amount]) -> bool:
    """True when every cell is in one column, with a readable heading, of one table."""
    cells = [cell for amount in amounts for cell in amount.cells]
    places = {(cell.table_id, cell.col, cell.col_path) for cell in cells}
    return len(places) == 1 and bool(cells[0].col_path.strip())


def _same_line(current: Amount, previous: Amount) -> bool:
    """True unless the two years come from different rows or from columns such as A and B."""

    def rows(amount: Amount) -> set[tuple[str, int]]:
        return {(cell.table_id, cell.row) for cell in amount.cells}

    def headings(amount: Amount) -> set[str]:
        # "2025 (Restated)" is still the same column as "2026". Gate G6 warns about it.
        year = r"\b\d{4}\b|\s*\(?\brestated\b\)?"
        return {re.sub(year, "", c.col_path, flags=re.IGNORECASE).strip() for c in amount.cells}

    tables = [{table for table, _ in rows(amount)} for amount in (current, previous)]
    if tables[0] & tables[1] and headings(current) != headings(previous):
        return False
    # "exceptional_item" covers many different rows, and a total covers whichever were chosen.
    loose = current.metric == EXCEPTIONAL or "total" in (
        current.made_by,
        previous.made_by,
    )
    return not loose or rows(current) == rows(previous)


def shows_nothing(cell: Cell) -> bool:
    """True for a dash, an empty cell or a printed 0. Text that cannot be read is not nothing."""
    if cell.value is None:
        return not cell.raw_text.strip() or is_dash(cell.raw_text)
    return cell.value == 0


def no_exceptional_problem(
    side: Amount, adjusted: Amount, cells: Mapping[str, Cell]
) -> str | None:
    """Say why `side`, which has no adjustment, cannot be compared with `adjusted`.

    It is allowed only when the filing shows no exceptional item in that year. A dash or an
    empty cell shows that, if the same row has a value in the other year.
    """
    rows = {(cells[i].table_id, cells[i].row) for i in adjusted.adjustments}
    tables = {table for table, _ in rows} | {cell.table_id for cell in side.cells}
    listed = [
        c for c in cells.values() if c.metric == EXCEPTIONAL and c.table_id in tables
    ]
    this_year = [cell for cell in listed if cell.period == side.period]
    for cell in this_year:
        if cell.value:
            return (
                f'{side.period} also has an exceptional item, "{cell.row_label}". '
                "Both years must be adjusted before they are compared."
            )
        if not shows_nothing(cell):
            return f'"{cell.row_label}" ({cell.period}) cannot be read as a number.'
    empty = {(c.table_id, c.row) for c in this_year if c.value is None}
    filled = {(c.table_id, c.row) for c in listed if c.value is not None}
    if not rows <= {(c.table_id, c.row) for c in this_year} or not empty <= filled:
        return (
            f"The filing does not show whether {side.period} had an exceptional item."
        )
    return None


def excludes_every_exceptional_item(amount: Amount, cells: Mapping[str, Cell]) -> bool:
    """True when a profit leaves out all exceptional items of its year (Clarification 7).

    `add_back` accepts some of the items, because a question may ask for some. Whoever
    knows the question calls this to see if "excluding exceptional items" is satisfied.
    """
    if amount.metric == BEFORE_EXCEPTIONAL:
        return True
    if amount.metric != AFTER_EXCEPTIONAL or not amount.adjustments:
        return False
    tables = {cell.table_id for cell in amount.cells}
    return all(
        cell.id in amount.adjustments or shows_nothing(cell)
        for cell in cells.values()
        if cell.metric == EXCEPTIONAL
        and cell.table_id in tables
        and cell.period == amount.period
    )


def _two_years(rules: Rules, current: Amount, previous: Amount) -> None:
    """The rules shared by `growth_pct` and `change`."""
    _basics(rules, [current, previous], one_period=False)
    rules.need(
        "G8",
        current.metric == previous.metric,
        f"{current.label} and {previous.label} are different measures.",
    )
    rules.need(
        "G8",
        _same_line(current, previous),
        f"{current.label} and {previous.label} come from different rows or columns.",
    )
    if bool(current.adjustments) != bool(previous.adjustments):
        plain, adjusted = (
            (previous, current) if current.adjustments else (current, previous)
        )
        rules.ask("G6", no_exceptional_problem, plain, adjusted, rules.cells)
    rules.need(
        "always",
        previous.value > 0,
        f"{previous.label} is not above zero, so there is nothing to compare with.",
    )


# The nine functions -----------------------------------------------------------------------


def growth_pct(rules: Rules, current: Amount, previous: Amount) -> Amount:
    """How much `current` grew since `previous`, in percent."""
    _two_years(rules, current, previous)
    growth = (current.value - previous.value) * HUNDRED / previous.value
    return _result(
        "growth_pct", growth, current, [previous], unit="percent", currency=UNKNOWN
    )


def change(rules: Rules, current: Amount, previous: Amount) -> Amount:
    """`current` less `previous`, in the original unit."""
    _two_years(rules, current, previous)
    return _result("change", current.value - previous.value, current, [previous])


def _percent_of(rules: Rules, name: str, top: Amount, bottom: Amount) -> Amount:
    rules.need(
        "always",
        bottom.value > 0,
        f"{bottom.label} is not above zero, so a percentage of it has no meaning.",
    )
    return _result(
        name,
        top.value * HUNDRED / bottom.value,
        top,
        [bottom],
        unit="percent",
        currency=UNKNOWN,
    )


def _is_part_of(rules: Rules, part: Amount, whole: Amount) -> str | None:
    pair = f"{part.label} is not a known part of {whole.label}."
    if part.metric == "gratuity_past_service" and whole.metric == EXCEPTIONAL:
        # A note is stored sentence by sentence: "...:n2:s0", "...:n2:s1". Compare whole notes.
        notes = [
            {re.sub(r":s\d+$", "", note) for note in rules.links.get(cell.id, ())}
            for cell in (*part.cells, *whole.cells)
        ]
        same = "do not link to the same note, so one may not be part of the other."
        return (
            None
            if set.intersection(*notes)
            else f"{part.label} and {whole.label} {same}"
        )
    if part.metric == "gratuity_past_service" and whole.made_by == "movement":
        same = "must come from the same column of the same table."
        return (
            None
            if _one_column([part, whole])
            else f"{part.label} and the movement {same}"
        )
    if part.metric == "free_cash_flow" and part.made_by != "free_cash_flow":
        return "Free cash flow must be worked out with free_cash_flow first."
    return None if (part.metric, whole.metric) in SHARE_PAIRS else pair


def share_pct(rules: Rules, part: Amount, whole: Amount) -> Amount:
    """`part` as a percentage of `whole`, for the allowed pairs only."""
    _basics(rules, [part, whole])
    rules.ask("G8", _is_part_of, rules, part, whole)
    return _percent_of(rules, "share_pct", part, whole)


def margin_pct(rules: Rules, profit: Amount, revenue: Amount) -> Amount:
    """`profit` as a percentage of `revenue`."""
    _basics(rules, [profit, revenue])
    rules.need("G8", profit.metric in PROFITS, f"{profit.label} is not a profit.")
    _role(rules, revenue, "revenue", "revenue")
    return _percent_of(rules, "margin_pct", profit, revenue)


def add_back(rules: Rules, base: Amount, items: Sequence[Amount]) -> Amount:
    """A profit after exceptional items, with those items added back."""
    everything = [base, *items]
    _basics(rules, everything)
    rules.need(
        "G8",
        base.metric in {AFTER_EXCEPTIONAL, BEFORE_EXCEPTIONAL},
        f"{base.label} is not profit before tax, so exceptional items cannot be added back to it.",
    )
    for item in items:
        _role(rules, item, EXCEPTIONAL, "an exceptional item")
    clean = not base.adjustments and base.metric != BEFORE_EXCEPTIONAL
    rules.need(
        "G6",
        clean,
        f"{base.label} already leaves out exceptional items, so nothing may be added back.",
    )
    _no_repeats(rules, everything)
    added = tuple(cell.id for item in items for cell in item.cells)
    total_value = sum((item.value for item in items), base.value)
    return _result(
        "add_back", total_value, base, items, adjustments=base.adjustments + added
    )


def free_cash_flow(rules: Rules, operating_cash: Amount, capex: Amount) -> Amount:
    """Operating cash plus capital expenditure, which is printed as a negative number."""
    both = [operating_cash, capex]
    _basics(rules, both)
    _role(rules, operating_cash, "operating_cash", "operating cash flow")
    _role(rules, capex, "capex", "capital expenditure")
    rules.need(
        "always",
        capex.value < 0,
        f"{capex.label} is not negative. Money spent must be shown as a negative number.",
    )
    return _result(
        "free_cash_flow",
        operating_cash.value + capex.value,
        operating_cash,
        [capex],
        metric="free_cash_flow",
    )


def movement(rules: Rules, closing: Amount, opening: Amount) -> Amount:
    """How far a balance moved during one year: closing less opening."""
    both = [closing, opening]
    _basics(rules, both)
    _role(rules, closing, "obligation_closing", "a closing balance")
    _role(rules, opening, "obligation_opening", "an opening balance")
    rules.need(
        "G8",
        _one_column(both),
        "The closing and opening balances must come from the same column of the same table.",
    )
    return _result(
        "movement", closing.value - opening.value, closing, [opening], metric="movement"
    )


def total(rules: Rules, items: Sequence[Amount]) -> Amount:
    """The sum of several amounts of the same kind."""
    _basics(rules, items)
    for item in items:
        rules.need(
            "G8",
            item.metric == items[0].metric,
            f"{items[0].label} and {item.label} are different measures.",
        )
    _no_repeats(rules, items)
    return _result(
        "total", sum((i.value for i in items), Decimal(0)), items[0], items[1:]
    )


def value(rules: Rules, of: Amount) -> Amount:
    """One cell, just as it is printed."""
    _basics(rules, [of])
    return of


FUNCTIONS: dict[str, tuple[Callable[..., Amount], tuple[str, ...]]] = {
    "growth_pct": (growth_pct, ("current", "previous")),
    "change": (change, ("current", "previous")),
    "share_pct": (share_pct, ("part", "whole")),
    "margin_pct": (margin_pct, ("profit", "revenue")),
    "add_back": (add_back, ("base", "items")),
    "free_cash_flow": (free_cash_flow, ("operating_cash", "capex")),
    "movement": (movement, ("closing", "opening")),
    "total": (total, ("items",)),
    "value": (value, ("of",)),
}
SIGNATURES = {name: arguments for name, (_, arguments) in FUNCTIONS.items()}


def call(
    name: str, rules: Rules, arguments: Mapping[str, Amount | list[Amount]]
) -> Amount:
    """Run one function with 28 digits, whatever the rest of the program has set."""
    with localcontext(Context(prec=DIGITS)):
        return FUNCTIONS[name][0](rules, **arguments)
