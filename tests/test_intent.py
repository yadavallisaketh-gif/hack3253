"""The rules that read a question. No AI is involved."""

import pytest

from engine.filing import DefinedMetric, Filing
from engine.intent import read_intent
from tests.saved_client import D1, D2, D3, D4, T1, T2, tcs_filing, typed_filing
from tests.typed_cells import CELLS, typed

CHARGE = "infy26c:p3:t1:r19:c3"
GRATUITY = "infy26c:p45:t1:r10:c2"


def parts(question: str, filing: Filing) -> list[tuple[str, str, str | None]]:
    intent = read_intent(question, filing)
    assert intent.status == "ready", intent.refusal
    return [(p.operation, p.metric, p.whole) for p in intent.parts]


def test_d1_has_four_parts(filing) -> None:
    assert parts(D1, filing) == [
        ("growth", "profit_before_tax", None),
        ("lookup", "exceptional_item", None),
        ("explain", "exceptional_item", None),
        ("share", "gratuity_past_service", "exceptional_item"),
    ]
    intent = read_intent(D1, filing)
    assert (intent.year, intent.year_assumed) == ("FY2026", False)
    assert intent.adjustment == "exclude_non_recurring"
    assert intent.parts[3].cell_ids == [GRATUITY, CHARGE]


def test_d2_is_a_share_of_revenue(filing) -> None:
    assert parts(D2, filing) == [("share", "free_cash_flow", "revenue")]
    assert read_intent(D2, filing).adjustment == "none"


def test_d3_finds_the_cell_through_the_note(filing) -> None:
    assert parts(D3, filing) == [("share", "gratuity_past_service", "movement")]
    intent = read_intent(D3, filing)
    assert intent.named_item == "Impact of Labour Codes"
    assert intent.parts[0].column == "Gratuity"
    assert intent.parts[0].cell_ids[0] == GRATUITY


def test_d3_needs_the_note_link(filing) -> None:
    unlinked = filing.model_copy(update={"links": {}})
    intent = read_intent(D3, unlinked)
    assert intent.status == "refused"
    assert "same note" in intent.refusal.reason


def test_d4_standalone_is_refused(filing) -> None:
    intent = read_intent(D4, filing)
    assert (intent.status, intent.basis, intent.parts) == ("refused", "standalone", [])
    assert "consolidated" in intent.refusal.reason


def test_consolidated_is_refused_for_a_standalone_filing() -> None:
    other = typed_filing(CELLS, basis="standalone")
    intent = read_intent("What was consolidated revenue in FY2026?", other)
    assert (intent.status, intent.basis) == ("refused", "consolidated")
    assert read_intent("What was standalone revenue in FY2026?", other).status == "ready"


@pytest.mark.parametrize(
    ("question", "adjustment"),
    [(T1, "exclude_exceptional"), (T2, "exclude_non_recurring")],
)
def test_t1_and_t2(question: str, adjustment: str) -> None:
    filing = tcs_filing()
    assert parts(question, filing) == [("growth", "profit_before_tax", None)]
    assert read_intent(question, filing).adjustment == adjustment


def test_leaving_out_one_named_item() -> None:
    question = "How much did profit before tax grow in FY2026 excluding the legal claim?"
    intent = read_intent(question, tcs_filing())
    assert (intent.adjustment, intent.named_item) == ("exclude_named", "Legal claim")


@pytest.mark.parametrize("words", ["days sales outstanding", "DSO"])
def test_a_measure_the_filing_defines_points_to_its_page(filing, words: str) -> None:
    intent = read_intent(f"What was Infosys's {words} in FY2026?", filing)
    assert intent.status == "refused"
    assert "26" in intent.refusal.suggestion


def test_the_registry_decides_which_measures_are_defined() -> None:
    other = typed_filing(CELLS, defined_metrics=[DefinedMetric(metric="revenue", pdf_page=9)])
    assert "9" in read_intent("What was revenue?", other).refusal.suggestion


def test_a_missing_year_uses_the_latest_and_says_so(filing) -> None:
    intent = read_intent("What was revenue?", filing)
    assert (intent.year, intent.year_assumed) == ("FY2026", True)
    assert "FY2026" in intent.messages[0]


@pytest.mark.parametrize("year", ["FY2025", "FY25", "fiscal 2025", "2024-25", "2025"])
def test_ways_to_write_a_year(filing, year: str) -> None:
    assert read_intent(f"What was revenue in {year}?", filing).year == "FY2025"


@pytest.mark.parametrize(
    "question",
    [
        "What was revenue in FY2019?",
        "By how much did revenue grow in FY2025?",  # FY2024 is not in the filing
        "What was revenue in Q4 FY2026?",
        "What was goodwill at December 31, 2025?",
    ],
)
def test_periods_that_are_not_in_the_filing(filing, question: str) -> None:
    intent = read_intent(question, filing)
    assert (intent.status, intent.refusal.gate) == ("refused", "G5")


