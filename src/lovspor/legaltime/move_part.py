"""The section a ``data-move-part`` address supplies to a renumbering whose prose names none.

``Nåværende fjerde ledd blir nytt femte ledd.`` names no section, so it reaches the replay
with no target. Lovdata's markup around such a sentence carries a structured address,
``data-move-part="lov/2021-06-18-97/§10-17/ledd/4;;lov/2021-06-18-97/§10-17/ledd/5"``. That
address supplies the missing section, and nothing else, only when every condition holds:

- exactly one ``<from>;;<to>`` pair, both ends on the same act, section and unit;
- the unit and both ordinals equal what the prose says (``ledd`` is ``ledd``, ``punktum``
  is ``setning``), and the prose renumbers one unit;
- the address's act equals the act the operation already has. That act was bound by the
  existing header-proof path (canonical intro, ``attribution.identified``, #872), so the
  address adds no attribution of its own; an address naming any other act supplies nothing.

Anything else fails closed: the operation keeps exactly what the prose gave it. An address
never attributes an operation, never overrides a section, and is read for no other kind.
Where absorption (``instructions._absorb``) would place the operation in another section,
neither wins: ``instructions._conflicts`` leaves it without a section.
"""

import re
from typing import TYPE_CHECKING

from lovspor.legaltime.document import Frozen
from lovspor.legaltime.text import section_key

if TYPE_CHECKING:
    from lovspor.legaltime.instructions import Operation, Shift

_END = re.compile(r"^(?P<act>lov/[^/]+)/(?P<section>§[^/]+)/(?P<unit>ledd|setning)/(?P<n>\d+)$")
_UNIT = {"ledd": "ledd", "punktum": "setning"}  # the prose's unit, as the address spells it


class _End(Frozen):
    act: str
    section: str
    unit: str
    number: int


def _end(text: str) -> _End | None:
    match = _END.match(text)
    if match is None or section_key(match.group("section")) != match.group("section"):
        return None  # a section outside the ``data-name`` key form is not read
    return _End(
        act=match.group("act"), section=match.group("section"), unit=match.group("unit"),
        number=int(match.group("n")),
    )  # fmt: skip


def _pair(move_part: tuple[str, ...]) -> tuple[_End, _End] | None:
    """The one ``<from>;;<to>`` pair, both ends on one act, section and unit; else None."""
    if len(move_part) != 1:
        return None
    texts = move_part[0].split(";;")
    old, new = (_end(texts[0]), _end(texts[-1])) if len(texts) == 2 else (None, None)  # noqa: PLR2004
    if old is None or new is None:
        return None
    same = (old.act, old.section, old.unit) == (new.act, new.section, new.unit)
    return (old, new) if same else None


def _section(shift: "Shift", move_part: tuple[str, ...], act: str) -> str | None:
    pair = _pair(move_part)
    if pair is None or len(shift.pairs) != 1:
        return None
    old, new = pair
    if old.unit != _UNIT[shift.unit] or (old.number, new.number) != shift.pairs[0]:
        return None
    return old.section if old.act == act else None


def supplied(op: "Operation", shift: "Shift | None", move_part: tuple[str, ...]) -> "Operation":
    """``op`` with its section from ``move_part`` when every condition holds, else ``op``.

    ``shift`` is the renumbering the prose states, read by ``instructions._shift``.
    """
    if op.kind != "renumber" or op.address.section is not None or op.act is None:
        return op
    if shift is None or shift.section is not None or not move_part:
        return op
    section = _section(shift, move_part, op.act)
    if section is None:
        return op
    return op.model_copy(update={"address": op.address.model_copy(update={"section": section})})
