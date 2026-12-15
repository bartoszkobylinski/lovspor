"""The legal units a commencement instrument names, and which operations they reach.

A unit is what a ``Delt`` decision or an exception clause points at: a
chapter, a section, a ledd, a punktum or an item inside it, or a heading.
Listings (``§ 12-11 annet ledd, § 13-5 og § 13-6 første ledd``) are read
token by token; one token outside the grammar refuses the whole listing,
because an exception the model cannot scope would otherwise date the very
provision it excepts (ADR-0020, Decision 6).

Reaching is literal: a unit ``covers`` an operation addressed inside it,
``spans`` one addressed to a larger unit that contains it, is ``disjoint``
from one beside it, and is ``unknown`` where the two addresses cannot be
compared without reading the act's text (a chapter against a section the
operation does not place in a chapter; a punktum named without its ledd
against one named with it).

An inserted section is placed in a chapter of the affected act only by its own source:
the structure sentence or the chapter title printed before it (#935). The amending
member's own chapter around the text proves nothing about the affected act, and no
placement is not a proven chapterless section: it is ``UNPLACED``.
"""

import re
from collections.abc import Mapping
from enum import Enum
from typing import Final, Literal

from lovspor.legaltime.document import Frozen
from lovspor.legaltime.instructions import Address, Operation
from lovspor.legaltime.text import (
    ORDINAL_ALT,
    chapter_in_range,
    chapter_key,
    ordinal,
    section_key_of,
)

Relation = Literal["covers", "spans", "disjoint", "unknown"]

_SECNUM = r"\d+(?:[A-Z]|\s[A-Z](?=-))?(?:-\d+)?(?:\s*[a-hj-zæøå](?![a-zæøå]))?"
_UNIT = re.compile(
    rf"^(?:(?P<new>ny|nytt|nye)\s+)?"
    rf"(?:(?P<chapter_heading>overskriften\s+til\s+)?kapit(?:te)?l\s+(?P<chapter>\d+\s*[A-Za-z]?)"
    rf"|§\s*(?P<sec>{_SECNUM})"
    rf"(?:\s+(?P<new_ledd>nytt\s+|ny\s+)?(?P<ledd>{ORDINAL_ALT})\s+ledd)?"
    rf"(?:\s+(?P<new_punktum>nytt\s+)?(?P<punktum>{ORDINAL_ALT})\s+punktum)?"
    rf"(?:\s+bokstav\s+(?P<bokstav>[a-zæøå])|\s+nr\.\s+(?P<nr>\d+))?"
    r"(?:\s+(?P<heading>paragrafoverskriften|overskriften))?)$",
    re.I,
)
_SPLIT = re.compile(r"\s*,\s*|\s+og\s+")


class Unit(Frozen):
    """One named legal unit; a chapter or a section, narrowed by the fields that are set."""

    chapter: str | None = None  # ``kap16``, the chapter section's data-name
    section: str | None = None  # ``§15-7``
    ledd: int | None = None
    punktum: int | None = None
    bokstav: str | None = None  # a letter, or an item number (``nr. 3``) as text
    heading: bool = False  # the section's or chapter's heading alone
    new: bool = False  # named as new text (``ny § 2-6``); recorded, never used to match

    def describe(self) -> str:
        head = self.section or self.chapter or "?"
        parts = [head]
        if self.ledd is not None:
            parts.append(f"ledd {self.ledd}")
        if self.punktum is not None:
            parts.append(f"punktum {self.punktum}")
        if self.bokstav is not None:
            parts.append(f"bokstav {self.bokstav}")
        if self.heading:
            parts.append("heading")
        return " ".join(parts)


def _unit(token: str) -> Unit | None:
    match = _UNIT.match(token)
    if match is None:
        return None
    if match.group("chapter"):
        return Unit(
            chapter=chapter_key(f"kapittel {match.group('chapter')}"),
            heading=match.group("chapter_heading") is not None,
            new=match.group("new") is not None,
        )
    return Unit(
        section=section_key_of(f"§ {match.group('sec')}"),
        ledd=ordinal(match.group("ledd")) if match.group("ledd") else None,
        punktum=ordinal(match.group("punktum")) if match.group("punktum") else None,
        bokstav=match.group("bokstav") or match.group("nr"),
        heading=match.group("heading") is not None,
        new=any(match.group(k) for k in ("new", "new_ledd", "new_punktum")),
    )


def _tokens(listing: str) -> list[str]:
    """Split a listing; after ``§§`` the bare numbers that follow carry the ``§`` with them."""
    tokens: list[str] = []
    carry = False
    for raw in _SPLIT.split(listing.strip()):
        token = raw
        if token.startswith("§§"):
            token, carry = "§ " + token[2:].lstrip(), True
        elif carry and token[:1].isdigit():
            token = "§ " + token
        tokens.append(token)
    return tokens


def parse_units(listing: str) -> tuple[Unit, ...] | None:
    """Every unit a listing names, or None when any token is outside the grammar."""
    units: list[Unit] = []
    for token in _tokens(listing):  # an empty listing yields one empty token, refused above
        unit = _unit(token)
        if unit is None:
            return None
        units.append(unit)
    return tuple(units)


ChapterOf = Mapping[str, str]  # section key → chapter data-name, read from the act's structure


class Unplaced(Enum):
    """An inserted section's chapter that no source states: unknown, never "no chapter"."""

    CHAPTER = "unplaced"


