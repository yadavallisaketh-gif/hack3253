"""Check a program, then run it by walking its tree. The program's text is never executed."""

import ast
import logging
from collections.abc import Collection, Iterable, Mapping

from pydantic import BaseModel

from core.models import Cell
from engine.functions import SIGNATURES, Rules, call
from engine.gates import (
    ALL_GATES,
    Amount,
    Gate,
    GateResult,
    Problem,
    RuleBroken,
    cell_id_of,
    cells_problem,
    parse_program,
    program_problem,
    run_check,
    typed_number_problem,
)

log = logging.getLogger(__name__)

_PASSED: dict[Gate, str] = {
    "G1": "The program contains no typed numbers and no operators.",
    "G2": "Every cell exists, has a value and was found for this question.",
    "G3": "The program uses only the allowed functions, names and sizes.",
    "G4": "Every unit is known, and amounts used together share it.",
    "G5": "Every period is known and fits the calculation.",
}


class NamedResult(Amount):
    """The value given to one name in the program. It is not rounded."""

    name: str


class Step(BaseModel):
    """One line of the program: what each argument was, and what came out."""

    name: str
    function: str
    arguments: dict[str, tuple[Amount, ...]]
    result: Amount


class Calculation(BaseModel):
    """What came out. `results` is empty when `stopped` says which rule was broken.

    `recorded` lists broken rules whose gate was switched off, so they did not stop the run.
    """

    results: list[NamedResult] = []
    steps: list[Step] = []
    operands: list[Cell] = []
    gates: list[GateResult] = []
    stopped: Problem | None = None
    recorded: list[Problem] = []

    @property
    def ok(self) -> bool:
        return self.stopped is None

    def result(self, name: str) -> NamedResult:
        """Return one result by its name."""
        return next(r for r in self.results if r.name == name)


def calculate(
    program: str,
    cells: Iterable[Cell],
    retrieved: Collection[str],
    links: Mapping[str, Collection[str]] | None = None,
    enabled: Collection[Gate] = ALL_GATES,
) -> Calculation:
    """Check and run a program.

    `cells` holds the cells of the filing, including empty ones: they show that a year had no
    exceptional item. `retrieved` holds the ids found for this question; no other cell may be
    used. `links` maps a cell id to the ids of its notes, as in the table `cell_notes`.
    G1 to G3 and impossible arithmetic always stop the run, whatever `enabled` says.
    """
    by_id = {cell.id: cell for cell in cells}
    try:
        tree = parse_program(program)
    except RuleBroken as broken:
        return _report({"G3": broken.problem.message}, broken.problem)

    checked: dict[Gate, str | None] = {
        "G1": run_check(typed_number_problem, tree),
        "G3": run_check(program_problem, tree, program, SIGNATURES),
    }
    if any(checked.values()):
        return _report(checked, _first(checked))

    ids = _cell_ids(tree)
    checked["G2"] = run_check(cells_problem, ids, by_id, retrieved)
    if checked["G2"]:
        return _report(checked, _first(checked))

    operands = [by_id[cell_id] for cell_id in ids]
    rules = Rules(by_id, links, enabled)
    try:
        steps = _run(tree, rules)
    except RuleBroken as broken:
        problem = broken.problem
        if problem.gate in _PASSED:
            checked[problem.gate] = problem.message
        return _report(checked, problem, operands, rules)
    except Exception:
        log.exception("The calculation crashed")
        problem = Problem(
            gate="always", message="The calculation could not be completed."
        )
        return _report(checked, problem, operands, rules)

    checked |= {"G4": None, "G5": None}
    report = _report(checked, None, operands, rules)
    results = [
        NamedResult(name=s.name, **{f: getattr(s.result, f) for f in Amount.model_fields})
        for s in steps
    ]
    return report.model_copy(update={"results": results, "steps": steps})


def _first(checked: Mapping[Gate, str | None]) -> Problem:
    gate = min(gate for gate, problem in checked.items() if problem)
    return Problem(gate=gate, message=checked[gate] or "")


def _lines(tree: ast.Module) -> list[tuple[str, str, list[ast.keyword]]]:
    """Return (result name, function, arguments) for each line. G3 has checked their shape."""
    return [
        (line.targets[0].id, line.value.func.id, line.value.keywords)
        for line in tree.body
    ]


def _cell_ids(tree: ast.Module) -> list[str]:
    """Return each cell id once, in the order the program uses them."""
    ids: dict[str, None] = {}
    for _, _, arguments in _lines(tree):
        for argument in arguments:
            node = argument.value
            for operand in node.elts if isinstance(node, ast.List) else [node]:
                if (cell_id := cell_id_of(operand)) is not None:
                    ids[cell_id] = None
    return list(ids)


def _amount_of(cell: Cell) -> Amount:
    if cell.value is None:  # G2 has already refused this
        raise RuleBroken("G2", f'The cell "{cell.row_label}" has no value.')
    return Amount(
        value=cell.value,
        unit=cell.unit,
        currency=cell.currency,
        period=cell.period,
        metric=cell.metric,
        cells=(cell,),
    )


def _run(tree: ast.Module, rules: Rules) -> list[Step]:
    """Work out each line in turn."""
    known: dict[str, Amount] = {}
    steps: list[Step] = []

    def read(node: ast.expr) -> Amount | list[Amount]:
        if isinstance(node, ast.List):
            return [read(item) for item in node.elts]
        if isinstance(node, ast.Name):
            return known[node.id]
        return _amount_of(rules.cells[cell_id_of(node)])

    for name, function, arguments in _lines(tree):
        values = {argument.arg: read(argument.value) for argument in arguments}
        known[name] = call(function, rules, values)
        used = {k: tuple(v) if isinstance(v, list) else (v,) for k, v in values.items()}
        steps.append(Step(name=name, function=function, arguments=used, result=known[name]))
    return steps


def _report(
    checked: Mapping[Gate, str | None],
    stopped: Problem | None,
    operands: list[Cell] | None = None,
    rules: Rules | None = None,
) -> Calculation:
    """Describe every gate. One that is off, or was not finished, is `not_run`."""
    gates = []
    for gate, passed in _PASSED.items():
        off = [p.message for p in rules.recorded if p.gate == gate] if rules else []
        if checked.get(gate):
            state, detail = "fail", checked[gate]
        elif rules and gate in ("G4", "G5") and gate not in rules.enabled:
            state = "not_run"
            detail = " ".join(["This check was switched off.", *off])
        elif gate in checked:
            state, detail = "pass", passed
        else:
            state = "not_run"
            detail = "The run stopped before this check was finished."
        gates.append(GateResult(gate=gate, state=state, detail=detail))
    return Calculation(
        operands=operands or [],
        gates=gates,
        stopped=stopped,
        recorded=rules.recorded if rules else [],
    )
