"""Save pages in the SQLite database. Saving a page again replaces it, so nothing is doubled."""

import json
import logging
import sqlite3
from pathlib import Path

from pydantic import BaseModel

from core.models import UNKNOWN, Basis, Cell, Document, Table
from ingest.enrich import NoteRef
from ingest.notes import PageNotes

log = logging.getLogger(__name__)

# `note_refs` is the one table that is not in MASTER_CONTEXT.md. It keeps what the "Note No."
# column says, so links appear even when the note's own page is added later.
SCHEMA = """
CREATE TABLE IF NOT EXISTS documents(
    id TEXT PRIMARY KEY, company TEXT NOT NULL, title TEXT NOT NULL, basis TEXT NOT NULL,
    currency TEXT NOT NULL, source_url TEXT NOT NULL, sha256 TEXT NOT NULL,
    pdf_pages INTEGER NOT NULL, printed_offset INTEGER NOT NULL, parser_version TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tables(
    id TEXT PRIMARY KEY, doc_id TEXT NOT NULL REFERENCES documents(id), pdf_page INTEGER NOT NULL,
    printed_page INTEGER NOT NULL, title TEXT NOT NULL, statement TEXT NOT NULL, unit TEXT NOT NULL,
    currency TEXT NOT NULL, parser TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cells(
    id TEXT PRIMARY KEY, table_id TEXT NOT NULL REFERENCES tables(id) ON DELETE CASCADE,
    row INTEGER NOT NULL, col INTEGER NOT NULL, section TEXT NOT NULL, row_label TEXT NOT NULL,
    col_path TEXT NOT NULL, raw_text TEXT NOT NULL, value TEXT, unit TEXT NOT NULL,
    currency TEXT NOT NULL, period TEXT NOT NULL, metric TEXT NOT NULL, bbox TEXT,
    value_ok INTEGER, row_ok INTEGER, col_ok INTEGER, manual_fix INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS notes(
    id TEXT PRIMARY KEY, doc_id TEXT NOT NULL REFERENCES documents(id), pdf_page INTEGER NOT NULL,
    label TEXT NOT NULL, sentence_no INTEGER NOT NULL, text TEXT NOT NULL, bbox TEXT NOT NULL,
    cues TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS note_amounts(
    id TEXT PRIMARY KEY, note_id TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    raw_text TEXT NOT NULL, value TEXT NOT NULL, unit TEXT NOT NULL, currency TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cell_notes(
    cell_id TEXT NOT NULL REFERENCES cells(id) ON DELETE CASCADE,
    note_id TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    link_type TEXT NOT NULL CHECK (link_type IN ('reference', 'marker', 'exceptional')),
    PRIMARY KEY (cell_id, note_id, link_type));
CREATE TABLE IF NOT EXISTS runs(
    id TEXT PRIMARY KEY, doc_id TEXT NOT NULL, question TEXT NOT NULL, intent TEXT, program TEXT,
    results TEXT, operands TEXT, gates TEXT, status TEXT, model TEXT, prompt_version TEXT,
    saved_from_cache INTEGER, latency_ms INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS note_refs(
    cell_id TEXT NOT NULL REFERENCES cells(id) ON DELETE CASCADE, label TEXT NOT NULL,
    link_type TEXT NOT NULL, PRIMARY KEY (cell_id, label, link_type));
"""


class DefinedMetric(BaseModel):
    metric: str
    pdf_page: int


class RegistryEntry(BaseModel):
    """One filing in data/registry.json."""

    id: str
    company: str
    title: str
    basis: Basis
    currency: str = UNKNOWN
    printed_offset: int
    demo_pages: list[int]
    filing_defined_metrics: list[DefinedMetric] = []
    source_url: str


def load_registry(path: Path) -> dict[str, RegistryEntry]:
    entries = json.loads(path.read_text(encoding="utf-8"))
    return {e["id"]: RegistryEntry.model_validate(e) for e in entries}


