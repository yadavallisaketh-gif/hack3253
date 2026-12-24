"""Turn the spreadsheet of questions into dev.jsonl, locked.jsonl and unseen.jsonl.

Run it from the repository root:  python -m eval.from_sheet questions.xlsx
It needs openpyxl, a development tool:  python -m pip install openpyxl
It never repairs an answer. If one row has a problem, no file is written.
"""

import argparse
import json
import re
import sys
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path
from typing import Any, get_args

from core.numbers import parse_number
from core.vocabulary import normalise
from engine.filing import REGISTRY
from engine.intent_models import Operation
from eval.schema import (
    EVAL,
    FINAL_SETS,
    SETS,
    CellName,
    NoteName,
    Question,
    Settings,
    as_line,
    load_settings,
    question_file,
)
from eval.validate import hash_problems, text_hash

SHEET, HEADING_ROW = "Questions", 3
HEADINGS = (
    "no", "set", "company", "idea", "question", "cellproof should", "correct answer", "unit",
    "pdf pages", "rows used", "written by", "checked by", "same answer", "notes",
)  # fmt: skip
SET_NAMES = {"practice": "dev", "locked": "locked", "tcs": "unseen"}
STATUSES = {"answer": "answer", "refuse": "refused", "ask to choose": "needs_choice"}
UNITS = {"%": "percent", "crore": "INR crore", "per share": "INR per share"}
_RUPEE = re.compile(r"\u20b9|\brs\b\.?|\binr\b", re.IGNORECASE)
_NOTE = re.compile(r"note\s+(\S+)", re.IGNORECASE)
_BRACKET = re.compile(r"^(.*\S)\s*\(([^()]+)\)$")
_TWO_PART_YEAR = re.compile(r"(?<!\d)(20\d\d)\s*[-\u2013/]\s*(?:20)?(\d\d)(?!\d)")


class SheetProblem(Exception):
    """Something in one row that a person must fix."""


def heading_name(text: object) -> str:
    """`Unit (%, crore)` gives `unit`, and `Same answer?` gives `same answer`."""
    return normalise(re.sub(r"\(.*", "", str(text or ""), flags=re.DOTALL))


def plain_text(value: object, number_format: str = "") -> str:
    """Return a spreadsheet value as typed. Excel stores 9.77% as 0.0977, so that is undone."""
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = Decimal(str(value)) * (100 if "%" in number_format else 1)
        text = f"{number:f}"
        return text.rstrip("0").rstrip(".") if "." in text else text
    return str(value).strip()


def read_year(text: str) -> str:
    """Return `FY2026` for 2026, FY26, FY2025-26 or 31 March 2026."""
    pair = _TWO_PART_YEAR.search(text)
    if pair and int(pair[1][2:]) + 1 == int(pair[2]):
        return f"FY20{pair[2]}"
    years = set(re.findall(r"(?<!\d)20\d\d(?!\d)", text))
    years |= {f"20{short}" for short in re.findall(r"\bFY\s?(\d\d)\b", text, re.IGNORECASE)}
    if pair or len(years) != 1:
        raise SheetProblem(f'the year "{text}" is not clear. Write one year, such as 2026.')
    return f"FY{years.pop()}"


def read_page(text: str) -> int:
    match = re.fullmatch(r"(?:pdf\s*)?(?:p(?:age)?\.?\s*)?(\d+)", text.strip(), re.IGNORECASE)
    if match is None or int(match[1]) < 1:
        raise SheetProblem(f'the page "{text}" is not a page number.')
    return int(match[1])