def test_unknown_measure_gives_choices_that_work(filing) -> None:
    intent = read_intent("How much did profit grow in FY2026?", filing)
    assert intent.status == "needs_choice"
    assert len(intent.choices) >= 3
    for choice in intent.choices:
        assert read_intent(choice.question, filing).status == "ready", choice.question


@pytest.mark.parametrize(
    "question",
    [
        "What was the adjusted profit before tax?",
        "How much did profit before tax grow excluding bad weather?",
    ],
)
def test_an_unclear_adjustment_is_never_dropped(filing, question: str) -> None:
    intent = read_intent(question, filing)
    assert intent.status == "needs_choice"
    assert read_intent(intent.choices[0].question, filing).adjustment == "exclude_named"


def test_net_profit_cannot_be_adjusted(filing) -> None:
    intent = read_intent("How much did net profit grow excluding exceptional items?", filing)
    assert (intent.status, intent.refusal.gate) == ("refused", "G6")


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("By how much did revenue change in FY2026?", ("change", "revenue", None)),
        ("By what percentage did total expenses increase?", ("growth", "total_expenses", None)),
        ("What was the net profit margin?", ("margin", "profit_for_year", "revenue")),
        ("What was free cash flow in FY2025?", ("free_cash_flow", "free_cash_flow", None)),
        ("By how much did the gratuity obligation rise?", ("movement", "movement", None)),
        ("Employee cost as a % of total expenses?", ("share", "employee_cost", "total_expenses")),
        ("What was the Labour Codes charge?", ("lookup", "exceptional_item", None)),
        ("What was profit before exceptional items and tax?",
         ("lookup", "profit_before_exceptional", None)),
    ],
)  # fmt: skip
def test_operations(filing, question: str, expected: tuple) -> None:
    assert parts(question, filing) == [expected]


@pytest.mark.parametrize(
    "question",
    [
        "How much did employee benefit expenses rise in percent?",
        "How much did employee benefit expenses increase in percentage terms?",
        "How much did employee benefit expenses fall in %?",
        "By what % did employee benefit expenses rise?",
        "What was the percentage increase in employee benefit expenses?",
        "What was the rise in employee benefit expenses, as a percentage?",
    ],
)
def test_a_move_in_percent_is_growth(filing, question: str) -> None:
    assert parts(question, filing) == [("growth", "employee_cost", None)]


@pytest.mark.parametrize(
    "question",
    [
        "How much did employee benefit expenses rise?",
        "How much did employee benefit expenses rise in rupees?",
        "By how many crore did employee benefit expenses increase?",
        "How much did employee benefit expenses fall in \u20b9 crore?",
        "How much did employee benefit expenses rise in rupees, not in percent?",
    ],
)
def test_a_move_in_rupees_stays_a_change(filing, question: str) -> None:
    assert parts(question, filing) == [("change", "employee_cost", None)]


def test_a_percentage_of_something_is_still_a_share(filing) -> None:
    question = "What percentage of the rise in the gratuity obligation came from the Labour Codes?"
    assert parts(question, filing) == [("share", "gratuity_past_service", "movement")]


def test_several_exceptional_items_are_totalled() -> None:
    question = "What were the exceptional items in FY2026?"
    assert parts(question, tcs_filing()) == [("total", "exceptional_item", None)]


def test_two_plans_without_a_name_need_a_choice(filing) -> None:
    intent = read_intent("By how much did the benefit obligation rise?", filing)
    assert [c.label for c in intent.choices] == ["Gratuity", "Pension"]


def test_the_note_link_rule_works_for_another_company() -> None:
    """The same question shape, with other names and no word from the vocabulary."""
    def plan_cell(row: int, metric: str, text: str, label: str):
        return typed(f"other26c:p45:t1:r{row}:c1", metric, text, row_label=label)

    charge = typed("other26c:p3:t1:r8:c1", "exceptional_item", "90", row_label="Harbour ruling")
    cells = [
        charge, plan_cell(2, "obligation_opening", "100", "Start"),
        plan_cell(5, "gratuity_past_service", "60", "Past service cost"),
        plan_cell(9, "obligation_closing", "200", "End"),
    ]  # fmt: skip
    links = {charge.id: {"other26c:p9:n4:s0"}, cells[2].id: {"other26c:p9:n4:s2"}}
    other = typed_filing(cells, links=links)
    question = "How much of the rise in the gratuity obligation came from the Harbour ruling?"
    assert read_intent(question, other).parts[0].cell_ids[0] == cells[2].id
