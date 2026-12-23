"""Tests for boxes, column headings and the fallback parser."""

from pathlib import Path

import pytest

from core.models import BBox
from ingest import parse
from ingest.columns import column_paths
from ingest.parse import ParsedPage, ParseError, Word, snap_to_words, to_fractions


def word(text: str, x0: float, x1: float, y: float = 0.1) -> Word:
    return Word(text=text, box=BBox(x0=x0, y0=y, x1=x1, y1=y + 0.01))


def test_top_left_box() -> None:
    box = to_fractions(50, 80, 100, 160, "TOPLEFT", 500, 800)
    assert box.as_list() == [0.1, 0.1, 0.2, 0.2]


def test_bottom_left_box_is_flipped() -> None:
    # The same place on the page, measured from the bottom: 800 - 80 and 800 - 160.
    box = to_fractions(50, 720, 100, 640, "BOTTOMLEFT", 500, 800)
    assert box.as_list() == [0.1, 0.1, 0.2, 0.2]


def test_unknown_origin_is_refused() -> None:
    with pytest.raises(ValueError, match="Unknown box origin"):
        to_fractions(0, 0, 1, 1, "CENTRE", 10, 10)


def test_a_loose_box_is_fitted_to_its_own_word_only() -> None:
    words = [word("1,234", 0.50, 0.55), word("9,999", 0.70, 0.75)]
    fitted = snap_to_words(BBox(x0=0.51, y0=0.098, x1=0.56, y1=0.112), words)
    assert fitted == words[0].box


def test_a_box_over_no_words_is_left_alone() -> None:
    box = BBox(x0=0.1, y0=0.8, x1=0.2, y1=0.9)
    assert snap_to_words(box, [word("1", 0.5, 0.6)]) == box


def extents(*edges: tuple[float, float]) -> dict[int, BBox]:
    return {
        i: BBox(x0=a, y0=0.3, x1=b, y1=0.9) for i, (a, b) in enumerate(edges, start=1)
    }


FOUR = extents((0.50, 0.56), (0.60, 0.66), (0.70, 0.76), (0.80, 0.86))


def test_merged_headings_cover_every_column_below_them() -> None:
    header = [word("Gratuity", 0.55, 0.61, 0.1), word("Pension", 0.75, 0.81, 0.1)]
    header += [
        word(year, box.x0, box.x1, 0.2)
        for year, box in zip(["2026", "2025"] * 2, FOUR.values(), strict=True)
    ]
    assert column_paths(header, FOUR, []) == {
        1: ["Gratuity", "2026"], 2: ["Gratuity", "2025"],
        3: ["Pension", "2026"], 4: ["Pension", "2025"],
    }  # fmt: skip


def test_a_heading_over_one_column_is_not_given_to_its_neighbours() -> None:
    header = [word("Plant", 0.60, 0.66, 0.1)]
    header += [
        word(n, b.x0, b.x1, 0.2) for n, b in zip("ABCD", FOUR.values(), strict=True)
    ]
    assert column_paths(header, FOUR, []) == {
        1: ["A"],
        2: ["Plant", "B"],
        3: ["C"],
        4: ["D"],
    }


def test_a_merged_heading_may_overhang_both_sides() -> None:
    header = [word("Ended", 0.48, 0.59, 0.1), word("2026", 0.52, 0.56, 0.2)]
    header.append(word("2025", 0.67, 0.70, 0.2))
    assert column_paths(header, extents((0.50, 0.56), (0.65, 0.70)), []) == {
        1: ["Ended", "2026"], 2: ["Ended", "2025"],
    }  # fmt: skip


def test_a_heading_printed_beside_its_numbers_is_still_found() -> None:
    header = [word("2026", 0.46, 0.485), word("2025", 0.60, 0.63)]
    assert column_paths(header, extents((0.50, 0.55), (0.60, 0.65)), []) == {
        1: ["2026"], 2: ["2025"],
    }  # fmt: skip


def test_pdfplumber_is_tried_and_recorded_when_docling_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake(pdf: Path, pdf_page: int, parser: str) -> ParsedPage:
        if parser == "docling":
            raise ParseError("out of memory")
        return ParsedPage(pdf_page=pdf_page, parser="pdfplumber 1", tables=[])

    monkeypatch.setattr(parse, "_run_child", fake)
    page = parse.parse_page(Path("any.pdf"), 1)
    assert page.parser == "pdfplumber 1"
    assert page.fallback_reason == "out of memory"


def test_the_fallback_parser_reads_numbers_in_its_own_process(small_pdf) -> None:
    page = parse._run_child(small_pdf.path, 1, "pdfplumber")
    texts = {c.text for t in page.tables for c in t.cells}
    assert page.parser.startswith("pdfplumber ")
    assert any("1,500" in text for text in texts)
