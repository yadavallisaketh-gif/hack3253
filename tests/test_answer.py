"""The answer object: templates, quotes, choices, stored answers and saved runs."""

import json
import sqlite3
from decimal import Decimal

import pytest

from engine.answer import answer_question
from engine.answer_models import Answer
from engine.filing import load_filing
from engine.gates import Amount
from engine.intent import read_intent
from engine.model_client import BackupClient, ModelServiceError
from engine.rule_program import write_program
from engine.runs import RunStore
from engine.saved_answers import SavedAnswer, find_saved, load_saved
from engine.wording import display, grouped, rounded
from scripts.save_answers import QUESTIONS, may_be_stored
from tests.invented import edited, three_items
from tests.saved_client import D1, D2, D3, D4, SAVED, T1, T2, SavedClient

GROWTH = "By how much did profit before tax grow in FY2026"
T2_CHOICES = [
    f"{GROWTH} excluding Statutory impact of new Labour Codes?",
    f"{GROWTH} excluding exceptional items?",
    f"{GROWTH}?",
]
D3_HEADLINE = (
    "Gratuity past service cost was 75.8% of the rise in the Gratuity benefit obligation in FY2026."
)
NON_RECURRING = "is an event of non-recurring nature"


def ask(question: str, filing, *replies, **options) -> Answer:
    return answer_question(question, filing, SavedClient(*replies), **options)


def by_rule(question: str, filing) -> Answer:
    """Ask with a reply that the rules wrote, as a model that always gets it right."""
    return ask(question, filing, write_program(read_intent(question, filing), filing))


def shown(answer: Answer) -> dict[str, str]:
    return {result.name: result.display for result in answer.results}


@pytest.fixture(scope="module")
def main_demo(filing) -> Answer:
    return ask(D1, filing, SAVED["main_demo"])


def test_the_main_demo_shows_every_figure(main_demo) -> None:
    assert (main_demo.status, main_demo.warnings) == ("verified", [])
    assert main_demo.headline == "Profit before tax grew 9.77%, excluding exceptional items."
    figures = shown(main_demo)
    assert figures["answer"] == "9.77%"
    assert figures["charge"] == "\u20b91,289 crore"
    assert figures["gratuity_share"] == "93.8%"
    assert figures["reported"] == "6.35%"
    assert [gate.state for gate in main_demo.gates] == ["pass"] * 8


def test_the_main_demo_cites_its_pages_and_quotes_the_note(main_demo, filing) -> None:
    pages = {o.pdf_page for o in main_demo.operands} | {n.pdf_page for n in main_demo.notes}
    assert pages == {3, 41, 45}
    (quote,) = main_demo.notes
    assert NON_RECURRING in quote.text
    assert quote.text in {note.text for note in filing.notes}
    assert (quote.reason, quote.printed_page) == ("why", 40)
    assert all(o.bbox and not o.manual_fix for o in main_demo.operands)


def test_the_main_demo_reconciles_with_the_printed_line(main_demo) -> None:
    line = main_demo.reconciles_with
    assert (line.raw_text, line.pdf_page, line.result) == ("41,284", 3, "adjusted")


def test_the_real_mistake_is_mended_by_the_one_retry(filing) -> None:
    answer = ask(D1, filing, SAVED["live_main_demo"], SAVED["main_demo"])
    assert (answer.status, shown(answer)["gratuity_share"]) == ("verified", "93.8%")


@pytest.mark.parametrize(
    ("question", "reply", "headline"),
    [
        (D2, "free_cash_flow_share", "Free cash flow was 17.5% of revenue in FY2026."),
        (D3, "gratuity_rise", D3_HEADLINE),
        ("What was revenue in FY2026?", "revenue", "Revenue was \u20b91,78,650 crore in FY2026."),
    ],
)  # fmt: skip
def test_headlines(filing, question: str, reply: str, headline: str) -> None:
    answer = ask(question, filing, SAVED[reply])
    assert (answer.status, answer.headline) == ("verified", headline)


def test_a_fall_is_called_a_fall(filing) -> None:
    answer = by_rule("How much did free cash flow grow in FY2026?", filing)
    assert answer.headline == "Free cash flow fell 6.57% in FY2026."


def test_reported_growth_is_a_warning_that_names_the_item(filing) -> None:
    answer = by_rule(f"{GROWTH}?", filing)
    assert (answer.status, shown(answer)["answer"]) == ("warning", "6.35%")
    assert "Impact of Labour Codes" in answer.warnings[0]


def test_a_refusal_says_what_which_why_and_what_would_help(filing) -> None:
    answer = ask(D4, filing)
    assert (answer.status, answer.model, answer.results) == ("refused", None, [])
    refusal = answer.refusal
    assert (refusal.asked, refusal.gate) == (D4, "G8")
    assert "standalone" in refusal.reason
    assert refusal.suggestion
    assert {g.gate: g.state for g in answer.gates}["G8"] == "fail"


