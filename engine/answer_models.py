"""The answer object, as MASTER_CONTEXT.md describes it. `api/` returns it unchanged."""

from typing import Literal

from pydantic import BaseModel

from core.models import BBox
from engine.gates import GateResult
from engine.intent_models import Choice, Refusal

AnswerStatus = Literal["verified", "warning", "needs_choice", "refused"]


class CellView(BaseModel):
    """A cited cell. `raw_text` is exactly what the filing prints."""

    cell_id: str
    label: str
    raw_text: str
    unit: str
    period: str
    pdf_page: int
    printed_page: int
    bbox: BBox | None
    manual_fix: bool


class ResultView(BaseModel):
    """One figure. `value` is the unrounded number as text; `display` is rounded once."""

    name: str
    label: str
    value: str
    display: str
    unit: str
    period: str
    metric: str
    cell_ids: list[str]


class NoteView(BaseModel):
    """An exact sentence from the filing. `reason` says why it is shown."""

    note_id: str
    label: str
    text: str
    pdf_page: int
    printed_page: int
    bbox: BBox
    reason: Literal["why", "check"]


class Reconciles(CellView):
    """A printed line that shows the same amount as the result named `result`."""

    result: str


class Answer(BaseModel):
    run_id: str
    status: AnswerStatus
    headline: str
    results: list[ResultView] = []
    program: str | None = None
    operands: list[CellView] = []
    notes: list[NoteView] = []
    reconciles_with: Reconciles | None = None
    gates: list[GateResult] = []
    warnings: list[str] = []
    choices: list[Choice] = []
    refusal: Refusal | None = None
    model: str | None = None
    prompt_version: str
    year_note: str | None = None
    saved_answer: bool = False
    saved_at: str | None = None
    latency_ms: int = 0
