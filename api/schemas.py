"""What the API receives and returns. The answer itself is described in engine/answer_models.py."""

from typing import Any

from pydantic import BaseModel, Field

from engine.answer_models import CellView
from engine.intent import MAX_QUESTION


class AskRequest(BaseModel):
    doc_id: str = Field(min_length=1, max_length=40)
    question: str = Field(min_length=1, max_length=MAX_QUESTION)


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


class HealthResponse(BaseModel):
    """What GET /api/health returns. `model` is the one that is asked first."""

    status: str
    version: str
    model: str


class Example(BaseModel):
    """An example question of a filing, shown as a button."""

    label: str = Field(min_length=1)
    question: str = Field(min_length=1, max_length=MAX_QUESTION)


class DocumentView(BaseModel):
    """One filing. `pages` are the PDF pages that have an image."""

    id: str
    company: str
    title: str
    basis: str
    currency: str
    source_url: str
    pdf_pages: int
    printed_offset: int
    years: list[str]
    pages: list[int]
    examples: list[Example]


class CellDetail(CellView):
    """A cell with everything known about it."""

    doc_id: str
    table_title: str
    section: str
    column: str
    value: str | None
    currency: str
    metric: str
    value_ok: bool | None
    row_ok: bool | None
    col_ok: bool | None


class RunView(BaseModel):
    """One saved run: the columns of the `runs` table."""

    id: str
    doc_id: str
    question: str
    intent: dict[str, Any] | None
    program: str | None
    results: list[dict[str, Any]] | None
    operands: list[dict[str, Any]] | None
    gates: list[dict[str, Any]] | None
    status: str | None
    model: str | None
    prompt_version: str | None
    saved_from_cache: bool
    latency_ms: int | None
    created_at: str | None
