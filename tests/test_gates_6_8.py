"""Gates G6 to G8: notes and adjustments, the second read, and the same meaning."""

import pytest

from engine.calculator import calculate
from engine.intent import read_intent
from engine.meaning_gates import Review, preflight, review
from engine.planner import plan
from engine.rule_program import answer_by_rule, write_program
from tests.conftest import HAS_INGEST_TOOLS
from tests.invented import (
    FIRE,
    FLOOD,
    MOVE,
    PROFIT,
    REVENUE,
    cell,
    edited,
    more,
    note,
    rows,
    three_items,
)  # fmt: skip
from tests.saved_client import D1, D3, SAVED, SavedClient

GROWTH = "By how much did profit before tax grow in FY2026"
ALL = f"{GROWTH} excluding exceptional items?"
REVENUE_GROWTH = "By how much did revenue grow in FY2026?"
REVENUE_LOOKUP = "What was revenue in FY2026?"


def grew(row: str) -> str:
    return f'answer = growth_pct(current=cell("{row}:c1"), previous=cell("{row}:c2"))'


def adjusted(*items: str) -> str:
    listed = ", ".join(f'cell("{item}:c1")' for item in items)
    return (
        f'left = add_back(base=cell("{PROFIT}:c1"), items=[{listed}])\n'
        f'answer = growth_pct(current=left, previous=cell("{PROFIT}:c2"))'
    )


def check(question: str, filing, program: str) -> Review:
    intent = preflight(read_intent(question, filing), filing)
    assert intent.status == "ready", intent.refusal
    ids = {c.id for c in filing.cells}
    outcome = calculate(program, filing.cells, ids, links=filing.links)
    assert outcome.ok, outcome.stopped
    return review(intent, outcome, filing)


def states(checked: Review) -> dict[str, str]:
    return {g.gate: g.state for g in checked.gates}


def failed(checked: Review) -> str | None:
    return checked.problem.gate if checked.problem else None


# G6 --------------------------------------------------------------------------------------------


def test_leaving_out_every_item_passes() -> None:
    checked = check(ALL, three_items(), adjusted(FLOOD, FIRE, MOVE))
    assert states(checked) == {"G6": "pass", "G7": "pass", "G8": "pass"}


def test_three_items_with_one_left_in_is_refused() -> None:
    checked = check(ALL, three_items(), adjusted(FLOOD, FIRE))
    assert (failed(checked), checked.final) == ("G6", False)
    assert "Office relocation" in checked.problem.message


def test_an_item_left_in_is_retried_once_and_then_refused() -> None:
    client = SavedClient(adjusted(FLOOD, FIRE), adjusted(FLOOD))
    outcome = plan(ALL, three_items(), client, runs_folder=None)
    assert (outcome.status, outcome.refusal.gate, len(client.prompts)) == ("refused", "G6", 2)
    client = SavedClient(adjusted(FLOOD, FIRE), adjusted(FLOOD, FIRE, MOVE))
    assert plan(ALL, three_items(), client, runs_folder=None).status == "calculated"


def test_an_item_the_question_did_not_name_may_not_be_left_out() -> None:
    question = f"{GROWTH} excluding Factory fire?"
    assert failed(check(question, three_items(), adjusted(FIRE))) is None
    assert failed(check(question, three_items(), adjusted(FIRE, FLOOD))) == "G6"


def test_plain_growth_warns_and_names_the_item() -> None:
    checked = check(f"{GROWTH}?", three_items(), grew(PROFIT))
    assert (states(checked)["G6"], failed(checked)) == ("warn", None)
    assert "Flood repairs" in checked.warnings[0]


def test_an_item_in_the_earlier_year_warns_too() -> None:
    filing = three_items()
    for row in (FLOOD, FIRE, MOVE):
        filing = edited(filing, f"{row}:c1", value=None, raw_text="-")
    filing = edited(filing, f"{FIRE}:c2", value=9, raw_text="9")
    checked = check(f"{GROWTH}?", filing, grew(PROFIT))
    assert "FY2025" in checked.warnings[0]
    assert "Factory fire" in checked.warnings[0]


