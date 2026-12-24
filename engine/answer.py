"""Join everything: ask, check, and fill in the answer object that the website shows."""

import time
from uuid import uuid4

from core.models import Cell, Note
from core.vocabulary import EXCEPTIONAL
from engine import question_words as words
from engine import rule_program
from engine.answer_models import Answer, CellView, NoteView, Reconciles, ResultView
from engine.calculator import Step
from engine.filing import Filing
from engine.functions import BEFORE_EXCEPTIONAL
from engine.gates import ALL_GATES, Amount, GateResult
from engine.intent_models import Choice, Refusal
from engine.model_client import ModelClient, ModelServiceError
from engine.note_gates import COMPARES, ONE_OFF_CUES, linked_notes, printed_line
from engine.planner import Plan, plan
from engine.prompt import PROMPT_VERSION
from engine.runs import RunStore
from engine.saved_answers import SavedAnswer, find_saved
from engine.wording import cell_label, display, headline, left_out_words, result_label

MAX_CHOICES = 3
REPORTED = "reported"
_INNER = {"add_back": "Profit before tax", "free_cash_flow": "Free cash flow",
          "movement": "Movement in the benefit obligation"}  # fmt: skip


def answer_question(
    question: str, filing: Filing, client: ModelClient,
    saved: list[SavedAnswer] | None = None, runs: RunStore | None = None,
) -> Answer:  # fmt: skip
    """Answer one question. Raise `ModelServiceError` if no model and no stored answer helps."""
    clock = time.perf_counter()
    outcome = plan(question, filing, client, runs_folder=None)
    status = None
    if outcome.status == "model_service_error":
        stored = find_saved(question, filing, saved or [])
        status = None if stored else "model_service_error"
        answer = stored or Answer(
            run_id="", status="refused", headline="", prompt_version=PROMPT_VERSION
        )
    else:
        answer = _Builder(outcome, filing).build()
    answer = answer.model_copy(
        update={
            "run_id": uuid4().hex,
            "latency_ms": round((time.perf_counter() - clock) * 1000),
        }
    )
    if runs is not None:
        runs.save(answer, outcome.intent, status)
    if status:
        raise ModelServiceError(outcome.error or "The model service has a problem.")
    return answer


def all_gates(known: list[GateResult], refusal: Refusal | None) -> list[GateResult]:
    """List all eight gates. The one that refused is `fail`, and the rest were not reached."""
    by_name = {result.gate: result for result in known}
    if refusal and refusal.gate and by_name.get(refusal.gate, None) is None:
        by_name[refusal.gate] = GateResult(gate=refusal.gate, state="fail", detail=refusal.reason)
    missed = "The run stopped before this check." if refusal else "Not needed: nothing was calculated."
    return [
        by_name.get(gate) or GateResult(gate=gate, state="not_run", detail=missed)
        for gate in sorted(ALL_GATES)
    ]


def fill_choices(choices: list[Choice], filing: Filing, figures: bool = True) -> list[Choice]:
    """Work out the figure for each choice by rule. It stays null if any gate refuses it."""
    filled = []
    for choice in choices[:MAX_CHOICES]:
        shown = None
        if figures and (found := rule_program.answer_by_rule(choice.question, filing)):
            step = next(step for step in found[2].matched if step)
            shown = display(step.result)
        filled.append(choice.model_copy(update={"display": shown}))
    return filled


