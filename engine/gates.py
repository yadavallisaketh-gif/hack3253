"""Gates G1 to G5. Each check returns None when all is well, or a sentence saying what is wrong.

G1, G2 and G3 look at the program before anything is calculated. G4 and G5 are asked by the
functions in `functions.py` while the program runs.
"""

import ast
import logging
import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from decimal import Decimal
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict

from core.models import UNKNOWN, Cell

log = logging.getLogger(__name__)

Gate = Literal["G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8"]
# "always" marks impossible arithmetic. It belongs to no gate, so it cannot be switched off.
RuleGate = Literal[Gate, "always"]
GateState = Literal["pass", "warn", "fail", "not_run"]
ALL_GATES: frozenset[Gate] = frozenset(get_args(Gate))
ALWAYS_ON: frozenset[RuleGate] = frozenset({"G1", "G2", "G3", "always"})

MAX_CHARACTERS, MAX_NODES, MAX_DEPTH, MAX_OTHER_NAMES = 2000, 200, 8, 3
ANSWER = "answer"

_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_PERIOD = re.compile(r"FY(\d{4})")
_NO_CURRENCY_NEEDED = {"percent", "shares"}
_OPERATORS = (
    ast.operator, ast.unaryop, ast.boolop, ast.cmpop, ast.AugAssign,
)  # fmt: skip


class Problem(BaseModel):
    """A broken rule: the gate it belongs to and a sentence for the user."""

    model_config = ConfigDict(frozen=True)

    gate: RuleGate
    message: str


class GateResult(BaseModel):
    gate: Gate
    state: GateState
    detail: str


class RuleBroken(Exception):
    """Raised when a rule stops the run."""

    def __init__(self, gate: RuleGate, message: str) -> None:
        super().__init__(message)
        self.problem = Problem(gate=gate, message=message)


class Amount(BaseModel):
    """A number on its way through a program, with everything needed to check it."""

    model_config = ConfigDict(frozen=True)

    value: Decimal
    unit: str
    currency: str
    period: str
    metric: str
    made_by: str = "cell"  # "cell", or the name of the function that made it
    adjustments: tuple[str, ...] = ()  # ids of the exceptional items added back
    cells: tuple[Cell, ...] = ()  # every cell it was made from

    @property
    def label(self) -> str:
        """A name for messages, such as `"Total income" (FY2026)`."""
        name = self.metric
        if self.made_by == "cell" and self.cells:
            name = self.cells[0].row_label or self.cells[0].id
        return f'"{name}" ({self.period})'


def run_check(check: Callable[..., str | None], *args: object) -> str | None:
    """Run one check. A check that crashes counts as failed, never as passed."""
    try:
        return check(*args)
    except Exception:
        log.exception("The check %s crashed", getattr(check, "__name__", check))
        return "This check stopped working, so the answer cannot be trusted."


# G1 ---------------------------------------------------------------------------------------


