"""The spreadsheet, the question files, the hashes and the names of cells."""

import json
import re
from pathlib import Path

import pytest

from eval import from_sheet, validate
from eval.cells import CellNotFound, cell_id_sets, resolve
from eval.from_sheet import (
    SheetProblem,
    plain_text,
    read_row,
    read_rows_used,
    read_year,
    write_files,
)
from eval.schema import SETS, as_line, load_settings, question_file, read_questions
from tests.eval_data import FILING, FILINGS, growth, name, question, refusal

HEADINGS = [
    "No.", "Set (Practice, Locked, TCS)", "Company", "Idea", "Question",
    "CellProof should (Answer, Refuse, Ask to choose)", "Correct answer",
    "Unit (%, \u20b9 crore, \u20b9 per share)", "PDF pages", "Rows used", "Written by",
    "Checked by", "Same answer?", "Notes",
]  # fmt: skip
ROW = {
    "no": "1", "set": "Practice", "company": "Infosys", "idea": "Invented", "question": "Invented?",
    "cellproof should": "Answer", "correct answer": "1,234", "unit": "\u20b9 crore",
    "pdf pages": "3, 45", "rows used": "3; Invented row; 2026\n45; Other row (Gratuity); 2025",
    "written by": "Ann", "checked by": "Ben", "same answer": "Yes", "notes": "",
}  # fmt: skip


def converted(**changes):
    return read_row(ROW | {k.replace("_", " "): v for k, v in changes.items()}, load_settings())


# One row -----------------------------------------------------------------------------------------


def test_a_row_becomes_a_question() -> None:
    q, remarks = converted()
    assert (q.id, q.set, q.doc_id, remarks) == ("dev-1", "dev", "infy26c", [])
    assert (q.expected_value, q.unit, q.tolerance_type) == ("1234", "INR crore", "exact")
    assert q.required_cells == [
        name("Invented row"), name("Other row", "FY2025", page=45, group="Gratuity")
    ]  # fmt: skip
    assert (q.pages_needed, q.operation, q.known_in_advance) == ([3, 45], None, False)


def test_a_percentage_has_a_tolerance_and_keeps_its_decimals() -> None:
    q, _ = converted(correct_answer="9.70%", unit="%", idea="Growth")
    assert (q.expected_value, q.tolerance_type, q.operation) == ("9.70", "0.05_points", "growth")


@pytest.mark.parametrize(
    ("value", "number_format", "text"),
    [(0.0977, "0.00%", "9.77"), (9.77, "General", "9.77"), (3.0, "0", "3"), (" x ", "@", "x"),
     (None, "", ""), (178650, "#,##0", "178650")],
)  # fmt: skip
def test_spreadsheet_numbers_are_read_as_typed(value, number_format: str, text: str) -> None:
    assert plain_text(value, number_format) == text


@pytest.mark.parametrize("text", ["2026", "FY26", "FY2026", "2025-26", "FY2025-26", "31 March 2026"])
def test_years(text: str) -> None:
    assert read_year(text) == "FY2026"


@pytest.mark.parametrize("text", ["", "this year", "2025, 2026", "2024-2026", "FY2024-26"])
def test_unclear_years_are_refused(text: str) -> None:
    with pytest.raises(SheetProblem, match="not clear"):
        read_year(text)


def test_or_starts_another_set_and_a_note_is_a_note() -> None:
    sets, notes = read_rows_used("3; A; 2026\nOR\np3; B; 2026\n3; C (net); 2026\n41; note 2.20.1")
    assert [[c.row for c in one] for one in sets] == [["A"], ["B", "C"]]
    assert (sets[1][1].column_group, notes[0].page, notes[0].label) == ("net", 41, "2.20.1")


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"set": "Extra"}, "must be one of"),
        ({"company": "Nobody"}, "not known"),
        ({"question": ""}, "is empty"),
        ({"checked_by": ""}, "is empty"),
        ({"correct_answer": ""}, "is empty"),
        ({"correct_answer": "about 5"}, "not one number"),
        ({"correct_answer": "5%"}, "unit is not %"),
        ({"unit": "dollars"}, "unit"),
        ({"rows_used": "3, Revenue, 2026"}, "page; row name; year"),
        ({"rows_used": "three; Revenue; 2026"}, "not a page number"),
        ({"pdf_pages": "3-6"}, "range"),
        ({"same_answer": ""}, "Yes or No"),
        ({"same_answer": "No"}, "how you settled it"),
    ],
)  # fmt: skip
def test_a_gap_is_reported_and_never_filled(changes: dict, message: str) -> None:
    with pytest.raises(SheetProblem, match=re.escape(message)):
        converted(**changes)


def test_a_refusal_keeps_no_value_and_a_disagreement_is_kept() -> None:
    q, remarks = converted(
        cellproof_should="Ask to choose", correct_answer="n/a", same_answer="No", notes="We talked."
    )
    assert (q.expected_status, q.expected_value, q.unit) == ("needs_choice", None, None)
    assert (q.disagreement_note, len(remarks)) == ("We talked.", 1)


def test_only_t1_and_t2_are_known_in_advance() -> None:
    settings = load_settings()
    for text in settings.known_in_advance.values():
        assert converted(question=text, set="TCS", company="TCS")[0].known_in_advance
    assert converted(no="T1", set="TCS", company="TCS")[0].known_in_advance


# The whole spreadsheet ---------------------------------------------------------------------------


def make_book(path: Path, rows: list[dict[str, str]]) -> Path:
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Questions"
    sheet["A1"] = "Invented questions"
    for column, heading in enumerate(HEADINGS, start=1):
        sheet.cell(3, column, heading)
    for number, row in enumerate(rows, start=4):
        for column, value in enumerate(row.values(), start=1):
            sheet.cell(number, column, value)
    book.save(path)
    return path


