"""Renumbering sentences read against the operation just before them.

A sentence such as ``Nåværende annet ledd blir tredje ledd`` states the effect of the operation
before it (an insertion or a repeal that shifts the numbers) or turns that operation into an
insertion (``§ N annet ledd skal lyde`` followed by it). A renumbering the operation before it
implies is *absorbed*: it carries that operation's id and moves no text of its own. Anything
else is left as read, and the replay refuses it. A punktum replacement whose punktum the
renumbering moves (or may shift, by moving an earlier punktum) is an insertion when the text
proves it, and refused otherwise (#1098); the replay applies the insertion only when the ledd
has exactly the punktum the renumbering names. A renumbering of punktum the grammar cannot
read refuses the replacement before it unless one of the shapes it does read shows the
replaced punktum stays where it is (#1279): an unread sentence never proves an insertion.
Wordings outside those shapes (other verbs, clause joins) are not covered: they leave the
replacement as read, as before #1279.

The grammar of the sentence itself (``Shift``, ``_shift``) stays in ``instructions``, which
passes it in, as for ``moved``.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING

from lovspor.legaltime.text import ORDINAL_ALT, ORDINALS, section_key

if TYPE_CHECKING:
    from lovspor.legaltime.instructions import Address, Operation, Shift

REFUSED = "a later renumbering moves the replaced punktum: not provably an insertion"  # #1098
REFUSED_UNREAD = (  # #1279
    "a renumbering the replay cannot read follows: the replaced punktum may move"
)
_UNIT = re.compile(r"\b(?:punktum|ledd)\w*", re.I)  # ``punktumene``, ``leddene`` too
_VERB = re.compile(r"\s(?:blir|vert)\s", re.I)  # bokmål and nynorsk
_CLAUSE = re.compile(r",\s*og\s+|;\s*|\.\s+")
_NOW = r"(?:nåværende|noverande|gjeldende|någjeldende|tidligere|tidlegare)"
_HEAD = re.compile(rf"^\s*(?:{_NOW}\s+)?(?P<sec>§\s*\d+(?:-\d+)?(?:\s?[a-z](?![a-zæøå]))?)", re.I)
_JOIN = r"(?:\s*,\s*|\s+og\s+|\s+til\s+)?(?:nytt\s+|nye\s+|ny\s+)?"
_NUMBERED = re.compile(  # ``annet, tredje og fjerde punktum``, ``første ledd``, ``til``
    rf"(?P<list>(?:\b(?:{ORDINAL_ALT})\b{_JOIN})+)\s*(?P<unit>ledd|punktum)\w*", re.I
)


def with_insertions(
    operations: list[Operation], shift: Callable[[str], Shift | None]
) -> tuple[Operation, ...]:
    """Every operation, with insertions a renumbering proves and renumberings absorbed."""
    result = list(operations)
    for index in range(1, len(result)):
        current, previous = result[index], result[index - 1]
        if current.act != previous.act:
            continue
        stated = shift(current.instruction)  # only a renumbering sentence matches
        if stated is None:
            result[index - 1] = _unread_after(previous, current)
            continue
        result[index - 1] = previous = _read_before(previous, current, stated)
        result[index] = _absorb(current, previous, stated)
    return tuple(result)


def _unread_after(previous: Operation, current: Operation) -> Operation:
    """#1279: a punktum renumbering the grammar cannot read may move the replaced punktum.

    Each clause (``…, og …``) is read on both sides of ``blir``/``vert``. The replacement
    stands only when every clause provably leaves that punktum alone: it names another
    section at its head, or numbers only punktum of another ledd or after the replaced ones.
    """
    if previous.kind != "replace_punktum" or current.kind not in ("renumber", "unsupported"):
        return previous
    clauses = _CLAUSE.split(current.instruction)
    if any(_clause_may_move(previous.address, clause) for clause in clauses):
        return previous.model_copy(update={"refusal": REFUSED_UNREAD})
    return previous


def _clause_may_move(address: Address, clause: str) -> bool:
    """One clause of an unread renumbering may move the punktum ``address`` replaces."""
    verb = _VERB.search(clause)
    old, new = (clause[: verb.start()], clause[verb.end() :]) if verb else (clause, "")
    if verb is None or "punktum" not in clause.lower() or _UNIT.search(new) is None:
        return False  # no renumbering of punktum (a repeal says "blir oppheva")
    head = _HEAD.match(old)
    if head is not None and section_key(head.group("sec")) not in (None, address.section):
        return False
    before, after = _numbers(old), _numbers(new)
    if "punktum" in old.lower() and not before.get("punktum"):
        return True  # the punktum it moves cannot be read
    place = after if "ledd" in after else before  # the new side may name its own ledd
    mine = _here(address, before, before) | _here(address, after, place)
    named = before.get("punktum", set()) | after.get("punktum", set())
    return _may_move(address, mine) if mine or not named else False


def _here(address: Address, numbers: dict[str, set[int]], place: dict[str, set[int]]) -> set[int]:
    """The punktum numbers of one side that lie in the replaced punktum's ledd."""
    ledd = place.get("ledd", set())
    if ledd and address.ledd is not None and address.ledd not in ledd:
        return set()
    return numbers.get("punktum", set())


