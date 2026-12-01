"""Apply a ``replace_globally`` operation to the act's text at its step (#1097, ruling 2026-12-01).

Every section is searched. A place is replaced only when it is an exact token of a listed term:
the same case, not inside a longer word or a hyphenated compound, and not inside a quotation.
The operation is refused as a whole, with nothing changed, when any listed term occurs in any
other form (an inflection not itself listed, another case, inside a longer word), inside a
quotation, in a heading (headings are not edited), where two listed terms overlap, where the
markup and the text disagree on the number of places, or when no place is found at all. The
sections replaced are recorded per operation, so each one is attributed to it.
"""

import re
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
_TAG = re.compile(r"(<[^>]*>)")


class Held(Protocol):
    """What the replay holds per section (``replay._Provision``)."""

    heading: str
    ledd: list[Ledd]
    repealed: bool
    unit: UnitState


def _token(term: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w-]){re.escape(term)}(?![\w-])")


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
    if any(text[:s].count("«") > text[:s].count("»") for s, _, _ in spans):
        return "a listed term occurs inside a quotation"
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
    sections: Mapping[str, Held], op: Operation, hits: dict[str, tuple[str, ...]]
) -> str | None:
    """Replace every place or none; record the sections replaced under ``op.id`` in ``hits``."""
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
