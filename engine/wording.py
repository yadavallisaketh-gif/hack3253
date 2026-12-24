"""Turn figures into words. Every sentence here is a template; none comes from an AI model."""

from decimal import ROUND_HALF_UP, Decimal

from core.models import Cell
from core.vocabulary import EXCEPTIONAL
from engine.calculator import Step
from engine.functions import BEFORE_EXCEPTIONAL
from engine.gates import Amount
from engine.intent import ADJUSTABLE
from engine.intent_models import Intent, Part
from engine.matching import content_words, plain_label

_NAMES = {
    "profit_for_year": "profit for the year",
    "profit_before_exceptional": "profit before exceptional items and tax",
    "capex": "capital expenditure",
    "operating_cash": "operating cash flow",
    "cash_and_equivalents": "cash and cash equivalents",
    "total_non_current_assets": "total non-current assets",
    "total_non_current_liabilities": "total non-current liabilities",
    "depreciation_amortization": "depreciation and amortization",
    "technical_subcontractor_cost": "cost of technical sub-contractors",
    "software_package_cost": "cost of software packages",
    "consultancy_and_professional_charges": "consultancy and professional charges",
    "equipment_and_software_licence_cost": "cost of equipment and software licences",
    "gratuity_past_service": "gratuity past service cost",
    "obligation_opening": "benefit obligation at the start",
    "obligation_closing": "benefit obligation",
}
# Every other measure is one thing: "revenue was", but "total expenses were".
_PLURAL = {
    "total_expenses", "trade_receivables", "total_current_assets", "total_assets",
    "total_non_current_assets", "total_current_liabilities", "total_non_current_liabilities",
    "cash_and_equivalents", "communication_expenses", "travel_expenses", "other_expenses",
    "consultancy_and_professional_charges", "trade_payables",
}  # fmt: skip


def rounded(value: Decimal, places: int) -> str:
    """Round half up, once, for the screen."""
    text = f"{value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP):f}"
    return text.removeprefix("-") if not text.strip("-0.") else text


def grouped(value: Decimal, indian: bool) -> str:
    """`178650` gives `1,78,650` in the Indian style and `178,650` in the western one."""
    sign, text = ("-", f"{-value:f}") if value < 0 else ("", f"{value:f}")
    whole, dot, rest = text.partition(".")
    size, head, tail = (2, whole[:-3], whole[-3:]) if indian else (3, whole[:-3], whole[-3:])
    groups = []
    while head:
        groups.insert(0, head[-size:])
        head = head[:-size]
    return sign + ",".join([*groups, tail]) + dot + rest


def display(amount: Amount) -> str:
    """Growth has two decimals, shares and margins have one, and amounts stay as printed."""
    if amount.made_by == "growth_pct":
        return f"{rounded(amount.value, 2)}%"
    if amount.made_by in ("share_pct", "margin_pct"):
        return f"{rounded(amount.value, 1)}%"
    if amount.unit == "percent":
        return f"{amount.value:f}%"
    text = grouped(abs(amount.value), indian=amount.unit != "USD million")
    sign = "-" if amount.value < 0 else ""
    if amount.unit == "INR crore":
        return f"{sign}\u20b9{text} crore"
    if amount.unit == "INR per share":
        return f"{sign}\u20b9{text} per share"
    if amount.unit == "USD million":
        return f"{sign}${text} million"
    return f"{sign}{text} {amount.unit}"


def column_of(cell: Cell) -> str:
    """Return a heading such as "Gratuity" that sets a column apart, or nothing for a year."""
    first = cell.col_path.split(" > ")[0]
    return first if content_words(first) else ""


def cell_label(cell: Cell) -> str:
    """`Past service cost (Gratuity)`: the printed row, and its column if that matters."""
    label, column = plain_label(cell.row_label) or cell.id, column_of(cell)
    return f"{label} ({column})" if column else label


def left_out_words(intent: Intent) -> str:
    """Return ", excluding ..." for an adjusted figure, or nothing."""
    if intent.adjustment == "none":
        return ""
    if intent.adjustment == "exclude_named":
        return f", excluding {intent.named_item}"
    return ", excluding exceptional items"


def _name(metric: str, column: str | None = None) -> str:
    name = _NAMES.get(metric, metric.replace("_", " "))
    return f"{column} {name}" if column and metric.startswith("obligation") else name


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _subject(part: Part, step: Step) -> str:
    if part.metric != EXCEPTIONAL:
        return _name(part.metric, part.column)
    labels = list(dict.fromkeys(plain_label(c.row_label) for c in step.result.cells))
    return labels[0] if len(labels) == 1 else "exceptional items"


def _moved(value: Decimal, up: str, down: str) -> str:
    return up if value > 0 else down


def result_label(part: Part, step: Step, intent: Intent) -> str:
    """Name a figure for the list of results."""
    subject = _capital(_subject(part, step))
    left_out = left_out_words(intent) if part.metric in ADJUSTABLE else ""
    if part.operation == "share":
        return f"{subject} as a share of {_whole(part, step)}"
    ending = {"growth": " growth", "change": " change", "margin": " margin"}.get(part.operation, "")
    if part.operation == "movement":
        return f"Movement in the {part.column or ''} benefit obligation".replace("  ", " ")
    return f"{subject}{ending}{left_out}"


def _whole(part: Part, step: Step) -> str:
    if part.whole == "movement":
        return f"the rise in the {part.column or ''} benefit obligation".replace("  ", " ")
    if part.whole == EXCEPTIONAL:
        cells = step.arguments["whole"][0].cells
        return " and ".join(dict.fromkeys(f'"{plain_label(c.row_label)}"' for c in cells))
    return _name(part.whole or "")


def headline(part: Part, step: Step, intent: Intent) -> str:
    """Write the one sentence at the top of the answer."""
    result, year = step.result, intent.year
    subject, shown = _capital(_subject(part, step)), display(result)
    left_out = left_out_words(intent) if part.metric in ADJUSTABLE else ""
    if part.metric == BEFORE_EXCEPTIONAL:
        left_out = ""  # the row's own name says it
    size = shown.removeprefix("-")
    if part.operation in ("growth", "change", "movement"):
        when = "" if left_out else f" in {year}"
        if part.operation == "movement":
            subject = _capital(f"{part.column or ''} benefit obligation".strip())
        if result.value == 0:
            return f"{subject} did not change{when}{left_out}."
        if part.operation == "growth":
            return f"{subject} {_moved(result.value, 'grew', 'fell')} {size}{when}{left_out}."
        return f"{subject} {_moved(result.value, 'rose', 'fell')} by {size}{when}{left_out}."
    plural = part.metric in _PLURAL or subject == "Exceptional items"
    verb = "were" if plural else "was"
    if part.operation == "share":
        return f"{subject} {verb} {shown} of {_whole(part, step)} in {year}."
    if part.operation == "margin":
        return f"{subject} was {shown} of revenue in {year}{left_out}."
    return f"{subject} {verb} {shown} in {year}{left_out}."