def _numbers(side: str) -> dict[str, set[int]]:
    """The ledd and punktum numbers one side of an unread renumbering names."""
    numbers: dict[str, set[int]] = {}
    for match in _NUMBERED.finditer(side):
        words = [w.lower() for w in re.findall(ORDINAL_ALT, match.group("list"), re.I)]
        # a span's lowest number decides (_may_move): ``til`` needs no filling in
        numbers.setdefault(match.group("unit").lower(), set()).update(ORDINALS[w] for w in words)
    return numbers


def _may_move(address: Address, named: set[int]) -> bool:
    """A named punktum at or before the replaced ones may move them (review F3)."""
    if address.punktum is None or address.last_punktum or not named:
        return True
    end = address.punktum_end or address.punktum
    return any(number <= end for number in named)


def _read_before(previous: Operation, current: Operation, shift: Shift) -> Operation:
    """The operation before a renumbering, as the renumbering shows it to be."""
    if previous.kind == "replace_punktum" and _moves_replaced(previous, shift):
        return _punktum_insertion(previous, current, shift)
    return _as_insertion(previous, shift) or previous


def _moves_replaced(previous: Operation, shift: Shift) -> bool:
    """#1098: the renumbering moves a punktum the replacement before it rewrites.

    ``siste punktum`` has no number until the replay counts the ledd, so any punktum
    renumbering of the same section may move it.
    """
    address = previous.address
    if shift.unit != "punktum" or shift.section not in (None, address.section):
        return False
    if address.punktum is None:
        return True
    end = address.punktum_end or address.punktum
    return any(old <= end for old, _ in shift.pairs)  # an earlier move shifts it too


def _punktum_insertion(previous: Operation, current: Operation, shift: Shift) -> Operation:
    """``§ N X punktum skal lyde`` + ``Nåværende X [og|til Y] punktum blir X+1 …`` inserts.

    Only one punktum, in the same part as the renumbering, which moves exactly that punktum
    and the ones after it up by one. Any other move of the replaced punktum leaves the
    replacement unreadable: it is refused, never applied as if nothing moved.
    """
    start, end = previous.address.punktum, previous.address.punktum_end
    single = start is not None and end in (None, start) and not previous.address.last_punktum
    same_part = current.part == previous.part
    if single and same_part and start is not None and _up_one_from(shift, start):
        span = (start, shift.pairs[-1][0])  # the replay checks it against the ledd it finds
        return previous.model_copy(update={"kind": "insert_punktum", "renumbered": span})
    return previous.model_copy(update={"refusal": REFUSED})


def _up_one_from(shift: Shift, first: int) -> bool:
    """The renumbered units run on from ``first`` without a gap, each moved up by one."""
    return all(old == first + k and new == old + 1 for k, (old, new) in enumerate(shift.pairs))


def _as_insertion(previous: Operation, shift: Shift) -> Operation | None:
    """``§ N X ledd skal lyde`` + ``Nåværende X [til Y] ledd blir X+1 [til Y+1] ledd`` inserts.

    Every renumbered ledd moves up by one from the ledd the previous sentence addressed, so
    that sentence states a new ledd, not a replacement of the one it numbers.
    """
    same_section = shift.section is None or shift.section == previous.address.section
    first = shift.pairs[0][0]
    fits = previous.kind == "replace_ledd" and previous.address.ledd == first
    shifted = all(new == old + 1 for old, new in shift.pairs) and all(
        shift.pairs[k][0] == first + k for k in range(len(shift.pairs))
    )
    if fits and same_section and shift.unit == "ledd" and shifted:
        return previous.model_copy(update={"kind": "insert_ledd"})
    return None


def _implied(previous: Operation, unit: str) -> tuple[int, int] | None:
    """(first number affected, delta) the previous operation imposes on ``unit`` numbers."""
    address = previous.address
    start = address.ledd if unit == "ledd" else address.punktum
    if start is None or previous.kind not in (f"insert_{unit}", f"repeal_{unit}"):
        return None
    end = (address.ledd_end if unit == "ledd" else address.punktum_end) or start
    count = end - start + 1
    if previous.kind == f"insert_{unit}":
        return (start, count)
    return (end + 1, -count)  # the repealed numbers themselves are gone, not shifted


def _absorbed(previous: Operation, shift: Shift) -> bool:
    """True when every old→new pair is exactly what the previous operation did to the numbers."""
    if shift.section is not None and shift.section != previous.address.section:
        return False
    implied = _implied(previous, shift.unit)
    if implied is None:
        return False
    first, delta = implied
    return all(old >= first and new == old + delta for old, new in shift.pairs)


def _absorb(current: Operation, previous: Operation, shift: Shift) -> Operation:
    """Once absorbed, address the renumbering to its predecessor's section (and ledd)."""
    if not _absorbed(previous, shift):
        return current  # its own address already names the section the sentence gave, if any
    ledd = previous.address.ledd if shift.unit == "punktum" else None
    address = type(previous.address)(section=previous.address.section, ledd=ledd)
    return current.model_copy(update={"address": address, "absorbed_by": previous.id})


def unnamed(span: tuple[int, int], count: int) -> str:
    """#1098: an insertion read from a renumbering moves every later punktum, and the
    renumbering must name each of them; otherwise the source does not prove it."""
    first, last = span
    named = f"the renumbering names punktum {first} to {last}, the ledd has {count}"
    return f"{named}: not provably an insertion"
