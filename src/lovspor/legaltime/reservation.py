"""A delegated reservation in the act's own commencement section (lovspor-notebook #169).

Straffeloven § 411 holds the default in ledd 1 ("Loven trer i kraft 1. oktober 2015.",
written by lov 2015-06-19-65) and, in ledd 2, a unit the King keeps ("Kapittel 16 kan
settes i kraft fra den tid Kongen bestemmer.", written by lov 2009-06-19-74). Owner
ruling 2026-12-01 (lovspor #861, item 3): the default does not reach the reserved unit
(rule B) only under three guards; otherwise the unit stays ``unresolved`` with a reason
naming the reservation (rule D).

(i) The reservation and the default are ledd of the **same section** in the act's
replayed text immediately before the default instrument's step: text existence
(ADR-0020 D3a), never legal effectiveness. Announced text alone does not prove it.
(ii) The reserved unit is placeable in the act; otherwise ``commencement names no
structure`` (ADR-0023 R8).
(iii) The reserved unit is dated only by instruments that name it, with D6 agreement
and conflict among them; none at all leaves it ``pending``.

No precedence between instruments is asserted: an earlier date never wins over a later
one for being earlier (the rejected option C).
"""

import re
from hashlib import sha256

from lovspor.legaltime.commencement import Event, Proof
from lovspor.legaltime.document import Frozen
from lovspor.legaltime.text import chapter_key, collapse, section_key, split_sentences
from lovspor.legaltime.units import Unit

RESERVED_UNPROVEN = "reserved unit dated apart; reservation text not proven"
NAMES_NO_STRUCTURE = "commencement names no structure"
# The shape exactly as the sources print it, case and spacing included: a chapter number with
# an optional capital letter after one space (``Kapittel 9 A``), or a section number with an
# optional lower-case letter after one space (``§ 12 a``), and the closing full stop.
_RESERVED = re.compile(
    r"^(?P<unit>Kapittel \d+(?: [A-Z])?|§ \d+(?:-\d+)?(?: [a-z])?) kan (?:settes|setjast) i kraft"
    r" (?:fra|frå) den tid Kongen (?:bestemmer|fastset)\.$"
)


class Reservation(Frozen):
    """A unit one ledd of the act's section leaves to the King, and where it was read."""

    unit: Unit
    section: str
    ledd: int
    proof: Proof


class SectionText(Frozen):
    """One section's ledd in the act's replayed text immediately before an instrument's step.

    ``step`` is the member path of that instrument; ``carrier`` is the announcement member
    that carries the text (D3a). An instance *is* the guard (i) proof, and ``proven`` trusts
    it, so only a replay that proves the text may build one. None does yet: no module of the
    engine constructs one and ``run.commencement_for`` passes ``texts=()``, both held by
    structural tests in ``tests/unit/test_legaltime_169_reservation.py``; wiring a producer
    is a reviewed change to those tests, never a side effect.
    """

    section: str
    step: str
    ledd: tuple[str, ...]
    carrier: Proof


def reserved_unit(sentence: str) -> Unit | None:
    """``Kapittel 16 kan settes i kraft fra den tid Kongen bestemmer.`` → chapter ``kap16``."""
    match = _RESERVED.match(collapse(sentence))
    if match is None:
        return None
    label = match.group("unit")
    if label.startswith("§"):
        key = section_key(label)
        return Unit(section=key) if key else None
    chapter = chapter_key(label)
    return Unit(chapter=chapter) if chapter else None


def reservations(section: str, ledd: tuple[str, ...], carrier: Proof) -> list[Reservation]:
    """Every reserving sentence in the section's ledd, each proven by its own digest."""
    found = []
    for index, text in enumerate(ledd, start=1):
        for sentence in split_sentences(text):
            unit = reserved_unit(sentence)
            if unit is None:
                continue
            digest = sha256(sentence.encode("utf-8")).hexdigest()
            proof = carrier.model_copy(update={"quote_sha256": digest})
            found.append(Reservation(unit=unit, section=section, ledd=index, proof=proof))
    return found


def proven(texts: tuple[SectionText, ...], section: str, step: str) -> list[Reservation]:
    """Guard (i): reservations in the section's replayed text right before ``step``."""
    return [
        reservation
        for text in texts
        if text.section == section and text.step == step
        for reservation in reservations(section, text.ledd, text.carrier)
    ]


def _carrier(event: Event) -> Proof | None:
    own = (p for p in event.timing.proofs if (p.refid, p.member) == (event.law, event.member))
    sha = next((p.sha256 for p in own), None)
    if sha is None:
        return None
    return Proof(refid=event.law, member=event.member, sha256=sha, quote_sha256="")


def announced(events: list[Event], act: str) -> list[Reservation]:
    """Reservations an announcement writes into one of the act's sections: text, not proof.

    They only name the reservation in an ``unresolved`` reason (rule D); guard (i) is
    never met by them, whatever operation carries the text.
    """
    found: list[Reservation] = []
    for event in events:
        provision = event.operation.new_provision
        carrier = _carrier(event)
        if event.operation.act != act or provision is None or carrier is None:
            continue
        ledd = tuple(item.text for item in provision.ledd)
        found.extend(reservations(provision.key, ledd, carrier))
    return found


def covers(reserved: Unit, unit: Unit, chapter_of: dict[str, str]) -> bool:
    """The fold's unit lies inside the reserved unit (a chapter or a section, by label)."""
    if reserved.section is not None:
        return unit.section == reserved.section
    if unit.chapter is not None:
        return unit.chapter == reserved.chapter
    return unit.section is not None and chapter_of.get(unit.section) == reserved.chapter
