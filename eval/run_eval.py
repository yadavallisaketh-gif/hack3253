"""Run the evaluation, or rebuild its figures from a saved run.

From the repository root:
  python -m eval.run_eval --set dev        the practice questions, as often as you like
  python -m eval.run_eval --final          the locked and unseen questions, once
  python -m eval.run_eval --rebuild final  every figure again from the saved run, no AI calls
"""

import argparse
import json
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from engine.filing import ROOT, Filing, filing_ids, load_filing
from engine.model_client import SERVICES
from engine.prompt import PROMPT_VERSION
from eval.baseline_text import run_baseline_a
from eval.cells import cell_problems
from eval.faults import FaultReport, run_faults
from eval.report import Record, SavedRun, evaluate, for_website, lines_for
from eval.schema import (
    EVAL,
    FINAL_SETS,
    RESULTS,
    Question,
    question_file,
    read_questions,
)
from eval.systems import (
    ABLATION,
    BASELINE_B,
    PatientClient,
    StopRun,
    run_cellproof,
    run_first_program,
)
from eval.validate import HASHES, check, field_problems

SAVED_FINAL = "eval/results/final_saved.json"
MEASURED_CODE = ("core", "engine", "eval", "data", ":!eval/results")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# Files -----------------------------------------------------------------------------------------


