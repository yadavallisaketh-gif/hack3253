"""The word patterns that the question rules look for. Most run on `normalise`d text."""

import re

from core.vocabulary import normalise

CLAUSES = re.compile(
    r"[?;]|\.\s|,?\s+(?:and|but)\s+(?=(?:by\s+)?(?:what|why|how|which|explain)\b)"
    r"|,\s*(?=(?:by\s+)?(?:what|why|how|which|explain)\b)",
    re.IGNORECASE,
)
YEAR = re.compile(
    r"(?<!\d)(?:fy\s?)?((?:19|20)\d{2})(?:\s?[-\u2013/]\s?((?:20)?\d{2})(?!\d))?(?!\d)|\bfy\s?(\d{2})(?!\d)",
    re.IGNORECASE,
)
LEAVE_OUT = (
    r"(?:excluding|excludes?|exclusive of|without|leaving out|ignoring|removing|stripping out"
    r"|not counting|other than|except for|adjusted for|adjusting for|before the effect of|ex)"
)
EXCEPTIONAL = r"exceptional(?: (?:item|charge|cost|expense|gain|loss))?s?"
ONE_OFF = (
    r"(?:non ?recurring|one offs?|one time)(?: (?:item|charge|cost|expense|gain|loss))?s?"
)
ONE_OFF_WORDS = re.compile(rf"\b{ONE_OFF}\b")
KNOWN = re.compile(
    rf"\b(?:{LEAVE_OUT}|before) (?:the |any |all |its )?(?:({EXCEPTIONAL})|({ONE_OFF}))\b"
)
ANY_LEFT_OUT = re.compile(rf"\b{LEAVE_OUT} (.+)$|\b(adjusted|underlying|normali[sz]ed)\b")
THE_CHARGE = re.compile(
    rf"\b(?:the|this|that) (?:charge|item)\b|\b{EXCEPTIONAL}\b|\b{ONE_OFF}\b"
)
PRONOUN = re.compile(r"\b(?:it|its|this|that|them)\b")
EXPLAIN = re.compile(r"\b(?:why|explain|reason)\b")
_MOVES = (
    r"(?:rise|rises|rose|risen|rising|increase|increases|increased|increasing|change|changes|changed"
    r"|movement|move|moved|fall|falls|fell|fallen|falling|decrease|decreases|decreased|drop|dropped"
    r"|decline|declines|declined|growth|grow|grew|difference)"
)
MOVED = re.compile(rf"\b{_MOVES}\b")
GOES = re.compile(r"\b(?:go|goes|going|gone|went) (?:up|down)\b")
# "%" is read as "percent". Either order: "what percent did it rise", "how much did it rise in %".
GROWTH = re.compile(
    r"\b(?:grow|grew|grown|growth|growing|yoy|year on year)\b"
    rf"|\bpercent(?:age)?\b.*\b{_MOVES}\b|\b{_MOVES}\b.*\bpercent(?:age)?\b"
)
IN_MONEY = re.compile(r"\bin (?:crores?|rupees|inr|absolute terms)\b")
SHARE = re.compile(
    r"\b(?:share|percent|percentage|proportion|fraction|portion|part)\b.*?\bof\b|\bhow much of\b"
)
TOTAL = re.compile(r"\b(?:sum of|total of|combined|altogether|total exceptional)\b")
LESS = re.compile(r"\b(?:less|minus|after)\b")
MEANING = re.compile(r"\b(?:meaning|that is|defined as|i e)\b.*$")


def clauses_of(question: str) -> list[str]:
    """Split a question into cleaned clauses, without a closing "meaning ..."."""
    cleaned = (normalise(c.replace("%", " percent ")) for c in CLAUSES.split(question))
    return [text for c in cleaned if (text := MEANING.sub("", c).strip())]


def year_before(year: str) -> str:
    """`FY2026` gives `FY2025`."""
    return f"FY{int(year[2:]) - 1}"


def year_of(match: re.Match[str]) -> str:
    """Read 2026, FY26 or 2025-26. A range such as 2025-26 is the year that ends in 2026."""
    full, second, short = match.groups()
    if short:
        return f"FY20{short}"
    if second and int(second[-2:]) == (int(full) + 1) % 100:
        return f"FY{int(full) + 1}"
    return f"FY{full}"
