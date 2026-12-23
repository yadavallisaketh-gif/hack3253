"""Every rule of the nine functions, each with a case that breaks it."""

import inspect
from decimal import Decimal

import pytest

from engine.functions import FUNCTIONS, excludes_every_exceptional_item
from engine.gates import ALL_GATES
from tests.typed_cells import (
    CAPEX,
    CASH,
    CELLS,
    CHARGE,
    CHARGE_25,
    CLOSING,
    GRATUITY,
    LINKS,
    NET_PROFIT,
    OPENING,
    OPENING_25,
    OTHER_INCOME,
    PBT,
    PBT_25,
    PENSION_CLOSING_25,
    PENSION_OPENING,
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

ADJUSTED = f'adjusted = add_back(base=cell("{PBT}"), items=[cell("{CHARGE}")])\n'
MOVED = f'moved = movement(closing=cell("{CLOSING}"), opening=cell("{OPENING}"))\n'
FCF = f'fcf = free_cash_flow(operating_cash=cell("{CASH}"), capex=cell("{CAPEX}"))\n'
GROWTH = ADJUSTED + f'answer = growth_pct(current=adjusted, previous=cell("{PBT_25}"))'


def line(function: str, **arguments: str | list[str]) -> str:
    """Write `answer = function(...)`. A text with ":" is a cell id, any other is a name."""

    def show(value: str | list[str]) -> str:
        if isinstance(value, list):
            return f"[{', '.join(map(show, value))}]"
        return f'cell("{value}")' if ":" in value else value

    listed = ", ".join(f"{name}={show(value)}" for name, value in arguments.items())
    return f"answer = {function}({listed})"


def test_there_are_nine_functions_and_their_arguments_match() -> None:
    assert len(FUNCTIONS) == 9
    for function, arguments in FUNCTIONS.values():
        assert tuple(inspect.signature(function).parameters)[1:] == arguments


# Meaning: G8 ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "program",
    [
        # growth_pct and change
        line("growth_pct", current=TOTAL_INCOME, previous=REVENUE_25),
        line("change", current=TOTAL_INCOME, previous=REVENUE_25),
        line("growth_pct", current=CLOSING, previous=PENSION_CLOSING_25),
        # share_pct
        line("share_pct", part=REVENUE, whole=CASH),
        line("share_pct", part=TOTAL_INCOME, whole=REVENUE),
        FCF + line("share_pct", part=REVENUE, whole="fcf"),
        FCF + line("share_pct", part="fcf", whole=TOTAL_INCOME),
        line("share_pct", part=CHARGE, whole=GRATUITY),
        # margin_pct
        line("margin_pct", profit=PBT, revenue=TOTAL_INCOME),
        line("margin_pct", profit=CASH, revenue=REVENUE),
        # add_back
        line("add_back", base=REVENUE, items=[CHARGE]),
        line("add_back", base=NET_PROFIT, items=[CHARGE]),
        line("add_back", base=PBT, items=[OTHER_INCOME]),
        # free_cash_flow
        line("free_cash_flow", operating_cash=PBT, capex=CAPEX),
        line("free_cash_flow", operating_cash=CASH, capex=CHARGE),
        # movement
        line("movement", closing=OPENING, opening=CLOSING),
        line("movement", closing=REVENUE, opening=OPENING),
        line("movement", closing=CLOSING, opening=REVENUE),
        line("movement", closing=GRATUITY, opening=OPENING),
        line("movement", closing=CLOSING, opening=GRATUITY),
        line("movement", closing=CLOSING, opening=PENSION_OPENING),
        # total
        line("total", items=[REVENUE, OTHER_INCOME]),
    ],
)
def test_wrong_measures_are_stopped(program: str) -> None:
    assert stopped_by(run(program)) == "G8"


