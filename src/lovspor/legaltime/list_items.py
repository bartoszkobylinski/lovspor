"""#1213 F-a: the run of a term-substitution list's items, and the items the reader refused.

An item naming sections and no act, in a list inside one act's amendment block, is refused
as an ``unsupported`` operation (``instructions._Reader._unread_item``). This module keeps the
state that decides when a node is still such an item, and keeps the refused items out of
the passes that read operations by their neighbours.

A list runs while each item follows the one before inside the intro's change article; once
broken it never resumes. A list some item of which names an act is a list of acts (#1213
F-b, read as before): the items refused before that item are withdrawn.
"""

from typing import TYPE_CHECKING

from lovspor.legaltime.errors import LegalTimeReadingError

if TYPE_CHECKING:
    from lovspor.legaltime.instructions import Operation

_Run = tuple[int, bool, str | None]  # next item's index, an item named an act, change article


class Items:
    """The open list's run, the ids it refused, and every id refused in the document."""

    def __init__(self) -> None:
        self.run: _Run | None = None
        self.open_list: set[str] = set()
        self.refused: set[str] = set()

    def open(self, first: int, change: str | None) -> None:
        self.run, self.open_list = (first, False, change), set()

    def step(self, index: int, change: str | None, act: str | None) -> set[str]:
        """Advance over the item at ``index``; the ids to withdraw if it names the first act."""
        run = self.run
        if run is None or run[0] != index or run[2] != change:
            self.run = None
            return set()
        self.run = (index + 1, act is not None or run[1], change)
        if act is None:  # after the first act no item is refused, so nothing is open
            return set()
        withdrawn, self.open_list = self.open_list, set()
        self.refused -= withdrawn
        return withdrawn

    def readable(self) -> bool:
        """The item just stepped over still belongs to a list that names no act."""
        return self.run is not None and not self.run[1]

    def refuse(self, op_id: str) -> None:
        self.open_list.add(op_id)
        self.refused.add(op_id)


def restored(
    stated: tuple["Operation", ...], read: tuple["Operation", ...], refused: set[str]
) -> tuple["Operation", ...]:
    """The refused items back in document order among the operations the passes read.

    The renumbering passes and the move addresses never see them, so no item breaks the
    adjacency or the run a punktum replacement is read by (#1098, #1279, #1197). The passes
    must hand back the ids they were given, in order (#1335): anything else would shift every
    operation after it, so it refuses the member instead.
    """
    given = _given(stated, refused)
    returned = [op.id for op in read]
    if returned != given:
        raise LegalTimeReadingError(
            f"the renumbering passes returned {len(returned)} operations for {len(given)}, "
            f"first difference at {_first_difference(given, returned)}"
        )
    rest = iter(read)
    return tuple(op if op.id in refused else next(rest) for op in stated)


def _given(stated: tuple["Operation", ...], refused: set[str]) -> list[str]:
    """The ids handed to the passes; the reading holds each id once and every refused one."""
    ids = [op.id for op in stated]
    if len(set(ids)) != len(ids):
        twice = sorted({i for i in ids if ids.count(i) > 1})
        raise LegalTimeReadingError(f"operation ids read twice: {twice[:3]}")
    if missing := sorted(refused - set(ids)):
        raise LegalTimeReadingError(f"refused list items not in the reading: {missing[:3]}")
    return [i for i in ids if i not in refused]


def _first_difference(given: list[str], returned: list[str]) -> str:
    for index, (expected, got) in enumerate(zip(given, returned, strict=False)):
        if expected != got:
            return f"position {index}: {expected} expected, {got} returned"
    return f"position {min(len(given), len(returned))}: one side ends"