def read_rows_used(text: str) -> tuple[list[list[CellName]], list[NoteName]]:
    """Read one cell per line. A line that says only OR starts another acceptable set."""
    sets: list[list[CellName]] = [[]]
    notes: list[NoteName] = []
    for line in (line.strip(" \t\u2022") for line in text.splitlines()):
        if not line:
            continue
        if line.casefold().strip(".:") == "or":
            sets.append([])
            continue
        parts = [part.strip() for part in line.strip(";").split(";")]
        if len(parts) == 2 and (note := _NOTE.fullmatch(parts[1])):
            notes.append(NoteName(page=read_page(parts[0]), label=note[1]))
            continue
        if len(parts) < 3 or not all(parts):
            raise SheetProblem(f'"Rows used" has the line "{line}". Write: page; row name; year.')
        row, group = "; ".join(parts[1:-1]), None
        if bracket := _BRACKET.fullmatch(row):
            row, group = bracket.groups()
        sets[-1].append(CellName(
            page=read_page(parts[0]), row=row, year=read_year(parts[-1]), column_group=group
        ))  # fmt: skip
    if len(sets) > 1 and not all(sets):
        raise SheetProblem('"Rows used" has an OR with no rows before or after it.')
    return sets, notes


def read_value(text: str) -> str:
    """Return the number as written, without commas and signs such as % and the rupee sign."""
    bare = re.sub(r"\bcrores?\b", "", _RUPEE.sub("", text), flags=re.IGNORECASE).strip()
    value = parse_number(bare)
    if value is None:
        raise SheetProblem(f'the correct answer "{text}" is not one number.')
    return f"{value:f}"


def _one_of(row: Mapping[str, str], heading: str, allowed: Mapping[str, str]) -> str:
    text = row[heading].casefold()
    if text not in allowed:
        listed = ", ".join(name.capitalize() for name in allowed)
        raise SheetProblem(f'"{heading}" is "{row[heading]}". It must be one of: {listed}.')
    return allowed[text]


def _document(company: str, settings: Settings) -> str:
    known = settings.documents | {
        entry["company"]: entry["id"] for entry in json.loads(REGISTRY.read_text(encoding="utf-8"))
    }
    for name, doc_id in known.items():
        if name.casefold() == company.casefold():
            return doc_id
    raise SheetProblem(f'the company "{company}" is not known. Use one of: {", ".join(known)}.')


def read_row(row: Mapping[str, str], settings: Settings) -> tuple[Question, list[str]]:
    """Turn one row into a question, with remarks about text that is left behind."""
    for heading in ("no", "question", "written by", "checked by"):
        if not row[heading]:
            raise SheetProblem(f'"{heading}" is empty.')
    remarks = []
    set_name = _one_of(row, "set", SET_NAMES)
    status = _one_of(row, "cellproof should", STATUSES)
    sets, notes = read_rows_used(row["rows used"])
    value = unit = tolerance = None
    if status == "answer" and (row["correct answer"] or not notes):
        if not row["correct answer"]:
            raise SheetProblem('"correct answer" is empty, but CellProof should answer.')
        value = read_value(row["correct answer"])
        unit = UNITS.get(_RUPEE.sub("", row["unit"]).strip().casefold())
        if unit is None:
            raise SheetProblem(f'"unit" is "{row["unit"]}". Use %, \u20b9 crore or \u20b9 per share.')
        if ("%" in row["correct answer"]) and unit != "percent":
            raise SheetProblem("the correct answer has a % sign, but the unit is not %.")
        tolerance = "0.05_points" if unit == "percent" else "exact"
    elif status != "answer" and row["correct answer"]:
        remarks.append("the text under Correct answer is not used, because no answer is expected")
    same = row["same answer"].casefold()
    if same not in ("yes", "y", "no", "n"):
        raise SheetProblem('"same answer?" must be Yes or No. It shows that the second check was done.')
    differs = same.startswith("n")
    if differs and not row["notes"]:
        raise SheetProblem('the two answers differed, so "notes" must say how you settled it.')
    if not differs and row["notes"]:
        remarks.append("the text under Notes stays in the spreadsheet only")
    if re.search(r"\d\s*[-\u2013]\s*\d", row["pdf pages"]):
        raise SheetProblem('"pdf pages" has a range. List each page, such as 3, 4, 5.')
    idea = normalise(row["idea"]).replace(" ", "_")
    question = " ".join(row["question"].split())
    known = {normalise(text) for text in settings.known_in_advance.values()}
    return Question(
        id=f"{set_name}-{row['no']}", set=set_name, doc_id=_document(row["company"], settings),
        question=question, expected_status=status, expected_value=value, unit=unit,
        tolerance_type=tolerance, required_cells=sets[0], alternative_cells=sets[1:],
        required_notes=notes, operation=idea if idea in get_args(Operation) else None,
        pages_needed=sorted({int(n) for n in re.findall(r"\d+", row["pdf pages"])}),
        known_in_advance=normalise(question) in known or row["no"].upper() in settings.known_in_advance,
        written_by=row["written by"], checked_by=row["checked by"],
        disagreement_note=row["notes"] if differs else "",
    ), remarks  # fmt: skip


