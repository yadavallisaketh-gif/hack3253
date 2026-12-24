"""Run CellProof, and run its first program again with some gates switched off."""

import re
import time
from collections.abc import Callable, Collection

from pydantic import BaseModel

from engine.answer import answer_question
from engine.answer_models import Answer
from engine.filing import Filing
from engine.gates import ALL_GATES, Gate
from engine.model_client import ModelClient, ModelReply, ModelServiceError
from engine.planner import Plan, plan
from eval.metrics import SHOWN, Outcome
from eval.schema import NoteName

WAIT_SECONDS = 70  # Groq allows about 8,000 tokens a minute
BUSY_TRIES, OTHER_TRIES = 8, 3
_BUSY = re.compile(r"error (?:429|5\d\d)|did not answer within|could not be reached")
_KEY = re.compile(r"API key|is not set|unusual character")

# The gates that stay on in each version. G1 to G3 can never be switched off.
BASELINE_B: frozenset[Gate] = frozenset({"G1", "G2", "G3"})
ABLATION: dict[str, frozenset[Gate]] = {
    "G4 to G8 off": BASELINE_B,
    "G6 and G8 off": ALL_GATES - {"G6", "G8"},
    "all gates on": ALL_GATES,
}


class StopRun(Exception):
    """The run cannot go on now. Finished questions are saved, so it can continue later."""


class SavedReply(BaseModel):
    text: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None


class PatientClient:
    """One model for the whole run. It waits between calls, and tries again when it is busy."""

    def __init__(
        self, inner: ModelClient, wait: float = WAIT_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:  # fmt: skip
        self.inner, self.model, self.wait = inner, inner.model, wait
        self.sleep, self.clock = sleep, clock
        self.last_call: float | None = None
        self.replies: list[SavedReply] = []
        self.seconds = 0.0  # time spent waiting for good replies, without the pauses

    def start(self) -> None:
        """Forget the replies of the question before."""
        self.replies, self.seconds = [], 0.0

    def _pause(self) -> None:
        if self.last_call is not None:
            left = self.wait - (self.clock() - self.last_call)
            if left > 0:
                self.sleep(left)

    def complete(self, system: str, prompt: str) -> ModelReply:
        tries = 0
        while True:
            self._pause()
            began = self.clock()
            try:
                reply = self.inner.complete(system, prompt)
            except ModelServiceError as error:
                self.last_call = self.clock()
                self._stop_or_wait(str(error), tries := tries + 1)
                continue
            self.last_call = self.clock()
            if reply.model != self.model:
                raise StopRun(f"The reply came from {reply.model}, not from {self.model}.")
            self.seconds += self.last_call - began
            self.replies.append(SavedReply(**reply.model_dump(include=set(SavedReply.model_fields))))
            return reply

    def _stop_or_wait(self, message: str, tries: int) -> None:
        if _KEY.search(message):
            raise StopRun(message)
        busy = bool(_BUSY.search(message))
        if tries >= (BUSY_TRIES if busy else OTHER_TRIES):
            if busy:
                raise StopRun(f"{message} It was tried {tries} times. Run the same command later.")
            raise ModelServiceError(message)
        print(f"  {message} Waiting {self.wait:g} seconds, then trying again.", flush=True)


class ReplayClient:
    """Gives saved replies. It never contacts a model."""

    model = "saved"

    def __init__(self, replies: Collection[str]) -> None:
        self.replies = list(replies)

    def complete(self, system: str, prompt: str) -> ModelReply:
        if not self.replies:
            raise ModelServiceError("There is no other saved reply.")
        return ModelReply(text=self.replies.pop(0), model=self.model)


def replay(
    question: str, filing: Filing, replies: Collection[str], enabled: Collection[Gate] = ALL_GATES
) -> Plan:
    return plan(question, filing, ReplayClient(replies), runs_folder=None, enabled=enabled)


def main_function(outcome: Plan) -> str | None:
    """Name the function of the line that gives the main result."""
    if outcome.review and (step := next((s for s in outcome.review.matched if s), None)):
        return step.function
    return None


def outcome_of(answer: Answer) -> Outcome:
    """Read the answer object that the website would show."""
    asked = next((g for g in answer.gates if g.state in ("fail", "warn")), None)
    declined = answer.status not in SHOWN
    main = answer.results[0] if answer.results and not declined else None
    return Outcome(
        status=answer.status, value=main.value if main else None, unit=main.unit if main else None,
        cells=[] if declined else [o.cell_id for o in answer.operands],
        notes=[] if declined else sorted(
            {NoteName(page=n.pdf_page, label=n.label) for n in answer.notes},
            key=lambda n: (n.page, n.label),
        ),
        gate=(answer.refusal.gate if answer.refusal else asked.gate if asked else None)
        if declined else None,
        reason=(answer.refusal.reason if answer.refusal else answer.headline) if declined else "",
    )  # fmt: skip


def run_cellproof(question: str, filing: Filing, client: PatientClient) -> tuple[Outcome, list[str]]:
    """Ask as the website does, but never use a stored answer.

    Returns the outcome and the ids of the cells that the search found.
    """
    client.start()
    began = client.clock()
    try:
        answer = answer_question(question, filing, client, saved=None, runs=None)
    except ModelServiceError as error:
        return Outcome(status="service_error", reason=str(error)), []
    outcome = outcome_of(answer)
    # Time for the model's replies, without our own pauses. The rules take far less than that.
    seconds = client.seconds if client.replies else client.clock() - began
    outcome.latency_ms = round(seconds * 1000)
    again = replay(question, filing, [r.text for r in client.replies])
    outcome.function = main_function(again) if outcome.status in SHOWN else None
    return outcome, sorted(again.retrieved.ids) if again.retrieved else []


def run_first_program(
    question: str, filing: Filing, replies: list[SavedReply], enabled: Collection[Gate]
) -> Outcome:
    """Run the first saved program again, with only the `enabled` gates. No model is called.

    There is no retry. If CellProof stopped before it asked the model, no program exists;
    that counts as a refusal and is marked `no_program`.
    """
    ran = replay(question, filing, [r.text for r in replies[:1]], enabled)
    if ran.status == "calculated":
        step = None
        if "G8" in enabled:
            step = next((s for s in ran.review.matched if s), None)
        step = step or next(s for s in ran.calculation.steps if s.name == "answer")
        return Outcome(
            status="answered", value=f"{step.result.value:f}", unit=step.result.unit,
            cells=[cell.id for cell in ran.calculation.operands], function=step.function,
        )  # fmt: skip
    if ran.status == "no_calculation":
        return Outcome(status="answered")
    if ran.first and ran.first.reply is None:
        return Outcome(status="refused", no_program=True, reason="No program was saved.")
    if ran.first and ran.first.failed_gate:
        return Outcome(status="refused", gate=ran.first.failed_gate, reason=ran.first.reason or "")
    refusal = ran.refusal
    return Outcome(
        status="needs_choice" if ran.status == "needs_choice" else "refused",
        gate=refusal.gate if refusal else None, reason=refusal.reason if refusal else "",
    )  # fmt: skip
