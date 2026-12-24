"""Turn chosen pages of a filing into data/cellproof.db and page images.

Usage: python -m ingest.cli --doc <document id> --pages demo   (or 2,3 or all)
"""

import argparse
import hashlib
import logging
import sqlite3
import sys
import time
from pathlib import Path

import pdfplumber
from pydantic import BaseModel

from core.models import Cell, Document
from ingest.enrich import EnrichedTable, enrich_table
from ingest.notes import read_notes
from ingest.parse import ParsedPage, Word, parse_page, parser_name, read_words
from ingest.render import draw_debug, render_page
from ingest.second_read import missed_numbers, second_read
from ingest.store import RegistryEntry, connect, load_registry, save_document, save_page

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


class InputError(ValueError):
    """The command cannot run as asked. The message says what to do."""


class PageResult(BaseModel):
    """The counts printed for one page."""

    pdf_page: int
    tables: int
    cells: list[Cell]
    parser: str
    seconds: float
    peak_mb: float
    problems: list[str]

    @property
    def numeric(self) -> list[Cell]:
        return [c for c in self.cells if c.value is not None]


def choose_pages(text: str, demo: list[int], pdf_pages: int) -> list[int]:
    """Read `demo`, `all` or a list such as `2,3`. Pages are PDF pages."""
    if text == "all":
        return list(range(1, pdf_pages + 1))
    try:
        pages = demo if text == "demo" else [int(part) for part in text.split(",")]
    except ValueError as error:
        message = (
            f"--pages must be demo, all or numbers such as 2,3. You gave {text!r}."
        )
        raise InputError(message) from error
    bad = [str(p) for p in pages if not 1 <= p <= pdf_pages]
    if bad:
        raise InputError(
            f"No such page: {', '.join(bad)}. The PDF has pages 1 to {pdf_pages}."
        )
    return sorted(set(pages))


def build_page(
    parsed: ParsedPage, words: list[Word], entry: RegistryEntry
) -> tuple[list[EnrichedTable], list[str]]:
    """Label the cells of each table on a page and run the second read."""
    tables, problems, floor = [], [], 0.0
    for number, grid in enumerate(parsed.tables, start=1):
        found = enrich_table(
            grid, words, floor, doc_id=entry.id, pdf_page=parsed.pdf_page,
            printed_page=parsed.pdf_page - entry.printed_offset, number=number,
            parser=parsed.parser, filing_currency=entry.currency,
        )  # fmt: skip
        floor = grid.bbox.y1
        if found is None:
            continue  # A block of text such as signatures, with no numbers to store.
        found.cells = second_read(found.cells, words, found.layout)
        missed = missed_numbers(found.cells, words, found.layout, grid.bbox)
        if missed:
            problems.append(
                f"{found.table.id}: printed but not in any cell: {', '.join(missed)}"
            )
        tables.append(found)
    return tables, problems


def ingest_page(
    db: sqlite3.Connection,
    pdf: Path,
    pdf_page: int,
    words: list[Word],
    entry: RegistryEntry,
) -> PageResult:
    """Read, check, save and draw one page."""
    started = time.perf_counter()
    parsed = parse_page(pdf, pdf_page)
    tables, problems = build_page(parsed, words, entry)
    if parsed.fallback_reason:
        problems.append(
            f"Docling failed, pdfplumber was used: {parsed.fallback_reason}"
        )
    if not tables:
        problems.append("no table with numbers was found")
    kept = {t.table.id for t in tables}
    grids = [
        g
        for n, g in enumerate(parsed.tables, start=1)
        if f"{entry.id}:p{pdf_page}:t{n}" in kept
    ]
    cells = [c for t in tables for c in t.cells]
    notes = read_notes(words, grids, doc_id=entry.id, pdf_page=pdf_page)
    refs = [r for t in tables for r in t.refs]
    save_page(db, entry.id, pdf_page, [t.table for t in tables], cells, notes, refs)
    image = render_page(pdf, pdf_page, DATA / "pages" / entry.id / f"{pdf_page}.png")
    draw_debug(image, cells, ROOT / "debug" / entry.id / f"{pdf_page}.png")
    return PageResult(
        pdf_page=pdf_page, tables=len(tables), cells=cells, parser=parsed.parser,
        seconds=time.perf_counter() - started, peak_mb=parsed.peak_mb, problems=problems,
    )  # fmt: skip


def show(result: PageResult) -> None:
    numeric = result.numeric
    print(
        f"PDF page {result.pdf_page}: {result.tables} tables, {len(result.cells)} cells, "
        f"{len(numeric)} numeric | {result.parser} | {result.seconds:.0f} s, "
        f"peak {result.peak_mb:.0f} MB"
    )
    for check in ("value_ok", "row_ok", "col_ok"):
        passed = sum(bool(getattr(c, check)) for c in numeric)
        print(f"  {check:<8} {passed} passed, {len(numeric) - passed} failed")
    for c in numeric:
        if not c.all_ok:
            failed = [n for n in ("value_ok", "row_ok", "col_ok") if not getattr(c, n)]
            print(f"  CHECK {c.id} {c.row_label!r} {c.raw_text!r}: {', '.join(failed)}")
    for problem in result.problems:
        print(f"  NOTE {problem}")
    sys.stdout.flush()


def run(doc: str, pages_text: str) -> int:
    registry = load_registry(DATA / "registry.json")
    if doc not in registry:
        raise InputError(
            f"Unknown document {doc!r}. Choose one of: {', '.join(registry)}."
        )
    entry = registry[doc]
    pdf = DATA / "raw" / f"{doc}.pdf"
    if not pdf.exists():
        raise InputError(
            f"The PDF is missing: {pdf}\nRun this first: python data/download.py {doc}"
        )

    results = []
    with pdfplumber.open(pdf) as opened:
        pages = choose_pages(pages_text, entry.demo_pages, len(opened.pages))
        db = connect(DATA / "cellproof.db")
        try:
            document = Document(
                **entry.model_dump(exclude={"demo_pages", "filing_defined_metrics"}),
                sha256=hashlib.sha256(pdf.read_bytes()).hexdigest(),
                pdf_pages=len(opened.pages), parser_version=parser_name("docling"),
            )  # fmt: skip
            save_document(db, document)
            for pdf_page in pages:
                words = read_words(opened.pages[pdf_page - 1])
                opened.pages[pdf_page - 1].close()
                results.append(ingest_page(db, pdf, pdf_page, words, entry))
                show(results[-1])
        finally:
            db.close()

    numeric = [c for r in results for c in r.numeric]
    print(
        f"Total: {len(numeric)} numeric cells, {sum(c.all_ok for c in numeric)} pass all checks."
    )
    empty = [str(r.pdf_page) for r in results if not r.tables]
    if empty:
        print(f"No table with numbers on PDF page {', '.join(empty)}.", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build data/cellproof.db from a filing."
    )
    parser.add_argument(
        "--doc", required=True, help="document id from data/registry.json"
    )
    parser.add_argument(
        "--pages", default="demo", help="demo, all, or PDF pages such as 2,3"
    )
    given = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="  %(levelname)s %(message)s")
    logging.getLogger("pdfminer").setLevel(logging.ERROR)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(
            encoding="utf-8"
        )  # Windows consoles may not print the rupee sign.
    try:
        return run(given.doc, given.pages)
    except (InputError, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
