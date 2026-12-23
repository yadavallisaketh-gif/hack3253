"""Collect the note headings and sentences printed on a page, with the amounts they name."""

import re

from pydantic import BaseModel

from core import ids
from core.models import UNKNOWN, Note, NoteAmount
from core.numbers import parse_number
from ingest.columns import is_bold, is_unit_note, text_of
from ingest.parse import ParsedTable, Word, group_lines, union

CUES: dict[str, str] = {
    "exceptional": r"\bexceptional\b",
    "non-recurring": r"\bnon[- ]?recurring\b",
    "one-time": r"\bone[- ](?:time|off)\b",
    "restated": r"\brestate(?:d|ment)\b",
    "reclassified": r"\breclassifi(?:ed|cation)\b",
    "not comparable": r"\bnot (?:strictly |directly )?comparable\b",
    "change in accounting policy": r"\bchanges? in (?:the )?accounting polic(?:y|ies)\b",
}
_NUMBERED = re.compile(r"(\d+(?:\.\d+)*)\.?\s+\S")
_MARKER = re.compile(r"(\*+|#+|\^+|\(\d{1,2}\))\s*\S")
_AMOUNT = re.compile(r"\u20b9\s*(\d[\d,]*(?:\.\d+)?)\s*crores?\b", re.IGNORECASE)
_ENDS = re.compile(r"[.?!:;][\"'\u201d\u2019)]*$")
_SHORT = re.compile(
    r"(?:\b(?:no|nos|rs|ltd|inc|co|mr|ms|mrs|dr|vs|viz|st)|\b\w\.\w|\b[a-z])\.$",
    re.IGNORECASE,
)
PARAGRAPH_GAP = 0.6  # Blank space above a new paragraph, in line heights.


class PageNotes(BaseModel):
    notes: list[Note] = []
    amounts: list[NoteAmount] = []


class _Block(BaseModel):
    label: str
    heading: list[Word] = []
    body: list[Word] = []


def cues_in(text: str) -> list[str]:
    """Return the warning words found in a sentence."""
    return [
        cue for cue, pattern in CUES.items() if re.search(pattern, text, re.IGNORECASE)
    ]


def split_sentences(words: list[Word]) -> list[list[Word]]:
    """Split running text into sentences. Each keeps its words, so its place is known."""
    sentences: list[list[Word]] = [[]]
    for i, word in enumerate(words):
        sentences[-1].append(word)
        following = words[i + 1].text if i + 1 < len(words) else ""
        starts = (
            following[:1].isupper()
            or following[:1] in "\u201c\u2018\"'("
            or not following
        )
        if _ENDS.search(word.text) and starts and not _SHORT.search(word.text):
            sentences.append([])
    return [s for s in sentences if s]


def _blocks(words: list[Word], tables: list[ParsedTable]) -> list[_Block]:
    """Group the text outside tables under note headings and footnote markers."""
    outside = [
        w for w in words
        if not any(
            t.bbox.x0 <= w.mid_x <= t.bbox.x1 and t.bbox.y0 <= w.mid_y <= t.bbox.y1 for t in tables
        )
    ]  # fmt: skip
    blocks: list[_Block] = []
    numbered: _Block | None = None
    footnote: _Block | None = None
    last_bottom = 0.0
    for line in group_lines(outside):
        text, top = text_of(line), min(w.box.y0 for w in line)
        if is_unit_note(text) or (top > 0.93 and text.isdigit()):
            continue
        gap = top - last_bottom > PARAGRAPH_GAP * line[0].height
        after_table = any(last_bottom <= t.bbox.y1 <= top + 0.005 for t in tables)
        last_bottom = max(w.box.y1 for w in line)
        marker = _MARKER.match(text)
        if marker and (after_table or footnote):
            footnote = _Block(label=marker[1], body=line)
            blocks.append(footnote)
            continue
        if footnote and not gap and not is_bold(line):
            footnote.body += line
            continue
        footnote = None
        found = _NUMBERED.match(text) if is_bold(line) else None
        if found:
            numbered = _Block(label=found[1], heading=line)
            blocks.append(numbered)
        elif is_bold(line) and numbered is None:
            blocks.append(_Block(label=text, heading=line))
        else:
            if not blocks:
                blocks.append(_Block(label=UNKNOWN))
            # A bold line inside a numbered note is a sub-heading: a sentence of its own.
            target = numbered or blocks[-1]
            target.body += line
    return blocks


def read_notes(
    words: list[Word], tables: list[ParsedTable], *, doc_id: str, pdf_page: int
) -> PageNotes:
    """Return the notes of one page. Sentence 0 is the heading; the text starts at 1."""
    page = PageNotes()
    number = 0
    for block in _blocks(words, tables):
        sentences = split_sentences(block.body)
        if not _NUMBERED.match(f"{block.label} x") and not _MARKER.match(
            f"{block.label}x"
        ):
            # Outside numbered notes, loose lines such as names and dates are not sentences.
            sentences = [s for s in sentences if _ENDS.search(s[-1].text)]
            if not sentences:
                continue
        number += 1
        parts = [(0, block.heading)] if block.heading else []
        for sentence_no, part in [*parts, *enumerate(sentences, start=1)]:
            text = text_of(part)
            note = Note(
                id=ids.note_id(doc_id, pdf_page, number, sentence_no), doc_id=doc_id,
                pdf_page=pdf_page, label=block.label, sentence_no=sentence_no, text=text,
                bbox=union([w.box for w in part]), cues=cues_in(text),
            )  # fmt: skip
            page.notes.append(note)
            for i, found in enumerate(_AMOUNT.finditer(text), start=1):
                value = parse_number(found[1])
                if value is not None:
                    page.amounts.append(
                        NoteAmount(
                            id=ids.amount_id(note.id, i), note_id=note.id, raw_text=found[0],
                            value=value, unit="INR crore", currency="INR",
                        )
                    )  # fmt: skip
    return page
