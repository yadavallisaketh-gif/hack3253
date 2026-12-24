"""Name the measures of the stored cells again, after a change to core/vocabulary.py.

From the repository root:
  python -m scripts.update_metrics          show what would change
  python -m scripts.update_metrics --write  change it

Only the column `metric` of the table `cells` is written. The name comes from `cell_metric`, as
in ingest, and from the labels already stored, so no PDF is needed.
"""

import argparse
import sqlite3
import sys
from pathlib import Path

from core.vocabulary import cell_metric

DATABASE = Path(__file__).resolve().parents[1] / "data" / "cellproof.db"
Rows = dict[str, list[tuple]]


def read_all(db: sqlite3.Connection) -> tuple[list[tuple], Rows]:
    """Return the shape of the database and every row of every table, by table name."""
    shape = db.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name").fetchall()
    tables = [name for kind, name, _ in shape if kind == "table"]
    # Table names come from our own database, never from a document.
    return shape, {t: db.execute(f"SELECT rowid, * FROM {t} ORDER BY rowid").fetchall() for t in tables}


def new_names(db: sqlite3.Connection) -> list[tuple[str, str, str, str]]:
    """Return (cell id, row label, old name, new name) of each cell whose name changes."""
    found = db.execute(
        "SELECT id, row_label, section, col_path, metric FROM cells WHERE manual_fix = 0 ORDER BY rowid"
    ).fetchall()
    changes = []
    for cell_id, label, section, col_path, old in found:
        new = cell_metric(label, section.split(" > ") if section else [], col_path)
        if new != old:
            changes.append((cell_id, label, old, new))
    return changes


def compare(db: sqlite3.Connection, before: tuple[list[tuple], Rows]) -> dict[str, int]:
    """Count the different entries in each column. Raise if any but `cells.metric` differs."""
    (old_shape, old), (new_shape, new) = before, read_all(db)
    if old_shape != new_shape or {t: len(r) for t, r in old.items()} != {t: len(r) for t, r in new.items()}:
        raise RuntimeError("The tables or their number of rows changed.")
    counts = {}
    for table, rows in old.items():
        names = ["rowid", *(c[1] for c in db.execute(f"PRAGMA table_info({table})"))]
        for place, name in enumerate(names):
            pairs = zip(rows, new[table], strict=True)
            # The type is compared too, because 1 and 1.0 are equal in Python.
            counts[f"{table}.{name}"] = sum(
                (type(a[place]), a[place]) != (type(b[place]), b[place]) for a, b in pairs
            )
    if wrong := [name for name, count in counts.items() if count and name != "cells.metric"]:
        raise RuntimeError(f"More than the metric would change: {', '.join(wrong)}.")
    return counts


def update(path: Path, write: bool) -> tuple[list[tuple[str, str, str, str]], dict[str, int]]:
    """Rename the measures in one transaction. It is undone if any other column would change."""
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=rw", uri=True)
    try:
        before = read_all(db)
        changes = new_names(db)
        db.executemany("UPDATE cells SET metric = ? WHERE id = ?", [(new, i) for i, _, _, new in changes])
        counts = compare(db, before)
        if write:
            db.commit()
        return changes, counts
    finally:
        db.close()  # without a commit, this undoes the change


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="change the database")
    write = parser.parse_args().write
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    changes, counts = update(DATABASE, write)
    for cell_id, label, old, new in changes:
        print(f"{cell_id:24} {label:42} {old} -> {new}")
    print("\nDifferent entries in each column:")
    for name, count in counts.items():
        print(f"  {name:28} {count}")
    print(f"\n{len(changes)} cells {'renamed' if write else 'would be renamed. Add --write to do it'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
