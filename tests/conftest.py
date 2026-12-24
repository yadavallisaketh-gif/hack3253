"""A small made-up statement, printed as a PDF, so tests need neither a filing nor Docling."""

from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path
from typing import Any

import pytest

# The website's own tests must still run where only requirements.txt is installed.
HAS_INGEST_TOOLS = all(
    find_spec(name) for name in ("pdfplumber", "pypdfium2", "reportlab")
)
collect_ignore = (
    []
    if HAS_INGEST_TOOLS
    else ["test_drawn_signs.py", "test_geometry.py", "test_second_read.py", "test_store.py"]
)


def pytest_report_header() -> str | None:
    if HAS_INGEST_TOOLS:
        return None
    return "Ingest tests are left out: install requirements-ingest.txt to run them."


WIDTH, HEIGHT = 595, 842
LABEL_X, NOTE_X, NOW_RIGHT, BEFORE_RIGHT = 60, 300, 440, 540
FONT_SIZE, FIRST_Y, STEP = 8, 700, 14

# label, note, this year, last year. Rows with only a label are headings.
ROWS = [
    ("Revenue from operations", "2.1", "1,500", "1,200"),
    ("Exceptional items", "", "", ""),
    ("Cost of a new law*", "2.2", "90", "-"),
    ("Profit before tax", "", "(410)", "300"),
    ("Tax expense:", "", "", ""),
    ("   Current tax", "", "75", "60"),
    ("A very long label about returns that needs", "", "33", "44"),
    ("", "", "108", "104"),
]
WRAPPED_ROW, WRAPPED_TEXT = 6, "two printed lines"


@dataclass
class SmallPdf:
    path: Path
    words: list[Any]
    page: Any


@pytest.fixture(scope="session")
def small_pdf(tmp_path_factory: pytest.TempPathFactory) -> SmallPdf:
    import pdfplumber
    from reportlab.pdfgen import canvas

    from ingest.parse import (
        ParsedCell,
        ParsedPage,
        ParsedTable,
        read_words,
        to_fractions,
    )

    path = tmp_path_factory.mktemp("pdf") / "small.pdf"
    draw = canvas.Canvas(str(path), pagesize=(WIDTH, HEIGHT))
    cells: list[ParsedCell] = []

    def put(
        text: str, y: float, row: int, col: int, *, left: float = 0, right: float = 0
    ) -> None:
        plain = text.strip()
        if not plain:
            return
        width = draw.stringWidth(plain, "Helvetica", FONT_SIZE)
        x = left if left else right - width
        x += 8 if text.startswith(" ") else 0
        draw.drawString(x, y, plain)
        box = to_fractions(x, y + 7, x + width, y - 2, "BOTTOMLEFT", WIDTH, HEIGHT)
        cells.append(
            ParsedCell(row=row, col=col, text=plain, bbox=box, column_header=row < 2)
        )

    draw.setFont("Helvetica", FONT_SIZE)
    draw.drawString(LABEL_X, 790, "The table below was made up for a test:")
    draw.drawString(450, 760, "(In Rs. crore)")
    put("Particulars", 740, 0, 0, left=LABEL_X)
    put("Note No.", 740, 0, 1, left=NOTE_X)
    draw.drawString(440, 740, "Year ended March 31,")
    put("2026", 726, 1, 2, right=NOW_RIGHT)
    put("2025", 726, 1, 3, right=BEFORE_RIGHT)
    y = FIRST_Y
    for i, (label, note, now, before) in enumerate(ROWS):
        put(label, y, i + 2, 0, left=LABEL_X)
        put(note, y, i + 2, 1, left=NOTE_X)
        put(now, y, i + 2, 2, right=NOW_RIGHT)
        put(before, y, i + 2, 3, right=BEFORE_RIGHT)
        if i == WRAPPED_ROW:
            y -= 10
            draw.drawString(LABEL_X, y, WRAPPED_TEXT)
            cells[-3].text += f" {WRAPPED_TEXT}"
        y -= STEP
    draw.drawString(LABEL_X, y - 20, "* Explained in a footnote.")
    draw.setFont("Helvetica-Bold", FONT_SIZE)
    draw.drawString(LABEL_X, y - 60, "2.2 New law")
    draw.setFont("Helvetica", FONT_SIZE)
    draw.drawString(
        LABEL_X, y - 80, "This is a non-recurring charge. It is shown on its own."
    )
    draw.save()

    box = to_fractions(55, 755, 545, y + 5, "BOTTOMLEFT", WIDTH, HEIGHT)
    table = ParsedTable(bbox=box, rows=len(ROWS) + 2, cols=4, cells=cells)
    with pdfplumber.open(path) as pdf:
        words = read_words(pdf.pages[0])
    return SmallPdf(
        path, words, ParsedPage(pdf_page=1, parser="test 1", tables=[table])
    )


@pytest.fixture(scope="session")
def filing():
    """The real filing, from the database in this repository."""
    from engine.filing import load_filing

    return load_filing("infy26c")
