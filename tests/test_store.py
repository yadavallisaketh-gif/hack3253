"""Tests for the database, the notes and the command line messages."""

import sqlite3
from pathlib import Path

import pytest

from core.models import Document
from ingest import cli
from ingest.notes import cues_in, read_notes
from ingest.render import render_page
from ingest.store import connect, load_registry, save_document, save_page
from tests.test_second_read import ENTRY

DOCUMENT = Document(
    id="small", company="Test", title="Test", basis="consolidated", currency="INR",
    source_url="https://example.com", sha256="0", pdf_pages=1, printed_offset=0,
    parser_version="test 1",
)  # fmt: skip


def save(db: sqlite3.Connection, small_pdf) -> None:
    tables, _ = cli.build_page(small_pdf.page, small_pdf.words, ENTRY)
    notes = read_notes(
        small_pdf.words, small_pdf.page.tables, doc_id="small", pdf_page=1
    )
    save_document(db, DOCUMENT)
    save_page(
        db, "small", 1, [t.table for t in tables], [c for t in tables for c in t.cells],
        notes, [r for t in tables for r in t.refs],
    )  # fmt: skip


def contents(db: sqlite3.Connection) -> dict[str, list]:
    names = [
        n for (n,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    ]
    return {
        n: sorted(db.execute(f"SELECT * FROM {n}").fetchall(), key=repr) for n in names
    }


@pytest.fixture
def db(tmp_path: Path, small_pdf):
    connection = connect(tmp_path / "test.db")
    save(connection, small_pdf)
    yield connection
    connection.close()


def test_saving_twice_changes_nothing(db, small_pdf) -> None:
    before = contents(db)
    save(db, small_pdf)
    assert contents(db) == before
    assert len(before["cells"]) == 12


def test_table_and_column_names_match_the_master_context(db) -> None:
    def columns(table: str) -> str:
        return " ".join(row[1] for row in db.execute(f"PRAGMA table_info({table})"))

    assert columns("documents") == (
        "id company title basis currency source_url sha256 pdf_pages printed_offset parser_version"
    )
    assert columns("tables") == (
        "id doc_id pdf_page printed_page title statement unit currency parser"
    )
    assert columns("cells") == (
        "id table_id row col section row_label col_path raw_text value unit currency period "
        "metric bbox value_ok row_ok col_ok manual_fix"
    )
    assert columns("notes") == "id doc_id pdf_page label sentence_no text bbox cues"
    assert columns("note_amounts") == "id note_id raw_text value unit currency"
    assert columns("cell_notes") == "cell_id note_id link_type"
    assert columns("runs") == (
        "id doc_id question intent program results operands gates status model prompt_version "
        "saved_from_cache latency_ms created_at"
    )


def test_cells_are_linked_to_notes_in_three_ways(db) -> None:
    links = db.execute(
        "SELECT DISTINCT cn.link_type, n.label FROM cell_notes cn "
        "JOIN cells c ON c.id = cn.cell_id JOIN notes n ON n.id = cn.note_id "
        "WHERE c.row_label = 'Cost of a new law'"
    ).fetchall()
    assert set(links) == {("reference", "2.2"), ("exceptional", "2.2"), ("marker", "*")}


def test_an_exceptional_row_without_a_note_number_uses_the_note_heading(db) -> None:
    db.execute("DELETE FROM note_refs")
    db.execute(
        "UPDATE cells SET row_label = 'New law' WHERE metric = 'exceptional_item'"
    )
    from ingest.store import _link_notes

    _link_notes(db, "small")
    found = db.execute("SELECT DISTINCT link_type FROM cell_notes").fetchall()
    assert found == [("exceptional",)]


def test_note_sentences_and_cues(db) -> None:
    rows = db.execute(
        "SELECT sentence_no, text, cues FROM notes WHERE label = '2.2' ORDER BY sentence_no"
    ).fetchall()
    assert rows == [
        (0, "2.2 New law", "[]"),
        (1, "This is a non-recurring charge.", '["non-recurring"]'),
        (2, "It is shown on its own.", "[]"),
    ]
    assert cues_in("Figures were restated after a change in accounting policy.") == [
        "restated", "change in accounting policy",
    ]  # fmt: skip


def test_a_cell_corrected_by_hand_is_kept(db, small_pdf) -> None:
    db.execute("UPDATE cells SET value = '7', manual_fix = 1 WHERE raw_text = '1,500'")
    db.commit()
    save(db, small_pdf)
    row = db.execute(
        "SELECT value, manual_fix FROM cells WHERE raw_text = '1,500'"
    ).fetchone()
    assert row == ("7", 1)


def test_a_failed_save_leaves_the_old_page(db, small_pdf) -> None:
    before = contents(db)
    tables, _ = cli.build_page(small_pdf.page, small_pdf.words, ENTRY)
    doubled = [c for t in tables for c in t.cells] * 2
    notes = read_notes(small_pdf.words, [], doc_id="small", pdf_page=1)
    with pytest.raises(sqlite3.IntegrityError):
        save_page(db, "small", 1, [t.table for t in tables], doubled, notes, [])
    assert contents(db) == before


def test_choosing_pages() -> None:
    assert cli.choose_pages("demo", [3, 2], 9) == [2, 3]
    assert cli.choose_pages("3,2,3", [], 9) == [2, 3]
    assert cli.choose_pages("all", [], 3) == [1, 2, 3]
    with pytest.raises(cli.InputError, match="pages 1 to 9"):
        cli.choose_pages("2,60", [], 9)
    with pytest.raises(cli.InputError, match="--pages must be"):
        cli.choose_pages("two", [], 9)


@pytest.mark.parametrize(
    ("doc", "message"),
    [("infy26c", "The PDF is missing"), ("nope", "Unknown document")],
)
def test_missing_inputs_give_a_clear_message(
    doc: str, message: str, tmp_path: Path, monkeypatch, capsys
) -> None:
    registry = (cli.DATA / "registry.json").read_text(encoding="utf-8")
    (tmp_path / "registry.json").write_text(registry, encoding="utf-8")
    monkeypatch.setattr(cli, "DATA", tmp_path)
    monkeypatch.setattr("sys.argv", ["cli", "--doc", doc])
    assert cli.main() != 0
    assert message in capsys.readouterr().err


def test_page_images_are_saved(small_pdf, tmp_path: Path) -> None:
    out = render_page(small_pdf.path, 1, tmp_path / "pages" / "1.png")
    assert out.read_bytes().startswith(b"\x89PNG")


def test_registry() -> None:
    entry = load_registry(cli.DATA / "registry.json")["infy26c"]
    assert entry.demo_pages == [2, 3, 6, 41, 45]
    assert entry.printed_offset == 1
    assert [m.model_dump() for m in entry.filing_defined_metrics] == [
        {"metric": "days_sales_outstanding", "pdf_page": 26}
    ]
