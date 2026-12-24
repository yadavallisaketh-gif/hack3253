"""Planted faults: each kind is made, and each is really a change."""

import pytest

from eval import faults
from eval.faults import KINDS, caught_by, correct_programs, make_faults, run_faults
from tests.eval_data import FILING, GROWTH, GROWTH_PROGRAM, P3


@pytest.fixture(scope="module")
def made(filing) -> list:
    return [f for pair in correct_programs(filing) for f in make_faults(*pair, filing)]


def by_kind(kind: str) -> list:
    return [f for f in make_faults(GROWTH, GROWTH_PROGRAM, FILING) if f.kind == kind]


def test_every_kind_is_made(made) -> None:
    assert {fault.kind for fault in made} == set(KINDS)


def test_every_fault_changes_the_program_or_one_number(made, filing) -> None:
    programs = {program for _, program in correct_programs(filing)}
    for fault in made:
        assert (fault.program not in programs) != (fault.changed_cell is not None), fault.what


def test_correct_programs_pass_before_they_are_broken(filing) -> None:
    assert len(correct_programs(filing)) >= 3


def test_one_off_ignored_uses_the_reported_profit() -> None:
    (fault,) = by_kind("one-off ignored")
    assert fault.program == (
        f'answer = growth_pct(current=cell("{P3}:r20:c1"), previous=cell("{P3}:r20:c2"))'
    )
    assert caught_by(fault, FILING) == "G6"


def test_an_item_counted_twice_is_caught() -> None:
    (fault,) = by_kind("item counted twice")
    assert fault.program.count(f"{P3}:r16:c1") == 2
    assert caught_by(fault, FILING) == "G6"


def test_a_shifted_cell_holds_the_number_below() -> None:
    fault = by_kind("shifted cell")[0]
    assert fault.changed_cell.value != next(
        c.value for c in FILING.cells if c.id == fault.changed_cell.id
    )
    assert fault.changed_cell.value_ok is False


def test_a_fault_that_no_gate_sees_is_reported(monkeypatch) -> None:
    """The report must be able to show a miss, so a correct program is passed off as a fault."""
    harmless = by_kind("wrong year")[0].model_copy(update={"program": GROWTH_PROGRAM})
    monkeypatch.setattr(faults, "correct_programs", lambda filing: [(GROWTH, GROWTH_PROGRAM)])
    monkeypatch.setattr(faults, "make_faults", lambda *args: [harmless])
    report = run_faults(FILING)
    assert (report.caught, report.total) == (0, 1)
    assert any("NOT caught" in line for line in faults.describe(report))
    assert "faults we chose" in next(iter(faults.describe(report)))