@pytest.mark.parametrize("function", ["growth_pct", "change", "share_pct", "margin_pct"])  # fmt: skip
def test_a_finished_result_cannot_be_used_again(function: str) -> None:
    first = {
        "growth_pct": line("growth_pct", current=PBT, previous=PBT_25),
        "change": line("change", current=PBT, previous=PBT_25),
        "share_pct": line("share_pct", part=REVENUE, whole=TOTAL_INCOME),
        "margin_pct": line("margin_pct", profit=PBT, revenue=REVENUE),
    }[function].replace("answer", "first")
    outcome = run(f"{first}\n{line('total', items=['first'])}")
    assert stopped_by(outcome) == "G8"
    assert function in outcome.stopped.message


def test_an_unknown_measure_is_refused() -> None:
    cells = with_changes(PBT={"metric": "unknown"})
    assert stopped_by(run(line("value", of=PBT), cells)) == "G8"


def test_messages_name_the_printed_row_and_its_year() -> None:
    outcome = run(line("margin_pct", profit=PBT, revenue=TOTAL_INCOME))
    assert outcome.stopped.message == '"total income" (FY2026) is not revenue.'


def test_a_printed_free_cash_flow_row_is_not_the_worked_out_one() -> None:
    cells = with_changes(OTHER_INCOME={"metric": "free_cash_flow"})
    program = line("share_pct", part=OTHER_INCOME, whole=REVENUE)
    assert stopped_by(run(program, cells)) == "G8"


@pytest.mark.parametrize(
    "links",
    [
        {},
        None,
        {CHARGE: LINKS[CHARGE]},
        LINKS | {GRATUITY: {"infy26c:p41:n1:s0"}},
        LINKS | {GRATUITY: {"infy26c:p41:n20:s0"}},
    ],
)
def test_gratuity_share_of_the_charge_needs_one_shared_note(links) -> None:
    program = line("share_pct", part=GRATUITY, whole=CHARGE)
    assert stopped_by(run(program, links=links)) == "G8"
    assert run(program).ok


@pytest.mark.parametrize(
    "change",
    [
        {"table_id": "infy26c:p45:t2"},
        {"col": 3},
        {"col_path": "Pension > As at > March 31, 2026"},
        {"col_path": ""},
    ],
)
def test_movement_and_its_part_stay_in_one_column_of_one_table(change: dict) -> None:
    program = line("movement", closing=CLOSING, opening=OPENING)
    assert stopped_by(run(program, with_changes(OPENING=change))) == "G8"
    share = MOVED + line("share_pct", part=GRATUITY, whole="moved")
    assert stopped_by(run(share, with_changes(GRATUITY=change))) == "G8"
    assert run(share).ok


def test_columns_without_any_heading_cannot_be_trusted_to_match() -> None:
    cells = with_changes(CLOSING={"col_path": ""}, OPENING={"col_path": ""})
    program = line("movement", closing=CLOSING, opening=OPENING)
    assert stopped_by(run(program, cells)) == "G8"


def test_two_different_exceptional_rows_are_not_one_item_growing() -> None:
    other = "infy26c:p3:t1:r21:c2"
    cells = [*CELLS, typed(other, "exceptional_item", "50", row_label="Fine")]
    program = line("growth_pct", current=CHARGE, previous=other)
    assert stopped_by(run(program, cells)) == "G8"


def test_a_total_is_compared_only_with_a_total_of_the_same_rows() -> None:
    program = (
        f'both = total(items=[cell("{OPENING}"), cell("{PENSION_OPENING}")])\n'
        + line("growth_pct", current="both", previous=OPENING_25)
    )
    assert stopped_by(run(program)) == "G8"


# Adjustments: G6 --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "program",
    [
        line("add_back", base=PBT, items=[CHARGE, CHARGE]),
        f'charge = value(of=cell("{CHARGE}"))\n'
        + line("add_back", base=PBT, items=["charge", CHARGE]),
        f'charges = total(items=[cell("{CHARGE}")])\n'
        + line("add_back", base=PBT, items=["charges", CHARGE]),
        line("total", items=[CHARGE, CHARGE]),
        ADJUSTED + line("add_back", base="adjusted", items=[CHARGE]),
        line("add_back", base=PRINTED, items=[CHARGE]),
    ],
)
def test_double_adjustments_are_stopped(program: str) -> None:
    assert stopped_by(run(program)) == "G6"