def test_a_refusal_after_the_model_shows_no_figure(filing) -> None:
    answer = ask(D1, filing, SAVED["live_main_demo"], SAVED["live_main_demo"])
    assert (answer.status, answer.refusal.gate, answer.results) == ("refused", "G8", [])
    assert (answer.model, answer.operands) == ("saved-replies", [])


def test_no_year_is_said_plainly(filing) -> None:
    assert ask("What was revenue?", filing, SAVED["revenue"]).year_note == (
        "No year was named, so FY2026 is used"
    )
    assert ask("What was revenue in FY2026?", filing, SAVED["revenue"]).year_note is None


def test_why_alone_is_answered_with_exact_sentences(filing) -> None:
    answer = ask("Why is the Labour Codes charge non-recurring?", filing)
    assert (answer.status, answer.model, answer.results) == ("verified", None, [])
    assert NON_RECURRING in answer.notes[0].text
    assert ask("Why did revenue grow?", filing).status == "refused"


def test_a_missing_why_is_a_warning(filing) -> None:
    silent = [n.model_copy(update={"cues": []}) for n in filing.notes]
    answer = ask(D1, filing.model_copy(update={"notes": silent}), SAVED["main_demo"])
    # Without the cue, the filing no longer calls the charge non-recurring, so it asks.
    assert answer.status == "needs_choice"
    question = "What was the Labour Codes charge, and why is it exceptional?"
    answer = ask(question, filing.model_copy(update={"notes": silent}),
                 'answer = value(of=cell("infy26c:p3:t1:r19:c3"))')  # fmt: skip
    assert (answer.status, answer.notes) == ("warning", [])


# Choices -------------------------------------------------------------------------------------


def test_choices_have_figures_and_can_be_sent_back() -> None:
    filing = three_items()
    answer = ask(f"{GROWTH} excluding non-recurring items?", filing)
    assert (answer.status, answer.refusal, answer.model) == ("needs_choice", None, None)
    assert "Flood repairs" in answer.headline
    assert [c.display for c in answer.choices] == ["0.00%", "10.00%", "-12.50%"]
    headlines = []
    for choice in answer.choices:
        again = by_rule(choice.question, filing)
        assert shown(again)["answer"] == choice.display
        headlines.append(again.headline)
    assert headlines == [
        "Profit before tax did not change, excluding Flood repairs.",
        "Profit before tax grew 10.00%, excluding exceptional items.",
        "Profit before tax fell 12.50% in FY2026.",
    ]


def test_choices_of_an_unclear_measure_can_be_sent_back(filing) -> None:
    answer = ask("How much did profit grow in FY2026?", filing)
    assert 2 <= len(answer.choices) <= 3
    for choice in answer.choices:
        assert shown(by_rule(choice.question, filing))["answer"] == choice.display


def test_a_choice_that_fails_a_gate_has_no_figure() -> None:
    filing = edited(three_items(), "demo26c:p3:t1:r16:c1", row_ok=False)
    answer = ask(f"{GROWTH} excluding non-recurring items?", filing)
    assert [c.display for c in answer.choices] == [None, None, "-12.50%"]


# A changed filing, stored answers and saved runs ----------------------------------------------


def changed_copy(folder, cell_id: str, raw: str, value: str):
    from engine.filing import DATABASE

    copy = folder / "copy.db"
    copy.write_bytes(DATABASE.read_bytes())
    db = sqlite3.connect(copy)
    db.execute("UPDATE cells SET raw_text = ?, value = ? WHERE id = ?", (raw, value, cell_id))
    db.commit()
    db.close()
    return load_filing("infy26c", copy)


def test_changing_a_cell_changes_the_answer(tmp_path, main_demo) -> None:
    changed = changed_copy(tmp_path, "infy26c:p3:t1:r20:c4", "30,000", "30000")
    answer = ask(D1, changed, SAVED["main_demo"])
    assert shown(answer)["answer"] == "37.61%"
    assert shown(main_demo)["answer"] == "9.77%"


def failing() -> BackupClient:
    return BackupClient(
        SavedClient(ModelServiceError("Busy.")), SavedClient(ModelServiceError("Busy too."))
    )


def stored(answer: Answer) -> list[SavedAnswer]:
    when = "2026-12-23T10:00:00+00:00"
    return [SavedAnswer(doc_id="infy26c", question=D1, saved_at=when, answer=answer)]


def test_the_stored_answer_is_served_and_labelled(filing, main_demo) -> None:
    answer = answer_question(D1, filing, failing(), saved=stored(main_demo))
    assert (answer.saved_answer, answer.saved_at) == (True, "2026-12-23T10:00:00+00:00")
    assert (answer.results, answer.model) == (main_demo.results, "saved-replies")
    assert answer.run_id != main_demo.run_id
    assert not main_demo.saved_answer