def test_profit_from_the_cash_flow_page_warns_too(filing) -> None:
    program = (
        'answer = growth_pct(current=cell("infy26c:p6:t1:r3:c3"), '
        'previous=cell("infy26c:p6:t1:r3:c4"))'
    )
    checked = check("How much did net profit grow in FY2026?", filing, program)
    assert "Impact of Labour Codes" in checked.warnings[0]


def with_marker(filing, *notes):
    return filing.model_copy(update={
        "markers": {f"{REVENUE}:c1": {"*"}}, "notes": [*filing.notes, *notes],
        "links": filing.links | {f"{REVENUE}:c1": {n.id for n in notes}},
    })  # fmt: skip


def test_a_footnote_with_its_text_is_cited() -> None:
    star = note(7, "* Net of discounts.", label="*")
    checked = check(REVENUE_LOOKUP, with_marker(three_items(), star),
                    f'answer = value(of=cell("{REVENUE}:c1"))')  # fmt: skip
    assert (states(checked)["G6"], checked.note_ids) == ("pass", [star.id])


def test_a_footnote_without_its_text_is_refused_at_once() -> None:
    client = SavedClient(f'answer = value(of=cell("{REVENUE}:c1"))')
    outcome = plan(REVENUE_LOOKUP, with_marker(three_items()), client, runs_folder=None)
    assert (outcome.status, outcome.refusal.gate, len(client.prompts)) == ("refused", "G6", 1)


def test_an_ordinary_note_number_never_warns() -> None:
    filing = three_items()
    plain = note(8, "Revenue is recognised when services are delivered.")
    filing = filing.model_copy(update={
        "notes": [*filing.notes, plain], "links": filing.links | {f"{REVENUE}:c1": {plain.id}},
        "note_labels": {f"{REVENUE}:c1": {"2.8"}},
    })  # fmt: skip
    checked = check(REVENUE_GROWTH, filing, grew(REVENUE))
    assert (states(checked)["G6"], checked.warnings) == ("pass", [])


@pytest.mark.parametrize(
    ("described", "labels"),
    [
        ((1,), ["Leave out only Flood repairs", "Leave out every exceptional item", "Leave nothing out"]),
        ((), ["Leave out every exceptional item", "Leave nothing out"]),
        ((1, 3), ["Leave out every exceptional item", "Leave nothing out"]),
    ],
)  # fmt: skip
def test_non_recurring_when_only_some_items_are_described_so(described, labels) -> None:
    client = SavedClient()
    question = f"{GROWTH} excluding non-recurring items?"
    outcome = plan(question, three_items(described), client, runs_folder=None)
    assert (outcome.status, client.prompts) == ("needs_choice", [])
    assert [choice.label for choice in outcome.intent.choices] == labels


def test_non_recurring_when_every_item_is_described_so() -> None:
    filing = three_items((1, 2, 3))
    question = f"{GROWTH} excluding non-recurring items?"
    assert failed(check(question, filing, adjusted(FLOOD, FIRE, MOVE))) is None


def test_items_that_share_a_note_must_each_be_named_in_it() -> None:
    filing = three_items()
    shared = note(1, "The flood repairs are of a non-recurring nature.", ("non-recurring",))
    links = {f"{row}:c{c}": {shared.id} for row in (FLOOD, FIRE, MOVE) for c in (1, 2)}
    filing = filing.model_copy(update={"notes": [shared], "links": links, "amounts": []})
    intent = preflight(read_intent(f"{GROWTH} excluding one-off items?", filing), filing)
    assert intent.choices[0].label == "Leave out only Flood repairs"


