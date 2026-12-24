"""Check the question files, and fix the hashes of the locked and unseen questions.

Run it from the repository root:  python -m eval.validate
"""

import hashlib
import json
import sys
from collections.abc import Mapping
from pathlib import Path

from core.vocabulary import normalise
from engine.filing import Filing, filing_ids, load_filing
from engine.intent import MAX_QUESTION
from eval.cells import cell_problems
from eval.metrics import as_decimal
from eval.schema import (
    EVAL,
    FINAL_SETS,
    SETS,
    Question,
    SetName,
    load_settings,
    question_file,
    read_questions,
)

COUNTS: dict[SetName, int] = {"dev": 8, "locked": 10, "unseen": 4}
HASHES = "hashes.json"


# Hashes ---------------------------------------------------------------------------------------


def text_hash(text: str) -> str:
    """SHA-256 of the text with plain line endings, so Windows and Linux agree."""
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def file_hashes(folder: Path = EVAL) -> dict[str, str]:
    paths = {name: question_file(name, folder) for name in FINAL_SETS}
    return {
        name: text_hash(path.read_bytes().decode("utf-8")) for name, path in paths.items()
        if path.exists()
    }  # fmt: skip


def hash_problems(found: Mapping[str, str], folder: Path = EVAL) -> list[str]:
    """Compare with hashes.json. There is no problem when the hashes are not fixed yet."""
    path = folder / HASHES
    if not path.exists():
        return []
    fixed = json.loads(path.read_text(encoding="utf-8"))
    return [
        f"{name}.jsonl is not the file whose hash is in {HASHES}. Questions must not change after "
        "they are fixed. If no test has run yet and the change is meant, delete eval/hashes.json "
        "yourself, and say so in the commit."
        for name in FINAL_SETS if fixed.get(f"{name}.jsonl") != found.get(name)
    ]  # fmt: skip


def write_hashes(folder: Path = EVAL) -> None:
    hashes = {f"{name}.jsonl": digest for name, digest in file_hashes(folder).items()}
    text = json.dumps(hashes, indent=2) + "\n"
    (folder / HASHES).write_text(text, encoding="utf-8", newline="\n")


# Questions -------------------------------------------------------------------------------------


def field_problems(q: Question) -> list[str]:
    """Check the fields of one question against each other."""
    wrong: list[str] = []

    def need(ok: bool, message: str) -> None:
        if not ok:
            wrong.append(f"{q.id}: {message}")

    for field in ("id", "doc_id", "question", "written_by", "checked_by"):
        need(bool(getattr(q, field).strip()), f"{field} is empty.")
    people = q.written_by.strip().casefold(), q.checked_by.strip().casefold()
    need(people[0] != people[1], "the writer and the checker must be two different people.")
    need(len(q.question) <= MAX_QUESTION, f"the question is longer than {MAX_QUESTION} characters.")
    need(bool(q.pages_needed) or q.expected_status != "answer", "pages_needed is empty.")
    if q.expected_status == "answer":
        need(all(q.cell_sets) or bool(q.required_notes), "no rows are given under Rows used.")
        need(
            q.expected_value is not None or bool(q.required_notes),
            "an answer needs a value, or a note when the question only asks why.",
        )
    else:
        need(q.expected_value is None, "a question that should not be answered has a value.")
    if q.expected_value is None:
        need(q.unit is None and q.tolerance_type is None, "there is a unit but no value.")
    else:
        need(as_decimal(q.expected_value) is not None, "expected_value is not a plain number.")
        need(q.unit is not None, "unit is missing.")
        wanted = "0.05_points" if q.unit == "percent" else "exact"
        need(q.tolerance_type == wanted, f"tolerance_type must be {wanted} for this unit.")
    used = {cell.page for cell in q.required_cells} | {note.page for note in q.required_notes}
    if extra := sorted(used - set(q.pages_needed)):
        need(False, f"Rows used names page {', '.join(map(str, extra))}, but PDF pages does not.")
    for names in q.cell_sets:
        need(len(set(names)) == len(names), "the same cell is listed twice under Rows used.")
    return wrong


def repeated(questions: list[Question]) -> list[str]:
    problems, texts, ids = [], {}, set()
    for q in questions:
        if q.id in ids:
            problems.append(f"{q.id}: this number is used twice.")
        ids.add(q.id)
        first = texts.setdefault((q.doc_id, normalise(q.question)), q)
        if first is not q:
            where = "in two sets" if first.set != q.set else "twice in one set"
            problems.append(f"{q.id}: the same question as {first.id}. A question may not be {where}.")
    return problems


def notices_for(q: Question) -> list[str]:
    settings = load_settings()
    notices = []
    demo = {normalise(text): name for name, text in settings.demo_questions.items()}
    if (name := demo.get(normalise(q.question))) and q.set != "dev":
        notices.append(
            f"{q.id}: this is demo question {name}, which was used while CellProof was built. "
            "It is not a fair test question. Decide if you want to replace it."
        )
    if q.operation is None:
        notices.append(f"{q.id}: Idea names no known operation, so that measure is not logged for it.")
    return notices


def check(
    folder: Path = EVAL, filings: Mapping[str, Filing] | None = None,
    counts: Mapping[SetName, int] = COUNTS,
) -> tuple[list[str], list[str]]:  # fmt: skip
    """Return (problems, notices). Filings that are not in the database cannot be checked."""
    problems, notices, questions = [], [], []
    for name in SETS:
        found, bad = read_questions(question_file(name, folder))
        problems += bad
        problems += [
            f"{q.id} is in {name}.jsonl but says {q.set}." for q in found if q.set != name
        ]
        if not bad and len(found) != counts[name]:
            problems.append(f"{name}.jsonl has {len(found)} questions. It must have {counts[name]}.")
        questions += found
    if filings is None:
        filings = {doc_id: load_filing(doc_id) for doc_id in filing_ids()}
    absent: set[str] = set()
    for q in questions:
        problems += field_problems(q)
        notices += notices_for(q)
        if q.doc_id in filings:
            wrong, said = cell_problems(q, filings[q.doc_id])
            problems += wrong
            notices += said
        else:
            absent.add(q.doc_id)
    notices += [
        f"{doc_id} is not in the database yet, so the rows of its questions are not checked."
        for doc_id in sorted(absent)
    ]
    marked = [q.id for q in questions if q.known_in_advance]
    notices.append(
        f"Marked as known in advance: {', '.join(marked) or 'none'}. T1 and T2 must be here. If one "
        "is missing, write T1 or T2 under No. in the spreadsheet."
    )
    problems += repeated(questions)
    problems += hash_problems(file_hashes(folder), folder)
    return problems, notices


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    problems, notices = check()
    for notice in notices:
        print(f"Note: {notice}")
    for problem in problems:
        print(f"Problem: {problem}")
    if problems:
        print(f"{len(problems)} problem(s). The hashes were not written.")
        return 1
    if (EVAL / HASHES).exists():
        print("All questions are in order, and the locked and unseen files have not changed.")
    else:
        write_hashes()
        print("All questions are in order. eval/hashes.json is written. Commit it now.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
