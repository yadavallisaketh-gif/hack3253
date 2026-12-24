"""Filings whose PDF hides a currency sign or bold type. Every text here is made up."""

import pytest

from core.models import BBox
from core.vocabulary import unit_of
from ingest.columns import column_paths, is_unit_note
from ingest.notes import read_notes
from ingest.parse import Word

LINE = 0.013
MARGIN, TEXT, INNER, INNER_TEXT = 0.10, 0.125, 0.15, 0.175
RUNNING = "The group kept to the same policy as before"


def print_line(top: float, *parts: tuple[float, str], bold: bool = False) -> list[Word]:
    """Print each part from its own left edge. A letter is 0.006 wide."""
    words = []
    for left, text in parts:
        for word in text.split():
            right = left + 0.006 * len(word)
            box = BBox(x0=left, y0=top, x1=right, y1=top + 0.0107)
            words.append(Word(text=word, box=box, bold=bold))
            left = right + 0.004
    return words


def page(*lines: list[tuple[float, str]] | None) -> list[Word]:
    """Print the lines one below the other. None leaves a blank line."""
    words, top = [], 0.1
    for line in lines:
        words += print_line(top, *line) if line else []
        top += LINE
    return words


def notes_of(words: list[Word]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for note in read_notes(words, [], doc_id="made", pdf_page=1).notes:
        found.setdefault(note.label, []).append(note.text)
    return found


# Units ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["( crore)", "(crore)", "Statement of profit ( crore) Note"])
def test_a_missing_sign_is_filled_from_the_registry(text: str) -> None:
    assert unit_of(text, "INR") == ("INR crore", "INR")


@pytest.mark.parametrize("currency", ["", "unknown", "USD"])
def test_without_a_fitting_currency_the_unit_stays_unknown(currency: str) -> None:
    assert unit_of("( crore)", currency) == ("unknown", "unknown")
    assert unit_of("( crore)") == ("unknown", "unknown")


@pytest.mark.parametrize("text", ["", "( lakh)", "net of cash of 130 crore) paid", "crore"])
def test_other_text_does_not_become_crore(text: str) -> None:
    assert unit_of(text, "INR") == ("unknown", "unknown")


def test_a_printed_currency_wins_over_the_registry() -> None:
    assert unit_of("(In US$ million)", "INR") == ("USD million", "USD")


# Headings ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["( crore)", "(crore)", "crore)", "(", "(\u20b9 crore)", "(US$ million)"])
def test_text_that_is_only_a_unit(text: str) -> None:
    assert is_unit_note(text)


@pytest.mark.parametrize("text", ["2026", "Total", "Crore Limited", "Level 1", "(1)", "%", "US$"])
def test_text_that_is_more_than_a_unit(text: str) -> None:
    assert not is_unit_note(text)


def test_a_unit_is_never_part_of_a_heading() -> None:
    header = [
        *print_line(0.10, (0.80, "("), (0.82, "crore)")),
        *print_line(0.12, (0.60, "Year ended"), (0.80, "Year ended")),
        *print_line(0.14, (0.60, "2026"), (0.80, "2025")),
    ]
    extents = {
        2: BBox(x0=0.60, y0=0.2, x1=0.68, y1=0.9), 3: BBox(x0=0.80, y0=0.2, x1=0.88, y1=0.9)
    }  # fmt: skip
    assert column_paths(header, extents, []) == {2: ["Year ended", "2026"], 3: ["Year ended", "2025"]}


# Notes --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("mark", ["7)", "7.", "7"])
def test_a_note_number_in_the_margin_starts_a_note(mark: str) -> None:
    words = page(
        [(MARGIN, mark), (TEXT, "In July the group closed a plant.")], [(TEXT, RUNNING)],
        [(TEXT, "29 older plants stay open.")], None, [(TEXT, "This cost is non-recurring.")],
    )  # fmt: skip
    assert notes_of(words) == {
        "7": [
            "In July the group closed a plant.", f"{RUNNING} 29 older plants stay open.",
            "This cost is non-recurring.",
        ]
    }  # fmt: skip


def test_the_next_note_starts_after_the_last_one_and_may_have_a_heading() -> None:
    words = page(
        [(MARGIN, "7)"), (TEXT, f"{RUNNING}.")], [(TEXT, f"{RUNNING}.")], None,
        [(MARGIN, "8)"), (TEXT, "Dividends")], None, [(TEXT, f"{RUNNING}.")],
    )  # fmt: skip
    assert notes_of(words) == {"7": [f"{RUNNING}."] * 2, "8": ["8) Dividends", f"{RUNNING}."]}


@pytest.mark.parametrize("mark", ["{})", "{}.", "{}"])
@pytest.mark.parametrize("left", [(INNER, INNER_TEXT), (TEXT, INNER), (MARGIN, TEXT)])
@pytest.mark.parametrize("blank", [True, False])
def test_a_numbered_list_inside_a_note_starts_no_note(
    mark: str, left: tuple[float, float], blank: bool
) -> None:
    """Also when the list stands in the margin itself: it starts again at 1."""
    number, text = left
    items = [[(number, mark.format(n)), (text, f"Item {n} was sold.")] for n in (1, 2, 3)]
    gap = [None] if blank else []
    words = page(
        [(MARGIN, "7)"), (TEXT, RUNNING)], *[[(TEXT, RUNNING)]] * 4, *gap,
        items[0], *gap, items[1], *gap, items[2],
    )  # fmt: skip
    assert set(notes_of(words)) == {"7"}


def test_a_list_carried_over_from_the_page_before_starts_no_note() -> None:
    words = page(
        [(TEXT, f"{RUNNING}.")], [(TEXT, f"{RUNNING}.")], None,
        [(INNER, "3)"), (INNER_TEXT, "Item 3 was sold.")], None,
        [(INNER, "4)"), (INNER_TEXT, "Item 4 was sold.")],
    )  # fmt: skip
    assert set(notes_of(words)) == {"unknown"}


def test_a_bold_number_still_starts_a_note_wherever_it_stands() -> None:
    words = print_line(0.1, (TEXT, "2.2 New law"), bold=True) + print_line(0.13, (TEXT, f"{RUNNING}."))
    assert notes_of(words) == {"2.2": ["2.2 New law", f"{RUNNING}."]}
