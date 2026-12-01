"""Applicability statements: who or what a unit applies to, never when (notebook #171).

Owner ruling 2026-12-01 (lovspor #861, rule B made deterministic): a sentence of a
commencement decision that makes a unit's application depend on a class of persons,
contracts, events or objects is not commencement. It dates nothing and undates nothing; the
fold keeps it as a fact on the units it names, with the digest of the sentence. The shapes
are a closed list, read literally:

- ``class_condition``: ``For <class> som …, <units> (skal) tre(r) i kraft …`` or
  ``For <class> som …, trer <units> i kraft …``
  (``For arbeidstakere som … har en særlig uavhengig stilling skal, …, lovens kapittel 10 tre
  i kraft 1. januar 2011.``)
- ``not_applied``: ``<units> får ikke anvendelse overfor|for <class>``
- ``applies_for_class``: ``<units> gjelder|gjeld fra|frå <date> for <class>``
  (``§ 28, § 30, § 31 og § 32 gjelder fra 1. juli 2012 for utenlandske treslag.``)

A sentence of any other shape, one whose units the unit grammar cannot read, or one that
cites an act or regulation by date (whose units would then be another act's) is not an
applicability statement and is read exactly as before: a scope, prose, or outside the
grammar, so an unlisted condition still unsettles every unit it could reach (ADR-0020 D6).
No act-specific choice is made here: the same sentence gives the same answer for every act.
"""

import re
from typing import Literal

from lovspor.legaltime.document import Frozen
from lovspor.legaltime.units import Unit, parse_units

Shape = Literal["class_condition", "not_applied", "applies_for_class"]

_UNITS = r"(?P<units>(?:§|kapit(?:te)?l\s).+?)"
_CLASS_CONDITION = re.compile(
    r"^For\s+[a-zæøå]+\s+som\s+[^§]*?,\s*(?P<verb>(?:skal\s+)?(?:tre|trer)\s+)?"
    rf"(?:(?:lovens|lovas)\s+)?{_UNITS}\s+(?(verb)|(?:skal\s+)?(?:tre|trer)\s+)i\s+kraft\s+\S.*$",
    re.I,
)
_NOT_APPLIED = re.compile(
    rf"^{_UNITS}\s+får\s+ikke\s+anvendelse\s+(?:overfor|for)\s+[^§]+$",
    re.I,
)
_APPLIES_FOR_CLASS = re.compile(
    rf"^{_UNITS}\s+(?:gjelder|gjeld)\s+(?:fra|frå)\s+\d{{1,2}}\.\s*[a-zæøå]+\s+\d{{4}}"
    r"\s+for\s+[a-zæøå][a-zæøå\s-]*\.?$",
    re.I,
)
_SHAPES: tuple[tuple[Shape, re.Pattern[str]], ...] = (
    ("class_condition", _CLASS_CONDITION),
    ("not_applied", _NOT_APPLIED),
    ("applies_for_class", _APPLIES_FOR_CLASS),
)
_CITES_AN_INSTRUMENT = re.compile(
    r"\b(?:lov|lova|loven|forskrift|forskrifta|forskriften)\s+(?:av\s+)?\d{1,2}\.\s*[a-zæøå]+\s+\d{4}",
    re.I,
)


class Applicable(Frozen):
    """The shape an applicability statement has, and the units of the act it names."""

    shape: Shape
    units: tuple[Unit, ...]


def applicability(sentence: str) -> Applicable | None:
    """The applicability statement the sentence is, or None when it is not of a listed shape."""
    if _CITES_AN_INSTRUMENT.search(sentence):
        return None
    for shape, pattern in _SHAPES:
        match = pattern.match(sentence.strip())
        if match is None:
            continue
        units = parse_units(match.group("units"))
        return Applicable(shape=shape, units=units) if units else None
    return None


def split_applicability(sentences: list[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The sentences that may date a unit, and the applicability statements kept apart."""
    facts = tuple(s for s in sentences if applicability(s) is not None)
    return tuple(s for s in sentences if applicability(s) is None), facts
