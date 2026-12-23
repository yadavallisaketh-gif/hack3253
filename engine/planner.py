"""From a question to a checked program: rules, search, model, calculator, one retry."""

import json
import logging
import re
import time
from collections.abc import Collection
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from engine.calculator import Calculation, calculate
from engine.filing import ROOT, Filing
from engine.gates import ALL_GATES, Gate, GateResult
from engine.intent import read_intent
from engine.intent_models import Intent, Refusal
from engine.meaning_gates import Review, preflight, review
from engine.model_client import ModelClient, ModelServiceError
from engine.prompt import (
    PROMPT_VERSION,
    SYSTEM,
    needed_lines,
    write_prompt,
    write_retry,
)
from engine.retrieve import Retrieved, retrieve

log = logging.getLogger(__name__)

RUNS = ROOT / "runs"
RETRIED = frozenset({"G1", "G2", "G3", "G5", "G6", "G8"})
_FENCED = re.compile(r"```[A-Za-z]*[ \t]*\r?\n(.*?)\r?\n?```", re.DOTALL)
_FIRST_LINE = re.compile(r"(?:#|[A-Za-z_]\w*\s*=)")

PlanStatus = Literal[
    "calculated", "no_calculation", "needs_choice", "refused", "model_service_error"
]


class Attempt(BaseModel):
    """One request to the model and what became of it."""

    prompt: str
    reply: str | None = None
    program: str | None = None
    model: str  # the model that wrote the reply
    switched_because: str | None = None
    prompt_version: str = PROMPT_VERSION
    failed_gate: str | None = None
    reason: str | None = None
    gates: list[GateResult] = []  # all eight, once the calculator has run
    started_at: str
    latency_ms: int
    input_tokens: int | None = None


class Plan(BaseModel):
    """The outcome for one question. `first` and `retry` stay apart for the evaluation."""

    status: PlanStatus
    intent: Intent
    retrieved: Retrieved | None = None
    first: Attempt | None = None
    retry: Attempt | None = None
    program: str | None = None
    calculation: Calculation | None = None
    review: Review | None = None
    refusal: Refusal | None = None
    error: str | None = None

    @property
    def attempts(self) -> list[Attempt]:
        return [attempt for attempt in (self.first, self.retry) if attempt]


def program_in(reply: str) -> tuple[str, str | None]:
    """Remove one code fence. Return the program, and a reason if there is other text."""
    text = reply.strip()
    if fenced := _FENCED.fullmatch(text):
        text = fenced.group(1).strip()
    lines = text.splitlines() or [""]
    ends_well = _FIRST_LINE.match(lines[-1]) or lines[-1].rstrip().endswith(")")
    clean = _FIRST_LINE.match(lines[0]) and ends_well
    if "```" in text or not clean:
        return text, "The reply contains something besides the program."
    return text, None


def plan(
    question: str, filing: Filing, client: ModelClient, runs_folder: Path | None = RUNS,
    enabled: Collection[Gate] = ALL_GATES,
) -> Plan:  # fmt: skip
    """Answer one question. A refusal by the rules or the search never calls the model.

    `enabled` exists for the evaluation, which measures what each gate adds. The app never
    sets it.
    """
    intent = preflight(read_intent(question, filing), filing, enabled)
    if intent.status != "ready":
        return Plan(status=intent.status, intent=intent, refusal=intent.refusal)
    found = retrieve(intent, filing)
    if found.refusal:
        return Plan(status="refused", intent=intent, retrieved=found, refusal=found.refusal)
    if all(part.operation == "explain" for part in intent.parts):
        return Plan(status="no_calculation", intent=intent, retrieved=found)
    prompt, found = write_prompt(intent, found)
    outcome = Plan(status="refused", intent=intent, retrieved=found)
    _try_twice(outcome, prompt, filing, client, enabled)
    if runs_folder is not None:
        _save(outcome, runs_folder)
    return outcome


def _try_twice(
    outcome: Plan, prompt: str, filing: Filing, client: ModelClient, enabled: Collection[Gate]
) -> None:  # fmt: skip
    ids = outcome.retrieved.ids
    message = prompt
    for name in ("first", "retry"):
        attempt, calculation, checked = _attempt(message, outcome.intent, filing, ids, client, enabled)
        setattr(outcome, name, attempt)
        if attempt.reply is None:
            outcome.status = "model_service_error"
            outcome.error = f"The model service has a problem. {attempt.reason}"
            return
        if attempt.failed_gate is None:
            outcome.status = "calculated"
            outcome.program, outcome.calculation = attempt.program, calculation
            outcome.review = checked
            return
        if attempt.failed_gate not in RETRIED or (checked and checked.final):
            break
        hint = needed_lines(outcome.intent) if attempt.failed_gate == "G8" else ""
        message = write_retry(prompt, attempt.failed_gate, attempt.reason or "", ids, hint)
    gate = attempt.failed_gate
    outcome.refusal = Refusal(
        asked=outcome.intent.question,
        gate=None if gate == "always" else gate,
        reason=attempt.reason or "",
        suggestion="Ask the question in another way.",
    )


def _attempt(
    prompt: str, intent: Intent, filing: Filing, ids: set[str], client: ModelClient,
    enabled: Collection[Gate],
) -> tuple[Attempt, Calculation | None, Review | None]:  # fmt: skip
    started, clock = datetime.now(UTC), time.perf_counter()
    attempt = Attempt(
        prompt=f"{SYSTEM}\n{prompt}", model=client.model,
        started_at=started.isoformat(timespec="milliseconds"), latency_ms=0,
    )  # fmt: skip
    try:
        reply = client.complete(SYSTEM, prompt)
    except ModelServiceError as error:
        attempt.reason = str(error)
        return attempt, None, None
    finally:
        attempt.latency_ms = round((time.perf_counter() - clock) * 1000)
    attempt.reply, attempt.input_tokens = reply.text, reply.input_tokens
    attempt.model, attempt.switched_because = reply.model, reply.switched_because
    attempt.program, other_text = program_in(reply.text)
    if other_text:
        attempt.failed_gate, attempt.reason = "G3", other_text
        return attempt, None, None
    calculation = calculate(
        attempt.program, filing.cells, ids, links=filing.links, enabled=enabled
    )
    checked = review(intent, calculation, filing, enabled) if calculation.ok else None
    problem = checked.problem if checked else calculation.stopped
    if problem:
        attempt.failed_gate, attempt.reason = problem.gate, problem.message
    attempt.gates = calculation.gates + (checked.gates if checked else [])
    return attempt, calculation, checked


def _save(outcome: Plan, folder: Path) -> None:
    """Write the attempts for checking by eye. A full or locked disk must not stop an answer."""
    record = {
        "question": outcome.intent.question,
        "status": outcome.status,
        "refusal": outcome.refusal.model_dump() if outcome.refusal else None,
        "error": outcome.error,
        "intent": outcome.intent.model_dump(),
        "first": outcome.first.model_dump() if outcome.first else None,
        "retry": outcome.retry.model_dump() if outcome.retry else None,
        "results": [
            {"name": r.name, "value": str(r.value), "unit": r.unit, "period": r.period}
            for r in (outcome.calculation.results if outcome.calculation else [])
        ],
    }
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
    try:
        folder.mkdir(parents=True, exist_ok=True)
        text = json.dumps(record, indent=2, ensure_ascii=False)
        (folder / f"{stamp}.json").write_text(text, encoding="utf-8")
    except OSError:
        log.warning("The run could not be saved in %s", folder)
