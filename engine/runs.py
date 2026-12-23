"""Keep a record of each question in a second database. `data/cellproof.db` is never written."""

import json
import logging
import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from engine.answer_models import Answer
from engine.filing import ROOT
from engine.intent_models import Intent

log = logging.getLogger(__name__)

_COLUMNS = (
    "id", "doc_id", "question", "intent", "program", "results", "operands", "gates", "status",
    "model", "prompt_version", "saved_from_cache", "latency_ms", "created_at",
)  # fmt: skip
_JSON = {"intent", "results", "operands", "gates"}
_CREATE = """CREATE TABLE IF NOT EXISTS runs(
    id TEXT PRIMARY KEY, doc_id TEXT NOT NULL, question TEXT NOT NULL, intent TEXT, program TEXT,
    results TEXT, operands TEXT, gates TEXT, status TEXT, model TEXT, prompt_version TEXT,
    saved_from_cache INTEGER, latency_ms INTEGER, created_at TEXT)"""


def runs_path() -> Path:
    """Return the file for saved runs. RUNS_DB can name another one."""
    return Path(os.environ.get("RUNS_DB", "").strip() or ROOT / "data" / "runs.db")


class RunStore:
    """Saves and finds runs. A full or locked disk must never stop an answer."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or runs_path()

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute(_CREATE)
        return db

    def save(self, answer: Answer, intent: Intent, status: str | None = None) -> None:
        """Write one run. `status` is given when the model service failed."""
        full = answer.model_dump(mode="json")
        record = {
            "id": answer.run_id, "doc_id": intent.doc_id, "question": intent.question,
            "intent": intent.model_dump(mode="json"), "status": status or answer.status,
            "saved_from_cache": int(answer.saved_answer),
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }  # fmt: skip
        for name in ("program", "results", "operands", "gates", "model", "prompt_version", "latency_ms"):
            record[name] = full[name]
        values = [
            json.dumps(record[name], ensure_ascii=False) if name in _JSON else record[name]
            for name in _COLUMNS
        ]
        marks = ", ".join("?" * len(_COLUMNS))
        try:
            with closing(self._open()) as db, db:
                db.execute(f"INSERT INTO runs({', '.join(_COLUMNS)}) VALUES ({marks})", values)
        except (OSError, sqlite3.Error):
            log.warning("The run could not be saved in %s", self.path)

    def find(self, run_id: str) -> dict[str, Any] | None:
        """Return one run, or None when there is none or the file cannot be read."""
        if not self.path.exists():
            return None
        try:
            with closing(self._open()) as db:
                row = db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        except (OSError, sqlite3.Error):
            log.warning("The runs in %s could not be read", self.path)
            return None
        if row is None:
            return None
        found = {k: json.loads(v) if k in _JSON and v else v for k, v in dict(row).items()}
        return found | {"saved_from_cache": bool(found["saved_from_cache"])}
