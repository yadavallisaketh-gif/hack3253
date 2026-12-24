"""Every measure is checked on outcomes typed by hand."""

import pytest

from engine.model_client import estimate_tokens
from eval.baseline_text import SYSTEM, TOKEN_BUDGET, read_reply, write_prompt
from eval.metrics import (
    METRICS,
    Count,
    Outcome,
    best_match,
    count_metrics,
    failure_group,
    logged_only,
    score,
    value_matches,
)
from tests.eval_data import FILING, NOTE, a_reply, growth, question, refusal


def right(**changes) -> Outcome:
    fields = {"status": "verified", "value": "5000", "unit": "INR crore", "cells": ["a"],
              "function": "value", "latency_ms": 100}  # fmt: skip
    return Outcome(**fields | changes)


def test_four_cited_three_accepted_three_required() -> None:
    """The example from the plan: precision 3 of 4 and recall 3 of 3."""
    one = score(question(), right(cells=["a", "b", "c", "extra"]), [{"a", "b", "c"}])
    counts = count_metrics([one])
    assert counts["citation_precision"] == Count(numerator=3, denominator=4)
    assert counts["citation_recall"] == Count(numerator=3, denominator=3)
    assert one.verified


def test_alternatives_are_scored_against_the_best_set() -> None:
    assert best_match(["x", "y"], [{"a", "b", "c"}, {"x", "y"}]) == (2, 2)
    assert best_match(["a", "x"], [{"a", "b", "c"}, {"x", "y"}]) == (1, 2)
    assert best_match([], [{"a", "b"}]) == (0, 2)


@pytest.mark.parametrize(
    ("expected", "actual", "tolerance", "result"),
    [
        ("9.77", "9.774516", "0.05_points", (True, False)),
        ("9.77", "9.8200", "0.05_points", (True, False)),
        ("9.77", "9.8201", "0.05_points", (False, False)),
        ("18", "17.6", "0.05_points", (True, True)),
        ("18", "17.4", "0.05_points", (False, False)),
        ("9.8", "9.7474", "0.05_points", (False, False)),
        ("5000", "5000.0", "exact", (True, False)),
        ("5000", "5001", "exact", (False, False)),
        ("71.58", "71.57", "exact", (False, False)),
        ("71.6", "71.58", "exact", (True, True)),
        ("6.57", "-6.57", "0.05_points", (False, False)),
        ("5000", None, "exact", (False, False)),
    ],
)  # fmt: skip
def test_values(expected: str, actual: str | None, tolerance: str, result: tuple) -> None:
    assert value_matches(expected, actual, tolerance) == result


def test_a_value_in_another_unit_is_wrong() -> None:
    one = score(question(), right(unit="percent"), [{"a"}])
    assert (one.value_ok, one.wrong_shown, one.verified) == (False, True, False)


def test_a_right_value_without_the_evidence_is_not_verified() -> None:
    one = score(question(), right(cells=["b"]), [{"a"}])
    assert (one.value_ok, one.wrong_shown, one.verified) == (True, False, False)
    needs_note = question(required_notes=[NOTE])
    assert not score(needs_note, right(), [{"a"}]).verified
    assert score(needs_note, right(notes=[NOTE]), [{"a"}]).verified


def test_the_seven_counts() -> None:
    scores = [
        score(question(), right(), [{"a"}]),
        score(question(), right(status="warning", value="4999"), [{"a"}]),
        score(question(), Outcome(status="refused"), [{"a"}]),
        score(refusal(), Outcome(status="refused"), [set()]),
        score(refusal(), Outcome(status="needs_choice"), [set()]),
        score(refusal(), right(), [set()]),
    ]
    counts = {name: str(count) for name, count in count_metrics(scores).items()}
    assert counts == {
        "verified_answer_accuracy": "2 of 6",  # asking is not the refusal that was written
        "wrong_answers_shown": "2 of 6",
        "numerical_accuracy": "1 of 3",
        "citation_precision": "2 of 3",
        "citation_recall": "2 of 3",
        "correct_refusals": "2 of 3",
        "wrong_refusals": "1 of 3",
    }
    assert tuple(counts) == METRICS


