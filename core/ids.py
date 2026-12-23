"""Build and read the ids used for tables, cells and notes. Everything counts from 1."""

import re
from typing import NamedTuple

_CELL_ID = re.compile(r"([a-z0-9_]+):p([1-9]\d*):t([1-9]\d*):r([1-9]\d*):c([1-9]\d*)")


class CellRef(NamedTuple):
    doc: str
    pdf_page: int
    table: int
    row: int
    col: int


def _check(**numbers: int) -> None:
    for name, number in numbers.items():
        if number < 1:
            raise ValueError(f"{name} must be 1 or more, not {number}.")


def table_id(doc: str, pdf_page: int, table: int) -> str:
    """Return a table id such as `abc26c:p3:t1`."""
    _check(pdf_page=pdf_page, table=table)
    return f"{doc}:p{pdf_page}:t{table}"


def cell_id(doc: str, pdf_page: int, table: int, row: int, col: int) -> str:
    """Return a cell id such as `abc26c:p3:t1:r23:c1`."""
    _check(row=row, col=col)
    return f"{table_id(doc, pdf_page, table)}:r{row}:c{col}"


def parse_cell_id(text: str) -> CellRef | None:
    """Split a cell id into its parts, or return None if it is not one."""
    match = _CELL_ID.fullmatch(text)
    if match is None:
        return None
    doc, *numbers = match.groups()
    return CellRef(doc, *(int(n) for n in numbers))


def note_id(doc: str, pdf_page: int, note: int, sentence_no: int) -> str:
    """Return a note sentence id such as `abc26c:p41:n2:s0`. Sentence 0 is the heading."""
    _check(pdf_page=pdf_page, note=note)
    return f"{doc}:p{pdf_page}:n{note}:s{sentence_no}"


def amount_id(sentence_id: str, number: int) -> str:
    """Return the id of an amount found in a note sentence."""
    _check(number=number)
    return f"{sentence_id}:a{number}"
