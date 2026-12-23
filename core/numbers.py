"""Read a printed number exactly as written. Unknown text gives None, never 0."""

import re
from decimal import Decimal

DASHES = frozenset("-\u2010\u2011\u2012\u2013\u2014\u2015\u2212")

# Footnote markers printed after a number or label: *, #, ^, daggers, small raised digits, (1).
_MARKERS = re.compile(
    r"(?:\s*(?:[*#^\u2020\u2021]+|[\u00b9\u00b2\u00b3\u2070-\u2079]+|\(\d{1,2}\)))+\s*$"
)
_INDIAN = r"\d{1,3}(?:,\d{2})*,\d{3}"
_WESTERN = r"\d{1,3}(?:,\d{3})+"
_NUMBER = re.compile(rf"(?:{_INDIAN}|{_WESTERN}|0|[1-9]\d*)(?:\.\d+)?")
_MINUS = "-\u2212"


def split_markers(text: str) -> tuple[str, list[str]]:
    """Split trailing footnote markers from text: `Basic (1)*` gives `Basic` and `["(1)", "*"]`."""
    text = text.strip()
    match = _MARKERS.search(text)
    if match is None or match.start() == 0:
        return text, []
    found = re.findall(r"\(\d{1,2}\)|[*]+|[#]+|[^\s()]", match.group())
    return text[: match.start()].rstrip(), found


def is_dash(text: str) -> bool:
    """True when the cell holds only a dash, which means nothing was reported."""
    text = text.strip()
    return bool(text) and all(ch in DASHES for ch in text)


def parse_number(text: str) -> Decimal | None:
    """Return the number in `text`, or None for a dash, a blank or anything else.

    Brackets or a leading minus mean a negative number.
    """
    body, _ = split_markers(text.replace("\u00a0", " "))
    negative = False
    if body.startswith("(") and body.endswith(")"):
        negative, body = True, body[1:-1].strip()
    body = body.removeprefix("\u20b9").strip()
    if body[:1] and body[0] in _MINUS:
        if negative:
            return None
        # "- 199" is not a negative number: it is a dash beside a number, from two cells.
        negative, body = True, body[1:].removeprefix("\u20b9")
    body = body.removesuffix("%").rstrip()
    if not _NUMBER.fullmatch(body):
        return None
    value = Decimal(body.replace(",", ""))
    return -value if negative and value else value
