"""The shape of one test question, and where the question files are."""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from engine.filing import ROOT
from engine.intent_models import Operation

EVAL = ROOT / "eval"
RESULTS = EVAL / "results"
SETTINGS = EVAL / "settings.json"

SetName = Literal["dev", "locked", "unseen"]
SETS: tuple[SetName, ...] = ("dev", "locked", "unseen")
FINAL_SETS: tuple[SetName, ...] = ("locked", "unseen")
ExpectedStatus = Literal["answer", "refused", "needs_choice"]
AnswerUnit = Literal["percent", "INR crore", "INR per share"]
ToleranceType = Literal["exact", "0.05_points"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CellName(_Strict):
    """A cell as a person names it. `column_group` is the bracket after the row's name."""

    page: int
    row: str
    year: str
    column_group: str | None = None

    def __str__(self) -> str:
        group = f" ({self.column_group})" if self.column_group else ""
        return f"{self.page}; {self.row}{group}; {self.year.removeprefix('FY')}"


class NoteName(_Strict):
    """A note that must be cited, such as page 41, note 2.20.1."""

    page: int
    label: str


class Question(_Strict):
    """One line of a question file.

    `alternative_cells` holds whole sets of cells. Citing one of them is as good as citing
    `required_cells`.
    """

    id: str
    set: SetName
    doc_id: str
    question: str
    expected_status: ExpectedStatus
    expected_value: str | None
    unit: AnswerUnit | None
    tolerance_type: ToleranceType | None
    required_cells: list[CellName]
    alternative_cells: list[list[CellName]]
    required_notes: list[NoteName]
    operation: Operation | None
    pages_needed: list[int]
    known_in_advance: bool
    written_by: str
    checked_by: str
    disagreement_note: str

    @property
    def cell_sets(self) -> list[list[CellName]]:
        return [self.required_cells, *self.alternative_cells]


class Settings(BaseModel):
    documents: dict[str, str]
    known_in_advance: dict[str, str]
    demo_questions: dict[str, str]


def load_settings(path: Path = SETTINGS) -> Settings:
    return Settings(**json.loads(path.read_text(encoding="utf-8")))


def question_file(name: SetName, folder: Path = EVAL) -> Path:
    return folder / f"{name}.jsonl"


def read_questions(path: Path) -> tuple[list[Question], list[str]]:
    """Read one file. Return the good lines, and a sentence for each bad one."""
    if not path.exists():
        return [], [f"{path.name} does not exist yet. Make it with eval.from_sheet."]
    questions, problems = [], []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            questions.append(Question(**json.loads(line)))
        except ValidationError as error:
            for one in error.errors():
                field = ".".join(map(str, one["loc"])) or "the line"
                problems.append(f"{path.name}, line {number}: {field}: {one['msg']}.")
        except (ValueError, TypeError):
            problems.append(f"{path.name}, line {number} is not a valid JSON object.")
    return questions, problems


def as_line(question: Question) -> str:
    return json.dumps(question.model_dump(mode="json"), ensure_ascii=False)
