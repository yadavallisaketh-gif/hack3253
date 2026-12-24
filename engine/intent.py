"""Read a question with plain rules, before any AI is called. The model cannot change this."""

import re
from collections.abc import Iterable

from core.models import UNKNOWN, Basis, Cell
from core.vocabulary import (
    BENEFIT_OBLIGATION,
    EXCEPTIONAL,
    asks_part_year,
    label_metric,
    metric_of,
    metrics_in,
    normalise,
)
from engine import question_words as words
from engine.filing import Filing
from engine.intent_models import Choice, Intent, Operation, Part, Refusal, Stop
from engine.matching import (
    best_exceptional_row,
    closest_rows,
    content_words,
    cost_rows,
    linked_cell,
    plain_label,
    plan_columns,
)
from engine.question_words import year_before, year_of

MAX_QUESTION = 300
PROFITS = {"profit_before_tax", "profit_before_exceptional", "profit_for_year"}
# Exceptional items are printed before tax, so they can only be added back to these.
ADJUSTABLE = {"profit_before_tax", "profit_before_exceptional"}


def read_intent(question: str, filing: Filing) -> Intent:
    """Turn a question into parts the engine understands, or say why it cannot."""
    intent = Intent(question=question, doc_id=filing.document.id)
    try:
        _Reader(question, filing, intent).read()
    except Stop as stop:
        intent.status = stop.status
        intent.refusal = Refusal(
            asked=question, gate=stop.gate, reason=stop.reason, suggestion=stop.suggestion
        )
        intent.choices = stop.choices
    return intent


