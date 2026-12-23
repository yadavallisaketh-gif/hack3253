"""Load one filing from the database, read-only, with its note links and registry facts."""

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from pydantic import BaseModel, Field

from core.models import UNKNOWN, BBox, Cell, Document, Note, NoteAmount, Table

ROOT = Path(__file__).resolve().parents[1]
DATABASE = ROOT / "data" / "cellproof.db"
REGISTRY = ROOT / "data" / "registry.json"


class DefinedMetric(BaseModel):
    """A measure the filing works out in its own way, and the PDF page that shows it."""

    metric: str
    pdf_page: int


class Filing(BaseModel):
    """Everything the engine knows about one filing. Empty cells are included."""

    document: Document
    tables: dict[str, Table]
    cells: list[Cell]
    notes: list[Note] = []
    links: dict[str, set[str]] = Field(
        default={}, description="cell id to note sentence ids"
    )
    note_labels: dict[str, set[str]] = Field(
        default={}, description="cell id to note numbers"
    )
    markers: dict[str, set[str]] = Field(
        default={}, description="cell id to footnote markers such as *"
    )
    amounts: list[NoteAmount] = []
    defined_metrics: list[DefinedMetric] = []
    other_companies: list[str] = []

    @property
    def years(self) -> list[str]:
        """Every period in the filing, oldest first."""
        return sorted({c.period for c in self.cells if c.period != UNKNOWN})

    def notes_of(self, cell_id: str) -> set[str]:
        """Return the whole notes a cell links to: `...:n2`, not the sentence `...:n2:s3`."""
        return {whole_note(note) for note in self.links.get(cell_id, ())}


def whole_note(note_id: str) -> str:
    """Drop the sentence number from a note id."""
    return re.sub(r":s\d+$", "", note_id)


def _cell(row: sqlite3.Row) -> Cell:
    fields = dict(row)
    box = json.loads(fields.pop("bbox") or "null")
    return Cell(**fields, bbox=_box(box) if box else None)


def _box(numbers: list[float]) -> BBox:
    return BBox(**dict(zip(("x0", "y0", "x1", "y1"), numbers, strict=True)))


def _registry_facts(doc_id: str, company: str, registry: Path) -> dict[str, list]:
    entries = json.loads(registry.read_text(encoding="utf-8"))
    mine = next((e for e in entries if e["id"] == doc_id), {})
    others = {e["company"] for e in entries} - {company}
    return {
        "defined_metrics": mine.get("filing_defined_metrics", []),
        "other_companies": sorted(others),
    }


def filing_ids(database: Path = DATABASE) -> list[str]:
    """Return the id of every filing in the database."""
    if not database.exists():
        raise FileNotFoundError(f"{database} is missing. Build it with ingest.cli.")
    with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as db:
        return [row[0] for row in db.execute("SELECT id FROM documents ORDER BY id")]


def load_filing(
    doc_id: str, database: Path = DATABASE, registry: Path = REGISTRY
) -> Filing:
    """Read one filing. The database is opened read-only, so nothing here can change it."""
    if not database.exists():
        raise FileNotFoundError(f"{database} is missing. Build it with ingest.cli.")
    uri = f"{database.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        found = db.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if found is None:
            raise ValueError(f'There is no filing "{doc_id}" in {database.name}.')
        document = Document(**dict(found))
        tables = [
            Table(**dict(row))
            for row in db.execute("SELECT * FROM tables WHERE doc_id = ?", (doc_id,))
        ]
        cells = [
            _cell(row)
            for row in db.execute(
                "SELECT c.* FROM cells c JOIN tables t ON t.id = c.table_id "
                "WHERE t.doc_id = ? ORDER BY t.pdf_page, c.table_id, c.row, c.col",
                (doc_id,),
            )
        ]
        notes = []
        for row in db.execute(
            "SELECT * FROM notes WHERE doc_id = ? ORDER BY rowid", (doc_id,)
        ):
            fields = dict(row)
            box, cues = (json.loads(fields.pop(name)) for name in ("bbox", "cues"))
            notes.append(Note(**fields, bbox=_box(box), cues=cues))
        mine = {cell.id for cell in cells}
        label_of = {note.id: note.label for note in notes}
        links: dict[str, set[str]] = {}
        labels: dict[str, set[str]] = {}
        for cell_id, note_id in db.execute("SELECT cell_id, note_id FROM cell_notes"):
            if cell_id in mine and note_id in label_of:
                links.setdefault(cell_id, set()).add(note_id)
                labels.setdefault(cell_id, set()).add(label_of[note_id])
        marked = "SELECT cell_id, note_id FROM cell_notes WHERE link_type = 'marker'"
        markers: dict[str, set[str]] = {}
        for cell_id, note_id in db.execute(marked):
            if cell_id in mine and note_id in label_of:
                markers.setdefault(cell_id, set()).add(label_of[note_id])
        amounts = [
            NoteAmount(**dict(row)) for row in db.execute("SELECT * FROM note_amounts")
            if row["note_id"] in label_of
        ]  # fmt: skip
        # `note_refs` also names notes whose own page is not in the database yet.
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'note_refs'"
        ).fetchone():
            for cell_id, label, link_type in db.execute(
                "SELECT cell_id, label, link_type FROM note_refs"
            ):
                if cell_id in mine:
                    labels.setdefault(cell_id, set()).add(label)
                    if link_type == "marker":
                        markers.setdefault(cell_id, set()).add(label)
    return Filing(
        document=document,
        tables={table.id: table for table in tables},
        cells=cells,
        notes=notes,
        links=links,
        note_labels=labels,
        markers=markers,
        amounts=amounts,
        **_registry_facts(doc_id, document.company, registry),
    )
