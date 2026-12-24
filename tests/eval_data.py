"""Invented test questions about an invented filing. Nothing here is a real test question."""

from eval.schema import CellName, NoteName, Question
from tests.invented import three_items

FILING = three_items(described=(1,))
FILINGS = {"demo26c": FILING}
P3 = "demo26c:p3:t1"
GROWTH = "By how much did profit before tax grow in FY2026 excluding exceptional items?"
REVENUE = "What was revenue in FY2026?"
STANDALONE = "What was standalone revenue in FY2026?"
NON_RECURRING = "By how much did profit before tax grow in FY2026 excluding non-recurring items?"

ITEMS = f'items=[cell("{P3}:r16:c1"), cell("{P3}:r17:c1"), cell("{P3}:r18:c1")]'
GROWTH_PROGRAM = (
    f'adjusted = add_back(base=cell("{P3}:r20:c1"), {ITEMS})\n'
    f'answer = growth_pct(current=adjusted, previous=cell("{P3}:r20:c2"))'
)
REPORTED_PROGRAM = (
    f'answer = growth_pct(current=cell("{P3}:r20:c1"), previous=cell("{P3}:r20:c2"))'
)
REVENUE_PROGRAM = f'answer = value(of=cell("{P3}:r3:c1"))'


def name(row: str, year: str = "FY2026", page: int = 3, group: str | None = None) -> CellName:
    return CellName(page=page, row=row, year=year, column_group=group)


GROWTH_CELLS = [
    name("profit before tax"), name("Flood repairs"), name("Factory fire"),
    name("Office relocation"), name("profit before tax", "FY2025"),
]  # fmt: skip


def question(**changes) -> Question:
    """An invented question that expects 5,000 crore, unless the changes say otherwise."""
    fields = {
        "id": "dev-1", "set": "dev", "doc_id": "demo26c", "question": REVENUE,
        "expected_status": "answer", "expected_value": "5000", "unit": "INR crore",
        "tolerance_type": "exact", "required_cells": [name("revenue")], "alternative_cells": [],
        "required_notes": [], "operation": "lookup", "pages_needed": [3],
        "known_in_advance": False, "written_by": "Ann", "checked_by": "Ben",
        "disagreement_note": "",
    }  # fmt: skip
    return Question(**fields | changes)


def growth(**changes) -> Question:
    return question(**{
        "id": "dev-2", "question": GROWTH, "expected_value": "10", "unit": "percent",
        "tolerance_type": "0.05_points", "required_cells": GROWTH_CELLS, "operation": "growth",
    } | changes)  # fmt: skip


def refusal(**changes) -> Question:
    return question(**{
        "id": "dev-3", "question": STANDALONE, "expected_status": "refused",
        "expected_value": None, "unit": None, "tolerance_type": None, "required_cells": [],
    } | changes)  # fmt: skip


def a_reply(status: str = "ANSWER", value: str = "NONE", unit: str = "NONE", page: str = "3") -> str:
    return f"WORKING: none\nSTATUS: {status}\nVALUE: {value}\nUNIT: {unit}\nPAGE: {page}"


NOTE = NoteName(page=9, label="2.1")