def test_each_choice_is_answered_with_its_own_reading() -> None:
    filing = three_items()
    intent = preflight(read_intent(f"{GROWTH} excluding non-recurring items?", filing), filing)
    values = []
    for choice in intent.choices:
        _, outcome, checked = answer_by_rule(choice.question, filing)
        values.append(str(outcome.result("answer").value))
        assert checked.problem is None
    assert values == ["0", "10", "-12.5"]  # 800, 880 and 700, each against 800


def test_a_row_called_one_time_can_be_named() -> None:
    filing = three_items(())
    for column in (1, 2):
        filing = edited(filing, f"{FIRE}:c{column}", row_label="One-time wage cost")
    intent = preflight(read_intent(f"{GROWTH} excluding One-time wage cost?", filing), filing)
    assert (intent.status, intent.named_item) == ("ready", "One-time wage cost")


def test_a_restated_prior_year_warns() -> None:
    path = "Year ended March 31, > 2025 (Restated)"
    filing = edited(three_items(), f"{REVENUE}:c2", col_path=path)
    assert "restated" in check(REVENUE_GROWTH, filing, grew(REVENUE)).warnings[0]


@pytest.mark.parametrize(
    ("text", "cue"),
    [
        ("The figures for revenue are not comparable with the year before.", "not comparable"),
        ("There was a change in accounting policy for revenue.", "change in accounting policy"),
    ],
)
def test_years_that_do_not_compare(text: str, cue: str) -> None:
    filing = three_items()
    filing = filing.model_copy(update={"notes": [*filing.notes, note(9, text, (cue,))]})
    checked = check(REVENUE_GROWTH, filing, grew(REVENUE))
    assert (failed(checked), checked.final) == ("G6", True)
    lookup = check(REVENUE_LOOKUP, filing, f'answer = value(of=cell("{REVENUE}:c1"))')
    assert failed(lookup) is None


def test_a_policy_note_about_something_else_changes_nothing() -> None:
    filing = three_items()
    cue = ("change in accounting policy",)
    for text in ("There was a change in accounting policy for goodwill.",
                 "There was no change in accounting policy for revenue."):  # fmt: skip
        other = filing.model_copy(update={"notes": [*filing.notes, note(9, text, cue)]})
        assert failed(check(REVENUE_GROWTH, other, grew(REVENUE))) is None


def test_two_printed_figures_and_the_main_statement_wins() -> None:
    row = "demo26c:p7:t1:r2"
    filing = more(three_items(), *rows(row, "revenue", "5001", "4000"))
    program = 'answer = value(of=cell("{}:c1"))'
    checked = check(REVENUE_LOOKUP, filing, program.format(REVENUE))
    assert failed(checked) is None
    assert "5000" in checked.warnings[0]
    assert "5001" in checked.warnings[0]
    assert failed(check(REVENUE_LOOKUP, filing, program.format(row))) == "G6"
    same = more(three_items(), *rows(row, "revenue", "5000", "4000"))
    assert check(REVENUE_LOOKUP, same, program.format(REVENUE)).warnings == []


def test_a_table_and_a_note_that_disagree_are_refused() -> None:
    filing = three_items()
    wrong = filing.amounts[0].model_copy(update={"value": 101, "raw_text": "\u20b9101 crore"})
    filing = filing.model_copy(update={"amounts": [wrong, *filing.amounts[1:]]})
    checked = check(ALL, filing, adjusted(FLOOD, FIRE, MOVE))
    assert (failed(checked), checked.final) == ("G6", True)
    assert "101" in checked.problem.message


def test_a_note_may_give_an_amount_in_parts() -> None:
    filing = three_items()
    halves = [
        filing.amounts[0].model_copy(update={"id": f"a{n}", "value": n}) for n in (40, 60)
    ]
    filing = filing.model_copy(update={"amounts": [*halves, *filing.amounts[1:]]})
    assert failed(check(ALL, filing, adjusted(FLOOD, FIRE, MOVE))) is None


# G7 --------------------------------------------------------------------------------------------


