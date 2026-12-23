"""Gates G1 to G5: each one passes a good program and stops a bad one."""

import ast
from pathlib import Path

import pytest

from engine import calculator
from engine.gates import MAX_CHARACTERS, MAX_DEPTH, MAX_NODES
from tests.typed_cells import (
    CELLS,
    CHARGE,
    CHARGE_25,
    FOUR_LINES,
    PBT,
    PBT_25,
    PRINTED,
    REVENUE,
    REVENUE_25,
    TOTAL_INCOME,
    run,
    stopped_by,
    with_changes,
)  # fmt: skip

X = f'cell("{PBT}")'
GOOD = f"answer = value(of={X})"


def states(outcome) -> dict[str, str]:
    return {gate.gate: gate.state for gate in outcome.gates}


def test_a_good_program_passes_all_five_gates() -> None:
    outcome = run(FOUR_LINES)
    assert outcome.ok
    assert states(outcome) == dict.fromkeys(["G1", "G2", "G3", "G4", "G5"], "pass")
    assert all(gate.detail.endswith(".") for gate in outcome.gates)


@pytest.mark.parametrize(
    "program",
    [
        "answer = 5",
        "answer = 9.77",
        "answer = 2j",
        f"answer = growth_pct(current={X}, previous=37608)",
        "answer = cell(x)/cell(x)",
        f"answer = {X} - {X}",
        f"answer = value(of=-{X})",
        "answer = -5",
        f"answer = {X} > {X}",
        f"answer = {X} and {X}",
        f"answer = not {X}",
        f"{GOOD}\nanswer += {X}",
    ],
)
def test_g1_stops_typed_numbers_and_operators(program: str) -> None:
    outcome = run(program)
    assert stopped_by(outcome) == "G1"
    assert states(outcome)["G1"] == "fail"


def test_g2_stops_cells_that_cannot_be_used() -> None:
    unknown = run('answer = value(of=cell("infy26c:p3:t1:r99:c1"))')
    blank = run(f'answer = value(of=cell("{CHARGE_25}"))')
    elsewhere = run(GOOD, retrieved={CHARGE})
    for outcome, words in (
        (unknown, "There is no cell"),
        (blank, "has no value in the filing"),
        (elsewhere, "was not found for this question"),
    ):
        assert stopped_by(outcome) == "G2"
        assert words in outcome.stopped.message
        assert states(outcome)["G4"] == "not_run"


def test_g2_looks_inside_lists() -> None:
    program = f'answer = add_back(base={X}, items=[cell("{CHARGE_25}")])'
    assert stopped_by(run(program)) == "G2"


@pytest.mark.parametrize(
    "program",
    [
        "import os",
        "from os import path",
        'answer = eval("x")',
        'answer = open("x")',
        'answer = __import__("os")',
        f"answer = {X}.__class__",
        f"answer = value(of={X}.value)",
        f"answer = value.__class__(of={X})",
        "answer = lambda: x",
        f"for x in [{X}]:\n    answer = value(of=x)",
        f"while answer:\n    answer = value(of={X})",
        f"if answer:\n    answer = value(of={X})",
        f"answer = value(of={X}) if x else value(of={X})",
        f"answer = total(items=[x for x in [{X}]])",
        f"answer = total(items=[*[{X}]])",
        f"answer = value(**{{'of': {X}}})",
        f"answer = value(*[{X}])",
        'answer = value(of=f"{x}")',
        'answer = value(of=cell(f"{x}"))',
        "answer = value(of=x[y])",
        "answer = True",
        "answer = value(of=None)",
        "answer = value(of=False)",
        'answer = "41284"',
        'answer = value(of="41284")',
        "answer = value(of=cell(b'x'))",
        "answer = value(of=cell(x))",
        f'answer = value(of=cell("{PBT}", "{PBT}"))',
        f'answer = value(of=cell(id="{PBT}"))',
        "answer = value(of=cell())",
        # the shape of a line
        f"answer = {X}",
        f"{X}",
        f"answer: x = value(of={X})",
        f"first = answer = value(of={X})",
        f"answer, first = value(of={X})",
        f"(answer := value(of={X}))",
        f"def answer():\n    return {X}",
        # names
        f"result = value(of={X})",
        "\n".join(f"{n} = value(of={X})" for n in ("a", "b", "c", "d", "answer")),
        f"{GOOD}\n{GOOD}",
        f"total = value(of={X})\n{GOOD}",
        f"cell = value(of={X})\n{GOOD}",
        f"__class__ = value(of={X})\n{GOOD}",
        "answer = total(items=[later])\n" + GOOD.replace("answer", "later"),
        "answer = total(items=[answer])",
        f"first = value(of={X})\nanswer = value(of=first)",
        # arguments
        f"answer = value({X})",
        "answer = value()",
        f"answer = value(cell={X})",
        f"answer = value(of={X}, of={X})",
        f"answer = growth_pct(current={X})",
        f"answer = value(of=[{X}])",
        f"answer = total(items={X})",
        "answer = total(items=[])",
        f"answer = total(items=[[{X}]])",
        # one call for each line
        f"answer = growth_pct(current=add_back(base={X}, items=[{X}]), previous={X})",
        # not a program
        "",
        "   ",
        "answer = value(of=",
        "answer = \x00",
        " " + GOOD,
        "(" * 1000,
        GOOD + "  # growth was 9.77",
        None,
    ],
)
def test_g3_stops_everything_that_is_not_allowed(program: str) -> None:
    outcome = run(program)
    assert stopped_by(outcome) == "G3"
    assert states(outcome)["G3"] == "fail"
    assert "stopped working" not in outcome.stopped.message, "The check itself crashed."


