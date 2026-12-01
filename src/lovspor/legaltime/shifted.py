"""A replacement that a following renumbering contradicts is refused, never applied (#1098).

``§ 14-22 første ledd annet punktum skal lyde:`` followed by ``Nåværende annet og
tredje punktum blir tredje og nytt fjerde punktum.`` states a new second sentence:
the old second and third move up. Read alone, the first sentence is a replacement,
and applying it would drop the old second sentence. A replacement does not move
any number, so a renumbering of the same unit, in the same provision, that moves
a replaced number means the pair is not a replacement. The pilot
has no insertion reading for this pair (only the ledd case of
``instructions._as_insertion`` is accepted), so the replacement is refused and its
provision stays unresolved.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lovspor.legaltime.instructions import Operation, Shift

SHIFTED = (
    "a following renumbering shifts the replaced {unit}: the instruction inserts, not replaces"
)


def refusal(previous: "Operation", shift: "Shift") -> str | None:
    """Why ``previous`` must not apply as a replacement, given the renumbering after it."""
    if previous.kind != f"replace_{shift.unit}":
        return None
    address = previous.address
    if shift.section is not None and shift.section != address.section:
        return None  # another provision's numbers: says nothing about this replacement
    if shift.unit == "ledd":
        start, end = address.ledd, address.ledd_end
    else:
        start, end = address.punktum, address.punktum_end  # no start: ``siste punktum``
    moved = [old for old, new in shift.pairs if new != old]
    if any(start is None or start <= old <= (end or start) for old in moved):
        return SHIFTED.format(unit=shift.unit)
    return None