def test_cells_that_passed_the_second_read(filing) -> None:
    checked = check("What was revenue in FY2026?", filing, SAVED["revenue"])
    assert states(checked)["G7"] == "pass"


@pytest.mark.parametrize("flag", ["value_ok", "row_ok", "col_ok"])
@pytest.mark.parametrize("state", [False, None])
def test_any_failed_or_missing_check_is_refused_without_a_retry(flag: str, state) -> None:
    filing = edited(three_items(), f"{REVENUE}:c1", **{flag: state})
    client = SavedClient(f'answer = value(of=cell("{REVENUE}:c1"))')
    outcome = plan(REVENUE_LOOKUP, filing, client, runs_folder=None)
    assert (outcome.status, outcome.refusal.gate, len(client.prompts)) == ("refused", "G7", 1)


@pytest.mark.skipif(not HAS_INGEST_TOOLS, reason="Needs requirements-ingest.txt.")
def test_a_value_shifted_to_the_next_row_is_stopped(small_pdf) -> None:
    """The real second read marks the shifted value, and G7 then refuses it."""
    from ingest.cli import build_page
    from ingest.second_read import second_read
    from ingest.store import RegistryEntry
    from tests.saved_client import typed_filing

    entry = RegistryEntry(id="small", company="Example", title="", basis="consolidated",
                          currency="INR", printed_offset=0, demo_pages=[1], source_url="")  # fmt: skip
    table = build_page(small_pdf.page, small_pdf.words, entry)[0][0]
    tax = next(c for c in table.cells if c.metric == "current_tax" and c.period == "FY2026")
    below = next(c for c in table.cells if c.row > tax.row and c.period == "FY2026" and c.value)
    shifted = tax.model_copy(update={"value": below.value, "raw_text": below.raw_text, "bbox": below.bbox})
    question, program = "What was current tax in FY2026?", f'answer = value(of=cell("{tax.id}"))'
    for one, gate in ((tax, None), (shifted, "G7")):
        read = second_read([one], small_pdf.words, table.layout)
        assert failed(check(question, typed_filing(read, company="Example"), program)) == gate


# G8 --------------------------------------------------------------------------------------------


def test_the_right_measure_passes() -> None:
    assert states(check(REVENUE_GROWTH, three_items(), grew(REVENUE)))["G8"] == "pass"


def test_total_income_used_as_revenue_is_stopped() -> None:
    checked = check(REVENUE_GROWTH, three_items(), grew("demo26c:p3:t1:r5"))
    assert failed(checked) == "G8"
    assert "total income" in checked.problem.message


@pytest.mark.parametrize(
    ("question", "program"),
    [
        (REVENUE_LOOKUP, grew(REVENUE)),  # growth instead of the figure
        ("What was revenue in FY2025?", f'answer = value(of=cell("{REVENUE}:c1"))'),  # other year
        (f"{GROWTH}?", adjusted(FLOOD, FIRE, MOVE)),  # an adjustment nobody asked for
        ("How much did revenue change in FY2026?", grew(REVENUE)),  # percent instead of rupees
        (f"{GROWTH} excluding exceptional items? What was revenue?", adjusted(FLOOD, FIRE, MOVE)),
        ("What was the Factory fire cost?", f'answer = value(of=cell("{FLOOD}:c1"))'),
    ],
)
def test_other_meanings_are_stopped(question: str, program: str) -> None:
    assert failed(check(question, three_items(), program)) == "G8"


def test_an_unknown_measure_fails() -> None:
    filing = three_items()
    intent = read_intent(REVENUE_LOOKUP, filing)
    intent.parts[0].metric = "unknown"
    program = f'answer = value(of=cell("{REVENUE}:c1"))'
    outcome = calculate(program, filing.cells, {c.id for c in filing.cells})
    assert failed(review(intent, outcome, filing)) == "G8"


