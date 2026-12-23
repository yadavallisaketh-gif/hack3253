"""Read the tables of one PDF page.

Docling runs in its own process for each page, so its memory is given back when the page is
done. If it fails, pdfplumber's simpler table finder is tried and the result says so.
Every box leaves this file as page fractions with a top left origin.
"""

import argparse
import logging
import os
import subprocess
import sys
import tempfile
import time
from importlib.metadata import version
from pathlib import Path
from typing import Any

import pdfplumber
from pydantic import BaseModel

from core.models import BBox

log = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]
PAGE_TIMEOUT_SECONDS = 900
MIN_FONT_SIZE = 2.0  # Smaller text is invisible on the page.


class ParseError(RuntimeError):
    """A page could not be read. The message says why."""


class Word(BaseModel):
    """One printed word, in page fractions."""

    text: str
    box: BBox
    bold: bool = False
    italic: bool = False

    @property
    def mid_x(self) -> float:
        return (self.box.x0 + self.box.x1) / 2

    @property
    def mid_y(self) -> float:
        return (self.box.y0 + self.box.y1) / 2

    @property
    def height(self) -> float:
        return self.box.y1 - self.box.y0


class ParsedCell(BaseModel):
    """One cell of the grid. `row` and `col` count from 0, as the parser gives them."""

    row: int
    col: int
    row_span: int = 1
    col_span: int = 1
    text: str
    bbox: BBox | None = None
    column_header: bool = False
    row_section: bool = False


class ParsedTable(BaseModel):
    bbox: BBox
    rows: int
    cols: int
    cells: list[ParsedCell]


class ParsedPage(BaseModel):
    pdf_page: int
    parser: str
    tables: list[ParsedTable]
    fallback_reason: str = ""
    seconds: float = 0
    peak_mb: float = 0


# ---- Geometry -------------------------------------------------------------------------------


def to_fractions(
    left: float,
    top: float,
    right: float,
    bottom: float,
    origin: str,
    width: float,
    height: float,
) -> BBox:
    """Convert a box in points to page fractions with a top left origin.

    With a bottom left origin, y grows upwards, so both y values are flipped.
    """
    if origin == "BOTTOMLEFT":
        top, bottom = height - top, height - bottom
    elif origin != "TOPLEFT":
        raise ValueError(
            f"Unknown box origin {origin!r}. Expected TOPLEFT or BOTTOMLEFT."
        )

    def fraction(value: float, size: float) -> float:
        return min(1.0, max(0.0, value / size))

    y0, y1 = sorted((fraction(top, height), fraction(bottom, height)))
    x0, x1 = sorted((fraction(left, width), fraction(right, width)))
    return BBox(x0=x0, y0=y0, x1=x1, y1=y1)


def union(boxes: list[BBox]) -> BBox:
    """Return the smallest box around all the given boxes."""
    return BBox(
        x0=min(b.x0 for b in boxes), y0=min(b.y0 for b in boxes),
        x1=max(b.x1 for b in boxes), y1=max(b.y1 for b in boxes),
    )  # fmt: skip


def words_in(box: BBox, words: list[Word], margin: float = 0.0015) -> list[Word]:
    """Return the words whose centre is inside the box."""
    return [
        w
        for w in words
        if box.x0 - margin <= w.mid_x <= box.x1 + margin
        and box.y0 - margin <= w.mid_y <= box.y1 + margin
    ]


def snap_to_words(box: BBox, words: list[Word]) -> BBox:
    """Fit a loose parser box tightly around the words it covers. Text is never looked at."""
    inside = words_in(box, words)
    return union([w.box for w in inside]) if inside else box


def group_lines(words: list[Word]) -> list[list[Word]]:
    """Group words into printed lines, top to bottom and left to right."""
    lines: list[list[Word]] = []
    for word in sorted(words, key=lambda w: (w.mid_y, w.box.x0)):
        if lines:
            middle = sum(w.mid_y for w in lines[-1]) / len(lines[-1])
            if abs(word.mid_y - middle) <= 0.5 * word.height:
                lines[-1].append(word)
                continue
        lines.append([word])
    return [sorted(line, key=lambda w: w.box.x0) for line in lines]


# ---- pdfplumber -----------------------------------------------------------------------------


def read_words(page: Any) -> list[Word]:
    """Return every visible word on a pdfplumber page."""
    left, top, right, bottom = page.bbox
    visible = page.filter(
        lambda o: o["object_type"] != "char" or o["size"] >= MIN_FONT_SIZE
    )
    found = visible.extract_words(x_tolerance_ratio=0.15, extra_attrs=["fontname"])
    return [
        Word(
            text=w["text"],
            box=to_fractions(
                w["x0"] - left, w["top"] - top, w["x1"] - left, w["bottom"] - top,
                "TOPLEFT", right - left, bottom - top,
            ),
            bold="bold" in w["fontname"].lower(),
            italic="italic" in w["fontname"].lower() or "oblique" in w["fontname"].lower(),
        )
        for w in found
    ]  # fmt: skip


