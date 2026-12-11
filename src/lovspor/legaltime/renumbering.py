"""Renumbering sentences read against the operation just before them.

A sentence such as ``Nåværende annet ledd blir tredje ledd`` states the effect of the operation
before it (an insertion or a repeal that shifts the numbers) or turns that operation into an
insertion (``§ N annet ledd skal lyde`` followed by it). A renumbering the operation before it
implies is *absorbed*: it carries that operation's id and moves no text of its own. Anything
else is left as read, and the replay refuses it. A punktum replacement whose punktum the
renumbering moves is an insertion when the text proves it, and refused otherwise (#1098). A
renumbering of punktum the grammar cannot read refuses the replacement before it unless it
provably leaves the replaced punktum where it is (#1279): an unread sentence never proves an
insertion, and never lets a replacement overwrite a punktum it may move.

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
_UNIT = re.compile(r"\b(?:punktum|ledd)\b", re.I)
_JOIN = r"(?:\s*,\s*|\s+og\s+|\s+til\s+)?(?:nytt\s+|nye\s+|ny\s+)?"
_NUMBERED = re.compile(  # ``annet, tredje og fjerde punktum``, ``første ledd``, ``til``
    rf"(?P<list>(?:\b(?:{ORDINAL_ALT})\b{_JOIN})+)\s*(?P<unit>ledd|punktum)\b", re.I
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

    The replacement stands only when the sentence provably leaves that punktum alone: it
    names another section or ledd, or numbers only punktum outside the replaced ones.
    """
    if previous.kind != "replace_punktum" or current.kind not in ("renumber", "unsupported"):
        return previous
    old, joined, new = current.instruction.partition(" blir ")
    if not joined or "punktum" not in old.lower() or _UNIT.search(new) is None:
        return previous  # not a renumbering of punktum (a repeal says "blir oppheva")
    numbers = _old_numbers(old)
    if not _same_place(previous.address, section_key(old), numbers.get("ledd", set())):
        return previous
    if _may_move(previous.address, numbers.get("punktum", set())):
        return previous.model_copy(update={"refusal": REFUSED_UNREAD})
    return previous


def _same_place(address: Address, section: str | None, ledd: set[int]) -> bool:
    """No section or ledd named on the old side contradicts the replaced punktum's place."""
    if section not in (None, address.section):
        return False
    return not ledd or address.ledd is None or address.ledd in ledd


def _old_numbers(old: str) -> dict[str, set[int]]:
    """The ledd and punktum numbers an unread renumbering names before ``blir``."""
    numbers: dict[str, set[int]] = {}
    for match in _NUMBERED.finditer(old):
        words = [w.lower() for w in re.findall(ORDINAL_ALT, match.group("list"), re.I)]
        values = [ORDINALS[w] for w in words]
        if re.search(r"\btil\b", match.group("list"), re.I):  # a span names all between
            values = list(range(min(values), max(values) + 1))
        numbers.setdefault(match.group("unit").lower(), set()).update(values)
    return numbers


def _may_move(address: Address, named: set[int]) -> bool:
    """The replaced punktum is among the named ones, or cannot be told apart from them."""
    if address.punktum is None or address.last_punktum or not named:
        return True
    end = address.punktum_end or address.punktum
    return any(address.punktum <= number <= end for number in named)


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
    return any(address.punktum <= old <= end for old, _ in shift.pairs)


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
