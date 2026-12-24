"""Ordinary expense rows, trade payables and tax expense: names, shares and what stays refused.

Added after the final test. No test here contacts a model.
"""

import shutil
import sqlite3
from decimal import Decimal

import pytest

from core.vocabulary import EXPENSES, VOCABULARY, cell_metric, label_metric, metrics_in
from engine.answer import answer_question
from engine.filing import load_filing
from engine.functions import SHARE_PAIRS
from engine.intent import read_intent
from engine.meaning_gates import preflight
from scripts import update_metrics
from tests.invented import P3, rows
from tests.saved_client import SavedClient, typed_filing

NEW = EXPENSES - {"employee_cost", "depreciation_amortization", "finance_cost"}
NEW |= {"trade_payables", "total_tax_expense"}
BARE = [
    "How much did costs go up?", "How much did costs go up in FY2026?", "By how much did costs rise?",
    "What were the expenses in FY2026?", "What was the total cost?",
]  # fmt: skip


@pytest.fixture(scope="module")
def filings(filing) -> dict:
    return {"infy26c": filing, "tcs26c": load_filing("tcs26c")}


@pytest.fixture(scope="module")
def invented():
    """Every expense row is 10 times its number, and total expenses are 1,000."""
    cells = rows(f"{P3}:r3", "revenue", "2000", "1600")
    for number, metric in enumerate(sorted(EXPENSES), start=5):
        cells += rows(f"{P3}:r{number}", metric, str(number * 10), str(number * 8),
                      row_label=VOCABULARY[metric][0])  # fmt: skip
    cells += rows(f"{P3}:r20", "total_expenses", "1000", "800")
    cells += rows(f"{P3}:r22", "total_tax_expense", "90", "70", row_label="Total tax expense")
    cells += rows("demo26c:p2:t1:r4", "trade_payables", "300", "250", row_label="Trade payables")
    cells += rows("demo26c:p6:t1:r4", "operating_cash", "500", "400")
    return typed_filing(cells)


def ask(question: str, filing, *replies: str):
    client = SavedClient(*replies)
    return answer_question(question, filing, client), client


def pick(filing, metric: str, year: str, statement: int | None = None) -> str:
    """Return the text `cell("...")` for a measure, on one page if it is printed on several."""
    found = [
        c for c in filing.cells if (c.metric, c.period) == (metric, year)
        and statement in (None, filing.tables[c.table_id].pdf_page)
    ]  # fmt: skip
    return f'cell("{found[0].id}")'


def value_of(answer) -> Decimal:
    return Decimal(answer.results[0].value)


# Names --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("label", "metric"),
    [
        ("Communication expenses", "communication_expenses"),
        ("Travelling expenses", "travel_expenses"),
        ("Cost of technical sub-contractors", "technical_subcontractor_cost"),
        ("Cost of technical subcontractors (Refer to note 2.1)", "technical_subcontractor_cost"),
        ("Cost of software packages and others", "software_package_cost"),
        ("Consultancy & professional charges", "consultancy_and_professional_charges"),
        ("COST OF EQUIPMENT AND SOFTWARE LICENSES", "equipment_and_software_licence_cost"),
        ("Other expenses", "other_expenses"),
        ("Total tax expense", "total_tax_expense"),
        ("Income tax expense", "total_tax_expense"),
        # Rows that only look alike.
        ("Current tax expense", "unknown"),
        ("Income taxes paid", "unknown"),
        ("Other financial expenses", "unknown"),
        ("Travel and communication expenses", "unknown"),
        ("Trade payables and accrued expenses", "unknown"),
        ("Cost of revenue", "unknown"),
        ("Cost of software licences", "unknown"),
    ],
)
def test_row_names(label: str, metric: str) -> None:
    assert label_metric(label) == metric
    assert cell_metric(label, ["Expenses"], "2026") == metric


