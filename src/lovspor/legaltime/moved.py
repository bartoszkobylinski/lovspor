"""#1197 E2: a renumbering the reader cannot absorb takes its section from the move part.

A change article may carry ``data-move-part="<act>/<§>/<unit>/<old>;;<act>/<§>/<unit>/<new>"``.
A renumbering sentence the instruction before it does not imply keeps an empty address, so
ADR-0020 D7 counted it against the whole act. The renumbering takes a section only when two
sources agree: the move part states exactly the sentence's pairs, all in one section of the
operation's act, and the instruction just before it, in the same part and act, names that
section in its text. Markup alone is not proof (it is wrong in lov/2025-04-25-13 III). The
renumbering is still never applied (the replay refuses one no instruction implies), so the
problem becomes the section's. Anything less leaves the address empty, as before.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lovspor.legaltime.document import Document
    from lovspor.legaltime.instructions import Operation, Shift

_SIDE = re.compile(
    r"^(?P<act>lov/[^/]+)/(?P<sec>§[^/]+)(?P<path>(?:/[a-z]+/\d+)*?)/(?P<unit>ledd|setning)/(?P<n>\d+)$"
)
_SIDES = 2  # an entry is the old place, ";;", the new place
_UNITS = {"ledd": "ledd", "punktum": "setning"}  # the sentence's unit, as the move part spells it


def addressed(
    document: Document, operations: tuple[Operation, ...], shift: Callable[[str], Shift | None]
) -> tuple[Operation, ...]:
    """Every operation as given; a renumbering its move part and its text prove gets a section."""
    before = (None, *operations)[: len(operations)]
    return tuple(
        _addressed(document, op, prior, shift) for op, prior in zip(operations, before, strict=True)
    )


def _addressed(
    document: Document, op: Operation, prior: Operation | None, shift: Callable[[str], Shift | None]
) -> Operation:
    if op.kind != "renumber" or op.absorbed_by or op.address.section or op.act is None:
        return op
    stated = shift(op.instruction)
    section = _section(_move_part(document, op.id), op.act, stated) if stated else None
    if section is None or not _agrees(prior, op, section):
        return op
    return op.model_copy(update={"address": op.address.model_copy(update={"section": section})})


def _agrees(prior: Operation | None, op: Operation, section: str) -> bool:
    """The instruction just before, in the same part and act, names the same section in its text.

    The move part is Lovdata's markup and is sometimes wrong (lov/2025-04-25-13 III names
    § 3-1 where the text rewrites § 3-3), so it proves a section only when the text agrees.
    """
    if prior is None or prior.part != op.part or prior.act != op.act:
        return False
    return prior.address.section == section


def _move_part(document: Document, op_id: str) -> tuple[str, ...]:
    """The move part of the node an operation was read from (``<law>#<n>:<part>:<node>.<k>``)."""
    tag, rest = op_id.split("#", 1)[1].rsplit(":", 1)
    part, node = int(tag.split(":", 1)[0]), int(rest.split(".", 1)[0].split("-", 1)[0])
    return document.parts[part].nodes[node].move_part


def _section(entries: tuple[str, ...], act: str, stated: Shift) -> str | None:
    """The one section of ``act`` whose moves are exactly the sentence's pairs; None otherwise."""
    moves = [_move(entry, act, stated.unit) for entry in entries]
    found = [move for move in moves if move is not None]
    if not found or len(found) != len(moves) or [m[1:] for m in found] != list(stated.pairs):
        return None
    sections = {move[0] for move in found}
    return sections.pop() if len(sections) == 1 else None


def _move(entry: str, act: str, unit: str) -> tuple[str, int, int] | None:
    """``old;;new`` of one unit in one place of ``act``: (section, old, new); None otherwise."""
    sides = [_SIDE.match(side) for side in entry.split(";;")]
    if len(sides) != _SIDES:
        return None
    old, new = sides
    if old is None or new is None:
        return None
    same = ("act", "sec", "path", "unit")
    if any(old.group(key) != new.group(key) for key in same) or old.group("act") != act:
        return None
    if old.group("unit") != _UNITS.get(unit):
        return None
    return old.group("sec"), int(old.group("n")), int(new.group("n"))