def _plumber_tables(pdf: Path, pdf_page: int) -> list[ParsedTable]:
    with pdfplumber.open(pdf) as doc:
        page = doc.pages[pdf_page - 1]
        left, top, right, bottom = page.bbox

        def box(points: tuple[float, float, float, float]) -> BBox:
            x0, y0, x1, y1 = points
            return to_fractions(
                x0 - left,
                y0 - top,
                x1 - left,
                y1 - top,
                "TOPLEFT",
                right - left,
                bottom - top,
            )

        text = {"vertical_strategy": "text", "horizontal_strategy": "text"}
        tables = []
        for found in page.find_tables() or page.find_tables(table_settings=text):
            cells = [
                ParsedCell(
                    row=r,
                    col=c,
                    text=(value or "").replace("\n", " "),
                    bbox=box(points),
                )
                for r, (row, values) in enumerate(
                    zip(found.rows, found.extract(), strict=True)
                )
                for c, (points, value) in enumerate(zip(row.cells, values, strict=True))
                if points is not None and value
            ]
            cols = max((len(row.cells) for row in found.rows), default=0)
            tables.append(
                ParsedTable(
                    bbox=box(found.bbox), rows=len(found.rows), cols=cols, cells=cells
                )
            )
        return tables


# ---- Docling --------------------------------------------------------------------------------


def _docling_tables(pdf: Path, pdf_page: int) -> list[ParsedTable]:
    # Imported here so that only the page's own process pays for the memory.
    from docling.datamodel.accelerator_options import (
        AcceleratorDevice,
        AcceleratorOptions,
    )
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions(do_ocr=False, do_table_structure=True)
    options.accelerator_options = AcceleratorOptions(
        device=AcceleratorDevice.CPU, num_threads=min(4, os.cpu_count() or 1)
    )
    converter = DocumentConverter(
        allowed_formats=[InputFormat.PDF],
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)},
    )
    document = converter.convert(pdf, page_range=(pdf_page, pdf_page)).document
    size = document.pages[pdf_page].size

    def box(b: Any) -> BBox:
        return to_fractions(
            b.l, b.t, b.r, b.b, b.coord_origin.value, size.width, size.height
        )

    return [
        ParsedTable(
            bbox=box(table.prov[0].bbox),
            rows=table.data.num_rows,
            cols=table.data.num_cols,
            cells=[
                ParsedCell(
                    row=c.start_row_offset_idx,
                    col=c.start_col_offset_idx,
                    row_span=c.end_row_offset_idx - c.start_row_offset_idx,
                    col_span=c.end_col_offset_idx - c.start_col_offset_idx,
                    text=c.text.strip(),
                    bbox=box(c.bbox) if c.bbox else None,
                    column_header=c.column_header,
                    row_section=c.row_section,
                )
                for c in table.data.table_cells
            ],
        )
        for table in document.tables
        if table.prov
    ]


# ---- One process per page -------------------------------------------------------------------


def parser_name(parser: str) -> str:
    """Return the parser's name with its installed version."""
    return f"{parser} {version(parser)}"


def _peak_mb() -> float:
    """Return this process's highest memory use so far, in MB."""
    if sys.platform == "win32":
        import psutil  # Installed with Docling.

        return psutil.Process().memory_info().peak_wset / 2**20
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (2**20 if sys.platform == "darwin" else 2**10)


def _run_child(pdf: Path, pdf_page: int, parser: str) -> ParsedPage:
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "page.json"
        command = [
            sys.executable,
            "-m",
            "ingest.parse",
            str(pdf),
            str(pdf_page),
            str(out),
        ]
        try:
            done = subprocess.run(
                [*command, "--parser", parser], cwd=ROOT, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=PAGE_TIMEOUT_SECONDS, check=False,
            )  # fmt: skip
        except subprocess.TimeoutExpired as error:
            raise ParseError(
                f"{parser} took over {PAGE_TIMEOUT_SECONDS} seconds"
            ) from error
        if done.returncode != 0 or not out.exists():
            lines = done.stderr.strip().splitlines()
            raise ParseError(
                lines[-1] if lines else f"{parser} stopped, code {done.returncode}"
            )
        return ParsedPage.model_validate_json(out.read_text(encoding="utf-8"))


def parse_page(pdf: Path, pdf_page: int) -> ParsedPage:
    """Read one page in a separate process. Fall back to pdfplumber if Docling fails."""
    pdf = pdf.resolve()
    try:
        return _run_child(pdf, pdf_page, "docling")
    except ParseError as error:
        log.warning("Page %d: Docling failed (%s). Trying pdfplumber.", pdf_page, error)
        page = _run_child(pdf, pdf_page, "pdfplumber")
        page.fallback_reason = str(error)
        return page


def _child_main() -> None:
    args = argparse.ArgumentParser(description="Read one page. Used by ingest.cli.")
    args.add_argument("pdf", type=Path)
    args.add_argument("pdf_page", type=int)
    args.add_argument("out", type=Path)
    args.add_argument("--parser", choices=["docling", "pdfplumber"], default="docling")
    given = args.parse_args()
    started = time.perf_counter()
    read = _docling_tables if given.parser == "docling" else _plumber_tables
    tables = read(given.pdf, given.pdf_page)
    page = ParsedPage(
        pdf_page=given.pdf_page,
        parser=parser_name(given.parser),
        tables=tables,
        seconds=round(time.perf_counter() - started, 1),
        peak_mb=round(_peak_mb()),
    )
    given.out.write_text(page.model_dump_json(), encoding="utf-8")


if __name__ == "__main__":
    _child_main()
