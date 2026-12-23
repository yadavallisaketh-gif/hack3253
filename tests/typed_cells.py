"""Cells typed by hand for the engine tests. They need no PDF and no database."""

from decimal import Decimal

from core.ids import parse_cell_id
from core.models import Cell
from engine.calculator import Calculation, calculate

COLUMNS = {1: "Year ended March 31, > 2026", 2: "Year ended March 31, > 2025"}
PLANS = {1: "Gratuity > As at > March 31, 2026", 2: "Gratuity > As at > March 31, 2025",
         3: "Pension > As at > March 31, 2026", 4: "Pension > As at > March 31, 2025"}  # fmt: skip


def typed(cell_id: str, metric: str, text: str | None, **changes) -> Cell:
    """Make a cell. Odd columns are FY2026 and even columns are FY2025. `None` is a dash."""
    ref = parse_cell_id(cell_id)
    assert ref is not None
    headings = PLANS if ref.pdf_page == 45 else COLUMNS
    fields = {
        "id": cell_id,
        "table_id": cell_id.rsplit(":r", 1)[0],
        "row": ref.row,
        "col": ref.col,
        "row_label": metric.replace("_", " "),
        "col_path": headings[ref.col],
        "raw_text": text or "-",
        "value": None if text is None else Decimal(text),
        "unit": "INR crore",
        "currency": "INR",
        "period": "FY2026" if ref.col % 2 else "FY2025",
        "metric": metric,
    }
    return Cell(**fields | changes)


REVENUE, REVENUE_25 = "infy26c:p3:t1:r3:c1", "infy26c:p3:t1:r3:c2"
OTHER_INCOME = "infy26c:p3:t1:r4:c1"
TOTAL_INCOME = "infy26c:p3:t1:r5:c1"
PRINTED, PRINTED_25 = "infy26c:p3:t1:r20:c1", "infy26c:p3:t1:r20:c2"
CHARGE, CHARGE_25 = "infy26c:p3:t1:r22:c1", "infy26c:p3:t1:r22:c2"
PBT, PBT_25 = "infy26c:p3:t1:r23:c1", "infy26c:p3:t1:r23:c2"
NET_PROFIT = "infy26c:p3:t1:r30:c1"
CASH, CAPEX = "infy26c:p6:t1:r22:c1", "infy26c:p6:t1:r24:c1"
OPENING, OPENING_25 = "infy26c:p45:t1:r2:c1", "infy26c:p45:t1:r2:c2"
PENSION_OPENING = "infy26c:p45:t1:r2:c3"
GRATUITY = "infy26c:p45:t1:r7:c1"
CLOSING, CLOSING_25 = "infy26c:p45:t1:r11:c1", "infy26c:p45:t1:r11:c2"
PENSION_CLOSING_25 = "infy26c:p45:t1:r11:c4"

CELLS = [
    typed(REVENUE, "revenue", "178650"),
    typed(REVENUE_25, "revenue", "162990"),
    typed(OTHER_INCOME, "other_income", "4322"),
    typed(TOTAL_INCOME, "total_income", "182972"),
    typed(PRINTED, "profit_before_exceptional", "41284"),
    typed(PRINTED_25, "profit_before_exceptional", "37608"),
    typed(CHARGE, "exceptional_item", "1289", row_label="Impact of Labour Codes"),
    typed(CHARGE_25, "exceptional_item", None, row_label="Impact of Labour Codes"),
    typed(PBT, "profit_before_tax", "39995"),
    typed(PBT_25, "profit_before_tax", "37608"),
    typed(NET_PROFIT, "profit_for_year", "29474"),
    typed(CASH, "operating_cash", "33986"),
    typed(CAPEX, "capex", "-2727"),
    typed(OPENING, "obligation_opening", "2511"),
    typed(OPENING_25, "obligation_opening", "2116"),
    typed(PENSION_OPENING, "obligation_opening", "1183"),
    typed(GRATUITY, "gratuity_past_service", "1209"),
    typed(CLOSING, "obligation_closing", "4107"),
    typed(CLOSING_25, "obligation_closing", "2511"),
    typed(PENSION_CLOSING_25, "obligation_closing", "1183"),
]

# Different sentences of one note, as the table cell_notes may store them.
LINKS = {CHARGE: {"infy26c:p41:n2:s0"}, GRATUITY: {"infy26c:p41:n2:s3"}}

FOUR_LINES = """\
adjusted = add_back(base=cell("infy26c:p3:t1:r23:c1"), items=[cell("infy26c:p3:t1:r22:c1")])
charge = value(of=cell("infy26c:p3:t1:r22:c1"))
gratuity_share = share_pct(part=cell("infy26c:p45:t1:r7:c1"), whole=cell("infy26c:p3:t1:r22:c1"))
answer = growth_pct(current=adjusted, previous=cell("infy26c:p3:t1:r23:c2"))
"""


def with_changes(**changes: dict) -> list[Cell]:
    """Return the cells above with some fields changed: `with_changes(PBT={"unit": ...})`."""
    by_id = {globals()[name]: new for name, new in changes.items()}
    return [Cell(**c.model_dump() | by_id.get(c.id, {})) for c in CELLS]


def run(program: str, cells: list[Cell] = CELLS, links=LINKS, **options) -> Calculation:
    """Run a program in which every cell was found for the question."""
    options.setdefault("retrieved", {cell.id for cell in cells})
    return calculate(program, cells, links=links, **options)


def stopped_by(outcome: Calculation) -> str | None:
    if outcome.stopped is None:
        return None
    assert outcome.results == [], "A stopped run must not show results."
    assert outcome.stopped.message.endswith("."), "The reason must be a sentence."
    return outcome.stopped.gate
