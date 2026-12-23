"""Find the rows and notes a question needs. The calculator accepts only ids from here."""

import re

from pydantic import BaseModel
from rank_bm25 import BM25Okapi

from core.models import UNKNOWN, Cell, Note
from core.vocabulary import EXCEPTIONAL, names_of, normalise
from engine.filing import Filing, whole_note
from engine.intent_models import Intent, Part, Refusal
from engine.matching import content_words, singular
from engine.question_words import year_before

ROW_LIMIT = 25
PROFIT_AND_LOSS = "profit_and_loss"
# What a worked-out measure is made from.
_MADE_FROM = {
    "free_cash_flow": {"operating_cash", "capex"},
    "movement": {"obligation_opening", "obligation_closing"},
}
_BEFORE_TAX = {"profit_before_tax", "profit_before_exceptional"}
_NOTE_NUMBER = re.compile(r"\b\d+(?:\.\d+)+\b")
_WIDE_LETTERS = 5


class CandidateRow(BaseModel):
    """One row, with its cells for the years needed."""

    cells: list[Cell]

    @property
    def metrics(self) -> set[str]:
        return {cell.metric for cell in self.cells}


class Retrieved(BaseModel):
    """Rows come best first. The first `needed` rows are the ones a program cannot miss."""

    rows: list[CandidateRow] = []
    needed: int = 0
    notes: list[Note] = []
    years: list[str] = []
    widened: bool = False
    refusal: Refusal | None = None

    @property
    def cells(self) -> list[Cell]:
        return [cell for row in self.rows for cell in row.cells]

    @property
    def ids(self) -> set[str]:
        """The only cell ids that a program may use."""
        return {cell.id for cell in self.cells}


def years_needed(intent: Intent) -> list[str]:
    """Return the year asked about, and the year before when two years are compared."""
    compares = any(p.operation in ("growth", "change") for p in intent.parts)
    return [intent.year, year_before(intent.year)] if compares else [intent.year]


def metrics_needed(part: Part) -> set[str]:
    """Return the measures whose cells this part cannot do without."""
    needed: set[str] = set()
    for metric in (part.metric, part.whole):
        if metric:
            needed |= _MADE_FROM.get(metric, {metric})
    return needed


def retrieve(intent: Intent, filing: Filing, limit: int = ROW_LIMIT) -> Retrieved:
    """Return about `limit` rows, best first. Widen the search once, then refuse."""
    index = _Index(filing, years_needed(intent))
    for widened in (False, True):
        rows, needed = index.search(intent, limit, widened)
        missing = _missing(intent, rows)
        if not missing:
            break
    found = Retrieved(rows=rows, needed=needed, years=index.years, widened=widened)
    if missing:
        found.refusal = Refusal(
            asked=intent.question, gate="G2",
            reason=f"The filing pages in the database show no figure for {missing}.",
            suggestion="Ask about another measure or year.",
        )  # fmt: skip
        return found
    wanted = {whole_note(n) for c in found.cells for n in filing.links.get(c.id, ())}
    found.notes = [note for note in filing.notes if whole_note(note.id) in wanted]
    return found


def _missing(intent: Intent, rows: list[CandidateRow]) -> str:
    """Name what a part needs but the rows do not hold a value for, or return nothing."""
    # A dash is fine for an exceptional item last year, but never for the year asked about.
    held = {
        (c.metric, c.period) for row in rows for c in row.cells if c.value is not None
    }
    for part in intent.parts:
        if part.operation == "explain":
            continue
        years = [intent.year]
        if part.operation in ("growth", "change"):
            years.append(year_before(intent.year))
        for metric in sorted(metrics_needed(part)):
            for year in years:
                if (metric, year) not in held:
                    return f"{metric.replace('_', ' ')} in {year}"
    return ""


def _tokens(text: str) -> list[str]:
    words = re.findall(r"[^\W\d_]+", normalise(text))
    return [singular(word) for word in words] + _NOTE_NUMBER.findall(text)


class _Index:
    """A BM25 index with one entry for each row of the filing."""

    def __init__(self, filing: Filing, years: list[str]) -> None:
        self.filing, self.years = filing, years
        by_row: dict[tuple[str, int], list[Cell]] = {}
        for cell in filing.cells:
            by_row.setdefault((cell.table_id, cell.row), []).append(cell)
        self.rows = [
            CandidateRow(cells=wanted) for cells in by_row.values()
            if (wanted := [c for c in cells if c.period in years])
        ]  # fmt: skip
        self.entries = [_tokens(self._text(row)) for row in self.rows]
        self.bm25 = BM25Okapi(self.entries) if any(self.entries) else None

    def _text(self, row: CandidateRow) -> str:
        """`section | row label | column heading | table title | note number`."""
        first = row.cells[0]
        headings = " ".join(dict.fromkeys(c.col_path for c in row.cells))
        numbers = {n for c in row.cells for n in self.filing.note_labels.get(c.id, ())}
        title = self.filing.tables[first.table_id].title
        parts = [first.section, first.row_label, headings, title, " ".join(sorted(numbers))]
        return " | ".join(parts)

    def _query(self, intent: Intent, metrics: set[str], widened: bool) -> list[str]:
        words = content_words(intent.question) - content_words(self.filing.document.company)
        query = words | set(_NOTE_NUMBER.findall(intent.question))
        for metric in metrics:
            query |= {token for name in names_of(metric) for token in _tokens(name)}
        if intent.named_item:
            query |= set(_tokens(intent.named_item))
        if widened:
            starts = {word[:_WIDE_LETTERS] for word in query if len(word) >= _WIDE_LETTERS}
            query |= {
                token for entry in self.entries for token in entry
                if token[:_WIDE_LETTERS] in starts
            }  # fmt: skip
        return sorted(query)

    def search(self, intent: Intent, limit: int, widened: bool) -> tuple[list[CandidateRow], int]:
        """Return rows, best first, and how many of them hold a needed measure or cell."""
        metrics = {m for part in intent.parts for m in metrics_needed(part)} - {UNKNOWN}
        if intent.adjustment != "none":
            metrics |= _BEFORE_TAX | {EXCEPTIONAL}
        cell_ids = {cell_id for part in intent.parts for cell_id in part.cell_ids}
        if self.bm25 is None:
            return [], 0
        scores = self.bm25.get_scores(self._query(intent, metrics, widened))

        def needed(number: int) -> bool:
            row = self.rows[number]
            return bool(row.metrics & metrics or {c.id for c in row.cells} & cell_ids)

        order = sorted(
            range(len(self.rows)), key=lambda n: (not needed(n), -scores[n], n)
        )
        chosen = [n for n in order if needed(n) or scores[n] > 0]
        first = chosen[:limit]
        # Whoever looks at a profit must also see the exceptional items of that statement.
        statements = {
            table for n in first
            if self.filing.tables[table := self.rows[n].cells[0].table_id].statement
            == PROFIT_AND_LOSS
        }  # fmt: skip
        exceptional = [
            n for n, row in enumerate(self.rows)
            if EXCEPTIONAL in row.metrics and row.cells[0].table_id in statements
        ]  # fmt: skip
        extra = [n for n in exceptional if n not in first]
        must = [n for n in first if needed(n)]
        rest = [n for n in first if not needed(n)]
        kept = must + extra + rest[: max(0, limit - len(must) - len(extra))]
        return [self.rows[n] for n in kept], len(must) + len(extra)
