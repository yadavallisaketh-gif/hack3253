"""G8, before the model is called: does the question limit a measure in a way no row shows?

"Revenue from North America" must never be answered with total revenue. The words that
follow "from", "of" or "in", and the words beside a measure, must be printed in the rows
that hold the measure, or be plain words such as "reported".
"""

import re
from collections.abc import Iterable

from core.models import Cell
from core.vocabulary import EXCEPTIONAL, mark_metrics, normalise
from engine import question_words as words
from engine.filing import Filing
from engine.intent_models import Intent
from engine.matching import content_words, singular
from engine.retrieve import metrics_needed

_METRIC = "metricphrase"
_LIMIT_TEXT = """
    from of in for by within across outside at on to with under via through among into
    including excluding exclude ignoring without per before after
"""
_LIMITS = frozenset(_LIMIT_TEXT.split())
# These do not end a phrase: "the financial services segment".
_ARTICLE_TEXT = "the a an its their this that these those and or financial other"
_ARTICLES = frozenset(_ARTICLE_TEXT.split())
# Checked in capital letters, because "us" is also an ordinary word.
_US = re.compile(r"\bU\.?S\.?A?\b(?P<money>\s?(?:\$|dollars?))?")
# Tax paid in cash is another row than the tax expense of the year.
_PAID = re.compile(r"\b(?:pay|pays|paid|paying|payments?)\b")
_PLAIN_TEXT = """
    report reported reporting record recorded earn earned generate generated make post posted book
    booked produce produced achieve achieved deliver delivered incur incurred spend spent pay paid
    keep kept retain retained convert converted turn turned leave left remain use used need know
    find see want like overall actual annual yearly latest last previous prior preceding current
    earlier financial statement filing account page company group firm consolidated standalone
    unconsolidated alone stand figure number data level rate ratio term absolute rupee money basis
    versus vs against relative comparison only just exactly approximately roughly same period
    combined sum altogether entire full margin movement move moved risen rising grown growing yoy
    difference drop dropped decline declined compare balance sheet loss row line printed shown show
    less minus plus effect fcf reason explain cent annum adjusted underlying normalised normalized
"""
_PLAIN = frozenset(singular(word) for word in _PLAIN_TEXT.split())


def _row_words(cells: Iterable[Cell], *, headings: bool) -> set[str]:
    found: set[str] = set()
    for cell in cells:
        found |= content_words(f"{cell.section} {cell.row_label}")
        if headings:
            found |= content_words(cell.col_path)
    return found


def _shown(intent: Intent, filing: Filing) -> set[str]:
    """Every word that the rows for this question print, and the item it names."""
    ids = {i for part in intent.parts for i in part.cell_ids}
    metrics = {m for part in intent.parts for m in metrics_needed(part)}
    return (
        _row_words((c for c in filing.cells if c.metric in metrics), headings=False)
        | _row_words((c for c in filing.cells if c.id in ids), headings=True)
        | content_words(intent.named_item or "")
        | content_words(filing.document.company)
    )


def unshown_limit(intent: Intent, filing: Filing) -> str | None:
    """Return the words that limit a measure but are printed in no row used for it."""
    for found in _US.finditer(intent.question):
        if not (found["money"] and filing.document.currency == "USD"):
            return found.group().strip()
    shown = _shown(intent, filing) | _PLAIN
    company = re.escape(normalise(filing.document.company))
    for clause in words.clauses_of(intent.question):
        paid = _PAID.search(clause)
        if paid and any(p.metric == "total_tax_expense" for p in intent.parts):
            return paid.group()
        if words.EXPLAIN.search(clause):
            continue  # answered with sentences from the notes, not with a figure
        text = re.sub(rf"\b{company}\b", " ", words.KNOWN.sub(" ", clause))
        text = mark_metrics(text, f" {_METRIC} ")
        if found := _unshown_in(re.findall(r"[^\W\d_]+", text), shown):
            return " ".join(found)
    return None


def _unshown_in(tokens: list[str], shown: set[str]) -> list[str]:
    def is_new(token: str) -> bool:
        # `content_words` drops common words, so a common word is never new.
        return token != _METRIC and bool(content_words(token) - shown)

    def run(numbers: Iterable[int]) -> list[str]:
        """Collect new words until one that is known. Articles are passed over."""
        found: list[str] = []
        for n in numbers:
            if is_new(tokens[n]):
                found.append(tokens[n])
            elif tokens[n] not in _ARTICLES:
                break
        return found

    for place, token in enumerate(tokens):
        after = range(place + 1, len(tokens))
        if token == "per" and after and tokens[place + 1] not in ("cent", "year", "annum"):
            return tokens[place : place + 2]
        if (token in _LIMITS or token == _METRIC) and (found := run(after)):
            return found
        if token == _METRIC and (found := run(range(place - 1, -1, -1))):
            return found[::-1]
    return []


_SUM = re.compile(
    r"\b(?:less|minus|plus|than|times|divided|multiplied|ratio|difference between|sum of|combined)\b"
)
# "Income before tax expense" is another figure than tax expense itself.
_NET_OF = re.compile(rf"\b(?:before|after|net of) (?:the |any |all |its )?{_METRIC}\b")
_AND_MEASURE = re.compile(rf"\b(?:and|or|plus) (?:the |its )?{_METRIC}\b")


def unknown_sum(intent: Intent) -> str | None:
    """Return a clause that wants two measures combined in a way no function can do.

    "Revenue less total expenses" must not be answered with the two figures side by side.
    """
    for clause in words.clauses_of(intent.question):
        text = mark_metrics(clause, _METRIC)
        left_out = words.ANY_LEFT_OUT.search(text)
        if left_out and intent.adjustment == "exclude_named" and _AND_MEASURE.search(left_out.group()):
            return clause
        if _NET_OF.search(text) and all(p.metric != "free_cash_flow" for p in intent.parts):
            return clause
        looked_up = all(p.operation in ("lookup", "explain", "total") for p in intent.parts)
        if looked_up and text.count(_METRIC) > 1 and _SUM.search(text):
            return clause
    return None


def unused_item(intent: Intent) -> str | None:
    """Return an exceptional item that the question names but no part of the reading uses."""
    if intent.named_item is None or intent.adjustment != "none":
        return None
    for part in intent.parts:
        about_it = EXCEPTIONAL in (part.metric, part.whole)
        if about_it or part.operation == "explain" or part.whole == "movement":
            return None
    return intent.named_item