def read_sheet(path: Path) -> list[tuple[int, dict[str, str]]]:
    """Return the used rows with their row numbers in the spreadsheet."""
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise SheetProblem("openpyxl is missing. Run: python -m pip install openpyxl") from None
    book = load_workbook(path, data_only=True)
    if SHEET not in book.sheetnames:
        raise SheetProblem(f'there is no sheet called "{SHEET}".')
    sheet = book[SHEET]
    columns: dict[str, int] = {}
    for cell in sheet[HEADING_ROW]:
        name = heading_name(cell.value)
        if name in HEADINGS:
            columns.setdefault(name, cell.column)
    if missing := [name for name in HEADINGS if name not in columns]:
        raise SheetProblem(f"row {HEADING_ROW} has no heading for: {', '.join(missing)}.")
    rows = []
    for number in range(HEADING_ROW + 1, sheet.max_row + 1):
        found = {}
        for name, column in columns.items():
            cell: Any = sheet.cell(number, column)
            found[name] = plain_text(cell.value, cell.number_format or "")
        if any(found.values()):
            rows.append((number, found))
    return rows


def convert(path: Path, settings: Settings) -> tuple[list[Question], list[str], list[str]]:
    """Return the questions, the problems and the remarks."""
    questions, problems, remarks = [], [], []
    try:
        rows = read_sheet(path)
    except SheetProblem as error:
        return [], [f"{path.name}: {error}"], []
    for number, row in rows:
        try:
            question, said = read_row(row, settings)
        except SheetProblem as error:
            problems.append(f"Row {number} (No. {row['no'] or '?'}): {error}")
            continue
        questions.append(question)
        remarks += [f"Row {number} (No. {row['no']}): {text}." for text in said]
    return questions, problems, remarks


def write_files(questions: list[Question], folder: Path = EVAL) -> list[str]:
    """Write the three files, unless that would change a file whose hash is already fixed."""
    texts = {
        name: "".join(f"{as_line(q)}\n" for q in questions if q.set == name) for name in SETS
    }
    new = {name: text_hash(texts[name]) for name in FINAL_SETS}
    if problems := hash_problems(new, folder):
        return problems
    for name, text in texts.items():
        question_file(name, folder).write_text(text, encoding="utf-8", newline="\n")
    return []


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("spreadsheet", type=Path)
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not args.spreadsheet.exists():
        print(f"There is no file {args.spreadsheet}.")
        return 1
    questions, problems, remarks = convert(args.spreadsheet, load_settings())
    for remark in remarks:
        print(f"Note: {remark}")
    problems = problems or write_files(questions)
    for problem in problems:
        print(f"Problem: {problem}")
    if problems:
        print(f"{len(problems)} problem(s). No file was written.")
        return 1
    print(", ".join(f"{sum(q.set == name for q in questions)} {name}" for name in SETS))
    print("The files are written. Now run: python -m eval.validate")
    return 0


if __name__ == "__main__":
    sys.exit(main())
