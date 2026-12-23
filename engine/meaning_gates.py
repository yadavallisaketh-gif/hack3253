"""Gates G7 and G8, and the review that joins G6 to G8 after a program has run.

`preflight` holds the parts of G6 and G8 that need no program, so no AI call is wasted.
"""

from collections.abc import Collection, Iterable

from pydantic import BaseModel

from core.models import UNKNOWN, Cell
from core.vocabulary import EXCEPTIONAL
from engine.calculator import Calculation, Step
from engine.filing import Filing
from engine.functions import BEFORE_EXCEPTIONAL, excludes_every_exceptional_item
from engine.gates import ALL_GATES, Amount, Gate, GateResult, Problem, run_check
from engine.intent import ADJUSTABLE
from engine.intent_models import Choice, Intent, Part, Refusal
from engine.note_gates import Findings, check_notes, one_off_items, profits_in
from engine.question_limits import unknown_sum, unshown_limit, unused_item

FUNCTIONS_FOR = {
    "growth": {"growth_pct"}, "change": {"change"}, "share": {"share_pct"},
    "margin": {"margin_pct"}, "free_cash_flow": {"free_cash_flow"}, "movement": {"movement"},
    "total": {"total", "value"}, "lookup": {"value", "add_back"},
}  # fmt: skip
_CRASHED = "This check stopped working, so the answer cannot be trusted."


class Review(BaseModel):
    """The outcome of G6 to G8. `matched` has one entry for each part, or None for "why"."""

    gates: list[GateResult] = []
    problem: Problem | None = None
    final: bool = False
    warnings: list[str] = []
    note_ids: list[str] = []
    matched: list[Step | None] = []


# G7 -------------------------------------------------------------------------------------------


def second_read_problem(cells: Iterable[Cell]) -> str | None:
    """G7: the value, row and column of every cell agreed when the page was read again."""
    names = {"value_ok": "its value", "row_ok": "its row label", "col_ok": "its column heading"}
    for cell in cells:
        if wrong := [words for flag, words in names.items() if getattr(cell, flag) is not True]:
            return (
                f'"{cell.row_label}" ({cell.period}) did not pass the second read of the page: '
                f"{' and '.join(wrong)} could not be confirmed."
            )
    return None


# G8 -------------------------------------------------------------------------------------------


def _measure_fits(part: Part, amount: Amount, intent: Intent, cells: dict[str, Cell]) -> bool:
    if part.metric in ADJUSTABLE and intent.adjustment != "none":
        return amount.metric in ADJUSTABLE  # G6 checks what was left out
    if part.metric == BEFORE_EXCEPTIONAL and amount.adjustments:
        return excludes_every_exceptional_item(amount, cells)
    return amount.metric == part.metric and not amount.adjustments


def _mismatch(part: Part, step: Step, intent: Intent, cells: dict[str, Cell]) -> str | None:
    """Say why one line of the program does not answer this part, or return None."""
    asked = part.metric.replace("_", " ")
    if step.function in ("growth_pct", "change", "margin_pct"):
        amounts = profits_in(step)
    elif step.function == "share_pct":
        amounts = list(step.arguments["part"])
    else:
        amounts = [step.result]
    for amount in amounts:
        if not _measure_fits(part, amount, intent, cells):
            return f"The question asks about {asked}, but the program uses {amount.label}."
    if amounts[0].period != intent.year:
        return f"The question asks about {intent.year}, but the program uses {amounts[0].period}."
    if step.function == "share_pct":
        whole = step.arguments["whole"][0]
        if part.whole not in (whole.metric, whole.made_by):
            return f"The share must be of {(part.whole or '').replace('_', ' ')}, not of {whole.label}."
    used = {cell.id for cell in step.result.cells}
    wanted = set(part.cell_ids)
    exact = part.metric != EXCEPTIONAL or part.operation not in ("growth", "change")
    if wanted and (used != wanted if exact else not wanted <= used):
        return f"The program does not use exactly the cells that show {asked} for this question."
    return None


def match_parts(
    intent: Intent, calculation: Calculation, filing: Filing
) -> tuple[list[Step | None], str | None]:
    """Find the line that answers each part. Return them, and what is wrong if one is missing."""
    cells = {cell.id: cell for cell in filing.cells}
    matched: list[Step | None] = []
    problem = None
    for part in intent.parts:
        if part.operation == "explain":
            matched.append(None)
            continue
        asked = part.metric.replace("_", " ")
        if part.metric == UNKNOWN or part.whole == UNKNOWN:
            return matched, "The question names a measure that CellProof does not know."
        wanted = FUNCTIONS_FOR[part.operation]
        reason = (
            f"The question asks for the {part.operation.replace('_', ' ')} of {asked}, but the "
            f"program has no line with {' or '.join(sorted(wanted))} for it."
        )
        fit = None
        for step in calculation.steps:
            if step.function not in wanted:
                continue
            mismatch = _mismatch(part, step, intent, cells)
            if mismatch is None:
                fit = step
                break
            reason = mismatch
        matched.append(fit)
        if fit is None and problem is None:
            problem = reason
    if problem is None and not any(s and s.name == "answer" for s in matched):
        problem = 'The line named "answer" is not something the question asked for.'
    return matched, problem


