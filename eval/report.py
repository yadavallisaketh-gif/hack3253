"""Turn a saved run into counts, the file for the website, and text for the terminal."""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from pydantic import BaseModel

from core.vocabulary import EXCEPTIONAL
from engine.filing import Filing
from eval.cells import cell_id_sets
from eval.faults import FaultReport, describe
from eval.metrics import (
    METRICS,
    Count,
    FailureGroup,
    Logged,
    Outcome,
    Score,
    count_metrics,
    failure_group,
    logged_only,
    score,
)
from eval.schema import Question
from eval.systems import ABLATION, SavedReply

SYSTEMS = {"cellproof": "CellProof", "baseline_a": "Baseline A", "baseline_b": "Baseline B"}


class Record(BaseModel):
    """Everything saved for one question. `baseline_a` is empty until it has been asked."""

    id: str
    doc_id: str
    question: str
    asked_at: str
    cellproof: Outcome
    replies: list[SavedReply]  # CellProof's first program, and the second one if there was one
    retrieved: list[str]
    baseline_b: Outcome
    ablation: dict[str, Outcome]
    baseline_a: Outcome | None = None
    baseline_a_reply: str | None = None


class SavedRun(BaseModel):
    """A run as it is written to disk after every question."""

    name: str  # dev or final
    service: str
    model: str
    prompt_version: str
    commit: str
    started_at: str
    finished_at: str | None = None
    records: list[Record] = []

    def record(self, question: Question) -> Record | None:
        """Return what was saved for this very question. A changed question is asked again."""
        return next(
            (r for r in self.records
             if (r.id, r.doc_id, r.question) == (question.id, question.doc_id, question.question)),
            None,
        )  # fmt: skip


class SetCounts(BaseModel):
    set: str
    metrics: dict[str, Count]
    logged: Logged


class Details(BaseModel):
    """All measures of one run. Everything here is worked out from the saved run."""

    systems: dict[str, list[SetCounts]]
    ablation: dict[str, dict[str, Count]]
    failures: dict[str, FailureGroup]  # question id to group, for CellProof
    known_in_advance: list[str]
    without_a_saved_program: list[str]
    baseline_a_pages: Count  # the page it named is one of the pages needed
    scores: dict[str, list[Score]]
    faults: FaultReport


def _sets(scores: Sequence[Score], names: Sequence[str], cites_cells: bool) -> list[SetCounts]:
    groups: dict[str, list[Score]] = {"all": list(scores)}
    groups |= {name: [s for s in scores if s.set == name] for name in names}
    if any(s.known_in_advance for s in scores):
        groups["not known in advance"] = [s for s in scores if not s.known_in_advance]
    return [
        SetCounts(
            set=name, metrics=count_metrics(group, cites_cells=cites_cells),
            logged=logged_only(group, cites_cells=cites_cells),
        )
        for name, group in groups.items()
    ]  # fmt: skip


def evaluate(
    questions: Sequence[Question], run: SavedRun, filings: Mapping[str, Filing],
    faults: FaultReport,
) -> Details:  # fmt: skip
    """Score every saved outcome. No model is called."""
    scores: dict[str, list[Score]] = {name: [] for name in SYSTEMS}
    versions: dict[str, list[Score]] = {name: [] for name in ABLATION}
    failures: dict[str, FailureGroup] = {}
    without, pages = [], Count()
    for q in questions:
        record, filing = run.record(q), filings[q.doc_id]
        if record is None or record.baseline_a is None:
            raise ValueError(f"{q.id} has not been run yet.")
        sets = cell_id_sets(q, filing)
        main = score(q, record.cellproof, sets)
        one_offs = {c.id for c in filing.cells if c.metric == EXCEPTIONAL}
        group = failure_group(q, record.cellproof, main, sets, record.retrieved, one_offs)
        if group:
            main.group = failures[q.id] = group
        scores["cellproof"].append(main)
        scores["baseline_a"].append(
            score(q, record.baseline_a, sets, cites_cells=False, cites_notes=False)
        )
        scores["baseline_b"].append(score(q, record.baseline_b, sets, cites_notes=False))
        for name, outcome in record.ablation.items():
            versions[name].append(score(q, outcome, sets, cites_notes=False))
        if record.baseline_b.no_program:
            without.append(q.id)
        if record.baseline_a.page is not None and q.expected_status == "answer":
            pages.denominator += 1
            pages.numerator += record.baseline_a.page in q.pages_needed
    names = list(dict.fromkeys(q.set for q in questions))
    return Details(
        systems={
            name: _sets(found, names, name != "baseline_a") for name, found in scores.items()
        },
        ablation={name: count_metrics(found) for name, found in versions.items()},
        failures=failures, known_in_advance=[q.id for q in questions if q.known_in_advance],
        without_a_saved_program=without, baseline_a_pages=pages, scores=scores, faults=faults,
    )  # fmt: skip


def short(records: Iterable[Record]) -> str:
    """Name the questions without their set: L1, L5, T2."""
    return ", ".join(r.id.rsplit("-", 1)[-1] for r in records)