def test_the_same_item_printed_in_another_table_is_still_the_same_item() -> None:
    copy = "infy26c:p6:t1:r9:c1"
    cells = [*CELLS, typed(copy, "exceptional_item", "1289", row_label="Impact of labour codes")]  # fmt: skip
    program = line("add_back", base=PBT, items=[CHARGE, copy])
    assert stopped_by(run(program, cells)) == "G6"


def test_two_items_of_one_table_may_have_the_same_amount() -> None:
    other = "infy26c:p3:t1:r21:c1"
    cells = [*CELLS, typed(other, "exceptional_item", "1289", row_label="Fine")]
    outcome = run(line("add_back", base=PBT, items=[CHARGE, other]), cells)
    assert outcome.result("answer").value == 39995 + 1289 + 1289


@pytest.mark.parametrize(
    ("last_year", "allowed"),
    [
        ({"raw_text": "-"}, True),
        ({"raw_text": "\u2014"}, True),
        ({"raw_text": " "}, True),
        ({"raw_text": "0", "value": "0"}, True),
        ({"raw_text": "12", "value": "12"}, False),
        ({"raw_text": "(12)", "value": "-12"}, False),
        ({"raw_text": "see note"}, False),
        ({"period": "unknown"}, False),
    ],
)
def test_adjusted_growth_needs_a_previous_year_without_exceptional_items(
    last_year: dict, allowed: bool
) -> None:
    outcome = run(GROWTH, with_changes(CHARGE_25=last_year))
    assert stopped_by(outcome) == (None if allowed else "G6")


def test_adjusted_growth_is_refused_when_the_previous_year_is_not_shown() -> None:
    cells = [cell for cell in CELLS if cell.id != CHARGE_25]
    assert stopped_by(run(GROWTH, cells)) == "G6"


def test_a_row_that_is_empty_in_both_years_proves_nothing() -> None:
    row = [typed(f"infy26c:p3:t1:r21:c{col}", "exceptional_item", None) for col in (1, 2)]  # fmt: skip
    assert stopped_by(run(GROWTH, [*CELLS, *row])) == "G6"


def test_another_exceptional_item_last_year_is_noticed() -> None:
    other = typed("infy26c:p3:t1:r21:c2", "exceptional_item", "50", row_label="Fine")
    outcome = run(GROWTH, [*CELLS, other])
    assert stopped_by(outcome) == "G6"
    assert '"Fine". Both years must be adjusted' in outcome.stopped.message


def test_the_same_rule_holds_when_only_the_previous_year_is_adjusted() -> None:
    program = (
        f'before = add_back(base=cell("{PBT_25}"), items=[cell("{CHARGE_25}")])\n'
        + line("growth_pct", current=PBT, previous="before")
    )
    charge_last_year = {"value": "100", "raw_text": "100"}
    nothing_now = {"value": None, "raw_text": "-"}
    cells = with_changes(CHARGE=nothing_now, CHARGE_25=charge_last_year)
    assert run(program, cells).ok
    cells = with_changes(CHARGE_25=charge_last_year)
    assert stopped_by(run(program, cells)) == "G6"


def test_it_is_known_whether_every_exceptional_item_was_added_back() -> None:
    other = "infy26c:p3:t1:r21:c1"
    cells = [*CELLS, typed(other, "exceptional_item", "50", row_label="Fine")]

    def complete(program: str) -> bool:
        by_id = {cell.id: cell for cell in cells}
        answer = run(program, cells).result("answer")
        return excludes_every_exceptional_item(answer, by_id)

    assert complete(line("add_back", base=PBT, items=[CHARGE, other]))
    assert complete(line("value", of=PRINTED))
    assert not complete(line("add_back", base=PBT, items=[CHARGE]))
    assert not complete(line("value", of=PBT))
    assert not complete(line("value", of=CASH))