@pytest.mark.parametrize(
    ("headings", "metric"),
    [
        (["Liabilities", "Current liabilities", "Financial liabilities"], "trade_payables"),
        (["Current liabilities Financial liabilities"], "trade_payables"),
        (["Changes in assets and liabilities"], "unknown"),
        (["Changes in current liabilities"], "unknown"),
        ([], "unknown"),
    ],
)
def test_trade_payables_are_a_balance_and_not_a_movement(headings: list[str], metric: str) -> None:
    assert cell_metric("Trade payables", headings, "2026") == metric


@pytest.mark.parametrize("metric", sorted(NEW))
def test_the_name_in_a_suggestion_can_be_asked(metric: str) -> None:
    assert [m for _, m in metrics_in(metric.replace("_", " "))] == [metric]


# Shares -------------------------------------------------------------------------------------


@pytest.mark.parametrize("whole", ["total_expenses", "revenue"])
@pytest.mark.parametrize("expense", sorted(EXPENSES))
def test_every_expense_row_is_a_part_of_expenses_and_revenue(invented, expense: str, whole: str) -> None:
    question = f"What share of {whole.replace('_', ' ')} was {VOCABULARY[expense][0]} in FY2026?"
    program = f'answer = share_pct(part={pick(invented, expense, "FY2026")}, whole={pick(invented, whole, "FY2026")})'
    answer, _ = ask(question, invented, program)
    part = 10 * (5 + sorted(EXPENSES).index(expense))
    assert answer.status == "verified", answer.refusal
    assert value_of(answer) == Decimal(part * 100) / (1000 if whole == "total_expenses" else 2000)


def test_operating_cash_is_a_part_of_revenue(invented) -> None:
    program = f'answer = share_pct(part={pick(invented, "operating_cash", "FY2026")}, whole={pick(invented, "revenue", "FY2026")})'
    answer, _ = ask("What was operating cash flow as a share of revenue in FY2026?", invented, program)
    assert (answer.status, value_of(answer)) == ("verified", 25)


def test_no_other_share_was_added() -> None:
    before = {
        ("free_cash_flow", "revenue"), ("employee_cost", "total_expenses"), ("revenue", "total_income"),
        ("other_income", "total_income"), ("trade_receivables", "total_current_assets"),
        ("goodwill", "total_assets"), ("total_current_assets", "total_assets"),
    }  # fmt: skip
    asked = {(e, whole) for e in EXPENSES for whole in ("total_expenses", "revenue")}
    assert before | asked | {("operating_cash", "revenue")} == SHARE_PAIRS


@pytest.mark.parametrize(
    ("part", "whole"),
    [
        ("total_tax_expense", "revenue"), ("trade_payables", "revenue"), ("total_expenses", "revenue"),
        ("total_tax_expense", "total_expenses"), ("operating_cash", "total_expenses"),
        ("total_expenses", "other_expenses"), ("travel_expenses", "employee_cost"),
    ],
)  # fmt: skip
def test_other_shares_are_still_refused(invented, part: str, whole: str) -> None:
    question = f"What share of {whole.replace('_', ' ')} was {part.replace('_', ' ')} in FY2026?"
    program = f'answer = share_pct(part={pick(invented, part, "FY2026")}, whole={pick(invented, whole, "FY2026")})'
    answer, _ = ask(question.replace("employee cost", "employee costs"), invented, program, program)
    assert (answer.status, answer.refusal.gate, answer.results) == ("refused", "G8", [])


def test_a_share_with_the_wrong_expense_or_year_is_refused(invented) -> None:
    question = "What share of total expenses was travel expenses in FY2026?"
    whole = pick(invented, "total_expenses", "FY2026")
    for part in (pick(invented, "other_expenses", "FY2026"), pick(invented, "travel_expenses", "FY2025")):
        program = f"answer = share_pct(part={part}, whole={whole})"
        answer, _ = ask(question, invented, program, program)
        assert (answer.status, answer.results) == ("refused", [])


