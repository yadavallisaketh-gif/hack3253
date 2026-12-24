"""The shapes that describe what a question asks for."""

from typing import Literal

from pydantic import BaseModel

from core.models import Basis

Operation = Literal[
    "growth", "change", "share", "margin", "free_cash_flow", "movement", "total", "lookup",
    "explain",
]  # fmt: skip
Adjustment = Literal[
    "none", "exclude_exceptional", "exclude_non_recurring", "exclude_named"
]
Status = Literal["ready", "needs_choice", "refused"]


class Choice(BaseModel):
    """A row the person may have meant. `question` can be asked as it is."""

    label: str
    question: str
    display: str | None = None


class Refusal(BaseModel):
    asked: str
    gate: str | None = None
    reason: str
    suggestion: str = ""


class Part(BaseModel):
    """One thing the question asks for.

    `cell_ids` are cells the rules already found by name or through a note. `column` is the
    plan or segment, such as Gratuity, when a table shows several side by side.
    """

    operation: Operation
    metric: str
    whole: str | None = None
    column: str | None = None
    cell_ids: list[str] = []


class Intent(BaseModel):
    question: str
    doc_id: str
    status: Status = "ready"
    basis: Basis | None = None
    year: str = ""
    year_assumed: bool = False
    adjustment: Adjustment = "none"
    named_item: str | None = None
    parts: list[Part] = []
    messages: list[str] = []
    choices: list[Choice] = []
    choices_show_figures: bool = True
    refusal: Refusal | None = None


class Stop(Exception):
    """Raised by the rules when the question must be refused or needs a choice."""

    def __init__(
        self, reason: str, *, status: Status = "refused", gate: str | None = None,
        suggestion: str = "", choices: list[Choice] | None = None,
    ) -> None:  # fmt: skip
        super().__init__(reason)
        self.reason, self.status, self.gate = reason, status, gate
        self.suggestion, self.choices = suggestion, choices or []
