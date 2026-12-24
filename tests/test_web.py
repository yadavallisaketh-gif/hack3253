"""The interface: its types and example data must match the API, and it may hold no figures."""

import json
import re

import pytest

from api import schemas
from engine import answer_models, gates, intent_models
from engine.answer_models import Answer
from engine.filing import DATABASE, REGISTRY, ROOT, load_filing
from engine.saved_answers import load_saved
from tests.saved_client import D1, D4

WEB = ROOT / "web"
MOCKS = WEB / "public" / "mock"
TYPES = (WEB / "src" / "types.ts").read_text(encoding="utf-8")
STATES = {"empty", "loading", "verified", "warning", "needs_choice", "refused", "error", "saved"}


def mock(state: str) -> dict:
    return json.loads((MOCKS / f"{state}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "model",
    [
        answer_models.Answer, answer_models.CellView, answer_models.ResultView,
        answer_models.NoteView, gates.GateResult, intent_models.Choice, intent_models.Refusal,
        schemas.DocumentView, schemas.Example, schemas.ErrorDetail,
    ],
    ids=lambda model: model.__name__,
)  # fmt: skip
def test_the_types_have_the_same_fields_as_the_api(model) -> None:
    body = re.search(rf"export interface {model.__name__} \{{\n(.*?)\n\}}", TYPES, re.DOTALL)
    assert body
    assert set(re.findall(r"^  (\w+)\??:", body[1], re.MULTILINE)) == set(model.model_fields)


def test_there_is_one_example_file_for_each_state() -> None:
    assert {path.stem for path in MOCKS.glob("*.json")} == STATES
    for state in STATES:
        assert (mock(state)["mock"], mock(state)["state"]) == (True, state)


@pytest.mark.parametrize("state", ["verified", "warning", "needs_choice", "refused", "saved"])
def test_the_example_answers_are_valid_and_cite_real_cells(state: str) -> None:
    answer = Answer.model_validate(mock(state)["answer"])
    assert answer.status == ("verified" if state == "saved" else state)
    assert set(mock(state)["answer"]) == set(Answer.model_fields)
    cells = {cell.id: cell for cell in load_filing("infy26c", DATABASE, REGISTRY).cells}
    for operand in answer.operands:
        cell = cells[operand.cell_id]
        assert (operand.raw_text, operand.bbox) == (cell.raw_text, cell.bbox)


def test_example_answers_say_the_same_as_the_stored_ones() -> None:
    stored = {entry.question: entry for entry in load_saved()}
    for state, question in (("verified", D1), ("refused", D4), ("saved", D1)):
        answer = Answer.model_validate(mock(state)["answer"])
        assert answer.headline == stored[question].answer.headline
        assert answer.results == stored[question].answer.results


def test_no_printed_figure_is_written_in_the_interface() -> None:
    source = "\n".join(
        path.read_text(encoding="utf-8") for path in (WEB / "src").iterdir() if path.is_file()
    )
    printed = {c.raw_text.strip("()") for c in load_filing("infy26c", DATABASE, REGISTRY).cells}
    figures = {text for text in printed if re.search(r"\d[,.]\d", text)}
    assert len(figures) > 100
    assert [text for text in figures if re.search(rf"(?<![\d.,]){re.escape(text)}(?!\d)", source)] == []


def test_the_docker_image_gets_only_what_it_needs() -> None:
    lines = (ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines()
    copied = [line for line in lines if line.startswith("COPY")]
    assert "COPY --from=web /web/dist web/dist" in copied
    assert "COPY eval/results/ eval/results/" in copied
    others = [line for line in copied if line != "COPY eval/results/ eval/results/"]
    assert not any(re.search(r"\b(ingest|tests|eval)\b", line) for line in others)


def test_only_the_final_result_of_the_test_goes_into_the_image() -> None:
    """The questions, expected answers and saved replies of the test must stay out."""
    text = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    rules = [line for line in text.splitlines() if "eval" in line and not line.startswith("#")]
    assert rules == [
        "!eval", "eval/*", "!eval/results", "eval/results/*",
        "!eval/results/.gitkeep", "!eval/results/final.json",
    ]  # fmt: skip
    assert (ROOT / "eval" / "results" / ".gitkeep").is_file()