# Units G4, periods G5: every function asks for them ---------------------------------------

TWO_CELLS = [
    line("growth_pct", current=PBT, previous=PBT_25),
    line("change", current=PBT, previous=PBT_25),
    line("share_pct", part=REVENUE, whole=TOTAL_INCOME),
    line("margin_pct", profit=PBT, revenue=REVENUE),
    line("add_back", base=PBT, items=[CHARGE]),
    line("free_cash_flow", operating_cash=CASH, capex=CAPEX),
    line("movement", closing=CLOSING, opening=OPENING),
    line("total", items=[OPENING, PENSION_OPENING]),
]


def first_cell_changed(program: str, **change: str) -> list:
    return [
        c.model_copy(update=change) if program.index("infy") == program.find(c.id) else c
        for c in CELLS
    ]  # fmt: skip


@pytest.mark.parametrize("program", [*TWO_CELLS, line("value", of=PBT)])
def test_every_function_refuses_an_unknown_unit_and_an_unknown_period(program) -> None:
    unit = first_cell_changed(program, unit="unknown")
    assert stopped_by(run(program, unit)) == "G4"
    period = first_cell_changed(program, period="unknown")
    assert stopped_by(run(program, period)) == "G5"


@pytest.mark.parametrize("program", TWO_CELLS)
def test_every_function_refuses_mixed_units_and_wrong_years(program: str) -> None:
    dollars = first_cell_changed(program, unit="USD million", currency="USD")
    assert stopped_by(run(program, dollars)) == "G4"
    year = first_cell_changed(program, period="FY2020")
    assert stopped_by(run(program, year)) == "G5"


# Impossible arithmetic: always stopped ----------------------------------------------------


@pytest.mark.parametrize("enabled", [ALL_GATES, set()])
@pytest.mark.parametrize("text", ["0", "-5"])
@pytest.mark.parametrize("function", ["growth_pct", "change"])
def test_previous_must_be_above_zero(function: str, text: str, enabled) -> None:
    cells = with_changes(PBT_25={"value": text, "raw_text": text})
    program = line(function, current=PBT, previous=PBT_25)
    assert stopped_by(run(program, cells, enabled=enabled)) == "always"


@pytest.mark.parametrize("enabled", [ALL_GATES, set()])
@pytest.mark.parametrize("text", ["0", "2727"])
def test_capex_must_be_negative(text: str, enabled) -> None:
    cells = with_changes(CAPEX={"value": text, "raw_text": text})
    program = line("free_cash_flow", operating_cash=CASH, capex=CAPEX)
    assert stopped_by(run(program, cells, enabled=enabled)) == "always"


def test_a_percentage_needs_a_whole_above_zero() -> None:
    cells = with_changes(REVENUE={"value": "0", "raw_text": "0"})
    assert stopped_by(run(line("margin_pct", profit=PBT, revenue=REVENUE), cells)) == "always"  # fmt: skip
    cells = with_changes(CLOSING={"value": "2000", "raw_text": "2000"})
    share = MOVED + line("share_pct", part=GRATUITY, whole="moved")
    assert stopped_by(run(share, cells)) == "always"


def test_what_a_result_carries() -> None:
    outcome = run(ADJUSTED + FCF + MOVED + line("margin_pct", profit="adjusted", revenue=REVENUE))  # fmt: skip
    adjusted, fcf, moved, margin = outcome.results
    assert (adjusted.value, adjusted.metric) == (Decimal(41284), "profit_before_tax")
    assert adjusted.adjustments == margin.adjustments == (CHARGE,)
    assert (fcf.value, fcf.metric, fcf.unit) == (31259, "free_cash_flow", "INR crore")
    assert (moved.value, moved.metric, moved.period) == (1596, "movement", "FY2026")
    assert margin.unit == "percent"


def test_printed_rows_need_no_adjustment() -> None:
    program = line("growth_pct", current=PRINTED, previous=PRINTED_25)
    assert run(program).result("answer").adjustments == ()
