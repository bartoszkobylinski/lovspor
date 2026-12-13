"""Renumbering sentences read against the operation just before them.

A sentence such as ``Nåværende annet ledd blir tredje ledd`` states the effect of the operation
before it (an insertion or a repeal that shifts the numbers) or turns that operation into an
insertion (``§ N annet ledd skal lyde`` followed by it). A renumbering the operation before it
implies is *absorbed*: it carries that operation's id and moves no text of its own. Anything
else is left as read, and the replay refuses it. A punktum replacement whose punktum the
renumbering moves (a pair whose old or new number is at or before it) is an insertion when the
text proves it, and refused otherwise (#1098); the replay applies the insertion only when the
ledd has exactly the punktum the renumbering names. The whole run of renumbering and
unsupported sentences after a punktum replacement counts: a parsed one is read as above, and
one the grammar cannot read refuses it whenever it moves something and speaks of punktum,
unless it opens with one other section and holds no other number (#1279). An unread
sentence never proves an insertion and is never read further.

The grammar of the sentence itself (``Shift``, ``_shift``) stays in ``instructions``, which
passes it in, as for ``moved``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Protocol

from lovspor.legaltime.text import section_key

if TYPE_CHECKING:
    from lovspor.legaltime.instructions import Address, Operation, Shift

REFUSED = "a later renumbering moves the replaced punktum: not provably an insertion"  # #1098
REFUSED_LEDD = "a later renumbering moves the replaced ledd: not provably an insertion"  # #1264
REFUSED_UNREAD = (  # #1279
    "a renumbering the replay cannot read follows: the replaced punktum may move"
)
_PUNKTUM = re.compile(r"\bpunktum", re.I)  # ``punktum``, ``punktumet``, ``punktumene``
_MOVE = re.compile(  # a sentence that moves something; not "blir oppheva/endret/stående"
    r"\b(?:blir|vert|flyttes|flyttast|nummereres|skal\s+bli)\b"
    r"(?!\s+(?:oppheva|opphevet|opphevd|endret|endra|stående|ståande)\b)",
    re.I,
)
_NOW = r"(?:nåværende|noverande|gjeldende|någjeldende|tidligere|tidlegare)"
_HEAD = re.compile(rf"^\s*(?:{_NOW}\s+)?§", re.I)  # the sentence opens with a section


class _Holder(Protocol):
    """A provision being replayed: all ``show_refusal`` needs of it."""

    problems: list[str]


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
        result[index - 1] = previous = _read_before(previous, current, stated)
        result[index] = _absorb(current, previous, stated)
    return tuple(_refused_by_the_run(result, shift))


def _refused_by_the_run(
    operations: list[Operation], shift: Callable[[str], Shift | None]
) -> list[Operation]:
    """#1279: a punktum replacement, or an insertion a renumbering proved, is refused when
    the rest of the run of renumbering (or unsupported) sentences after it, in its act, may
    move the punktum it writes."""
    for index, op in enumerate(operations):
        read = op.kind == "replace_punktum" or op.renumbered is not None  # or proven insertion
        if read and op.refusal is None:
            reason = _run_reason(op, operations[index + 1 :], shift)
            operations[index] = op.model_copy(update={"refusal": reason}) if reason else op
    return operations


def _run_reason(
    replaced: Operation, later: list[Operation], shift: Callable[[str], Shift | None]
) -> str | None:
    """Why the sentences right after ``replaced`` may move its punktum, if they may."""
    for current in later:
        if current.act != replaced.act or current.kind not in ("renumber", "unsupported"):
            return None
        if current.absorbed_by == replaced.id:
            continue  # the renumbering that proved the insertion
        stated = shift(current.instruction)
        if stated is not None and _moves_replaced(replaced, stated):
            return REFUSED
        if stated is None and _unread_may_move(replaced.address, current.instruction):
            return REFUSED_UNREAD
    return None


def _unread_may_move(address: Address, sentence: str) -> bool:
    """An unread sentence that moves something and speaks of punktum may move any punktum,
    unless it opens with one other section and holds no other number: reading it further
    would be a guess."""
    if _PUNKTUM.search(sentence) is None or _MOVE.search(sentence) is None:
        return False
    if _HEAD.match(sentence) is None or sentence.count("§") != 1:
        return True
    head = section_key(sentence)  # the text grammar: ``§ 9 A-1`` is ``§9A-1``
    digits = re.findall(r"\d+", sentence)  # any other number may name this section too
    if head is None or head == address.section:
        return True
    return digits != re.findall(r"\d+", head)


def _read_before(previous: Operation, current: Operation, shift: Shift) -> Operation:
    """The operation before a renumbering, as the renumbering shows it to be."""
    if previous.kind == "replace_punktum" and _moves_replaced(previous, shift):
        return _punktum_insertion(previous, current, shift)
    inserted = _as_insertion(previous, shift)
    if inserted is None and previous.kind == "replace_ledd" and _moves_ledd(previous, shift):
        return previous.model_copy(update={"refusal": REFUSED_LEDD})  # #1264
    return inserted or previous


def _moves_ledd(previous: Operation, shift: Shift) -> bool:
    """#1264: a ledd renumbering of the section moves a ledd the replacement rewrites, or
    one before it (which shifts it)."""
    address = previous.address
    if shift.unit != "ledd" or shift.section not in (None, address.section):
        return False
    if address.ledd is None:
        return True
    end = address.ledd_end or address.ledd
    return any(min(old, new) <= end for old, new in shift.pairs)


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
    return any(min(old, new) <= end for old, new in shift.pairs)  # review F3, B4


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
    that sentence states a new ledd, not a replacement of the one it numbers. Only one ledd:
    a replaced range is never read as an insertion (#1301); it falls to #1264's refusal.
    """
    same_section = shift.section is None or shift.section == previous.address.section
    first = shift.pairs[0][0]
    single = previous.address.ledd_end in (None, previous.address.ledd)  # #1301: never a range
    fits = previous.kind == "replace_ledd" and single and previous.address.ledd == first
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


def show_refusal(op: Operation, targets: Sequence[_Holder], act_problems: list[str]) -> None:
    """#1268: an unresolved operation that is refused says why, on its provision (D7).

    The dated path records the refusal when it declines to apply the operation; an unresolved
    one never reaches that path, so its refusal is recorded here. A pending one is only
    postponed: its refusal stays in the operation record, with no legal effect of its own.
    """
    if op.refusal is None:
        return
    for target in targets:
        target.problems.append(f"{op.id}: {op.refusal}")
    if not targets:
        act_problems.append(f"{op.id}: {op.refusal}")