# Both filings -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("doc", "name", "metric", "text"),
    [
        ("infy26c", "communication expenses", "communication_expenses", "\u20b9603 crore"),
        ("infy26c", "travel expenses", "travel_expenses", "\u20b92,097 crore"),
        ("infy26c", "cost of technical sub-contractors", "technical_subcontractor_cost", "\u20b915,421 crore"),
        ("infy26c", "cost of software packages", "software_package_cost", "\u20b915,722 crore"),
        ("infy26c", "consultancy and professional charges", "consultancy_and_professional_charges",
         "\u20b92,090 crore"),
        ("infy26c", "other expenses", "other_expenses", "\u20b95,343 crore"),
        ("infy26c", "trade payables", "trade_payables", "\u20b94,744 crore"),
        ("infy26c", "total tax expense", "total_tax_expense", "\u20b910,521 crore"),
        ("tcs26c", "cost of equipment and software licences", "equipment_and_software_licence_cost",
         "\u20b94,399 crore"),
        ("tcs26c", "other expenses", "other_expenses", "\u20b935,230 crore"),
        ("tcs26c", "trade payables", "trade_payables", "\u20b914,808 crore"),
        ("tcs26c", "total tax expense", "total_tax_expense", "\u20b916,033 crore"),
    ],
)  # fmt: skip
def test_printed_rows_are_answered(filings, doc: str, name: str, metric: str, text: str) -> None:
    filing = filings[doc]
    answer, _ = ask(f"What was {name} in FY2026?", filing, f"answer = value(of={pick(filing, metric, 'FY2026')})")
    assert (answer.status, answer.results[0].display) == ("verified", text), answer.refusal


def test_shares_in_both_filings(filings) -> None:
    for doc, question, part, whole, expected in (
        ("infy26c", "What share of total expenses was travel expenses?", "travel_expenses", "total_expenses", "1.5%"),
        ("infy26c", "What was operating cash flow as a share of revenue?", "operating_cash", "revenue", "19.0%"),
        ("tcs26c", "What were other expenses as a share of revenue?", "other_expenses", "revenue", "13.2%"),
    ):
        filing = filings[doc]
        program = f'answer = share_pct(part={pick(filing, part, "FY2026")}, whole={pick(filing, whole, "FY2026")})'
        answer, _ = ask(question, filing, program)
        assert (answer.status, answer.results[0].display) == ("verified", expected), answer.refusal


@pytest.mark.parametrize("year", ["FY2026", "FY2025"])
@pytest.mark.parametrize("doc", ["infy26c", "tcs26c"])
def test_tax_expense_is_current_and_deferred_tax_everywhere_it_is_printed(filings, doc, year) -> None:
    def values(metric: str) -> set:
        return {c.value for c in filings[doc].cells if (c.metric, c.period) == (metric, year)}

    (current,), (deferred,) = values("current_tax"), values("deferred_tax")
    assert values("total_tax_expense") == {current + deferred}


@pytest.mark.parametrize(("doc", "page"), [("infy26c", 2), ("tcs26c", 1)])
def test_only_the_balance_of_trade_payables_has_the_name(filings, doc: str, page: int) -> None:
    filing = filings[doc]
    named = [c for c in filing.cells if c.metric == "trade_payables"]
    assert {filing.tables[c.table_id].pdf_page for c in named} == {page}
    assert len([c for c in filing.cells if c.row_label == "Trade payables"]) == 2 * len(named) == 4


# What still gets no number --------------------------------------------------------------------


@pytest.mark.parametrize("doc", ["infy26c", "tcs26c"])
@pytest.mark.parametrize("question", BARE)
def test_costs_alone_ask_for_a_choice_without_a_number(filings, doc: str, question: str) -> None:
    answer, client = ask(question, filings[doc])
    assert (answer.status, answer.results, answer.operands, client.prompts) == ("needs_choice", [], [], [])
    assert len(answer.choices) == 3
    assert [choice.display for choice in answer.choices] == [None] * 3
    assert "\u20b9" not in answer.model_dump_json()
    for choice in read_intent(question, filings[doc]).choices:
        assert preflight(read_intent(choice.question, filings[doc]), filings[doc]).status == "ready"


def test_the_choices_keep_the_question_about_a_rise(filing) -> None:
    def first(question: str) -> str:
        return read_intent(question, filing).choices[0].question

    assert first("How much did costs go up?") == "By how much did Total expenses change in FY2026?"
    assert first("By how much did costs grow?") == "By how much did Total expenses grow in FY2026?"
    assert first("What were the costs?") == "What was Total expenses in FY2026?"
    # The filing has no FY2024 to compare with.
    assert first("How much did costs go up in FY2025?") == "What was Total expenses in FY2025?"


