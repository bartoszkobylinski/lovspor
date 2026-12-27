"""A law's own clause that dates listed units of the act it amends (ADR-0020 D5/D6).

``Endringene i barnevernsloven § 1-2, § 5-1 første ledd bokstav e, … og § 14-23 trer i kraft
straks.`` (lov/2026-06-19-35 II) names the amended act by its short title and lists units of
it. The clause grammar has no such shape, so the sentence used to leave every operation of the
law "commencement sentence outside the grammar". It is read here only when nothing else in the
clause fails, and on the terms the decisions' unit scopes are read on (#861, #1134):

- the sentence is exactly ``Endringene i <name> <units> trer i kraft <one date or straks or a
  delegation>``, with no reservation;
- the name binds to the one amended act whose own title declares it (``short_titles``);
- every listed unit is reached whole by at least one operation of the law on that act;
- an operation a listed unit covers takes the sentence's timing; one a unit only spans, or that
  cannot be placed against it, stays unresolved; every other operation keeps the clause's own
  timing, read without the sentence;
- an operation a decision has dated otherwise stays unresolved: two sources, one answer unknown.

Anything else leaves the timings exactly as the clause grammar gave them.
"""

import re

from lovspor.legaltime.commencement import (
    DecisionsLike,
    Timing,
    _decisions,
    _exception_timing,
    _sentences,
    _unresolved,
    clause_timings,
    resolve_timings,
)
from lovspor.legaltime.dated_titles import titles_at
from lovspor.legaltime.document import Document
from lovspor.legaltime.instructions import Operation
from lovspor.legaltime.units import Unit, parse_units, relation

OUTSIDE = "commencement sentence outside the grammar"
SPANS = "the clause dates a unit this operation only partly reaches"
TWO_SOURCES = "the clause and a decision date this operation differently"
TWO_LISTINGS = "two listing sentences date this operation differently"
_LISTED = re.compile(
    r"^(?:Endringene|Endringane|Endringa|Endringen)\s+i\s+(?P<name>[a-zæøå-]+?(?:loven|lova))\s+"
    r"(?P<units>§.+?)\s+trer\s+i\s+kraft\s+(?P<when>straks|(?:fra\s+|frå\s+)?\d{1,2}\.\s*"
    r"[a-zæøå]+\s+\d{4}|fra\s+den\s+tid(?:en)?\s+Kongen\s+bestemmer)\.?$",
    re.I,
)
_RESERVATION = re.compile(r"\b(?:unntatt|bortsett|likevel|med\s+unntak|unnateke)\b", re.I)
Read = tuple[tuple[str, ...], tuple[Operation, ...]]


def _listed(sentence: str) -> tuple[str, tuple[Unit, ...]] | None:
    match = _LISTED.match(sentence)
    if match is None or _RESERVATION.search(sentence):
        return None
    units = parse_units(match.group("units"))
    return (match.group("name").lower(), units) if units else None


def _without(clauses: tuple[str, ...], sentences: set[str]) -> tuple[str, ...]:
    kept = [" ".join(s for s in _sentences((clause,)) if s not in sentences) for clause in clauses]
    return tuple(clause for clause in kept if clause)


def _act(name: str, operations: tuple[Operation, ...], titles: dict[str, str]) -> str | None:
    """The one amended act whose own title declares ``name``; None for none or several.

    As ``scopes.bind_names`` (strict D6, owner ruling 2026-12-03): an operation of no act, or
    an amended act whose title is not known, could be what the name means, so nothing binds.
    """
    acts = {op.act for op in operations}
    if None in acts or not acts <= titles.keys():
        return None
    named = {act for act in acts if act is not None and titles[act] == name}
    return named.pop() if len(named) == 1 else None


def _placeable(op: Operation) -> bool:
    """An operation a unit can be placed against: read, and naming its section."""
    return op.kind != "unsupported" and op.address.section is not None


def _reach(op: Operation, act: str, units: tuple[Unit, ...]) -> str:
    if op.act != act:
        return "disjoint"
    if not _placeable(op):
        return "spans"  # no source says whether a listed unit reaches it
    found = {relation(unit, op) for unit in units}
    if "spans" in found or "unknown" in found:
        return "spans"
    return "covers" if "covers" in found else "disjoint"


def _held(act: str, units: tuple[Unit, ...], operations: tuple[Operation, ...]) -> bool:
    held = [op for op in operations if op.act == act and _placeable(op)]
    return all(any(relation(u, op) == "covers" for op in held) for u in units)


Listing = tuple[str, str, tuple[Unit, ...]]  # sentence, act, units


def _listings(
    clauses: tuple[str, ...], operations: tuple[Operation, ...], titles: dict[str, str]
) -> list[Listing] | None:
    """Every listing sentence, bound and held; None when one of them does not bind or hold."""
    found: list[Listing] = []
    for sentence in _sentences(clauses):
        read = _listed(sentence)
        if read is None:
            continue
        act = _act(read[0], operations, titles)
        if act is None or not _held(act, read[1], operations):
            return None
        found.append((sentence, act, read[1]))
    return found


def _timing(law: Document, op: Operation, listings: list[Listing], kept: Timing) -> Timing:
    reaches = [(sentence, _reach(op, act, units)) for sentence, act, units in listings]
    if any(answer == "spans" for _, answer in reaches):
        return _unresolved(law, SPANS, next(s for s, a in reaches if a == "spans"))
    covered = [_exception_timing(law, s) for s, answer in reaches if answer == "covers"]
    if len({(t.status, t.effective) for t in covered}) > 1:
        return _unresolved(law, TWO_LISTINGS, next(s for s, a in reaches if a == "covers"))
    return covered[0] if covered else kept


def dated_units(
    law: Document, read: Read, decisions: DecisionsLike, timings: dict[str, Timing]
) -> dict[str, Timing]:
    """The timings with listed units dated, when only listing sentences kept the clause unread."""
    clauses, operations = read
    if not timings or any(t.reason != OUTSIDE for t in timings.values()):
        return timings
    context = _decisions(decisions)
    titles = titles_at(context.short_titles, context.dated_titles, law)  # #1134 R2
    listings = _listings(clauses, operations, titles)
    if not listings:
        return timings
    rest = _without(clauses, {sentence for sentence, _, _ in listings})
    own = clause_timings(law, rest, operations)
    if any(t.status == "unresolved" for t in own.values()):
        return timings  # another sentence of the clause fails too: nothing is read from it
    kept = resolve_timings(law, rest, operations, decisions)
    result = {}
    for op in operations:
        timing = _timing(law, op, listings, kept[op.id])
        moved = kept[op.id] != own[op.id] and timing is not kept[op.id]
        result[op.id] = _unresolved(law, TWO_SOURCES, listings[0][0]) if moved else timing
    return result
