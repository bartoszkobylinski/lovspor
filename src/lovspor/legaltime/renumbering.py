"""Renumbering sentences read against the operation just before them.

A sentence such as ``Nåværende annet ledd blir tredje ledd`` states the effect of the operation
before it (an insertion or a repeal that shifts the numbers) or turns that operation into an
insertion (``§ N annet ledd skal lyde`` followed by it). A renumbering the operation before it
implies is *absorbed*: it carries that operation's id and moves no text of its own. Anything
else is left as read, and the replay refuses it.

The grammar of the sentence itself (``Shift``, ``_shift``) stays in ``instructions``, which
passes it in, as for ``moved``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lovspor.legaltime.instructions import Operation, Shift


def with_insertions(
    operations: list[Operation], shift: Callable[[str], Shift | None]
) -> tuple[Operation, ...]:
    """Every operation, with insertions a renumbering proves and renumberings absorbed."""
    result = list(operations)
    for index in range(1, len(result)):
        current, previous = result[index], result[index - 1]
        stated = shift(current.instruction)  # only a renumbering sentence matches
        if stated is None or current.act != previous.act:
            continue
        result[index - 1] = previous = _as_insertion(previous, stated) or previous
        result[index] = _absorb(current, previous, stated)
    return tuple(result)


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