def stopped_early_note(run: SavedRun) -> str | None:
    """Name the questions where no model was asked, and say why Baseline B gave no answer there.

    An empty list of replies means that no model was asked. `no_program` alone is not enough: it
    leaves out the questions that the rules for reading the question also stop in Baseline B.
    """
    stopped = [r for r in run.records if not r.replies]
    if not stopped:
        return None
    parts = [
        (
            f"CellProof stopped before it asked the model on {len(stopped)} of {len(run.records)} "
            f"questions ({short(stopped)})."
        )
    ]
    by_rules = [r for r in stopped if not r.baseline_b.no_program]
    if refused := [r for r in by_rules if r.baseline_b.status == "refused"]:
        parts.append(
            f"Baseline B refused {short(refused)} too, because it keeps the rules that read the question."
        )
    if asked := [r for r in by_rules if r.baseline_b.status == "needs_choice"]:
        parts.append(f"For the same reason it asked for a choice on {short(asked)}.")
    if without := [r for r in stopped if r.baseline_b.no_program]:
        parts.append(
            f"On {short(without)} CellProof was stopped by a check that is off in Baseline B. "
            "No program was written, so Baseline B had nothing to run, and this is counted as a refusal."
        )
    return " ".join(parts)


def note_for(run: SavedRun, details: Details) -> str:
    """Say what a reader must know to judge the figures fairly."""
    total = len(run.records)
    notes = [
        (
            "Baseline A searches the page text and lets the same model calculate. It cites no cells, "
            "so its verified accuracy counts only the status and the value, which is an easier test."
        ),
        "Baseline B runs CellProof's first program with checks G4 to G8 off and no second try.",
    ]
    if known := len(details.known_in_advance):
        notes.append(f"{known} of the {total} questions were known in advance.")
    if stopped := stopped_early_note(run):
        notes.append(stopped)
    if rounded := {
        name for found in details.systems.values() for one in found
        for name in one.logged.right_only_after_rounding
    }:  # fmt: skip
        notes.append(
            f"For {len(rounded)} question(s) a value was right only after rounding it to the "
            "decimals of the written answer."
        )
    return " ".join(notes)


def for_website(run: SavedRun, details: Details, names: Sequence[str]) -> dict[str, Any]:
    """Return the shape that MASTER_CONTEXT.md gives for GET /api/eval."""
    failures = Counter(details.failures.values())
    return {
        "measured": True, "run_at": run.finished_at, "commit": run.commit, "model": run.model,
        "note": note_for(run, details),
        "systems": [
            {"name": name, "sets": [
                {"set": one.set, "metrics": {k: c.model_dump() for k, c in one.metrics.items()}}
                for one in found if one.set in names
            ]}
            for name, found in details.systems.items()
        ],
        "failures": [{"group": group, "count": count} for group, count in failures.most_common()],
        "faults": {"caught": details.faults.caught, "total": details.faults.total},
    }  # fmt: skip


# Text for the terminal -----------------------------------------------------------------------


def _table(heads: Sequence[str], rows: Iterable[tuple[str, Mapping[str, Count]]]) -> list[str]:
    found = list(rows)
    lines = [f"{'':28}" + "".join(f"{head:>18}" for head in heads)]
    for metric in METRICS:
        cells = [str(c) if (c := counts.get(metric)) else "not compared" for _, counts in found]
        lines.append(f"{metric.replace('_', ' '):28}" + "".join(f"{text:>18}" for text in cells))
    return lines


def lines_for(run: SavedRun, details: Details) -> list[str]:
    lines = [f"Model: {run.model} ({run.service}). Code version: {run.commit}."]
    for place, one in enumerate(details.systems["cellproof"]):
        lines += ["", f"Set: {one.set} ({one.metrics['verified_answer_accuracy'].denominator} questions)"]
        lines += _table(
            list(SYSTEMS.values()),
            [(name, found[place].metrics) for name, found in details.systems.items()],
        )
    lines += ["", "First programs only, with checks switched off (no second try):"]
    lines += _table(list(ABLATION), list(details.ablation.items()))
    lines += ["", "Logged only:"]
    for name, found in details.systems.items():
        log = found[0].logged
        time = "no time" if log.median_ms is None else f"{log.median_ms} ms"
        lines.append(
            f"  {SYSTEMS[name]}: citation F1 {log.citation_f1 or 'not compared'}, correct operation "
            f"{log.correct_operation}, multi-page {log.multi_page_accuracy}, median time {time}"
        )
        if log.right_only_after_rounding:
            lines.append(f"    Right only after rounding: {', '.join(log.right_only_after_rounding)}")
    lines.append(f"  Baseline A named a needed page: {details.baseline_a_pages}")
    lines += ["", f"Known in advance: {', '.join(details.known_in_advance) or 'none'}"]
    lines += ["", f"CellProof's failures: {len(details.failures)}"]
    for question_id, group in details.failures.items():
        record = next(r for r in run.records if r.id == question_id)
        said = record.cellproof
        shown = f"{said.value} {said.unit}" if said.value is not None else said.reason
        lines.append(f"  {question_id}: {group}. CellProof said {said.status}: {shown}")
    lines += ["", *describe(details.faults), "", note_for(run, details)]
    return lines
