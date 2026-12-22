"""The Lagting agenda as the second confirmation of a Besl. O. case (ADR-0032 D-A1, D-A2).

`eksport/moter?sesjonid=S` lists a session's meetings; those with
`mote_ting = lagting` are the Lagting's. `eksport/dagsorden?moteid=M` is one
meeting's agenda. An agenda item counts for a Besl. O. only when its type is
`Besl.` and its `henvisning` opens with exactly "Besl. O. nr. N (S)": the head
reference, never a "jf." cross-reference, never a date, title or URL (O-A2).
Every Innst. O. the item names is read, so an item naming two is not a match.

This parser shares no code and no identity with the case reader
(`sak-besl-o-1`), the listing hint (`besl-o-discovery-*`) or the header reader
(`besl-o-header-1`): it is a separate reading of a separate record. It is not a
publisher-independent source: Stortinget publishes both records, and a shared
origin in its case database is not excluded (ADR-0032 A1, accepted risk, O-A1).
Nothing here fetches.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from lxml import etree

from lovspor.errors import ParseError
from lovspor.parsing.xml_normalizer import safe_parser

LAGTING_AGENDA_PARSER_VERSION = "lagting-agenda-1"
LAGTING_MEETINGS_PARSER_VERSION = "lagting-meetings-1"
_NS = "{http://data.stortinget.no}"
_SESSION = r"\(\s*(\d{4})\s*[-\u2013]\s*(\d{4})\s*\)"
_HEAD = re.compile(rf"^\(?\s*Besl\.\s*O\.\s*nr\.\s*(\d{{1,4}})\s*{_SESSION}")
_INNST = re.compile(rf"Innst\.\s*O\.\s*nr\.\s*(\d{{1,4}})\s*{_SESSION}")
_MAX_BODY = 20_000_000


@dataclass(frozen=True, order=True)
class Ref:
    """A (session, number) reference: a Besl. O. or an Innst. O."""

    session_id: str
    number: int


@dataclass(frozen=True)
class Item:
    """One agenda item that heads a Besl. O."""

    number: int
    decision: Ref
    sak_id: int
    innst_o: tuple[Ref, ...]


@dataclass(frozen=True)
class Agenda:
    mote_id: int
    items: tuple[Item, ...]


def _root(body: bytes, what: str) -> etree._Element:
    if len(body) > _MAX_BODY:
        raise ParseError(f"{what} too large")
    try:
        return etree.fromstring(body, parser=safe_parser())
    except etree.XMLSyntaxError as exc:
        raise ParseError(f"{what} is not XML") from exc


def _text(element: etree._Element, name: str) -> str:
    return (element.findtext(f"{_NS}{name}") or "").strip()


def _int(element: etree._Element, name: str, what: str) -> int:
    value = _text(element, name)
    if not re.fullmatch(r"-?\d{1,9}", value):
        raise ParseError(f"{what}: {name} is not an integer")
    return int(value)


def lagting_meetings(body: bytes, session_id: str) -> tuple[int, ...]:
    """The ids of the Lagting's meetings in one `eksport/moter` listing of this session."""
    root = _root(body, "moter listing")
    if root.tag != f"{_NS}mote_oversikt":
        raise ParseError("moter listing: unexpected root")
    if _text(root, "sesjon_id") != session_id:
        raise ParseError(f"moter listing: not the listing of session {session_id}")
    meetings = root.findall(f"{_NS}moter_liste/{_NS}mote")
    found = {_int(m, "id", "mote") for m in meetings if _text(m, "mote_ting") == "lagting"}
    return tuple(sorted(found))


def _ref(match: re.Match[str]) -> Ref | None:
    first, last = int(match[2]), int(match[3])
    if last != first + 1:
        return None
    return Ref(f"{match[2]}-{match[3]}", int(match[1]))


def head_reference(henvisning: str) -> Ref | None:
    """The Besl. O. the henvisning opens with; None for anything else (a jf. reference)."""
    match = _HEAD.match(henvisning.strip())
    return _ref(match) if match else None


def innst_o_references(henvisning: str) -> tuple[Ref, ...]:
    """Every distinct Innst. O. the henvisning names, sorted."""
    found = (_ref(m) for m in _INNST.finditer(henvisning))
    return tuple(sorted({ref for ref in found if ref is not None}))


def _item(element: etree._Element) -> Item | None:
    if _text(element, "dagsordensak_type") != "Besl.":
        return None
    henvisning = _text(element, "dagsordensak_henvisning")
    decision = head_reference(henvisning)
    if decision is None:
        return None
    number = _int(element, "dagsordensak_nummer", "dagsordensak")
    sak_id = _int(element, "sak_id", "dagsordensak")
    return Item(number, decision, sak_id, innst_o_references(henvisning))


def lagting_agenda(body: bytes, mote_id: int) -> Agenda:
    """One Lagting meeting's agenda: its Besl. O. head items; refused if it is another's."""
    root = _root(body, "dagsorden")
    if root.tag != f"{_NS}mote_dagsorden_oversikt":
        raise ParseError("dagsorden: unexpected root")
    if _int(root, "mote_id", "dagsorden") != mote_id or _text(root, "mote_ting") != "lagting":
        raise ParseError(f"dagsorden: not the agenda of Lagting meeting {mote_id}")
    elements = root.findall(f"{_NS}dagsordensak_liste/{_NS}dagsordensak")
    items = (_item(element) for element in elements)
    return Agenda(mote_id, tuple(item for item in items if item is not None))
