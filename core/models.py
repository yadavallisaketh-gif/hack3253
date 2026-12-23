"""Data shapes that match the tables in the database, field for field."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

UNKNOWN = "unknown"

Unit = Literal[
    "INR crore", "USD million", "INR per share", "percent", "shares", "unknown"
]
Basis = Literal["consolidated", "standalone"]
LinkType = Literal["reference", "marker", "exceptional"]
Fraction = Annotated[float, Field(ge=0, le=1)]


class BBox(BaseModel):
    """A box on a page. Fractions of the page size, measured from the top left corner."""

    model_config = ConfigDict(frozen=True)

    x0: Fraction
    y0: Fraction
    x1: Fraction
    y1: Fraction

    def as_list(self) -> list[float]:
        """Return `[x0, y0, x1, y1]`, the form stored in the database."""
        return [round(v, 6) for v in (self.x0, self.y0, self.x1, self.y1)]


class Document(BaseModel):
    id: str
    company: str
    title: str
    basis: Basis
    currency: str
    source_url: str
    sha256: str
    pdf_pages: int
    printed_offset: int
    parser_version: str


class Table(BaseModel):
    id: str
    doc_id: str
    pdf_page: int
    printed_page: int
    title: str
    statement: str
    unit: Unit = UNKNOWN
    currency: str = UNKNOWN
    parser: str


class Cell(BaseModel):
    """One value cell. `value` is None when nothing was reported or nothing could be read."""

    id: str
    table_id: str
    row: int
    col: int
    section: str = ""
    row_label: str = ""
    col_path: str = ""
    raw_text: str = ""
    value: Decimal | None = None
    unit: Unit = UNKNOWN
    currency: str = UNKNOWN
    period: str = UNKNOWN
    metric: str = UNKNOWN
    bbox: BBox | None = None
    value_ok: bool | None = None
    row_ok: bool | None = None
    col_ok: bool | None = None
    manual_fix: bool = False

    @field_validator("value", mode="before")
    @classmethod
    def _no_floats(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError("Filing values must be Decimal or text, never float.")  # noqa: TRY004 - Pydantic needs ValueError
        return value

    @property
    def all_ok(self) -> bool:
        """True when all three parts of the second read agree."""
        return bool(self.value_ok and self.row_ok and self.col_ok)


class Note(BaseModel):
    """One sentence of a note. Sentence 0 is the note's heading."""

    id: str
    doc_id: str
    pdf_page: int
    label: str
    sentence_no: int
    text: str
    bbox: BBox
    cues: list[str] = []


class NoteAmount(BaseModel):
    id: str
    note_id: str
    raw_text: str
    value: Decimal
    unit: Unit
    currency: str


class CellNote(BaseModel):
    cell_id: str
    note_id: str
    link_type: LinkType
