"""The search for rows and notes."""

import pytest

from core.vocabulary import EXCEPTIONAL
from engine.filing import Filing
from engine.intent import read_intent
from engine.retrieve import ROW_LIMIT, Retrieved, retrieve
from tests.saved_client import D1, D2, D3, T1, tcs_filing

CHARGE = "infy26c:p3:t1:r19:c3"
P3, P6, P45 = "infy26c:p3:t1", "infy26c:p6:t1", "infy26c:p45:t1"


def search(question: str, filing: Filing) -> Retrieved:
    intent = read_intent(question, filing)
    assert intent.status == "ready", intent.refusal
    return retrieve(intent, filing)


@pytest.mark.parametrize(
    ("question", "cells"),
    [
        (D1, {f"{P3}:r20:c3", f"{P3}:r20:c4", CHARGE, f"{P45}:r10:c2"}),
        (D2, {f"{P6}:r22:c3", f"{P6}:r24:c3", f"{P3}:r3:c3"}),
        (D3, {f"{P45}:r14:c2", f"{P45}:r5:c2", f"{P45}:r10:c2"}),
    ],
)
def test_needed_cells_are_found_for_the_demo_questions(filing, question, cells) -> None:
    found = search(question, filing)
    assert cells <= found.ids
    assert len(found.rows) <= ROW_LIMIT


@pytest.mark.parametrize(
    "question",
    [
        "By how much did profit before tax grow in FY2026?",
        "What was profit before tax?",
        "What was the net profit in FY2026?",
        "By how much did profit for the year change?",
        "What was the net profit margin in FY2026?",
        "What was profit before exceptional items and tax?",
        "How much did profit before tax grow excluding exceptional items?",
        D1,
    ],
)
def test_every_profit_question_brings_the_exceptional_row(filing, question: str) -> None:
    assert CHARGE in search(question, filing).ids


def test_all_exceptional_rows_come_even_when_there_is_little_room() -> None:
    filing = tcs_filing()
    found = retrieve(read_intent(T1, filing), filing, limit=1)
    rows = [row for row in found.rows if EXCEPTIONAL in row.metrics]
    assert len(rows) == 3


def test_linked_notes_come_whole(filing) -> None:
    notes = {n.id for n in search(D1, filing).notes}
    assert {f"infy26c:p41:n2:s{n}" for n in range(6)} <= notes


def test_only_the_years_needed(filing) -> None:
    assert {c.period for c in search(D2, filing).cells} == {"FY2026"}
    assert {c.period for c in search(D1, filing).cells} == {"FY2025", "FY2026"}


def test_a_dash_is_kept_and_has_no_value(filing) -> None:
    last_year = next(c for c in search(D1, filing).cells if c.id == f"{P3}:r19:c4")
    assert last_year.value is None


def test_a_missing_measure_is_searched_twice_then_refused(filing) -> None:
    no_revenue = [c for c in filing.cells if c.metric != "revenue"]
    found = search(D2, filing.model_copy(update={"cells": no_revenue}))
    assert found.widened
    assert found.refusal.gate == "G2"
    assert "revenue in FY2026" in found.refusal.reason


def test_an_empty_cell_for_the_year_is_refused(filing) -> None:
    found = search("What was the exceptional item in FY2025?", filing)
    assert found.refusal is not None


def test_a_filing_with_no_words_is_refused_and_does_not_crash(filing) -> None:
    empty = filing.model_copy(update={"cells": []})
    assert retrieve(read_intent(D2, filing), empty).refusal is not None