def write_json(path: Path, content: object) -> None:
    """Write a file in one step, so a stop in the middle never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = content.model_dump(mode="json") if isinstance(content, BaseModel) else content
    text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
    part = path.with_suffix(".part")
    part.write_text(text, encoding="utf-8", newline="\n")
    part.replace(path)


def load_run(path: Path) -> SavedRun | None:
    return SavedRun(**json.loads(path.read_text(encoding="utf-8"))) if path.exists() else None


def git(*arguments: str) -> str:
    done = subprocess.run(
        ["git", *arguments], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False
    )
    if done.returncode:
        raise StopRun(f"git {arguments[0]} did not work: {done.stderr.strip()}")
    return done.stdout.strip()


def commit_now() -> str:
    """Name the code version. It ends in -dirty when some files are not committed."""
    return git("describe", "--always", "--exclude=*", "--dirty")


# Before a run -------------------------------------------------------------------------------------


def load_questions(name: str, folder: Path = EVAL) -> list[Question]:
    questions = []
    for one in FINAL_SETS if name == "final" else ("dev",):
        found, bad = read_questions(question_file(one, folder))
        if bad:
            raise StopRun(" ".join(bad))
        questions += found
    if not questions:
        raise StopRun("There are no questions.")
    return questions


def load_filings(questions: Sequence[Question]) -> dict[str, Filing]:
    """Load every filing that is asked about. Stop if one is not in the database."""
    wanted = {q.doc_id for q in questions}
    if absent := sorted(wanted - set(filing_ids())):
        raise StopRun(
            f"{', '.join(absent)} is not in the database, so its questions cannot be asked. "
            "Add that filing with ingest.cli first. Nothing was run."
        )
    return {doc_id: load_filing(doc_id) for doc_id in sorted(wanted)}


def check_questions(questions: Sequence[Question], filings: Mapping[str, Filing]) -> None:
    """Stop before the first AI call if a question or one of its cells is wrong."""
    problems = [p for q in questions for p in field_problems(q)]
    problems += [p for q in questions for p in cell_problems(q, filings[q.doc_id])[0]]
    if problems:
        raise StopRun("Nothing was run. Fix these first:\n  " + "\n  ".join(problems))


def check_final(results: Path = RESULTS) -> None:
    """Stop unless the final test may run: only once, on committed code and fixed questions."""
    if (results / "final.json").exists():
        raise StopRun("eval/results/final.json exists. The final test runs once and is never replaced.")
    if not (EVAL / HASHES).exists():
        raise StopRun("eval/hashes.json does not exist. Run: python -m eval.validate")
    if problems := check()[0]:
        raise StopRun("The question files have problems:\n  " + "\n  ".join(problems))
    changed = git("status", "--porcelain", "--untracked-files=all", "--", ".", f":!{SAVED_FINAL}")
    if changed:
        raise StopRun(f"Some files are not committed. Commit them first:\n{changed}")


def same_code(old: str) -> None:
    """An unfinished final test may go on only with the code it began with."""
    if git("diff", "--name-only", old, "HEAD", "--", *MEASURED_CODE):
        raise StopRun(f"The code changed after this final test began at {old}. Go back to {old} to finish.")


# The run --------------------------------------------------------------------------------------------


def start_or_continue(path: Path, name: str, service: str, model: str, commit: str) -> SavedRun:
    run = load_run(path)
    if run is None:
        return SavedRun(
            name=name, service=service, model=model, prompt_version=PROMPT_VERSION, commit=commit,
            started_at=now(),
        )  # fmt: skip
    if (run.service, run.model) != (service, model):
        raise StopRun(
            f"The saved run used {run.model} ({run.service}). One run uses one model: continue with "
            f"--service {run.service}" + (", or add --fresh to start again." if name == "dev" else ".")
        )
    return run


def ask_all(
    questions: Sequence[Question], filings: Mapping[str, Filing], client: PatientClient,
    run: SavedRun, path: Path, say: Callable[[str], None] = print,
) -> None:  # fmt: skip
    """Ask what has not been asked yet. The file is written after every answer."""
    for number, q in enumerate(questions, start=1):
        filing, record = filings[q.doc_id], run.record(q)
        if record is None:
            say(f"{number} of {len(questions)}, {q.id}: asking CellProof")
            outcome, retrieved = run_cellproof(q.question, filing, client)
            replies = list(client.replies)

            def first(gates, q=q, filing=filing, replies=replies):
                return run_first_program(q.question, filing, replies, gates)

            record = Record(
                id=q.id, doc_id=q.doc_id, question=q.question, asked_at=now(), cellproof=outcome,
                replies=replies, retrieved=retrieved, baseline_b=first(BASELINE_B),
                ablation={name: first(gates) for name, gates in ABLATION.items()},
            )  # fmt: skip
            run.records = [r for r in run.records if r.id != q.id] + [record]
            run.finished_at = None
            write_json(path, run)
        if record.baseline_a is None:
            say(f"{number} of {len(questions)}, {q.id}: asking Baseline A")
            record.baseline_a, record.baseline_a_reply = run_baseline_a(q.question, filing, client)
            run.finished_at = None
            write_json(path, run)
    if run.finished_at is None:
        run.finished_at = now()
        write_json(path, run)


def planted_faults(filings: Mapping[str, Filing]) -> FaultReport:
    """Break programs of every filing asked about. A filing without programs adds nothing."""
    reports = [run_faults(filing) for filing in filings.values()]
    return FaultReport(
        programs=sum(r.programs for r in reports), results=[one for r in reports for one in r.results]
    )


def results_of(run: SavedRun, questions: Sequence[Question], filings: Mapping[str, Filing]):
    details = evaluate(questions, run, filings, planted_faults(filings))
    names = ("dev",) if run.name == "dev" else ("all", *FINAL_SETS)
    return details, for_website(run, details, names)


def replay_differences(run: SavedRun, filings: Mapping[str, Filing]) -> list[str]:
    """Run every saved program again and name the questions whose outcome is now different."""
    different = []
    for record in run.records:
        again = {
            name: run_first_program(record.question, filings[record.doc_id], record.replies, gates)
            for name, gates in ABLATION.items()
        }
        if again != record.ablation:
            different.append(record.id)
    return different


def rebuild(name: str, results: Path = RESULTS, folder: Path = EVAL) -> int:
    """Work out every figure again. No model is called.

    If the wording of the note is the only difference, the note is updated. A figure never is.
    """
    run = load_run(results / f"{name}_saved.json")
    if run is None or run.finished_at is None:
        raise StopRun(f"There is no finished {name} run to rebuild.")
    questions = load_questions(name, folder)
    filings = load_filings(questions)
    details, website = results_of(run, questions, filings)
    print("\n".join(lines_for(run, details)))
    if changed := replay_differences(run, filings):
        print(f"\nThe saved programs now give another outcome for: {', '.join(changed)}.")
    else:
        print("\nEvery saved first program gave the same outcome again.")
    stored = results / f"{name}.json"
    if not stored.exists():
        print(f"There is no {stored.name} to compare with.")
        return 1
    before = json.loads(stored.read_text(encoding="utf-8"))
    if {**before, "note": None} != {**website, "note": None}:
        print(f"The rebuilt figures are NOT the same as {stored.name}.")
        return 1
    print(f"The rebuilt figures are the same as {stored.name}.")
    if before.get("note") != website["note"]:
        write_json(stored, website)
        print("Only the wording of the note was different. It has been updated.")
    return 0


def run_set(name: str, service: str, fresh: bool = False, results: Path = RESULTS) -> int:
    path = results / f"{name}_saved.json"
    if name == "final":
        check_final(results)
    questions = load_questions(name)
    filings = load_filings(questions)
    check_questions(questions, filings)
    if fresh and path.exists():
        kept = path.with_name(f"{name}_saved_{datetime.now(UTC):%Y%m%d-%H%M%S}.json")
        path.rename(kept)
        print(f"The run before is kept as {kept.name}.")
    client = PatientClient(SERVICES[service][0]())
    # The clean state was checked above. The saved run itself does not count as a change.
    commit = commit_now() if name == "dev" else git("rev-parse", "--short", "HEAD")
    run = start_or_continue(path, name, service, client.model, commit)
    if name == "final" and run.records:
        same_code(run.commit)
    if run.finished_at and all(run.record(q) for q in questions):
        print("This run is already finished, so no question is asked again. Use --fresh for a new one.")
    ask_all(questions, filings, client, run, path)
    details, website = results_of(run, questions, filings)
    write_json(results / f"{name}_details.json", details)
    write_json(results / f"{name}.json", website)
    print("\n".join(["", *lines_for(run, details)]))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--set", choices=["dev"], help="run the practice questions")
    what.add_argument("--final", action="store_true", help="run locked and unseen, once")
    what.add_argument("--rebuild", choices=["dev", "final"], help="figures from a saved run")
    parser.add_argument("--service", choices=sorted(SERVICES), default="groq")
    parser.add_argument("--fresh", action="store_true", help="with --set dev: start a new run")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.fresh and not args.set:
        parser.error("--fresh is only for --set dev")
    try:
        if args.rebuild:
            return rebuild(args.rebuild)
        return run_set("final" if args.final else args.set, args.service, args.fresh)
    except StopRun as stop:
        print(f"Stopped: {stop}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
