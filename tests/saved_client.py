"""Stands in for the AI model. It gives saved replies and remembers what it was sent."""

import json
from pathlib import Path

from core.models import Cell, Document, Table
from engine.filing import Filing
from engine.model_client import ModelReply, ModelServiceError
from tests.typed_cells import typed

FIXTURES = Path(__file__).parent / "fixtures"
SAVED = json.loads((FIXTURES / "model_replies.json").read_text(encoding="utf-8"))

D1 = (
    "By how much did Infosys's profit before tax grow in FY2026 excluding the non-recurring "
    "charge? What was the charge, why is it non-recurring, and how much of it was gratuity?"
)
D2 = (
    "What share of FY2026 revenue did Infosys keep as free cash flow, meaning operating cash "
    "flow less capital expenditure?"
)
D3 = (
    "How much of the rise in Infosys's gratuity obligation in FY2026 came from the Labour "
    "Codes change?"
)
D4 = "What was Infosys's standalone revenue in FY2026?"
T1 = "By how much did TCS's profit before tax grow in FY2026 excluding exceptional items?"
T2 = "By how much did TCS's profit before tax grow in FY2026 excluding non-recurring items?"


class SavedClient:
    """Gives the replies in order. A reply that is an exception is raised instead."""

    model = "saved-replies"

    def __init__(self, *replies: str | ModelServiceError) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    def complete(self, system: str, prompt: str) -> ModelReply:
        self.prompts.append(f"{system}\n{prompt}")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return ModelReply(text=reply, model=self.model, input_tokens=1)


def typed_filing(
    cells: list[Cell], company: str = "Example", basis: str = "consolidated", **more
) -> Filing:
    """Make a filing from typed cells. PDF page 3 is the profit and loss statement."""
    doc_id = cells[0].id.split(":")[0]
    tables = {
        table_id: Table(
            id=table_id, doc_id=doc_id, pdf_page=int(table_id.split(":p")[1].split(":")[0]),
            printed_page=1, title="Statement",
            statement="profit_and_loss" if ":p3:" in table_id else "note", parser="typed",
        )
        for table_id in {c.table_id for c in cells}
    }  # fmt: skip
    document = Document(
        id=doc_id, company=company, title="Typed", basis=basis, currency="INR", source_url="",
        sha256="", pdf_pages=50, printed_offset=0, parser_version="typed",
    )  # fmt: skip
    return Filing(document=document, tables=tables, cells=cells, **more)


def tcs_filing() -> Filing:
    """Three exceptional items this year and none last year, as in the second demo filing."""
    cells = [
        typed("tcs26c:p3:t1:r20:c1", "profit_before_tax", "65487"),
        typed("tcs26c:p3:t1:r20:c2", "profit_before_tax", "65331"),
    ]
    rows = [("Legal claim", "1010"), ("Restructuring", "1388"), ("New wage law", "2128")]
    for number, (label, amount) in enumerate(rows, start=16):
        item = f"tcs26c:p3:t1:r{number}"
        cells += [
            typed(f"{item}:c1", "exceptional_item", amount, row_label=label),
            typed(f"{item}:c2", "exceptional_item", None, row_label=label),
        ]
    return typed_filing(cells, company="TCS")