def test_no_stored_answer_means_an_error_and_never_an_invented_one(filing, main_demo) -> None:
    with pytest.raises(ModelServiceError):
        answer_question("What was revenue?", filing, failing(), saved=stored(main_demo))


def test_a_stored_answer_is_not_used_when_the_filing_changed(tmp_path, main_demo) -> None:
    changed = changed_copy(tmp_path, "infy26c:p3:t1:r20:c4", "30,000", "30000")
    with pytest.raises(ModelServiceError):
        answer_question(D1, changed, failing(), saved=stored(main_demo))


def test_a_working_model_is_preferred_to_the_stored_answer(filing, main_demo) -> None:
    answer = ask(D1, filing, SAVED["main_demo"], saved=stored(main_demo))
    assert not answer.saved_answer


def test_a_missing_or_damaged_file_of_stored_answers(tmp_path) -> None:
    assert load_saved(tmp_path / "none.json") == []
    (tmp_path / "bad.json").write_text('[{"doc_id": 1}]', encoding="utf-8")
    assert load_saved(tmp_path / "bad.json") == []


def test_every_run_is_saved(tmp_path, filing) -> None:
    runs = RunStore(tmp_path / "runs.db")
    answer = ask(D1, filing, SAVED["main_demo"], runs=runs)
    run = runs.find(answer.run_id)
    assert (run["question"], run["status"], run["model"]) == (D1, "verified", "saved-replies")
    assert run["operands"] == json.loads(answer.model_dump_json())["operands"]
    assert len(run["gates"]) == 8
    assert run["prompt_version"] == answer.prompt_version
    assert run["created_at"]
    assert runs.find("nothing") is None


def test_a_disk_that_cannot_be_written_does_not_stop_an_answer(tmp_path, filing) -> None:
    (tmp_path / "file").write_text("", encoding="utf-8")
    runs = RunStore(tmp_path / "file" / "runs.db")
    assert ask(D1, filing, SAVED["main_demo"], runs=runs).status == "verified"


# Figures ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "places", "text"),
    [("9.775", 2, "9.78"), ("93.75", 1, "93.8"), ("-0.001", 2, "0.00"), ("-2.345", 2, "-2.35")],
)
def test_rounding_is_half_up(value: str, places: int, text: str) -> None:
    assert rounded(Decimal(value), places) == text


def test_grouping_and_units() -> None:
    assert grouped(Decimal(4112814745), indian=True) == "4,11,28,14,745"
    assert grouped(Decimal("-178650.5"), indian=False) == "-178,650.5"
    amount = Amount(value=Decimal(-1234), unit="USD million", currency="USD", period="FY2026", metric="x")
    assert display(amount) == "-$1,234 million"
    per_share = amount.model_copy(update={"unit": "INR per share", "value": Decimal("71.58")})
    assert display(per_share) == "\u20b971.58 per share"


def test_the_real_stored_answers_still_fit_the_filing(filing) -> None:
    saved = load_saved()
    assert [entry.question for entry in saved] == [D1, D2, D3, D4, T1, T2, *T2_CHOICES]
    filings = {"infy26c": filing, "tcs26c": load_filing("tcs26c")}
    for entry in [*saved[:3], saved[4]]:
        assert entry.answer.status == "verified"
        assert {gate.state for gate in entry.answer.gates} == {"pass"}
        assert entry.answer.model
        found = find_saved(entry.question, filings[entry.doc_id], saved)
        assert (found.saved_answer, found.saved_at) == (True, entry.saved_at)
    assert saved[3].answer.refusal.gate == "G8"
    assert shown(saved[4].answer)["answer"] == "7.17%"
    assert saved[5].answer.status == "needs_choice"


def test_each_choice_of_t2_has_a_stored_answer() -> None:
    tcs, saved = load_filing("tcs26c"), load_saved()
    choices = answer_question(T2, tcs, failing()).choices
    assert [choice.question for choice in choices] == T2_CHOICES
    assert [choice.display for choice in choices] == ["3.50%", "7.17%", "0.24%"]
    for choice, status in zip(choices, ["verified", "verified", "warning"], strict=True):
        answer = answer_question(choice.question, tcs, failing(), saved=saved)
        assert (answer.saved_answer, answer.status) == (True, status)
        assert shown(answer)["answer"] == choice.display
        assert answer.model
        # Only the reported figure has a warning: it includes the exceptional items.
        not_passed = [(gate.gate, gate.state) for gate in answer.gates if gate.state != "pass"]
        assert not_passed == ([("G6", "warn")] if status == "warning" else [])


def test_only_t7_may_be_stored_with_a_warning() -> None:
    answer = by_rule(QUESTIONS["T7"], load_filing("tcs26c"))
    assert answer.status == "warning"
    assert may_be_stored("T7", answer)
    assert not may_be_stored("T6", answer)
    gates = [g.model_copy(update={"state": "warn"}) if g.gate == "G7" else g for g in answer.gates]
    assert not may_be_stored("T7", answer.model_copy(update={"gates": gates}))