def typed_number_problem(tree: ast.AST) -> str | None:
    """G1: no typed numbers and no operators anywhere."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float, complex):
            return (
                "The program contains a typed number. Numbers may only come from cells."
            )
        if isinstance(node, _OPERATORS):
            return (
                "The program contains an operator such as +, -, / or >. "
                "Only the named functions may calculate or compare."
            )
    return None


# G3 ---------------------------------------------------------------------------------------


def parse_program(source: str) -> ast.Module:
    """Turn the text into a tree, or raise a G3 failure. Nothing in the text is ever run."""
    if not isinstance(source, str) or not source.strip():
        raise RuleBroken("G3", "The program is empty.")
    if len(source) > MAX_CHARACTERS:
        raise RuleBroken(
            "G3", f"The program is longer than {MAX_CHARACTERS:,} characters."
        )
    try:
        return ast.parse(source)
    except Exception as error:  # includes RecursionError, MemoryError and SyntaxError
        raise RuleBroken("G3", "The program is not written correctly.") from error


def program_problem(
    tree: ast.Module, source: str, signatures: Mapping[str, Sequence[str]]
) -> str | None:
    """G3: only the allowed shapes, names, arguments and sizes."""
    return (
        _size_problem(tree)
        or _comment_problem(source)
        or _statements_problem(tree, signatures)
    )


def _size_problem(tree: ast.AST) -> str | None:
    nodes, level, depth = 0, [tree], 0
    while level:  # one level at a time, so a deep program cannot exhaust Python's stack
        nodes, depth = nodes + len(level), depth + 1
        level = [child for node in level for child in ast.iter_child_nodes(node)]
    if nodes > MAX_NODES:
        return f"The program is too big: it has more than {MAX_NODES} parts."
    if depth > MAX_DEPTH:
        return (
            "The program is nested too deeply. Put each function call on its own line."
        )
    return None


def _comment_problem(source: str) -> str | None:
    # No cell id contains "#", so any "#" is a comment or a wrong id.
    return "The program may not contain comments." if "#" in source else None


def _statements_problem(
    tree: ast.Module, signatures: Mapping[str, Sequence[str]]
) -> str | None:
    names: list[str] = []
    for line in tree.body:
        if not (
            isinstance(line, ast.Assign)
            and len(line.targets) == 1
            and isinstance(line.targets[0], ast.Name)
        ):
            return "Every line must have the form: name = function(...)."
        name = line.targets[0].id
        if not _NAME.fullmatch(name):
            return f'"{name}" is not a plain name.'
        if name == "cell" or name in signatures:
            return f'"{name}" is the name of a function, so a result cannot use it.'
        if name in names:
            return f'The name "{name}" is given a value twice.'
        if problem := _call_problem(line.value, names, signatures):
            return problem
        names.append(name)
    if ANSWER not in names:
        return f'The program does not define "{ANSWER}".'
    if len(names) > MAX_OTHER_NAMES + 1:
        return (
            f'The program has more than {MAX_OTHER_NAMES} results besides "{ANSWER}".'
        )
    return None


def _call_problem(
    call: ast.expr, names: Collection[str], signatures: Mapping[str, Sequence[str]]
) -> str | None:
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)):
        return "Every line must call exactly one of the named functions."
    function = call.func.id
    if function not in signatures:
        return f'"{function}" is not one of the allowed functions.'
    given = [keyword.arg for keyword in call.keywords]
    wanted = signatures[function]
    if call.args or len(given) != len(wanted) or set(given) != set(wanted):
        return f"{function} needs exactly these named arguments: {', '.join(wanted)}."
    for keyword in call.keywords:
        values = [keyword.value]
        if keyword.arg == "items":
            if not isinstance(keyword.value, ast.List) or not keyword.value.elts:
                return f"{function} needs a list with at least one item in items."
            values = keyword.value.elts
        for value in values:
            if function == "value" and isinstance(value, ast.Name):
                return (
                    "value looks up one cell, so it cannot take an earlier result. "
                    "Give that earlier line the name answer instead."
                )
            if problem := _operand_problem(value, names):
                return problem
    return None


def _operand_problem(node: ast.expr, names: Collection[str]) -> str | None:
    if isinstance(node, ast.Name):
        if node.id in names:
            return None
        return f'"{node.id}" is used before it is given a value.'
    if cell_id_of(node) is not None:
        return None
    if isinstance(node, ast.Call) and not (
        isinstance(node.func, ast.Name) and node.func.id == "cell"
    ):
        return "A function call cannot sit inside another. Give it its own line first."
    if isinstance(node, ast.Call):
        return "cell needs exactly one id, written as text."
    return 'Only cell("...") and the names of earlier results may be used as arguments.'


def cell_id_of(node: ast.expr) -> str | None:
    """Return the id in `cell("id")`, or None if this is anything else."""
    match node:
        case ast.Call(
            func=ast.Name(id="cell"), args=[ast.Constant(value=str(text))], keywords=[]
        ):
            return text
    return None


# G2 ---------------------------------------------------------------------------------------


def cells_problem(
    ids: Iterable[str], cells: Mapping[str, Cell], retrieved: Collection[str]
) -> str | None:
    """G2: every cell exists, was retrieved for this question and holds a value."""
    for cell_id in ids:
        if cell_id not in cells:
            return f'There is no cell with the id "{cell_id[:80]}".'
        cell = cells[cell_id]
        if cell_id not in retrieved:
            return f'The cell "{cell.row_label}" ({cell_id}) was not found for this question.'
        if cell.value is None:
            return f'The cell "{cell.row_label}" ({cell.period}) has no value in the filing.'
    return None


# G4 and G5 --------------------------------------------------------------------------------


def units_problem(amounts: Sequence[Amount]) -> str | None:
    """G4: every unit is known, and currency and scale are the same."""
    first = amounts[0]
    for amount in amounts:
        no_currency = (
            amount.currency == UNKNOWN and amount.unit not in _NO_CURRENCY_NEEDED
        )
        if amount.unit == UNKNOWN or no_currency:
            return f"The unit of {amount.label} is not known."
        if (amount.unit, amount.currency) != (first.unit, first.currency):
            return (
                f"{first.label} is in {first.unit} but {amount.label} is in {amount.unit}. "
                "They cannot be used together."
            )
    return None


def _year(amount: Amount) -> int | None:
    match = _PERIOD.fullmatch(amount.period)
    return int(match.group(1)) if match else None


def one_period_problem(amounts: Sequence[Amount]) -> str | None:
    """G5: every amount belongs to the same known period."""
    first = amounts[0]
    for amount in amounts:
        if _year(amount) is None:
            return f"The period of {amount.label} is not known."
        if amount.period != first.period:
            return f"{first.label} and {amount.label} belong to different years."
    return None


def next_year_problem(amounts: Sequence[Amount]) -> str | None:
    """G5: the first amount is exactly one year after the second."""
    current, previous = amounts
    later, earlier = _year(current), _year(previous)
    if later is None or earlier is None:
        unclear = current if later is None else previous
        return f"The period of {unclear.label} is not known."
    if later < earlier:
        return f"The years are the wrong way round: {current.period} is before {previous.period}."
    if later != earlier + 1:
        return f"{current.period} and {previous.period} are not one year apart."
    return None
