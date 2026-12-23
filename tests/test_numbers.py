"""Tests for reading numbers, ids and data shapes."""

import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from core.ids import amount_id, cell_id, note_id, parse_cell_id, table_id
from core.models import BBox, Cell
from core.numbers import is_dash, parse_number, split_markers

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1,78,650", "178650"),
        ("(1,246)", "-1246"),
        ("-1,246", "-1246"),
        ("\u22121,246", "-1246"),
        ("71.58", "71.58"),
        ("  4,322  ", "4322"),
        ("\u20b91,289", "1289"),
        ("\u20b9 1,289", "1289"),
        ("(\u20b9 5)", "-5"),
        ("411,28,14,745", "4112814745"),
        ("1,234,567", "1234567"),
        ("416", "416"),
        ("(1)", "-1"),
        ("0", "0"),
        ("0.50", "0.50"),
        ("1,289*", "1289"),
        ("1,289 #", "1289"),
        ("1,289(1)", "1289"),
        ("(1,246) (2)", "-1246"),
        ("12.5%", "12.5"),
    ],
)
def test_numbers_are_read_exactly(text: str, expected: str) -> None:
    assert parse_number(text) == Decimal(expected)


@pytest.mark.parametrize(
    "text",
    [
        "\u2014", "-", "\u2013", "", "   ", "*", "2.20.1", "2.2, 2.4.2 and 2.21", "March 31, 2026",
        "Total income", "(1,246", "1,246)", "1,2,3", "12,34", "-(5)", "060408", "1 2", "()", "N/A", "- 199", "5.7 years",
    ],
)  # fmt: skip
def test_anything_else_is_none(text: str) -> None:
    assert parse_number(text) is None


def test_dash_is_told_apart_from_blank_and_text() -> None:
    assert is_dash("\u2014") and is_dash(" - ")
    assert not is_dash("") and not is_dash("-5") and not is_dash("n/a")


def test_markers_are_split_from_labels() -> None:
    assert split_markers("Other income (1)*") == ("Other income", ["(1)", "*"])
    assert split_markers("Basic (in shares)") == ("Basic (in shares)", [])
    assert split_markers("*") == ("*", [])


def test_ids_round_trip() -> None:
    made = cell_id("abc26c", 3, 1, 23, 1)
    assert made == "abc26c:p3:t1:r23:c1"
    assert parse_cell_id(made) == ("abc26c", 3, 1, 23, 1)
    assert table_id("abc26c", 3, 1) == "abc26c:p3:t1"
    assert amount_id(note_id("abc26c", 41, 2, 3), 1) == "abc26c:p41:n2:s3:a1"


@pytest.mark.parametrize(
    "text", ["abc:p0:t1:r1:c1", "abc:p1:t1:r1", "x abc:p1:t1:r1:c1", ""]
)
def test_bad_ids_are_refused(text: str) -> None:
    assert parse_cell_id(text) is None


def test_ids_count_from_one() -> None:
    with pytest.raises(ValueError, match="row must be 1 or more"):
        cell_id("abc", 1, 1, 0, 1)


def test_a_filing_value_can_never_be_a_float() -> None:
    with pytest.raises(ValidationError, match="never float"):
        Cell(id="a", table_id="t", row=1, col=1, value=1.5)


def test_boxes_must_be_page_fractions() -> None:
    with pytest.raises(ValidationError):
        BBox(x0=0, y0=0, x1=120, y1=1)


def test_core_never_imports_the_laptop_only_tools() -> None:
    names = [
        f"core.{p.stem}" for p in (ROOT / "core").glob("*.py") if p.stem != "__init__"
    ]
    code = (
        f"import sys, {', '.join(names)}\n"
        "bad = {'docling', 'pdfplumber', 'torch', 'pypdfium2', 'ingest'} & set(sys.modules)\n"
        "sys.exit(f'core imported {bad}' if bad else 0)"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
