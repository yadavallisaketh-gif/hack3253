"""Score answers against the question files. Every measure is a count, such as 11 of 14."""

from collections.abc import Collection, Iterable, Sequence
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from statistics import median
from typing import Literal

from pydantic import BaseModel

from engine.meaning_gates import FUNCTIONS_FOR
from eval.schema import NoteName, Question

POINTS = Decimal("0.05")
# "answered" is used by the systems that verify nothing.
OutcomeStatus = Literal[
    "verified", "warning", "answered", "needs_choice", "refused", "unreadable", "service_error"
]
SHOWN = {"verified", "warning", "answered"}
DECLINED = {"refused", "needs_choice"}
FailureGroup = Literal[
    "parsing", "retrieval", "wrong row", "wrong operation", "note missed", "wrong refusal",
    "model service",
]  # fmt: skip
METRICS = (
    "verified_answer_accuracy", "wrong_answers_shown", "numerical_accuracy", "citation_precision",
    "citation_recall", "correct_refusals", "wrong_refusals",
)  # fmt: skip


class Outcome(BaseModel):
    """What one system said to one question."""

    status: OutcomeStatus
    value: str | None = None
    unit: str | None = None
    cells: list[str] = []
    notes: list[NoteName] = []
    page: int | None = None
    function: str | None = None
    gate: str | None = None
    reason: str = ""
    no_program: bool = False  # there was no saved program to run again
    latency_ms: int | None = None


class Count(BaseModel):
    numerator: int = 0
    denominator: int = 0

    def __str__(self) -> str:
        return f"{self.numerator} of {self.denominator}" if self.denominator else "no cases"


class Score(BaseModel):
    """How one outcome compares with the written answer."""

    id: str
    set: str
    known_in_advance: bool
    status_ok: bool
    value_ok: bool
    rounded: bool  # right only after rounding to the decimals of the written answer
    evidence_ok: bool
    verified: bool
    wrong_shown: bool
    asks_number: bool  # the written answer is a number
    answerable: bool
    declined: bool
    cited: int
    accepted: int
    required: int
    operation_ok: bool | None
    pages: int
    latency_ms: int | None
    group: FailureGroup | None = None


def as_decimal(text: str | None) -> Decimal | None:
    try:
        number = Decimal(text) if text else None
    except InvalidOperation:
        return None
    return number if number is not None and number.is_finite() else None


def _decimals(number: Decimal) -> int:
    return max(0, -number.as_tuple().exponent)


def value_matches(expected: str, actual: str | None, tolerance: str | None) -> tuple[bool, bool]:
    """Return (right, right only after rounding).

    The unrounded value is compared first. If that fails and the written answer has fewer
    decimals, the value is rounded half up to those decimals and compared again.
    """
    wanted, got = as_decimal(expected), as_decimal(actual)
    if wanted is None or got is None:
        return False, False
    allowed = POINTS if tolerance == "0.05_points" else Decimal(0)
    if abs(wanted - got) <= allowed:
        return True, False
    if _decimals(wanted) < _decimals(got):
        rounded = got.quantize(Decimal(1).scaleb(-_decimals(wanted)), ROUND_HALF_UP)
        return rounded == wanted, rounded == wanted
    return False, False


def best_match(cited: Collection[str], sets: Sequence[Collection[str]]) -> tuple[int, int]:
    """Return (accepted, required) for the acceptable set that fits the citations best."""

    def fit(wanted: Collection[str]) -> tuple[bool, float]:
        shared = len(set(cited) & set(wanted))
        return shared == len(set(wanted)), 2 * shared / ((len(set(cited)) + len(set(wanted))) or 1)

    best = max(sets, key=fit)
    return len(set(cited) & set(best)), len(set(best))