def test_a_spreadsheet_is_converted(tmp_path) -> None:
    rows = [ROW, ROW | {"set": "Locked", "question": "Other?"}, ROW | {"set": "TCS", "company": "TCS"}]
    questions, problems, _ = from_sheet.convert(make_book(tmp_path / "q.xlsx", rows), load_settings())
    assert problems == []
    assert write_files(questions, tmp_path) == []
    for set_name in SETS:
        found, bad = read_questions(question_file(set_name, tmp_path))
        assert ([q.set for q in found], bad) == ([set_name], [])


def test_problems_name_the_row(tmp_path) -> None:
    book = make_book(tmp_path / "q.xlsx", [ROW, ROW | {"no": "2", "unit": ""}])
    _, problems, _ = from_sheet.convert(book, load_settings())
    assert len(problems) == 1
    assert problems[0].startswith("Row 5 (No. 2)")


# The checker ---------------------------------------------------------------------------------------


def write_sets(folder: Path, dev: list, locked: list, unseen: list) -> None:
    for set_name, found in zip(SETS, (dev, locked, unseen), strict=True):
        text = "".join(f"{as_line(q)}\n" for q in found)
        question_file(set_name, folder).write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def folder(tmp_path) -> Path:
    write_sets(
        tmp_path, [question()], [growth(id="locked-1", set="locked")],
        [refusal(id="unseen-1", set="unseen")],
    )  # fmt: skip
    return tmp_path


def run_check(folder: Path, count: int = 1) -> list[str]:
    return validate.check(folder, FILINGS, dict.fromkeys(SETS, count))[0]


def test_good_files_pass(folder) -> None:
    assert run_check(folder) == []


def test_the_counts_are_checked(folder) -> None:
    assert validate.COUNTS == {"dev": 8, "locked": 10, "unseen": 4}
    assert len(run_check(folder, 2)) == 3


def test_a_question_in_two_sets_is_found(folder) -> None:
    write_sets(folder, [question()], [question(id="locked-1", set="locked")], [refusal(set="unseen")])
    assert any("two sets" in problem for problem in run_check(folder))


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"checked_by": " ann "}, "two different people"),
        ({"expected_value": None}, "needs a value"),
        ({"tolerance_type": "0.05_points"}, "tolerance_type must be exact"),
        ({"pages_needed": [4]}, "names page 3"),
        ({"required_cells": []}, "no rows are given"),
        ({"required_cells": [name("revenue"), name("revenue")]}, "listed twice"),
        ({"expected_status": "refused"}, "has a value"),
    ],
)  # fmt: skip
def test_fields_are_checked(changes: dict, message: str) -> None:
    assert any(message in problem for problem in validate.field_problems(question(**changes)))


def test_a_line_with_a_missing_field_is_reported(folder) -> None:
    fields = question().model_dump(mode="json")
    del fields["unit"]
    question_file("dev", folder).write_text(json.dumps(fields), encoding="utf-8")
    assert any("unit" in problem for problem in run_check(folder))


def test_a_changed_locked_file_fails(folder) -> None:
    validate.write_hashes(folder)
    assert run_check(folder) == []
    changed = growth(id="locked-1", set="locked", expected_value="11")
    write_sets(folder, [question()], [changed], [refusal(id="unseen-1", set="unseen")])
    assert any("locked.jsonl is not the file" in problem for problem in run_check(folder))
    assert write_files([changed], folder), "The converter must not replace a fixed file."
    question_file("locked", folder).unlink()
    assert any("locked.jsonl is not the file" in problem for problem in run_check(folder))


def test_windows_line_endings_do_not_change_the_hash() -> None:
    assert validate.text_hash("a\r\nb\r\n") == validate.text_hash("a\nb\n")


# Names of cells ------------------------------------------------------------------------------------


def test_cells_are_found_by_name(filing) -> None:
    assert resolve(name("Revenue from operations"), filing).id == "infy26c:p3:t1:r3:c3"
    gratuity = name("Benefit obligations at the end", page=45, group="Gratuity")
    pension = name("Benefit obligations at the end", "FY2025", page=45, group="Pension")
    assert resolve(gratuity, filing).id == "infy26c:p45:t1:r14:c2"
    assert resolve(pension, filing).id == "infy26c:p45:t1:r14:c5"


def test_a_bracket_that_belongs_to_the_row_name(filing) -> None:
    found = resolve(name("Basic", group="\u20b9"), filing)
    assert found.row_label == "Basic (\u20b9)"


@pytest.mark.parametrize(
    ("cell", "message"),
    [
        (name("Revenue from operation"), "Revenue from operations"),
        (name("Revenue from operations", page=4), "holds pages 2, 3, 6, 41, 45"),
        (name("Revenue from operations", "FY2020"), "no column for FY2020"),
        (name("Benefit obligations at the end", page=45), "more than one cell"),
        (name("Owners of the Company"), "more than one cell"),
    ],
)  # fmt: skip
def test_a_cell_that_cannot_be_found_is_explained(filing, cell, message: str) -> None:
    with pytest.raises(CellNotFound, match=re.escape(message)):
        resolve(cell, filing)


def test_a_section_can_settle_two_rows_with_one_name(filing) -> None:
    owners = name("Owners of the Company", group="Profit attributable to:")
    assert resolve(owners, filing).id == "infy26c:p3:t1:r38:c3"


def test_alternatives_become_sets_of_ids() -> None:
    q = question(alternative_cells=[[name("total income")]])
    assert cell_id_sets(q, FILING) == [{"demo26c:p3:t1:r3:c1"}, {"demo26c:p3:t1:r5:c1"}]
