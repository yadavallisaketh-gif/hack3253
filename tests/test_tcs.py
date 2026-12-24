"""The TCS filing, read by code that was frozen before the PDF was opened.

See docs/PARSER_FREEZE.md. A test marked `xfail` records a real failure on this filing. It is
strict: once the cause is mended the test complains, so the mark cannot be forgotten.
"""

import hashlib
import json
from decimal import Decimal
from pathlib import Path

import pytest

from core.models import Cell
from engine.answer import answer_question
from engine.filing import Filing, load_filing
from tests.saved_client import T1, T2, SavedClient

ROOT = Path(__file__).resolve().parents[1]
PDF = ROOT / "data" / "raw" / "tcs26c.pdf"
DOC = "tcs26c"
ITEMS = [Decimal(1388), Decimal(2128), Decimal(1010)]

needs_pdf = pytest.mark.skipif(
    not PDF.exists(), reason=f"The filing is missing. Save it as {PDF} to run this test."
)
NO_UNIT = (
    "The PDF draws the rupee sign as a shape, not as a letter, so its text says only '( crore)'. The unit is "
    "therefore stored as unknown."
)
NO_NOTE = (
    "TCS numbers its notes '25)' with a bracket, and its font names do not say that the number is "
    "bold. The reader needs '25' or '25.' in bold, so the note's text is stored without its number."
)
CRORE_IN_HEADING = (
    "Without the rupee sign, '( crore)' is not seen as a unit note. It is taken as part of the "
    "FY2025 heading only, so gate G8 would find that the two years come from different columns."
)
GLUED = "The table reader put two printed rows, or a note number and a value, into one cell."

# The program that openai/gpt-oss-120b wrote for T1 on 24 December 2026, copied from the run.
T1_PROGRAM = (
    'adjusted = add_back(base=cell("tcs26c:p2:t1:r17:c3"), items=[cell("tcs26c:p2:t1:r14:c3"), '
    'cell("tcs26c:p2:t1:r16:c3"), cell("tcs26c:p2:t1:r15:c3")])\n'
    'answer = growth_pct(current=adjusted, previous=cell("tcs26c:p2:t1:r17:c4"))'
)


@pytest.fixture(scope="module")
def tcs() -> Filing:
    return load_filing(DOC)


def on_page(tcs: Filing, page: int, metric: str, period: str) -> list[Cell]:
    return [
        c for c in tcs.cells
        if tcs.tables[c.table_id].pdf_page == page and (c.metric, c.period) == (metric, period)
    ]  # fmt: skip


# What works ------------------------------------------------------------------------------------


@needs_pdf
def test_the_database_was_made_from_this_pdf(tcs) -> None:
    assert tcs.document.sha256 == hashlib.sha256(PDF.read_bytes()).hexdigest()


@needs_pdf
def test_the_printed_page_number_is_the_pdf_page(tcs) -> None:
    pdfplumber = pytest.importorskip("pdfplumber")
    with pdfplumber.open(PDF) as pdf:
        assert len(pdf.pages) == tcs.document.pdf_pages == 62
        for page in (1, 2, 6, 61, 62):
            printed = int(pdf.pages[page - 1].extract_text().split()[-1])
            assert page - printed == tcs.document.printed_offset


@pytest.mark.parametrize(("period", "value"), [("FY2026", "65487"), ("FY2025", "65331")])
def test_profit_before_tax(tcs, period: str, value: str) -> None:
    (cell,) = on_page(tcs, 2, "profit_before_tax", period)
    assert cell.value == Decimal(value)
    assert cell.all_ok


def test_all_three_exceptional_items_are_found_by_their_heading(tcs) -> None:
    items = on_page(tcs, 2, "exceptional_item", "FY2026")
    assert [c.value for c in items] == ITEMS
    assert {c.section for c in items} == {"Exceptional items"}
    assert all(c.all_ok for c in items)
    before = on_page(tcs, 2, "exceptional_item", "FY2025")
    assert [(c.raw_text, c.value) for c in before] == [("-", None)] * 3


def test_no_exceptional_row_name_is_in_the_vocabulary() -> None:
    words = (ROOT / "core" / "vocabulary.py").read_text(encoding="utf-8").casefold()
    for name in ("re-structuring", "restructuring", "labour code", "legal claim"):
        assert name not in words