def score(
    q: Question, outcome: Outcome, sets: Sequence[Collection[str]], *,
    cites_cells: bool = True, cites_notes: bool = True,
) -> Score:  # fmt: skip
    """Compare one outcome with the written answer. `sets` holds the acceptable cell ids."""
    shown, answerable = outcome.status in SHOWN, q.expected_status == "answer"
    status_ok = shown if answerable else outcome.status == q.expected_status
    value_ok, rounded = False, False
    if answerable and shown:
        if q.expected_value is None:
            value_ok = True  # a "why" question: only the evidence can be right or wrong
        elif outcome.unit == q.unit:
            value_ok, rounded = value_matches(q.expected_value, outcome.value, q.tolerance_type)
    accepted, required = best_match(outcome.cells, sets) if answerable else (0, 0)
    cells_ok = not cites_cells or accepted == required
    notes_ok = not cites_notes or set(q.required_notes) <= set(outcome.notes)
    evidence_ok = not answerable or (cells_ok and notes_ok)
    operation_ok = None
    if q.operation and answerable and outcome.function:
        operation_ok = outcome.function in FUNCTIONS_FOR.get(q.operation, set())
    return Score(
        id=q.id, set=q.set, known_in_advance=q.known_in_advance, status_ok=status_ok,
        value_ok=value_ok, rounded=rounded, evidence_ok=evidence_ok,
        verified=status_ok and evidence_ok and (value_ok or not answerable),
        wrong_shown=shown and outcome.value is not None and not value_ok,
        asks_number=answerable and q.expected_value is not None, answerable=answerable,
        declined=outcome.status in DECLINED, cited=len(set(outcome.cells)), accepted=accepted,
        required=required, operation_ok=operation_ok, pages=len(q.pages_needed),
        latency_ms=outcome.latency_ms,
    )  # fmt: skip


def _count(scores: Iterable[Score], field: str) -> Count:
    values = [getattr(s, field) for s in scores]
    return Count(numerator=sum(map(bool, values)), denominator=len(values))


def count_metrics(scores: Sequence[Score], *, cites_cells: bool = True) -> dict[str, Count]:
    """Add up the seven measures. Citations are left out for a system that cites no cells."""
    answerable = [s for s in scores if s.answerable]
    not_answerable = [s for s in scores if not s.answerable]
    counts = {
        "verified_answer_accuracy": _count(scores, "verified"),
        "wrong_answers_shown": _count(scores, "wrong_shown"),
        "numerical_accuracy": _count([s for s in scores if s.asks_number], "value_ok"),
        "correct_refusals": _count(not_answerable, "declined"),
        "wrong_refusals": _count(answerable, "declined"),
    }
    if cites_cells:
        accepted = sum(s.accepted for s in scores)
        counts["citation_precision"] = Count(
            numerator=accepted, denominator=sum(s.cited for s in scores)
        )
        counts["citation_recall"] = Count(
            numerator=accepted, denominator=sum(s.required for s in scores)
        )
    return {name: counts[name] for name in METRICS if name in counts}


class Logged(BaseModel):
    """Measures that are written down but not shown as main results."""

    citation_f1: Count | None = None  # 2 x accepted, over cited plus required
    correct_operation: Count
    multi_page_accuracy: Count
    median_ms: int | None
    right_only_after_rounding: list[str]


def logged_only(scores: Sequence[Score], *, cites_cells: bool = True) -> Logged:
    times = [s.latency_ms for s in scores if s.latency_ms is not None]
    f1 = Count(
        numerator=2 * sum(s.accepted for s in scores),
        denominator=sum(s.cited + s.required for s in scores),
    )
    return Logged(
        citation_f1=f1 if cites_cells else None,
        correct_operation=_count([s for s in scores if s.operation_ok is not None], "operation_ok"),
        multi_page_accuracy=_count([s for s in scores if s.pages > 1], "verified"),
        median_ms=round(median(times)) if times else None,
        right_only_after_rounding=[s.id for s in scores if s.rounded],
    )


def failure_group(
    q: Question, outcome: Outcome, result: Score, sets: Sequence[Collection[str]],
    retrieved: Collection[str], one_offs: Collection[str],
) -> FailureGroup | None:  # fmt: skip
    """Put a failure in one group by fixed rules, tried in this order. None means no failure.

    `retrieved` holds the cell ids the search found, `one_offs` the exceptional items.
    """
    if result.verified:
        return None
    if outcome.status == "service_error":
        return "model service"
    if not result.answerable:
        return "wrong refusal"  # it answered, or it asked instead of refusing
    reachable = not retrieved or any(set(wanted) <= set(retrieved) for wanted in sets)
    if not result.status_ok:
        if outcome.gate == "G7":
            return "parsing"  # the second read of the page did not agree
        return "wrong refusal" if reachable and outcome.gate != "G2" else "retrieval"
    if not result.value_ok and result.operation_ok is False:
        return "wrong operation"
    if result.accepted < result.required:
        if not reachable:
            return "retrieval"
        missing = min((set(wanted) - set(outcome.cells) for wanted in sets), key=len)
        return "note missed" if missing & set(one_offs) else "wrong row"
    return "note missed" if result.value_ok else "wrong operation"
