"""Whole programs: ten correct ones, the switches for the gates, and the real filing."""

import sqlite3
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path

import pytest

from core.models import Cell
from engine.calculator import Calculation, calculate
from tests.typed_cells import (
    CAPEX,
    CASH,
    CELLS,
    CHARGE,
    CLOSING,
    CLOSING_25,
    FOUR_LINES,
    GRATUITY,
    OPENING,
    PBT,
    PBT_25,
    PRINTED,
    PRINTED_25,
    REVENUE,
    REVENUE_25,
    TOTAL_INCOME,
    run,
    stopped_by,
    typed,
    with_changes,
)  # fmt: skip

DATABASE = Path(__file__).resolve().parents[1] / "data" / "cellproof.db"

TCS = [
    typed("tcs26c:p3:t1:r20:c1", "profit_before_tax", "65487"),
    typed("tcs26c:p3:t1:r20:c2", "profit_before_tax", "65331"),
]
for number, amount in enumerate(("1388", "2128", "1010"), start=16):
    label = f"Exceptional row {number}"
    TCS += [
        typed(f"tcs26c:p3:t1:r{number}:c1", "exceptional_item", amount, row_label=label),
        typed(f"tcs26c:p3:t1:r{number}:c2", "exceptional_item", None, row_label=label),
    ]  # fmt: skip


def check_percent(outcome: Calculation, name: str, exact: Fraction, shown: str) -> None:
    """Compare with the exact fraction, and with the figure to four decimals."""
    assert outcome.ok, outcome.stopped
    result = outcome.result(name)
    assert abs(Fraction(result.value) - exact) < Fraction(1, 10**24)
    assert f"{result.value:.4f}" == shown
    assert result.unit == "percent"


def adjusted_growth(base: str, items: list[str], previous: str) -> str:
    listed = ", ".join(f'cell("{item}")' for item in items)
    return (
        f'adjusted = add_back(base=cell("{base}"), items=[{listed}])\n'
        f'answer = growth_pct(current=adjusted, previous=cell("{previous}"))'
    )


def share_of_free_cash_flow(cash: str, capex: str, revenue: str) -> str:
    return (
        f'fcf = free_cash_flow(operating_cash=cell("{cash}"), capex=cell("{capex}"))\n'
        f'answer = share_pct(part=fcf, whole=cell("{revenue}"))'
    )


def share_of_movement(part: str, closing: str, opening: str) -> str:
    return (
        f'moved = movement(closing=cell("{closing}"), opening=cell("{opening}"))\n'
        f'answer = share_pct(part=cell("{part}"), whole=moved)'
    )


@pytest.mark.parametrize(
    ("program", "cells", "exact", "shown"),
    [
        (adjusted_growth(PBT, [CHARGE], PBT_25), CELLS,
         Fraction((41284 - 37608) * 100, 37608), "9.7745"),
        (f'answer = growth_pct(current=cell("{PRINTED}"), previous=cell("{PRINTED_25}"))', CELLS,
         Fraction((41284 - 37608) * 100, 37608), "9.7745"),
        (f'answer = growth_pct(current=cell("{PBT}"), previous=cell("{PBT_25}"))', CELLS,
         Fraction((39995 - 37608) * 100, 37608), "6.3471"),
        (f'answer = share_pct(part=cell("{GRATUITY}"), whole=cell("{CHARGE}"))', CELLS,
         Fraction(1209 * 100, 1289), "93.7936"),
        (share_of_free_cash_flow(CASH, CAPEX, REVENUE), CELLS,
         Fraction((33986 - 2727) * 100, 178650), "17.4973"),
        (share_of_movement(GRATUITY, CLOSING, OPENING), CELLS,
         Fraction(1209 * 100, 4107 - 2511), "75.7519"),
        (adjusted_growth("tcs26c:p3:t1:r20:c1", [f"tcs26c:p3:t1:r{r}:c1" for r in (16, 17, 18)],
                         "tcs26c:p3:t1:r20:c2"), TCS,
         Fraction((65487 + 1388 + 2128 + 1010 - 65331) * 100, 65331), "7.1666"),
        (f'answer = margin_pct(profit=cell("{PBT}"), revenue=cell("{REVENUE}"))', CELLS,
         Fraction(39995 * 100, 178650), "22.3873"),
    ],
)  # fmt: skip
def test_correct_percentages(program: str, cells: list[Cell], exact, shown: str) -> None:  # fmt: skip
    check_percent(run(program, cells), "answer", exact, shown)