def test_a_system_without_cells_has_no_citation_counts() -> None:
    one = score(question(), right(cells=[]), [{"a"}], cites_cells=False)
    assert one.verified
    assert "citation_precision" not in count_metrics([one], cites_cells=False)


def test_a_service_error_is_neither_right_nor_a_refusal() -> None:
    for status in ("service_error", "unreadable"):
        counts = count_metrics([score(refusal(), Outcome(status=status), [set()])])
        assert counts["correct_refusals"].numerator == 0
        assert counts["verified_answer_accuracy"].numerator == 0


def test_logged_only() -> None:
    scores = [
        score(question(pages_needed=[3, 6]), right(latency_ms=300), [{"a"}]),
        score(growth(), right(value="1", unit="percent", latency_ms=100), [{"a", "b"}]),
    ]
    log = logged_only(scores)
    assert str(log.citation_f1) == "4 of 5"
    assert (str(log.correct_operation), str(log.multi_page_accuracy)) == ("1 of 2", "1 of 1")
    assert log.median_ms == 200


@pytest.mark.parametrize(
    ("q", "outcome", "retrieved", "group"),
    [
        (question(), right(), "ab", None),
        (question(), Outcome(status="service_error"), "ab", "model service"),
        (question(), Outcome(status="refused", gate="G7"), "ab", "parsing"),
        (question(), Outcome(status="refused", gate="G2"), "", "retrieval"),
        (question(), Outcome(status="refused", gate="G8"), "b", "retrieval"),
        (question(), Outcome(status="refused", gate="G8"), "ab", "wrong refusal"),
        (refusal(), right(), "ab", "wrong refusal"),
        (question(), right(value="1", function="growth_pct"), "ab", "wrong operation"),
        (question(), right(value="1", cells=["b"]), "ab", "wrong row"),
        (question(), right(value="1", cells=["b"]), "b", "retrieval"),
        (question(required_notes=[NOTE]), right(), "ab", "note missed"),
    ],
)  # fmt: skip
def test_failure_groups(q, outcome: Outcome, retrieved: str, group: str | None) -> None:
    sets = [{"a"}] if q.expected_status == "answer" else [set()]
    result = score(q, outcome, sets)
    assert failure_group(q, outcome, result, sets, set(retrieved), one_offs=()) == group


def test_a_one_off_left_out_is_a_missed_note() -> None:
    sets, outcome = [{"a", "item"}], right(value="1")
    result = score(question(), outcome, sets)
    assert failure_group(question(), outcome, result, sets, {"a", "item"}, {"item"}) == "note missed"


# Baseline A -----------------------------------------------------------------------------------


def test_baseline_a_reads_the_lines() -> None:
    said = read_reply(a_reply(value="**1,78,650**", unit="INR crore"))
    assert (said.status, said.value, said.unit, said.page) == ("answered", "178650", "INR crore", 3)
    assert read_reply(a_reply(value="-6.57%", unit="percent")).value == "-6.57"
    assert read_reply("**STATUS:** Not in filing\n**VALUE:** NONE").status == "refused"
    assert read_reply(a_reply("ASK")).status == "needs_choice"
    assert read_reply("Revenue was 5.").status == "unreadable"
    assert read_reply("STATUS: ANSWER\nVALUE:\nUNIT: percent").value is None


def test_baseline_a_sees_the_numbers_and_gets_a_fair_prompt(filing) -> None:
    prompt = write_prompt("What was revenue from operations in FY2026?", filing)
    assert "1,78,650" in prompt
    assert "[PDF page 3]" in prompt
    assert estimate_tokens(SYSTEM + prompt) <= TOKEN_BUDGET
    for words in ("one-off", "NOT_IN_FILING", "PAGE"):
        assert words in SYSTEM
    assert "non-recurring" in write_prompt("Why is the charge non-recurring?", FILING)