@pytest.mark.parametrize("doc", ["infy26c", "tcs26c"])
@pytest.mark.parametrize(
    "question",
    [
        "What was the cost of revenue in FY2026?",
        "What was the employee attrition rate in FY2026?",
        "What was the cost of attrition in FY2026?",
        "What were non-trade payables in FY2026?",
        "What were other expenses in Europe in FY2026?",
        "What were other operating expenses in FY2026?",
        "What were communication and travel expenses in FY2026?",
        "What was employee travel cost in FY2026?",
        "What was the cost of software licences in FY2026?",
        "How much tax expense was paid in FY2026?",
        "What was income before tax expense in FY2026?",
        "What was profit before finance cost in FY2026?",
        "What was profit before other expenses in FY2026?",
        "What was revenue net of other expenses in FY2026?",
        "What was left after total tax expense in FY2026?",
    ],
)
def test_another_figure_is_never_answered_with_the_printed_row(filings, doc: str, question: str) -> None:
    answer, client = ask(question, filings[doc])
    assert answer.status in ("refused", "needs_choice")
    assert (answer.results, client.prompts) == ([], [])
    assert [choice.display for choice in answer.choices] == [None] * len(answer.choices)


@pytest.mark.parametrize(
    ("question", "part"),
    [
        ("What was profit after tax expense?", ("lookup", "profit_for_year")),
        ("What was current tax expense?", ("lookup", "current_tax")),
        ("What was operating cash flow after capital expenditure?", ("free_cash_flow", "free_cash_flow")),
        ("How much did the company pay for travel expenses?", ("lookup", "travel_expenses")),
    ],
)
def test_clear_questions_beside_these_still_work(filing, question: str, part: tuple[str, str]) -> None:
    intent = preflight(read_intent(question, filing), filing)
    assert intent.status == "ready", intent.refusal
    assert [(p.operation, p.metric) for p in intent.parts] == [part]


def test_a_row_the_filing_does_not_print_is_refused(filings) -> None:
    answer, client = ask("What were travel expenses in FY2026?", filings["tcs26c"])
    assert (answer.status, answer.refusal.gate, client.prompts) == ("refused", "G2", [])


# The database ---------------------------------------------------------------------------------


def test_the_stored_names_are_the_ones_ingest_would_give(filings) -> None:
    for filing in filings.values():
        for c in filing.cells:
            headings = c.section.split(" > ") if c.section else []
            assert c.metric == cell_metric(c.row_label, headings, c.col_path), c.id


@pytest.fixture
def old_database(tmp_path):
    """A copy of the database in which the new names are not known yet."""
    path = tmp_path / "cellproof.db"
    shutil.copy(update_metrics.DATABASE, path)
    db = sqlite3.connect(path)
    slots = ", ".join("?" * len(NEW))
    db.execute(f"UPDATE cells SET metric = 'unknown' WHERE metric IN ({slots})", sorted(NEW))
    db.commit()
    db.close()
    return path


def test_the_update_changes_only_the_metric(old_database) -> None:
    first = old_database.read_bytes()
    changes, counts = update_metrics.update(old_database, write=False)
    assert old_database.read_bytes() == first
    assert {name for name, count in counts.items() if count} == {"cells.metric"}
    assert counts["cells.metric"] == len(changes) == 26
    assert {(old, new in NEW) for _, _, old, new in changes} == {("unknown", True)}
    update_metrics.update(old_database, write=True)
    assert update_metrics.update(old_database, write=True)[0] == []


def test_a_change_to_another_column_stops_the_update(old_database) -> None:
    db = sqlite3.connect(old_database)
    before = update_metrics.read_all(db)
    db.execute("UPDATE cells SET value = value || '0' WHERE metric = 'revenue'")
    with pytest.raises(RuntimeError, match="cells.value"):
        update_metrics.compare(db, before)
    db.close()