def _basis_problem(intent: Intent, filing: Filing) -> str | None:
    if intent.basis not in (None, filing.document.basis):
        return f"The question asks for {intent.basis} figures, but the filing is {filing.document.basis}."
    return None


# All three --------------------------------------------------------------------------------------


def review(
    intent: Intent, calculation: Calculation, filing: Filing,
    enabled: Collection[Gate] = ALL_GATES,
) -> Review:  # fmt: skip
    """Check a finished calculation. G8 comes first: it decides which lines answer what."""
    matched: list[Step | None] = []
    found = Findings()

    def same_meaning() -> str | None:
        nonlocal matched
        matched, problem = match_parts(intent, calculation, filing)
        return _basis_problem(intent, filing) or problem

    def notes() -> str | None:
        nonlocal found
        found = check_notes(intent, calculation.steps, [s for s in matched if s], filing)
        found.problems.sort(key=lambda pair: not pair[1])  # final problems first
        return found.problems[0][0] if found.problems else None

    problems: dict[Gate, str | None] = {
        "G8": run_check(same_meaning),
        "G6": run_check(notes),
        "G7": run_check(second_read_problem, calculation.operands),
    }
    passed = {
        "G6": " ".join(dict.fromkeys(found.facts)) or "Nothing in the notes changes these figures.",
        "G7": "Every value, row label and column heading was confirmed by a second read.",
        "G8": "The program answers every part of the question with the right measure.",
    }
    gates = []
    for gate in ("G6", "G7", "G8"):
        if gate not in enabled:
            state, detail = "not_run", "This check was switched off."
        elif problems[gate]:
            state, detail = "fail", problems[gate]
        elif gate == "G6" and found.warnings:
            state, detail = "warn", " ".join(found.warnings)
        else:
            state, detail = "pass", passed[gate]
        gates.append(GateResult(gate=gate, state=state, detail=detail))
    failed = [g for g in ("G8", "G6", "G7") if g in enabled and problems[g]]
    final_g6 = bool(found.problems) and found.problems[0][1] and "G6" in enabled
    if final_g6:
        failed = ["G6"]  # nothing the model writes can mend this
    problem = Problem(gate=failed[0], message=problems[failed[0]]) if failed else None
    return Review(
        gates=gates, problem=problem, final=final_g6, matched=matched, note_ids=found.note_ids,
        warnings=found.warnings if "G6" in enabled else [],
    )  # fmt: skip


def preflight(
    intent: Intent, filing: Filing, enabled: Collection[Gate] = ALL_GATES
) -> Intent:
    """Refuse or ask before the model is called, when the question alone is enough."""
    if intent.status != "ready":
        return intent
    if "G8" in enabled:
        reason, name = None, intent.parts[0].metric.replace("_", " ")
        try:
            if limit := unshown_limit(intent, filing):
                reason = f'The question limits the figure to "{limit}", but no row found for it shows that.'
            elif clause := unknown_sum(intent):
                reason = f'CellProof has no function for the sum in "{clause}".'
            elif item := unused_item(intent):
                reason = f'It is not clear what the question wants to know about "{item}".'
        except Exception:  # noqa: BLE001 - a check that crashes counts as failed
            reason = _CRASHED
        if reason:
            tip = f'Ask without it, for example "What was {name} in {intent.year}?"'
            return _stopped(intent, "G8", reason, tip)
    if "G6" in enabled and intent.adjustment == "exclude_non_recurring":
        try:
            called, others = one_off_items(intent, filing)
        except Exception:  # noqa: BLE001
            return _stopped(intent, "G6", _CRASHED, "Ask the question in another way.")
        if others:
            return _ask_which(intent, called, others)
    return intent


def _stopped(intent: Intent, gate: Gate, reason: str, tip: str) -> Intent:
    refusal = Refusal(asked=intent.question, gate=gate, reason=reason, suggestion=tip)
    return intent.model_copy(update={"status": "refused", "refusal": refusal})


def _ask_which(intent: Intent, called: list[str], others: list[str]) -> Intent:
    part = next(p for p in intent.parts if p.metric in ADJUSTABLE)
    base = {
        "growth": "By how much did profit before tax grow in {year}",
        "change": "By how much did profit before tax change in {year}",
        "margin": "What was the profit before tax margin in {year}",
    }.get(part.operation, "What was profit before tax in {year}").format(year=intent.year)
    quoted = " and ".join(f'"{name}"' for name in called)
    if called:
        reason = f"The notes describe only {quoted} as non-recurring, not every exceptional item."
    else:
        reason = "The notes do not describe any exceptional item as non-recurring."
    choices = []
    if len(called) == 1:
        choices.append(
            Choice(label=f"Leave out only {called[0]}", question=f"{base} excluding {called[0]}?")
        )
    choices += [
        Choice(label="Leave out every exceptional item", question=f"{base} excluding exceptional items?"),
        Choice(label="Leave nothing out", question=f"{base}?"),
    ]
    refusal = Refusal(
        asked=intent.question, gate="G6", reason=reason,
        suggestion="Choose what should be left out.",
    )  # fmt: skip
    return intent.model_copy(
        update={"status": "needs_choice", "refusal": refusal, "choices": choices}
    )
