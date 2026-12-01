"""Apply a ``replace_globally`` operation to the act's text at its step (#1097, ruling 2026-12-01).

Every section is searched. A place is replaced only when it is an exact token of a listed term:
the same case, not inside a longer word or a hyphenated compound, and not inside a quotation.
The operation is refused as a whole, with nothing changed, when any listed term occurs in any
other form (an inflection not itself listed, another case, inside a longer word), inside a
quotation, in a heading (headings are not edited), where two listed terms overlap, where the
markup and the text disagree on the number of places, or when no place is found at all. The
sections replaced are recorded per operation, so each one is attributed to it.

Review 1 of #1105 widened the refusals: a term outside the sections (``global_scope``), a
compound joined by a slash or any Unicode dash, a combining mark after the term, a ledd whose
text is not in NFC where a term occurs, and a term inside straight, curly or low-high quotes
as well as «…».
"""

import re
import unicodedata
from collections.abc import Mapping
from itertools import pairwise
from typing import Protocol

from lovspor.legaltime.baseline import UnitState
from lovspor.legaltime.document import Ledd
from lovspor.legaltime.instructions import Operation

Terms = tuple[tuple[str, str], ...]
Span = tuple[int, int, str]  # start, end, the new term
Swapped = tuple[str, int] | str  # (new value, places) or the reason for refusing

NONE_FOUND = "no listed term occurs in the act"
OUTSIDE = "a listed term occurs outside the sections (title, heading, preamble or note)"
_JOIN = (
    r"\w/\-\u2010-\u2015\u2212\u2e3a\u2e3b\ufe58\ufe63\uff0d"  # slash, hyphens and dashes
    r"\u0300-\u036f\u1ab0-\u1aff\u1dc0-\u1dff\u20d0-\u20ff\ufe20-\ufe2f"  # combining marks
)
_QUOTES = (("«", "»"), ("\u201c", "\u201d"), ("\u2018", "\u2019"), ("\u201e", "\u201c"))
_TAG = re.compile(r"(<[^>]*>)")


class Held(Protocol):
    """What the replay holds per section (``replay._Provision``)."""

    heading: str
    ledd: list[Ledd]
    repealed: bool
    unit: UnitState


def _token(term: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![{_JOIN}]){re.escape(term)}(?![{_JOIN}])")


def _spans(text: str, terms: Terms) -> list[Span]:
    return sorted(
        (m.start(), m.end(), new) for old, new in terms for m in _token(old).finditer(text)
    )


def _flaw(text: str, terms: Terms, spans: list[Span]) -> str | None:
    """Why the places in ``text`` cannot be replaced unambiguously, or None."""
    if any(b[0] < a[1] for a, b in pairwise(spans)):
        return "two listed terms overlap"
    for old, _ in terms:
        for m in re.finditer(re.escape(old), text, re.I):
            if not any(s <= m.start() and m.end() <= e for s, e, _ in spans):
                return f"«{old}» occurs in a form other than the exact term"
    return None


def _quoted(before: str) -> bool:
    """An opening mark before the place is not closed (fail closed: „…“ counts “ twice)."""
    if before.count('"') % 2:
        return True
    return any(before.count(start) > before.count(end) for start, end in _QUOTES)


def _text_flaw(text: str, terms: Terms) -> str | None:
    """What only the plain text can show: a quotation around a place, or a form not in NFC."""
    if any(_quoted(text[:start]) for start, _, _ in _spans(text, terms)):
        return "a listed term occurs inside a quotation"
    composed = unicodedata.normalize("NFC", text)
    if composed != text and _mentions(composed, terms):
        return "a ledd holding a listed term is not in NFC"
    return None


def _swap(text: str, terms: Terms) -> Swapped:
    spans = _spans(text, terms)
    flaw = _flaw(text, terms, spans)
    if flaw is not None:
        return flaw
    pieces, last = [], 0
    for start, end, new in spans:
        pieces += [text[last:start], new]
        last = end
    return "".join([*pieces, text[last:]]), len(spans)


def _swap_markup(xml: str, terms: Terms) -> Swapped:
    """``_swap`` on the text between tags; tags and attributes are left alone."""
    pieces, places = _TAG.split(xml), 0
    for index, piece in enumerate(pieces):
        if piece.startswith("<"):
            continue
        swapped = _swap(piece, terms)
        if isinstance(swapped, str):
            return swapped
        pieces[index], places = swapped[0], places + swapped[1]
    return "".join(pieces), places


def _ledd(ledd: Ledd, terms: Terms) -> tuple[Ledd, int] | str:
    flaw = _text_flaw(ledd.text, terms)
    if flaw is not None:
        return flaw
    text, xml = _swap(ledd.text, terms), _swap_markup(ledd.xml, terms)
    if isinstance(text, str):
        return text
    if isinstance(xml, str):
        return xml
    if text[1] != xml[1]:
        return "the markup and the text hold a different number of places"
    return Ledd(xml=xml[0], text=text[0]), text[1]


def _mentions(value: str, terms: Terms) -> bool:
    return any(re.search(re.escape(old), value, re.I) for old, _ in terms)


def _section(held: Held, terms: Terms) -> tuple[list[Ledd], int] | str:
    if _mentions(held.heading, terms):
        return "a listed term occurs in the heading, which is not edited"
    edited, places = [], 0
    for ledd in held.ledd:
        done = _ledd(ledd, terms)
        if isinstance(done, str):
            return done
        edited.append(done[0])
        places += done[1]
    return edited, places


def replace_globally(
    sections: Mapping[str, Held],
    op: Operation,
    hits: dict[str, tuple[str, ...]],
    outside: tuple[str, ...],
) -> str | None:
    """Replace every place or none; record the sections replaced under ``op.id`` in ``hits``.

    ``outside`` is the act's text that is no section's (``global_scope.outside_text``).
    """
    if any(_mentions(text, op.terms) for text in outside):
        return OUTSIDE
    edits: dict[str, list[Ledd]] = {}
    for key, held in sections.items():
        if held.repealed:
            continue
        done = _section(held, op.terms)
        if isinstance(done, str):
            return f"{key}: {done}"
        if done[1]:
            edits[key] = done[0]
    if not edits:
        return NONE_FOUND
    for key, ledd in edits.items():
        sections[key].ledd = ledd
    hits[op.id] = tuple(edits)
    return None


def candidates(
    sections: Mapping[str, Held], op: Operation, hits: dict[str, tuple[str, ...]]
) -> list[str]:
    """The sections replaced; before (or without) a replacement, those any term occurs in."""
    if op.id in hits:
        return list(hits[op.id])
    return [
        key
        for key, held in sections.items()
        if not held.repealed
        and any(
            _mentions(value, op.terms) for value in (held.heading, *(x.text for x in held.ledd))
        )
    ]


def touches_flagged(sections: Mapping[str, Held], op: Operation) -> bool:
    """A section the terms occur in has a ledd dated apart and not in force at D."""
    return any(
        any(i <= len(sections[key].ledd) for i in sections[key].unit.flagged)
        for key in candidates(sections, op, {})
    )
