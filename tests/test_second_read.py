"""Tests for labels and the second read, on a small made-up PDF."""

from decimal import Decimal

import pytest

from core.models import Cell
from ingest.cli import build_page
from ingest.enrich import EnrichedTable, note_labels
from ingest.second_read import missed_numbers, second_read
from ingest.store import RegistryEntry

ENTRY = RegistryEntry(
    id="small", company="Test", title="Test", basis="consolidated", currency="INR",
    printed_offset=0, demo_pages=[1], source_url="https://example.com",
)  # fmt: skip


@pytest.fixture
def table(small_pdf) -> EnrichedTable:
    tables, problems = build_page(small_pdf.page, small_pdf.words, ENTRY)
    assert problems == []
    return tables[0]


def pick(table: EnrichedTable, label: str, period: str = "FY2026") -> Cell:
    found = [
        c for c in table.cells if c.row_label.startswith(label) and c.period == period
    ]
    assert len(found) == 1, (label, [c.row_label for c in table.cells])
    return found[0]


def test_correct_cells_pass_every_check(table) -> None:
    numeric = [c for c in table.cells if c.value is not None]
    assert len(numeric) == 11
    assert [c.id for c in numeric if not c.all_ok] == []


def test_a_value_from_the_next_row_fails_row_ok(small_pdf, table) -> None:
    cell, below = pick(table, "Current tax"), pick(table, "A very long label")
    wrong = cell.model_copy(update={"value": below.value, "bbox": below.bbox})
    checked = second_read([wrong], small_pdf.words, table.layout)[0]
    assert (checked.value_ok, checked.row_ok, checked.col_ok) == (True, False, True)


def test_a_value_from_the_other_year_fails_col_ok(small_pdf, table) -> None:
    cell, before = pick(table, "Revenue"), pick(table, "Revenue", "FY2025")
    wrong = cell.model_copy(update={"value": before.value, "bbox": before.bbox})
    checked = second_read([wrong], small_pdf.words, table.layout)[0]
    assert (checked.value_ok, checked.row_ok, checked.col_ok) == (True, True, False)


def test_a_misread_value_fails_value_ok(small_pdf, table) -> None:
    wrong = pick(table, "Revenue").model_copy(update={"value": Decimal(1501)})
    checked = second_read([wrong], small_pdf.words, table.layout)[0]
    assert (checked.value_ok, checked.row_ok, checked.col_ok) == (False, True, True)


def test_an_unknown_period_never_passes_col_ok(small_pdf, table) -> None:
    wrong = pick(table, "Revenue").model_copy(update={"period": "unknown"})
    assert second_read([wrong], small_pdf.words, table.layout)[0].col_ok is False


def test_a_number_missing_from_the_cells_is_reported(small_pdf, table) -> None:
    fewer = [c for c in table.cells if c.raw_text != "1,500"]
    box = small_pdf.page.tables[0].bbox
    assert missed_numbers(fewer, small_pdf.words, table.layout, box) == ["1,500"]


def test_labels_sections_and_units(table) -> None:
    revenue = pick(table, "Revenue")
    assert revenue.col_path == "Year ended March 31, > 2026"
    assert (revenue.unit, revenue.currency, revenue.metric) == (
        "INR crore",
        "INR",
        "revenue",
    )
    assert table.table.title == "The table below was made up for a test:"
    assert pick(table, "Current tax").section == "Tax expense:"


def test_exceptional_section_ends_at_the_next_profit_line(table) -> None:
    law, profit = pick(table, "Cost of a new law"), pick(table, "Profit before tax")
    assert (law.section, law.metric) == ("Exceptional items", "exceptional_item")
    assert (profit.section, profit.metric) == ("", "profit_before_tax")


def test_a_dash_keeps_its_text_and_has_no_value(table) -> None:
    dash = pick(table, "Cost of a new law", "FY2025")
    assert (dash.raw_text, dash.value) == ("-", None)
    assert (dash.value_ok, dash.row_ok, dash.col_ok) == (None, None, None)


def test_the_note_column_becomes_references_and_not_cells(table) -> None:
    law = pick(table, "Cost of a new law")
    assert law.row_label == "Cost of a new law"
    refs = {(r.label, r.link_type) for r in table.refs if r.cell_id == law.id}
    assert refs == {("2.2", "reference"), ("2.2", "exceptional"), ("*", "marker")}
    assert "2.1" not in {c.raw_text for c in table.cells}


def test_note_numbers_in_text() -> None:
    assert note_labels("Costs (Refer to note 2.20.1)") == ["2.20.1"]
    assert note_labels("Costs (refer notes 2.2, 2.4 and 3)") == ["2.2", "2.4", "3"]
    assert note_labels("Costs of 2.5") == []
