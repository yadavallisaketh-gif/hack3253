"""Stored answers for the demo questions, used only when both model services fail."""

import json
import logging
from pathlib import Path

from pydantic import BaseModel, ValidationError

from core.vocabulary import normalise
from engine.answer_models import Answer
from engine.filing import ROOT, Filing

log = logging.getLogger(__name__)

SAVED_ANSWERS = ROOT / "data" / "saved_answers.json"


class SavedAnswer(BaseModel):
    """One answer from a real run, with the time of that run."""

    doc_id: str
    question: str
    saved_at: str
    answer: Answer


def load_saved(path: Path = SAVED_ANSWERS) -> list[SavedAnswer]:
    """Read the stored answers. A missing or damaged file means there are none."""
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
        return [SavedAnswer(**entry) for entry in entries]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError, ValidationError):
        log.warning("%s could not be read, so no stored answer can be used.", path)
        return []


def find_saved(question: str, filing: Filing, saved: list[SavedAnswer]) -> Answer | None:
    """Return the stored answer to this question, marked as stored.

    It is not used if any cell it cites has changed since.
    """
    printed = {cell.id: cell.raw_text for cell in filing.cells}
    for entry in saved:
        same = normalise(entry.question) == normalise(question)
        if not same or entry.doc_id != filing.document.id:
            continue
        if any(printed.get(o.cell_id) != o.raw_text for o in entry.answer.operands):
            log.warning("The stored answer no longer matches the filing, so it is not used.")
            return None
        return entry.answer.model_copy(update={"saved_answer": True, "saved_at": entry.saved_at})
    return None