def test_change_keeps_the_original_unit() -> None:
    outcome = run(f'answer = change(current=cell("{CLOSING}"), previous=cell("{CLOSING_25}"))')  # fmt: skip
    answer = outcome.result("answer")
    assert (answer.value, answer.unit, answer.period) == (1596, "INR crore", "FY2026")


def test_total() -> None:
    items = ", ".join(f'cell("tcs26c:p3:t1:r{row}:c1")' for row in (16, 17, 18))
    answer = run(f"answer = total(items=[{items}])", TCS).result("answer")
    assert (answer.value, answer.metric) == (4526, "exceptional_item")


def test_the_four_line_program() -> None:
    outcome = run(FOUR_LINES)
    assert [r.name for r in outcome.results] == ["adjusted", "charge", "gratuity_share", "answer"]  # fmt: skip
    adjusted, charge = outcome.result("adjusted"), outcome.result("charge")
    assert (adjusted.value, adjusted.adjustments) == (41284, (CHARGE,))
    assert (charge.value, charge.unit, charge.period, charge.metric) == (
        Decimal(1289), "INR crore", "FY2026", "exceptional_item",
    )  # fmt: skip
    check_percent(outcome, "gratuity_share", Fraction(120900, 1289), "93.7936")
    check_percent(outcome, "answer", Fraction(367600, 37608), "9.7745")
    assert outcome.result("answer").adjustments == (CHARGE,)
    assert [cell.id for cell in outcome.operands] == [PBT, CHARGE, GRATUITY, PBT_25]


def test_the_surrounding_decimal_settings_do_not_matter() -> None:
    with localcontext() as context:
        context.prec = 3
        outcome = run(FOUR_LINES)
    assert outcome.result("answer").value == run(FOUR_LINES).result("answer").value


def test_a_rule_of_a_disabled_gate_is_recorded_and_does_not_stop_the_run() -> None:
    two_years = (
        f'answer = share_pct(part=cell("{REVENUE_25}"), whole=cell("{TOTAL_INCOME}"))'
    )
    twice = f'answer = add_back(base=cell("{PBT}"), items=[cell("{CHARGE}"), cell("{CHARGE}")])'
    wrong = f'answer = margin_pct(profit=cell("{PBT}"), revenue=cell("{TOTAL_INCOME}"))'
    growth = f'answer = growth_pct(current=cell("{PBT}"), previous=cell("{PBT_25}"))'
    dollars = with_changes(PBT={"unit": "USD million"})
    everything = {"G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8"}
    for gate, program, cells in (
        ("G4", growth, dollars),
        ("G5", two_years, CELLS),
        ("G6", twice, CELLS),
        ("G8", wrong, CELLS),
    ):
        assert stopped_by(run(program, cells)) == gate
        outcome = run(program, cells, enabled=everything - {gate})
        assert outcome.ok, gate
        assert outcome.result("answer").value
        assert {problem.gate for problem in outcome.recorded} == {gate}
        state = {g.gate: g for g in outcome.gates}.get(gate)
        if state:
            assert state.state == "not_run"
            assert outcome.recorded[0].message in state.detail


@pytest.mark.parametrize(
    ("program", "gate"),
    [
        ("answer = 5", "G1"),
        ('answer = value(of=cell("infy26c:p9:t1:r1:c1"))', "G2"),
        ("import os", "G3"),
    ],
)
def test_the_first_three_gates_cannot_be_switched_off(program: str, gate: str) -> None:
    assert stopped_by(run(program, enabled=set())) == gate