def test_each_exceptional_item_names_its_note(tcs) -> None:
    items = on_page(tcs, 2, "exceptional_item", "FY2026")
    assert [tcs.note_labels[c.id] for c in items] == [{"25"}, {"26"}, {"20"}]


def test_every_number_on_the_five_pages_matches_the_second_read(tcs) -> None:
    numeric = [c for c in tcs.cells if c.value is not None]
    assert len(numeric) == 252
    assert all(c.value_ok and c.col_ok for c in numeric)


def test_t2_asks_the_user_to_choose(tcs) -> None:
    answer = answer_question(T2, tcs, SavedClient())
    assert (answer.status, answer.results, answer.refusal) == ("needs_choice", [], None)


# What fails, and why ----------------------------------------------------------------------------


@pytest.mark.xfail(reason=NO_UNIT, strict=True)
@pytest.mark.parametrize("page", [1, 2, 6, 61])
def test_the_unit_is_crore(tcs, page: int) -> None:
    assert {t.unit for t in tcs.tables.values() if t.pdf_page == page} == {"INR crore"}


@pytest.mark.xfail(reason=CRORE_IN_HEADING, strict=True)
@pytest.mark.parametrize("page", [1, 2, 6, 61])
def test_no_heading_holds_the_unit(tcs, page: int) -> None:
    cells = [c for c in tcs.cells if tcs.tables[c.table_id].pdf_page == page]
    assert not any("crore" in c.col_path for c in cells)


@pytest.mark.xfail(reason=NO_NOTE, strict=True)
@pytest.mark.parametrize(("label", "page"), [("25", 61), ("26", 62)])
def test_the_note_is_on_its_page(tcs, label: str, page: int) -> None:
    assert {n.pdf_page for n in tcs.notes if n.label == label} == {page}


@pytest.mark.xfail(reason=NO_NOTE, strict=True)
def test_the_new_law_item_is_linked_to_the_sentence_that_calls_it_non_recurring(tcs) -> None:
    item = on_page(tcs, 2, "exceptional_item", "FY2026")[1]
    linked = [n for n in tcs.notes if n.id in tcs.links.get(item.id, ())]
    assert any("non-recurring" in n.cues for n in linked)


@pytest.mark.xfail(reason=NO_NOTE, strict=True)
def test_t2_gives_a_true_reason(tcs) -> None:
    """Note 26 calls one item non-recurring, but the answer says that no note does."""
    answer = answer_question(T2, tcs, SavedClient())
    assert "do not describe any" not in answer.headline


@pytest.mark.xfail(reason=f"{NO_UNIT} {CRORE_IN_HEADING}", strict=True)
def test_t1_with_the_program_of_the_real_run(tcs) -> None:
    answer = answer_question(T1, tcs, SavedClient(T1_PROGRAM))
    assert answer.status == "verified"
    shown = {result.name: result.display for result in answer.results}
    assert (shown["answer"], shown["reported"]) == ("7.17%", "0.24%")


@pytest.mark.xfail(reason=GLUED, strict=True)
@pytest.mark.parametrize(
    ("page", "metric", "value"),
    [(1, "total_assets", "182372"), (1, "total_current_assets", "135705"),
     (1, "total_current_liabilities", "60914")],
)  # fmt: skip
def test_balance_sheet_totals(tcs, page: int, metric: str, value: str) -> None:
    assert [c.value for c in on_page(tcs, page, metric, "FY2026")] == [Decimal(value)]


@pytest.mark.xfail(
    reason="The vocabulary has 'net cash generated from operating activities' but TCS prints "
    "'Net cash flows generated from operating activities'.",
    strict=True,
)
def test_operating_cash_is_recognised(tcs) -> None:
    assert [c.value for c in on_page(tcs, 6, "operating_cash", "FY2026")] == [Decimal(52094)]


def test_the_registry_holds_the_only_company_facts() -> None:
    entries = json.loads((ROOT / "data" / "registry.json").read_text(encoding="utf-8"))
    entry = next(e for e in entries if e["id"] == DOC)
    assert (entry["demo_pages"], entry["printed_offset"]) == ([1, 2, 6, 61, 62], 0)