class _Builder:
    """Builds the answer for one finished plan."""

    def __init__(self, outcome: Plan, filing: Filing) -> None:
        self.outcome, self.filing, self.intent = outcome, filing, outcome.intent
        self.cells: dict[str, Cell] = {}
        self.notes: dict[str, NoteView] = {}
        self.warnings: list[str] = []

    def build(self) -> Answer:
        last = self.outcome.attempts[-1] if self.outcome.attempts else None
        answer = Answer(
            run_id="", status="refused", headline="", program=self.outcome.program,
            model=last.model if last else None, prompt_version=PROMPT_VERSION,
            year_note=self._year_note(),
        )  # fmt: skip
        gates = last.gates if last else []
        if self.outcome.status == "calculated":
            changes = self._calculated()
        elif self.outcome.status == "no_calculation":
            changes = self._only_why()
        elif self.outcome.status == "needs_choice":
            changes = self._needs_choice()
        else:
            changes = _refused(self.outcome.refusal)
            answer.program = last.program if last else None
        refusal = changes.get("refusal")
        known = changes.pop("gates", None) or gates
        return answer.model_copy(update={"gates": all_gates(known, refusal), **changes})

    def _year_note(self) -> str | None:
        if not self.intent.year_assumed:
            return None
        return f"No year was named, so {self.intent.year} is used"

    # A calculated answer ---------------------------------------------------------------------

    def _calculated(self) -> dict:
        checked, intent = self.outcome.review, self.intent
        self.warnings += checked.warnings
        pairs = [(p, s) for p, s in zip(intent.parts, checked.matched, strict=True) if s]
        shown: dict[str, ResultView] = {}
        for part, step in pairs:
            shown.setdefault(step.name, self._result(step, result_label(part, step, intent)))
        reported, reconciles = None, None
        for _, step in pairs:
            for inner in self._inner(step):
                label = _INNER[inner.function]
                if inner.function == "add_back":
                    label += left_out_words(intent)
                shown.setdefault(inner.name, self._result(inner, label))
            reported = reported or self._reported(step)
            reconciles = reconciles or self._reconciles(step)
        results = [r.model_copy(update={"name": "answer_reported"}) if r.name == REPORTED else r
                   for r in shown.values()]  # fmt: skip
        if reported:
            results.append(reported)
        for note in self.filing.notes:
            if note.id in checked.note_ids:
                self._quote(note, "check")
        for part in intent.parts:
            if part.operation == "explain" and not self._why(part.metric, part.cell_ids):
                self.warnings.append("The notes of the filing do not say why in these words.")
        first_part, first_step = pairs[0]
        return {
            "status": "warning" if self.warnings else "verified",
            "headline": headline(first_part, first_step, intent),
            "results": results, "operands": [self._cell(c) for c in self.cells.values()],
            "notes": list(self.notes.values()), "reconciles_with": reconciles,
            "warnings": self.warnings,
        }  # fmt: skip

    def _result(self, step: Step, label: str, name: str | None = None) -> ResultView:
        amount: Amount = step.result
        for cell in amount.cells:
            self.cells[cell.id] = cell
        return ResultView(
            name=name or step.name, label=label, value=f"{amount.value:f}", display=display(amount),
            unit=amount.unit, period=amount.period, metric=amount.metric,
            cell_ids=list(dict.fromkeys(cell.id for cell in amount.cells)),
        )  # fmt: skip

    def _inner(self, step: Step) -> list[Step]:
        """Return the lines that this line was worked out from."""
        used = [amount for amounts in step.arguments.values() for amount in amounts]
        return [
            s for s in self.outcome.calculation.steps
            if s.function in _INNER and s.name != step.name and s.result in used
        ]  # fmt: skip

    def _reported(self, step: Step) -> ResultView | None:
        if self.intent.adjustment == "none" or step.function not in COMPARES:
            return None
        if not any(c.metric == EXCEPTIONAL for c in step.result.cells) and not any(
            c.metric == BEFORE_EXCEPTIONAL for c in step.result.cells
        ):
            return None  # another measure in the same question, such as revenue
        plain = rule_program.reported(step, self.filing)
        if plain is None:
            self.warnings.append("The reported figure could not be worked out for comparison.")
            return None
        word = "growth" if step.function == "growth_pct" else "change"
        return self._result(plain.steps[0], f"Profit before tax {word}, as reported", REPORTED)

    def _reconciles(self, step: Step) -> Reconciles | None:
        """Find the printed line that equals an adjusted profit of this year."""
        for adjusted in [*self._inner(step), step]:
            result = adjusted.result
            if adjusted.function != "add_back" or result.period != self.intent.year:
                continue
            line = printed_line(result, self.filing)
            if line is not None and line.value == result.value and line.all_ok:
                return Reconciles(**self._cell(line).model_dump(), result=adjusted.name)
        return None

    def _cell(self, cell: Cell) -> CellView:
        table = self.filing.tables[cell.table_id]
        return CellView(
            cell_id=cell.id, label=cell_label(cell), raw_text=cell.raw_text, unit=cell.unit,
            period=cell.period, pdf_page=table.pdf_page, printed_page=table.printed_page,
            bbox=cell.bbox, manual_fix=cell.manual_fix,
        )  # fmt: skip

    # Sentences from the notes ------------------------------------------------------------------

    def _quote(self, note: Note, reason: str) -> None:
        self.notes.setdefault(note.id, NoteView(
            note_id=note.id, label=note.label, text=note.text, pdf_page=note.pdf_page,
            printed_page=note.pdf_page - self.filing.document.printed_offset, bbox=note.bbox,
            reason=reason,
        ))  # fmt: skip

    def _why(self, metric: str, cell_ids: list[str]) -> list[Note]:
        """Quote the sentences that hold the words the question asks about."""
        clause = next(
            (c for c in words.clauses_of(self.intent.question) if words.EXPLAIN.search(c)), ""
        )
        cues: set[str] = set()
        if words.ONE_OFF_WORDS.search(clause):
            cues = ONE_OFF_CUES
        elif "exceptional" in clause:
            cues = {"exceptional"}
        elif metric == EXCEPTIONAL:
            cues = ONE_OFF_CUES | {"exceptional"}
        ids = cell_ids or [
            c.id for c in self.filing.cells if c.metric == metric and c.period == self.intent.year
        ]
        linked = {n.id: n for i in ids for n in linked_notes(i, self.filing) if cues & set(n.cues)}
        for note in linked.values():
            self._quote(note, "why")
        return list(linked.values())

    def _only_why(self) -> dict:
        quoted = [n for p in self.intent.parts for n in self._why(p.metric, p.cell_ids)]
        if not quoted:
            return _refused(Refusal(
                asked=self.intent.question, gate="G6",
                reason="The notes linked to these figures do not say why.",
                suggestion="Ask for the figure itself, or why an exceptional item is non-recurring.",
            ))  # fmt: skip
        labels = " and ".join(dict.fromkeys(n.label for n in quoted))
        detail = "The sentences are quoted exactly from the linked note."
        return {
            "status": "verified", "headline": f"Note {labels} of the filing explains this.",
            "notes": list(self.notes.values()),
            "gates": [GateResult(gate="G6", state="pass", detail=detail)],
        }  # fmt: skip

    # Choices -----------------------------------------------------------------------------------

    def _needs_choice(self) -> dict:
        refusal = self.intent.refusal
        gate = refusal.gate if refusal else None
        gates = [GateResult(gate=gate, state="warn", detail=refusal.reason)] if gate else []
        return {
            "status": "needs_choice", "refusal": None, "gates": gates,
            "headline": " ".join(t for t in (refusal.reason, refusal.suggestion) if t),
            "choices": fill_choices(
                self.intent.choices, self.filing, self.intent.choices_show_figures
            ),
        }  # fmt: skip


def _refused(refusal: Refusal | None) -> dict:
    refusal = refusal or Refusal(asked="", reason="The question could not be answered.")
    if not refusal.suggestion:
        tip = "Ask about one measure and one year that the filing prints."
        refusal = refusal.model_copy(update={"suggestion": tip})
    return {"status": "refused", "headline": "CellProof cannot answer this.", "refusal": refusal}