class _Reader:
    """Reads one question into `intent`. Raises `Stop` when it must refuse or ask."""

    def __init__(self, question: str, filing: Filing, intent: Intent) -> None:
        self.question, self.filing, self.intent = question, filing, intent
        self.plain = normalise(question.replace("%", " percent "))

    def read(self) -> None:
        if not self.plain or len(self.question) > MAX_QUESTION:
            raise Stop(f"A question must have 1 to {MAX_QUESTION} characters.")
        self._company()
        self._basis()
        self._defined_by_the_filing()
        self._year()
        item = best_exceptional_row(self.plain, self.filing, self.intent.year)
        self.intent.named_item = plain_label(item[0].row_label) if item else None
        self.named = item
        self._adjustment()
        for text in words.clauses_of(self.question):
            self.intent.parts += self._parts(text)
        if not self.intent.parts:
            raise self._not_recognised(self.plain)
        self._check_adjustment()

    # Refusals that need no model ------------------------------------------------------------

    def _company(self) -> None:
        mine = normalise(self.filing.document.company)
        for name in self.filing.other_companies:
            other = normalise(name)
            if re.search(rf"\b{re.escape(other)}\b", self.plain) and mine not in self.plain:
                raise Stop(
                    f"This filing is from {self.filing.document.company}, not {name}.",
                    gate="G8", suggestion=f"Choose the filing from {name}.",
                )  # fmt: skip

    def _basis(self) -> None:
        asked: set[Basis] = set()
        if re.search(r"\b(?:standalone|stand alone|unconsolidated)\b", self.plain):
            asked.add("standalone")
        if re.search(r"\bconsolidated\b", self.plain):
            asked.add("consolidated")
        has = self.filing.document.basis
        self.intent.basis = next(iter(asked - {has} or asked), None)
        if asked - {has}:
            raise Stop(
                f"The question asks for {self.intent.basis} figures, but this filing has only "
                f"{has} figures.",
                gate="G8", suggestion=f"Ask for the {has} figure, or choose another filing.",
            )  # fmt: skip

    def _defined_by_the_filing(self) -> None:
        asked = {metric for _, metric in metrics_in(self.plain)}
        for defined in self.filing.defined_metrics:
            if defined.metric in asked:
                name = defined.metric.replace("_", " ")
                raise Stop(
                    f"The filing works out {name} in its own way, so CellProof does not "
                    f"calculate it.",
                    gate="G8", suggestion=f"See PDF page {defined.pdf_page} of the filing.",
                )  # fmt: skip

    def _year(self) -> None:
        if asks_part_year(self.question):
            raise Stop(
                "The question asks about part of a year or another date. This filing has only "
                "full years that end on 31 March.",
                gate="G5", suggestion="Ask about a full year, such as "
                f"{self.filing.years[-1]}.",
            )  # fmt: skip
        years = sorted({year_of(m) for m in words.YEAR.finditer(self.question)})
        if missing := [year for year in years if year not in self.filing.years]:
            raise Stop(
                f"This filing has no figures for {missing[0]}. "
                f"It has {' and '.join(self.filing.years)}.",
                gate="G5",
            )
        if years:
            self.intent.year = years[-1]
        else:
            self.intent.year, self.intent.year_assumed = self.filing.years[-1], True
            self.intent.messages.append(
                f"The question names no year, so {self.intent.year} is used, the latest in "
                "the filing."
            )
        self.years = years or [self.intent.year]

    # What to leave out ----------------------------------------------------------------------

    def _adjustment(self) -> None:
        known = words.KNOWN.search(self.plain)
        # A row may itself be called "One-time wage cost". Its full name means that row only.
        label = re.escape(normalise(self.intent.named_item or ""))
        if known and label and re.search(rf"\b{words.LEAVE_OUT} (?:the )?{label}\b", self.plain):
            self.intent.adjustment = "exclude_named"
            return
        # "Profit before exceptional items" is the name of a printed row, not an adjustment.
        if known and known.group().startswith("before") and known.group(1):
            known = None
        if known:
            self.intent.adjustment = (
                "exclude_exceptional" if known.group(1) else "exclude_non_recurring"
            )
            return
        for clause in words.CLAUSES.split(self.question):
            left_out = words.ANY_LEFT_OUT.search(normalise(clause))
            if left_out is None:
                continue
            tail = left_out.group(1) or ""
            if best_exceptional_row(tail, self.filing, self.intent.year):
                self.intent.adjustment = "exclude_named"
                return
            rows = [c for c in self.filing.cells if c.metric == EXCEPTIONAL]
            grew = words.GROWTH.search(self.plain)
            form = "By how much did" if grew else "What was"
            form += " profit before tax" + (" grow" if grew else "")
            raise Stop(
                "It is not clear what the question wants to leave out. This filing names "
                "these exceptional items.",
                status="needs_choice", gate="G6",
                choices=self._choices(rows, form + " in {year} excluding {label}?"),
            )  # fmt: skip

    def _check_adjustment(self) -> None:
        if self.intent.adjustment == "none":
            return
        if not any(self._exceptional_cells()):
            raise Stop(
                f"The filing shows no exceptional item in {self.intent.year}, so there is "
                "nothing to leave out.",
                gate="G6", suggestion="Ask for the reported figure.",
            )  # fmt: skip
        if not any(part.metric in ADJUSTABLE for part in self.intent.parts):
            raise Stop(
                "The filing shows exceptional items before tax, so they can only be left out "
                "of profit before tax.",
                gate="G6", suggestion="Ask about profit before tax.",
            )  # fmt: skip

    def _exceptional_cells(self) -> list[Cell]:
        """Return the exceptional items of the year: the named one, or all with a value."""
        cells = self.named or [c for c in self.filing.cells if c.metric == EXCEPTIONAL]
        return [
            c for c in cells if c.period == self.intent.year and c.value is not None
        ]

    # Parts ----------------------------------------------------------------------------------

    def _parts(self, text: str) -> list[Part]:
        stripped = words.KNOWN.sub(" ", text)
        if self.intent.adjustment == "exclude_named":
            stripped = words.ANY_LEFT_OUT.sub(" ", stripped)
        found = metrics_in(stripped) or metrics_in(text)
        if any(metric == UNKNOWN for _, metric in found):
            raise self._not_recognised(text)
        metrics = list(dict.fromkeys(metric for _, metric in found))
        if {"operating_cash", "capex"} <= set(metrics) and words.LESS.search(stripped):
            metrics = ["free_cash_flow"]
        about_charge = self._is_about_the_charge(stripped)
        if words.EXPLAIN.search(text):
            metric = EXCEPTIONAL if about_charge else (metrics or self._previous())[:1]
            return [self._part("explain", metric if about_charge else self._one(metric, text))]
        if re.search(r"\bmargin\b", text):
            return [self._margin(metrics, text)]
        if share := self._share(stripped, about_charge):
            return [share]
        if not metrics and about_charge:
            metrics = [EXCEPTIONAL]
        if not metrics and words.PRONOUN.search(stripped) and not _names_something(stripped):
            metrics = self._previous()
        if not metrics:
            if not content_words(stripped) and not words.GROWTH.search(stripped):
                return []  # only "Excluding exceptional items," with no question in it
            raise self._not_recognised(stripped)
        return [self._part(self._operation(text, m), m) for m in metrics]

    def _is_about_the_charge(self, text: str) -> bool:
        charge = words.THE_CHARGE.search(text)
        named = self.named and best_exceptional_row(text, self.filing, self.intent.year)
        return bool((charge or named) and not metrics_in(text))

    def _previous(self) -> list[str]:
        """What "it" stands for: the metric of the part before."""
        return [self.intent.parts[-1].metric] if self.intent.parts else []

    def _one(self, metrics: list[str], text: str) -> str:
        if not metrics:
            raise self._not_recognised(text)
        return metrics[0]

    def _operation(self, text: str, metric: str) -> Operation:
        wants_growth = bool(words.GROWTH.search(text) and not words.IN_MONEY.search(text))
        if metric == BENEFIT_OBLIGATION:
            if not words.MOVED.search(text):
                return "lookup"
            return "growth" if wants_growth else "movement"
        if wants_growth:
            return "growth"
        if words.MOVED.search(text):
            return "change"
        if metric == "free_cash_flow":
            return "free_cash_flow"
        several = metric == EXCEPTIONAL and len(self._exceptional_cells()) > 1
        return "total" if words.TOTAL.search(text) or several else "lookup"

    def _margin(self, metrics: list[str], text: str) -> Part:
        profit = next((m for m in metrics if m != "revenue"), None)
        if words.GROWTH.search(text) or words.MOVED.search(text):
            raise Stop(
                "CellProof cannot compare the margins of two years yet.",
                gate="G8", suggestion="Ask for the margin of one year at a time.",
            )  # fmt: skip
        if profit == "free_cash_flow":
            return self._part("share", profit, "revenue")
        if profit not in PROFITS:
            raise self._not_recognised(text)
        return self._part("margin", profit, "revenue")

    def _share(self, text: str, about_charge: bool) -> Part | None:
        asked = words.SHARE.search(text)
        if asked is None:
            return None
        before = [m for _, m in metrics_in(text[: asked.end()])]
        rest = text[asked.end() :]
        after = [m for _, m in metrics_in(rest)]
        if after[:1] == [BENEFIT_OBLIGATION] and words.MOVED.search(rest):
            return self._share_of_movement(rest)
        if not after:
            first = re.split(r"\b(?:was|is|were|came|comes|did|does|relates?)\b", rest)[0]
            pronoun = words.PRONOUN.search(first) and self._previous() == [EXCEPTIONAL]
            if not (pronoun or (about_charge and self._is_about_the_charge(first))):
                return None
            return self._share_of_charge(rest)
        whole = after[0]
        part = next((m for m in (*before, *after) if m != whole), None)
        if part is None:
            return None if words.GROWTH.search(text) else self._stop_share(text)
        if part in PROFITS and whole == "revenue":
            return self._part("margin", part, whole)
        return self._part("share", part, whole)

    def _stop_share(self, text: str) -> Part:
        raise self._not_recognised(text)

    def _share_of_charge(self, text: str) -> Part:
        """Find the part through the note that explains the charge, whatever it is called."""
        charges = self._exceptional_cells()
        cell = linked_cell(text, charges, self.filing, self.intent.year)
        if cell is None:
            raise self._no_linked_part()
        same_note = self.filing.notes_of(cell.id)
        whole = [c.id for c in charges if self.filing.notes_of(c.id) & same_note]
        return self._part("share", cell.metric, EXCEPTIONAL, [cell.id, *whole])

    def _share_of_movement(self, text: str) -> Part:
        """Find the cell in the movement's own table and column that links to the item's note."""
        table_id, column = self._plan_column()
        inside = [
            c for c in self.filing.cells
            if c.table_id == table_id and c.col_path.split(" > ")[0] == column
        ]  # fmt: skip
        direct = [m for _, m in metrics_in(text) if m != BENEFIT_OBLIGATION]
        if direct:
            cell = next(
                (c for c in inside if c.metric == direct[0] and c.period == self.intent.year),
                None,
            )
        elif self.named or self._is_about_the_charge(text):
            cell = linked_cell("", self._exceptional_cells(), self.filing,
                               self.intent.year, inside)  # fmt: skip
        else:
            cell = None
        if cell is None:
            raise self._no_linked_part()
        ends = [
            c.id for c in inside
            if c.period == cell.period and c.metric in ("obligation_opening", "obligation_closing")
        ]  # fmt: skip
        return self._part("share", cell.metric, "movement", [cell.id, *ends], column)

    def _plan_column(self) -> tuple[str, str]:
        """Choose the plan, such as the first word of "Gratuity > As at > March 31, 2026"."""
        columns = plan_columns(self.filing)
        named = [c for c in columns if content_words(c[1]) & content_words(self.plain)]
        chosen = named or columns
        if len(chosen) != 1:
            raise Stop(
                "The filing shows more than one plan. Choose one."
                if chosen else "The filing pages in the database show no benefit obligation.",
                status="needs_choice" if chosen else "refused", gate="G8",
                choices=[
                    Choice(label=c, question=f"By how much did the {c} obligation rise in "
                           f"{self.intent.year}?")
                    for _, c in chosen
                ],
            )  # fmt: skip
        return chosen[0]

    def _part(
        self, operation: Operation, metric: str, whole: str | None = None,
        cell_ids: Iterable[str] = (), column: str | None = None,
    ) -> Part:  # fmt: skip
        ids = list(cell_ids)
        if metric == BENEFIT_OBLIGATION:
            table_id, column = self._plan_column()
            wanted = (
                {"obligation_opening", "obligation_closing"}
                if operation == "movement" else {"obligation_closing"}
            )  # fmt: skip
            ids = [
                c.id for c in self.filing.cells
                if c.table_id == table_id and c.metric in wanted
                and c.col_path.split(" > ")[0] == column and c.period in self._periods(operation)
            ]  # fmt: skip
            metric = "movement" if operation == "movement" else "obligation_closing"
        elif metric == EXCEPTIONAL and not ids:
            ids = [c.id for c in self._exceptional_cells()]
        if operation in ("growth", "change"):
            self._check_two_years()
        elif len(self.years) > 1 and operation != "explain":
            raise Stop(
                "The question names two years, but this part needs one.",
                status="needs_choice", gate="G5",
                choices=[
                    Choice(label=year, question=f"What was {metric.replace('_', ' ')} in {year}?")
                    for year in self.years
                ],
            )  # fmt: skip
        return Part(operation=operation, metric=metric, whole=whole, column=column, cell_ids=ids)

    def _periods(self, operation: Operation) -> set[str]:
        return {self.intent.year} | (
            {year_before(self.intent.year)} if operation in ("growth", "change") else set()
        )

    def _check_two_years(self) -> None:
        before = year_before(self.intent.year)
        if before not in self.filing.years:
            raise Stop(
                f"Growth in {self.intent.year} needs {before}, which is not in this filing.",
                gate="G5",
            )
        if any(year not in (before, self.intent.year) for year in self.years):
            raise Stop("Growth is only worked out between two years in a row.", gate="G5")

    # Asking the person ----------------------------------------------------------------------

    def _no_linked_part(self) -> Stop:
        return Stop(
            "No cell in this filing links that part to the same note as the whole.",
            gate="G8", suggestion="Ask about a part that the note's own table shows.",
        )  # fmt: skip

    def _not_recognised(self, text: str) -> Stop:
        costs = cost_rows(text, self.filing, self.intent.year)
        if len(costs) > 1:
            self.intent.choices_show_figures = False
            return self._which_cost(costs, text)
        rows = closest_rows(text, self.filing, self.intent.year)
        answerable = [c for c in rows if metric_of(c.row_label) != UNKNOWN or c.metric == EXCEPTIONAL]
        reason = "CellProof does not recognise the measure in this question."
        if rows and label_metric(rows[0].row_label) == UNKNOWN and rows[0].metric == UNKNOWN:
            reason += f' The closest row is "{plain_label(rows[0].row_label)}".'
        if not answerable:
            return Stop(reason, gate="G8", suggestion="Use the words printed in the filing.")
        # "Profit" may be any row that says profit. "Attrition rate" is no row, so the figure of
        # a row that shares another word with it must not stand beside it.
        asked = content_words(text) - content_words(self.filing.document.company)
        known = not any(metric == UNKNOWN for _, metric in metrics_in(text))
        self.intent.choices_show_figures = known and len(answerable) > 1 and all(
            asked <= content_words(c.row_label) for c in answerable
        )  # fmt: skip
        grows = words.GROWTH.search(text)
        form = "By how much did {label} grow in {year}?" if grows else "What was {label} in {year}?"
        return Stop(
            f"{reason} Choose one of these rows.", status="needs_choice", gate="G8",
            choices=self._choices(answerable, form),
        )  # fmt: skip

    def _which_cost(self, rows: list[Cell], text: str) -> Stop:
        """Ask which expense row "costs" stands for, and keep the question about its move."""
        form = "What was {label} in {year}?"
        if year_before(self.intent.year) in self.filing.years:
            if words.GROWTH.search(text):
                form = "By how much did {label} grow in {year}?"
            elif words.MOVED.search(text) or words.GOES.search(text):
                form = "By how much did {label} change in {year}?"
        return Stop(
            "The filing prints more than one kind of cost. Choose one of these rows, or name another.",
            status="needs_choice", gate="G8", choices=self._choices(rows, form),
        )  # fmt: skip

    def _choices(self, cells: list[Cell], form: str) -> list[Choice]:
        labels = dict.fromkeys(plain_label(c.row_label) for c in cells)
        return [
            Choice(label=label, question=form.format(label=label, year=self.intent.year))
            for label in list(labels)[:5]
        ]


def _names_something(text: str) -> bool:
    return bool(content_words(text) - {"much", "many"})