def connect(path: Path) -> sqlite3.Connection:
    """Open the database and create any table that is missing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA)
    return db


def _insert(db: sqlite3.Connection, table: str, rows: list[BaseModel]) -> None:
    for item in rows:
        row = item.model_dump()
        for name, value in row.items():
            if name == "bbox" and value is not None:
                row[name] = json.dumps(item.bbox.as_list())
            elif name == "value" and value is not None:
                row[name] = format(value, "f")
            elif name == "cues":
                row[name] = json.dumps(value)
        names = ", ".join(row)
        slots = ", ".join(f":{name}" for name in row)
        # Table and column names come from our own code, never from a document.
        db.execute(f"INSERT INTO {table}({names}) VALUES ({slots})", row)


def save_document(db: sqlite3.Connection, document: Document) -> None:
    """Add the filing, or refresh its details."""
    row = document.model_dump()
    changes = ", ".join(f"{name} = excluded.{name}" for name in row if name != "id")
    with db:
        db.execute(
            f"INSERT INTO documents({', '.join(row)}) VALUES ({', '.join(':' + n for n in row)}) "
            f"ON CONFLICT(id) DO UPDATE SET {changes}",
            row,
        )


def save_page(
    db: sqlite3.Connection, doc_id: str, pdf_page: int, tables: list[Table],
    cells: list[Cell], notes: PageNotes, refs: list[NoteRef],
) -> None:  # fmt: skip
    """Replace everything stored for one page, in one transaction.

    Cells corrected by hand are kept as they were.
    """
    page = (doc_id, pdf_page)
    with db:
        found = db.execute(
            "SELECT c.* FROM cells c JOIN tables t ON t.id = c.table_id "
            "WHERE t.doc_id = ? AND t.pdf_page = ? AND c.manual_fix = 1",
            page,
        )
        names = [column[0] for column in found.description]
        by_hand = [dict(zip(names, row, strict=True)) for row in found]
        db.execute("DELETE FROM notes WHERE doc_id = ? AND pdf_page = ?", page)
        db.execute("DELETE FROM tables WHERE doc_id = ? AND pdf_page = ?", page)
        _insert(db, "tables", tables)
        _insert(db, "cells", cells)
        _insert(db, "notes", notes.notes)
        _insert(db, "note_amounts", notes.amounts)
        for row in by_hand:
            changes = ", ".join(f"{name} = :{name}" for name in names if name != "id")
            kept = db.execute(f"UPDATE cells SET {changes} WHERE id = :id", row)
            if kept.rowcount != 1:
                raise RuntimeError(
                    f"{row['id']} was corrected by hand but is no longer on the page. "
                    "Nothing was changed. Check that cell before running again."
                )
            log.warning("%s was corrected by hand and has been kept.", row["id"])
        db.executemany(
            "INSERT OR IGNORE INTO note_refs(cell_id, label, link_type) VALUES (?, ?, ?)",
            [(r.cell_id, r.label, r.link_type) for r in refs],
        )
        _link_notes(db, doc_id)


def _link_notes(db: sqlite3.Connection, doc_id: str) -> None:
    """Rebuild the links between the cells and the note sentences of one filing."""
    db.execute(
        "DELETE FROM cell_notes WHERE cell_id IN (SELECT c.id FROM cells c "
        "JOIN tables t ON t.id = c.table_id WHERE t.doc_id = ?)",
        (doc_id,),
    )
    # Numbered notes, named in the note column or in the row label.
    db.execute(
        "INSERT INTO cell_notes SELECT r.cell_id, n.id, r.link_type FROM note_refs r "
        "JOIN cells c ON c.id = r.cell_id JOIN tables t ON t.id = c.table_id "
        "JOIN notes n ON n.doc_id = t.doc_id AND n.label = r.label "
        "WHERE t.doc_id = ? AND r.link_type != 'marker'",
        (doc_id,),
    )
    # Markers point to the nearest matching footnote below the table on the same page.
    marked = db.execute(
        "SELECT r.cell_id, r.label, t.pdf_page, json_extract(c.bbox, '$[3]') FROM note_refs r "
        "JOIN cells c ON c.id = r.cell_id JOIN tables t ON t.id = c.table_id "
        "WHERE t.doc_id = ? AND r.link_type = 'marker'",
        (doc_id,),
    ).fetchall()
    for cell_id, label, pdf_page, bottom in marked:
        nearest = db.execute(
            "SELECT id FROM notes WHERE doc_id = ? AND pdf_page = ? AND label = ? "
            "AND json_extract(bbox, '$[1]') > ? ORDER BY json_extract(bbox, '$[1]') LIMIT 1",
            (doc_id, pdf_page, label, bottom),
        ).fetchone()
        if nearest:
            footnote = nearest[0].rsplit(":s", 1)[0]
            db.execute(
                "INSERT INTO cell_notes SELECT ?, id, 'marker' FROM notes "
                "WHERE substr(id, 1, ?) = ?",
                (cell_id, len(footnote) + 2, f"{footnote}:s"),
            )
    # An exceptional row that names no note is linked to the note whose heading names the row.
    db.execute(
        "INSERT INTO cell_notes SELECT c.id, n.id, 'exceptional' FROM cells c "
        "JOIN tables t ON t.id = c.table_id "
        "JOIN notes h ON h.doc_id = t.doc_id AND h.sentence_no = 0 AND c.row_label != '' "
        "AND instr(lower(h.text), lower(c.row_label)) > 0 "
        "JOIN notes n ON n.doc_id = h.doc_id AND n.label = h.label "
        "WHERE t.doc_id = ? AND c.metric = 'exceptional_item' AND NOT EXISTS ("
        "SELECT 1 FROM note_refs r WHERE r.cell_id = c.id AND r.link_type = 'exceptional') "
        "GROUP BY c.id, n.id",
        (doc_id,),
    )