def test_a_nested_call_is_told_what_to_do() -> None:
    nested = f"answer = growth_pct(current=value(of={X}), previous={X})"
    assert "own line" in run(nested).stopped.message


@pytest.mark.parametrize(
    ("operand", "words"),
    [
        ("open(x)", "cannot sit inside another"),
        ("cell()", "exactly one id"),
        ('"41284"', "Only cell"),
    ],
)
def test_a_wrong_argument_gets_a_fitting_reason(operand: str, words: str) -> None:
    assert words in run(f"answer = value(of={operand})").stopped.message


def test_length_is_checked_before_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    assert run(GOOD.ljust(MAX_CHARACTERS)).ok

    def never(_: str) -> None:
        raise AssertionError("The program was parsed")

    monkeypatch.setattr(ast, "parse", never)
    outcome = run(GOOD.ljust(MAX_CHARACTERS + 1))
    assert stopped_by(outcome) == "G3"
    assert "longer than" in outcome.stopped.message


def test_too_many_parts_is_stopped() -> None:
    items = ", ".join(["x"] * MAX_NODES)
    outcome = run(f"x = value(of={X})\nanswer = total(items=[{items}])")
    assert stopped_by(outcome) == "G3"
    assert "too big" in outcome.stopped.message


def test_the_main_program_is_exactly_as_deep_as_allowed() -> None:
    def depth(node: ast.AST) -> int:
        return 1 + max(map(depth, ast.iter_child_nodes(node)), default=0)

    assert depth(ast.parse(FOUR_LINES)) == MAX_DEPTH
    deeper = run(f"answer = total(items=[[{X}]])")
    assert "nested too deeply" in deeper.stopped.message


@pytest.mark.parametrize("error", [RecursionError, MemoryError, ValueError, SyntaxError])  # fmt: skip
def test_every_parse_error_becomes_g3(monkeypatch, error: type[Exception]) -> None:
    def broken(_: str) -> None:
        raise error("no")

    monkeypatch.setattr(ast, "parse", broken)
    outcome = run(GOOD)
    assert stopped_by(outcome) == "G3"
    assert states(outcome)["G1"] == "not_run"


@pytest.mark.parametrize(
    ("program", "change"),
    [
        (f'answer = growth_pct(current={X}, previous=cell("{PBT_25}"))', {"unit": "USD million"}),
        (f'answer = growth_pct(current={X}, previous=cell("{PBT_25}"))', {"currency": "USD"}),
        (GOOD, {"unit": "unknown"}),
        (GOOD, {"currency": "unknown"}),
    ],
)  # fmt: skip
def test_g4_stops_units_that_do_not_agree(program: str, change: dict) -> None:
    outcome = run(program, with_changes(PBT=change))
    assert stopped_by(outcome) == "G4"
    assert states(outcome) == {"G1": "pass", "G2": "pass", "G3": "pass", "G4": "fail", "G5": "not_run"}  # fmt: skip


def test_a_count_of_shares_needs_no_currency() -> None:
    cells = with_changes(PBT={"unit": "shares", "currency": "unknown"})
    assert run(GOOD, cells).ok


@pytest.mark.parametrize(
    ("current", "previous", "words"),
    [
        (REVENUE_25, REVENUE, "wrong way round"),
        (REVENUE, PRINTED, "not one year apart"),
        (REVENUE, "two years apart", "not one year apart"),
        (REVENUE, "unknown", "is not known"),
    ],
)
def test_g5_stops_years_that_do_not_fit(current: str, previous: str, words: str) -> None:  # fmt: skip
    cells = CELLS
    if ":" not in previous:
        period = "unknown" if previous == "unknown" else "FY2024"
        cells, previous = with_changes(REVENUE_25={"period": period}), REVENUE_25
    program = (
        f'answer = growth_pct(current=cell("{current}"), previous=cell("{previous}"))'
    )
    outcome = run(program, cells)
    assert stopped_by(outcome) == "G5"
    assert words in outcome.stopped.message


def test_g5_stops_a_ratio_across_two_years() -> None:
    program = (
        f'answer = share_pct(part=cell("{REVENUE_25}"), whole=cell("{TOTAL_INCOME}"))'
    )
    assert stopped_by(run(program)) == "G5"


@pytest.mark.parametrize(
    ("check", "gate"),
    [
        ("engine.calculator.typed_number_problem", "G1"),
        ("engine.calculator.cells_problem", "G2"),
        ("engine.calculator.program_problem", "G3"),
        ("engine.functions.units_problem", "G4"),
        ("engine.functions.one_period_problem", "G5"),
    ],
)
def test_a_gate_that_crashes_counts_as_failed(monkeypatch, check: str, gate: str) -> None:  # fmt: skip
    def crash(*_: object) -> None:
        raise ZeroDivisionError

    monkeypatch.setattr(check, crash)
    outcome = run(GOOD)
    assert stopped_by(outcome) == gate
    assert states(outcome)[gate] == "fail"


def test_a_crash_outside_the_gates_shows_no_result(monkeypatch) -> None:
    def crash(*_: object) -> None:
        raise ZeroDivisionError

    monkeypatch.setattr(calculator, "call", crash)
    assert stopped_by(run(GOOD)) == "always"


def test_the_engine_never_runs_text_as_code() -> None:
    """Clarification 2: read our own files instead of patching `compile`."""
    files = sorted((Path(__file__).parents[1] / "engine").rglob("*.py"))
    assert len(files) >= 4
    for file in files:
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {"eval", "exec", "compile"}, file.name