def test_another_basis_fails() -> None:
    filing = three_items()
    intent = read_intent(REVENUE_LOOKUP, filing).model_copy(update={"basis": "standalone"})
    program = f'answer = value(of=cell("{REVENUE}:c1"))'
    outcome = calculate(program, filing.cells, {c.id for c in filing.cells})
    assert failed(review(intent, outcome, filing)) == "G8"


def test_the_gratuity_amount_is_not_its_share(filing) -> None:
    """A real model gave the amount when the main demo asks for a share."""
    checked = check(D1, filing, SAVED["live_main_demo"])
    assert failed(checked) == "G8"
    assert "share" in checked.problem.message


def test_the_whole_charge_as_a_share_of_the_gratuity_rise(filing) -> None:
    """A real model wrote this on 23 December: the charge in place of its gratuity part."""
    wrong = SAVED["gratuity_rise"].replace(
        'part=cell("infy26c:p45:t1:r10:c2")', 'part=cell("infy26c:p3:t1:r19:c3")'
    )
    assert wrong != SAVED["gratuity_rise"]
    client = SavedClient(wrong, wrong)
    outcome = plan(D3, filing, client, runs_folder=None)
    assert (outcome.status, outcome.refusal.gate) == ("refused", "G8")
    assert outcome.first.failed_gate == "G8"
    assert "share: gratuity_past_service of movement" in client.prompts[1].split("refused by")[1]


@pytest.mark.parametrize(
    "question",
    [
        "What was revenue from North America in FY2026?",
        "What was the revenue of the retail segment?",
        "How much did retail revenue grow in FY2026?",
        "What was revenue in the financial services segment?",
        "What was US revenue in FY2026?",
        "What was revenue in US dollars?",
        "What was net profit per share?",
        "How much did revenue grow in constant currency?",
        "What was revenue guidance for FY2026?",
        "What share of revenue from Europe was free cash flow?",
        "How much did the Labour Codes affect profit before tax?",
        "What was revenue before discounts?",
        "What was revenue less total expenses?",
        "How much bigger was revenue than total expenses?",
        "How much did profit before tax grow excluding the Labour Codes and other income?",
    ],
)
def test_a_limit_that_no_row_shows_is_refused_without_the_model(filing, question: str) -> None:
    client = SavedClient()
    outcome = plan(question, filing, client, runs_folder=None)
    assert (outcome.status, outcome.refusal.gate, client.prompts) == ("refused", "G8", [])


@pytest.mark.parametrize(
    "question",
    [
        "How much revenue did Infosys earn in FY2026?",
        "What was revenue from operations in FY2026 compared to last year?",
        "Show me the total income for the year ended March 31, 2026",
        "How much free cash flow did Infosys generate in FY2026?",
        "What percentage of total income came from other income?",
        "What was the pension obligation at the end of FY2026?",
        "What was the cost of the Labour Codes in FY2026?",
        "What were revenue and total expenses in FY2026?",
        "Excluding the Labour Codes charge, how much did profit before tax grow?",
        "What was operating cash flow after capital expenditure?",
        "Tell me the reported profit before tax growth for FY2026.",
    ],
)
def test_plain_wording_is_not_mistaken_for_a_limit(filing, question: str) -> None:
    intent = preflight(read_intent(question, filing), filing)
    assert intent.status == "ready", intent.refusal


def test_a_crash_in_a_gate_counts_as_failed(monkeypatch) -> None:
    monkeypatch.setattr("engine.meaning_gates.check_notes", lambda *_: 1 / 0)
    checked = check(REVENUE_GROWTH, three_items(), grew(REVENUE))
    assert (failed(checked), states(checked)["G6"]) == ("G6", "fail")


def test_the_rules_write_the_adjusted_program() -> None:
    filing = three_items()
    assert write_program(read_intent(ALL, filing), filing).count("add_back") == 1
    assert cell("demo26c:p3:t1:r1:c1", "revenue", "1").all_ok
