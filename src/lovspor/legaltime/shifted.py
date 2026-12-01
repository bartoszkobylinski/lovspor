"""A replacement that a following renumbering may contradict is refused, never applied (#1098).

``§ 14-22 første ledd annet punktum skal lyde:`` followed by ``Nåværende annet og
tredje punktum blir tredje og nytt fjerde punktum.`` states a new second sentence:
the old second and third move up. Read alone, the first sentence is a replacement,
and applying it would drop the old second sentence. A replacement moves no number,
so a renumbering in the same provision that moves the replaced position means the
pair is not a replacement. The pilot has no insertion reading for this (only the ledd
case of ``instructions._as_insertion`` is accepted, and it runs first), so the
replacement is refused and its provision stays unresolved.

The renumbering need not follow at once: any earlier replacement of the same provision
in the same block is checked, and a renumbering that names no provision also checks the
nearest replacement in the block, because it cannot be proven to be about another one.
A renumbering of the other unit refuses too, unless its text proves it misses the
replaced position (a ledd shift that leaves the replaced sentence's ledd in place).
"""

import re
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

from lovspor.legaltime.document import Frozen
from lovspor.legaltime.text import ORDINALS

if TYPE_CHECKING:
    from lovspor.legaltime.instructions import Operation

SHIFTED = (
    "a following renumbering shifts the replaced {unit}: the instruction inserts, not replaces"
)
UNPROVEN = (
    "a following renumbering in the same provision may move the replaced unit: "
    "not proven a replacement"
)
_REPLACES = ("replace_ledd", "replace_punktum")
_NYE = re.compile(
    r"\bnye\s+"
)  # ``blir nye fjerde``: read as ``nytt`` here only, see refuse_shifted


class Shift(Frozen):
    """``Nåværende X [og|til Y] ledd blir A [og|til B] ledd``, read as old→new pairs."""

    section: str | None
    unit: str
    pairs: tuple[tuple[int, int], ...]


def _ordinals(first: str, joiner: str | None, last: str | None) -> list[int]:
    a = ORDINALS[first.lower()]
    if last is None:
        return [a]
    b = ORDINALS[last.lower()]
    return list(range(a, b + 1)) if joiner == "til" else [a, b]


def _moves(shift: Shift, start: int | None, end: int | None) -> bool:
    """The shift moves a number in ``start..end``; any number when ``start`` is unknown."""
    moved = [old for old, new in shift.pairs if new != old]
    return any(start is None or start <= old <= (end or start) for old in moved)


def refusal(replaced: "Operation", shift: Shift) -> str | None:
    """Why ``replaced`` must not apply as a replacement, given a renumbering of its provision."""
    address = replaced.address
    if replaced.kind == "replace_ledd" and shift.unit == "ledd":
        moved = _moves(shift, address.ledd, address.ledd_end)
        return SHIFTED.format(unit="ledd") if moved else None
    if replaced.kind == "replace_punktum" and shift.unit == "punktum":
        moved = _moves(shift, address.punktum, address.punktum_end)  # no start: ``siste punktum``
        return SHIFTED.format(unit="punktum") if moved else None
    if replaced.kind == "replace_ledd":
        return UNPROVEN if _moves(shift, None, None) else None  # the punktum shift names no ledd
    return UNPROVEN if _moves(shift, address.ledd, None) else None  # moves the sentence's ledd


def _candidates(operations: Sequence["Operation"], index: int, shift: Shift) -> list[int]:
    """Earlier replacements in the renumbering's act and block that it may concern."""
    current = operations[index]
    here = (current.act, current.part)
    block = [k for k in range(index) if (operations[k].act, operations[k].part) == here]
    replaces = [k for k in block if operations[k].kind in _REPLACES]
    if shift.section is not None:
        return [k for k in replaces if operations[k].address.section == shift.section]
    provision = operations[block[-1]].address.section if block else None
    same = [k for k in replaces if provision and operations[k].address.section == provision]
    return sorted({*same, *replaces[-1:]})  # unnamed: the nearest replacement is not ruled out


def refuse_shifted(
    operations: tuple["Operation", ...], shift_of: Callable[[str], Shift | None]
) -> tuple["Operation", ...]:
    """Every replacement a later unexplained renumbering may contradict, marked ``refused``.

    The refusal reads ``nye`` as ``nytt``; the absorption grammar does not, so a ``nye``
    renumbering is never newly absorbed and no problem it raises today is removed.
    """
    result = list(operations)
    for index, op in enumerate(operations):
        unexplained = op.kind == "renumber" and not op.absorbed_by
        shift = shift_of(_NYE.sub("nytt ", op.instruction)) if unexplained else None
        if shift is None:
            continue
        for k in _candidates(result, index, shift):
            reason = refusal(result[k], shift)
            if reason is not None and result[k].refused is None:
                result[k] = result[k].model_copy(update={"refused": reason})
    return tuple(result)