UNPLACED: Final = Unplaced.CHAPTER
ChapterClaim = str | None | Literal[Unplaced.CHAPTER]  # None: proven to stand in no chapter
_SEVERAL_CHAPTERS = re.compile(r"\bkapitler\b|\btil\b", re.I)


def inserted_chapter(operation: Operation) -> str | Literal[Unplaced.CHAPTER]:
    """The affected act's chapter the insertion's own source states, else ``UNPLACED`` (#935).

    Read from ``Operation.stated`` only. A printed chapter title the grammar cannot read, a
    sentence naming one chapter above a title naming another, or a sentence naming several
    chapters (``Nye kapitler 21 til 31``) with no title read before the text, states no one
    chapter.
    """
    stated, new = operation.stated, operation.new_provision
    if stated is None or new is None or new.chapter is None:  # _placed: no chapter read
        return UNPLACED
    if stated.title is not None and chapter_key(stated.title) is None:
        return UNPLACED
    named = chapter_key(stated.sentence)
    if _SEVERAL_CHAPTERS.search(stated.sentence) is not None:
        titled = stated.chapter_from == "title" and chapter_in_range(stated.sentence, new.chapter)
        return new.chapter if titled else UNPLACED
    return UNPLACED if named not in {None, new.chapter} else new.chapter


Where = tuple[ChapterClaim, tuple[str, ...]]  # a section's chapter, and its part labels


def inserted_where(operation: Operation) -> Where:
    """An inserted section's chapter and part labels, from its own source only (#935)."""
    new = operation.new_provision
    part = (new.part if new is not None else None) or ""
    return inserted_chapter(operation), (part, operation.part.upper())


def _chapter_relation(unit: Unit, operation: Operation, chapter_of: ChapterOf) -> Relation:
    if unit.heading:
        return "disjoint"  # no operation kind addresses a chapter heading
    if operation.kind == "insert_section":
        claim = inserted_chapter(operation)
        if claim is UNPLACED:
            # never read from the label or the amending member's chapter; a plain ``Ny §``
            # may sit in a chapter another amender created (#861 ruling 2026-12-01, item 2)
            return "unknown"
        return "covers" if claim == unit.chapter else "disjoint"
    chapter = chapter_of.get(operation.address.section or "")
    if chapter is None:
        # A *new* chapter is only the text its chapter insertion carries; anything else is
        # beside it. An existing chapter's members only the act's structure can name.
        return "disjoint" if unit.new else "unknown"
    return "covers" if chapter == unit.chapter else "disjoint"


def _heading_relation(operation: Operation) -> Relation:
    if operation.kind == "replace_heading":
        return "covers"
    return "spans" if operation.kind in {"replace_section", "repeal_section"} else "disjoint"


def _level(unit_value: int | None, op_value: int | None, op_end: int | None) -> Relation | None:
    """Compare one address level; None means equal, go on to the finer level."""
    if unit_value is None:
        return None
    if op_value is None:
        return "spans"
    if op_end is not None and op_end != op_value:
        return "spans" if op_value <= unit_value <= op_end else "disjoint"
    return None if op_value == unit_value else "disjoint"


def _item_level(unit_item: str | None, op_item: str | None) -> Relation | None:
    """Compare the item (bokstav or nummer) level; None means equal or unnamed, go on."""
    if unit_item is None:
        return None
    if op_item is None:
        return "spans"
    return None if op_item == unit_item else "disjoint"


def relation(unit: Unit, operation: Operation, chapter_of: ChapterOf | None = None) -> Relation:
    """How the unit stands to the operation's address: covers, spans, disjoint or unknown.

    ``chapter_of`` places an existing section in its chapter, from the act's own structure.
    """
    if unit.chapter is not None:
        return _chapter_relation(unit, operation, chapter_of or {})
    address = operation.address
    if unit.section != address.section:
        return "disjoint"
    if unit.heading:
        return _heading_relation(operation)
    if operation.kind == "replace_heading":
        body = (unit.ledd, unit.punktum, unit.bokstav)
        return "covers" if body == (None, None, None) else "disjoint"  # a heading has no body
    levels = _levels(unit, address)
    skips_ledd = unit.ledd is None and (unit.punktum is not None or unit.bokstav is not None)
    if skips_ledd and address.ledd is not None:
        return "unknown"  # the unit skips the ledd the operation names
    return next((found for found in levels if found is not None), "covers")


_Levels = tuple[Relation | None, Relation | None, Relation | None]


def _levels(unit: Unit, address: Address) -> _Levels:
    """Ledd, punktum and item compared in turn; a punktum of an item compares the item first."""
    if address.item is not None:
        return _item_punktum_levels(unit, address)
    return (
        _level(unit.ledd, address.ledd, address.ledd_end),
        _level(unit.punktum, address.punktum, address.punktum_end),
        _item_level(unit.bokstav, address.bokstav),
    )


def _item_punktum_levels(unit: Unit, address: Address) -> _Levels:
    """A punktum of item ``nr. N`` in a ledd (#1128): the item comes before its punktum.

    A unit's own punktum counts the ledd's sentences, never the item's: not comparable.
    """
    ledd_punktum: Relation | None = "unknown" if unit.punktum is not None else None
    item = _item_level(unit.bokstav, address.item)
    return (_level(unit.ledd, address.ledd, address.ledd_end), ledd_punktum, item)