# The real filing --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def filing() -> tuple[list[Cell], dict[str, set[str]], dict[str, int]]:
    """Every stored cell of the filing, its note links and its PDF page."""
    db = sqlite3.connect(f"{DATABASE.as_uri()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    rows = db.execute(
        "SELECT c.*, t.pdf_page FROM cells c JOIN tables t ON t.id = c.table_id "
        "WHERE t.doc_id = 'infy26c'"
    ).fetchall()
    links: dict[str, set[str]] = {}
    for cell_id, note_id in db.execute("SELECT cell_id, note_id FROM cell_notes"):
        links.setdefault(cell_id, set()).add(note_id)
    db.close()
    cells = [
        Cell(**{k: v for k, v in dict(row).items() if k not in ("pdf_page", "bbox")})
        for row in rows
    ]  # fmt: skip
    return cells, links, {row["id"]: row["pdf_page"] for row in rows}


@pytest.fixture
def ask(filing):
    """Return `find`, which picks one real cell, and `real`, which runs a program on them."""
    cells, links, pages = filing
    found: set[str] = set()

    def find(page: int, metric: str, period: str, heading: str = "") -> str:
        matches = [
            c.id for c in cells
            if (pages[c.id], c.metric, c.period) == (page, metric, period)
            and c.col_path.startswith(heading)
        ]  # fmt: skip
        assert len(matches) == 1, (page, metric, period, heading, matches)
        found.add(matches[0])
        return matches[0]

    def real(program: str) -> Calculation:
        return calculate(program, cells, retrieved=found, links=links)

    return find, real


def test_real_cells_run_the_four_line_program(ask) -> None:
    find, real = ask
    swaps = {
        PBT: find(3, "profit_before_tax", "FY2026"),
        CHARGE: find(3, "exceptional_item", "FY2026"),
        GRATUITY: find(45, "gratuity_past_service", "FY2026", "Gratuity"),
        PBT_25: find(3, "profit_before_tax", "FY2025"),
    }
    program = FOUR_LINES
    for number, typed_id in enumerate(
        swaps
    ):  # two steps, so no real id is swapped again
        program = program.replace(typed_id, f"<{number}>")
    for number, real_id in enumerate(swaps.values()):
        program = program.replace(f"<{number}>", real_id)
    outcome = real(program)
    check_percent(outcome, "answer", Fraction(367600, 37608), "9.7745")
    check_percent(outcome, "gratuity_share", Fraction(120900, 1289), "93.7936")
    assert outcome.result("adjusted").value == 41284
    assert outcome.result("charge").value == 1289


def test_real_cells_give_free_cash_flow_as_a_share_of_revenue(ask) -> None:
    find, real = ask
    program = share_of_free_cash_flow(
        find(6, "operating_cash", "FY2026"),
        find(6, "capex", "FY2026"),
        find(3, "revenue", "FY2026"),
    )
    check_percent(real(program), "answer", Fraction(3125900, 178650), "17.4973")


def test_real_cells_give_gratuity_as_a_share_of_the_movement(ask) -> None:
    find, real = ask
    program = share_of_movement(
        find(45, "gratuity_past_service", "FY2026", "Gratuity"),
        find(45, "obligation_closing", "FY2026", "Gratuity"),
        find(45, "obligation_opening", "FY2026", "Gratuity"),
    )
    check_percent(real(program), "answer", Fraction(120900, 1596), "75.7519")


def test_real_pension_and_gratuity_columns_are_not_mixed(ask) -> None:
    find, real = ask
    program = share_of_movement(
        find(45, "gratuity_past_service", "FY2026", "Gratuity"),
        find(45, "obligation_closing", "FY2026", "Gratuity"),
        find(45, "obligation_opening", "FY2026", "Pension"),
    )
    assert stopped_by(real(program)) == "G8"
