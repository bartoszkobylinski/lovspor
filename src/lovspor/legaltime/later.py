"""ADR-0020 7b: an unresolved commencement proven to come later than D does not block D.

A partial decision may date a law's part in two scopes, ``del I med unntak av nytt kapittel 9 A``
on one day and ``nytt kapittel 9 A`` on another (FOR-2025-12-19-2711). An inserted section whose
chapter is not read cannot be placed against them (``UNPLACED``): its day is one of the days
stated, the engine does not know which, and it stays unresolved. It is proven, though, that the
operation cannot take effect before the earliest day any instrument states for the law.

That floor is set only when every instrument dating the law is read whole: the law's own clause,
and each decision citing it, every one readable, none conditional, none dating anything before
its own publication. Otherwise there is no floor and the refusal stands. Only the placement
refusal gets one: any other unresolved reason leaves the day open in ways no list of stated days
bounds. The replay reads ``not_before`` and nothing else changes in the timing.
"""

from datetime import date

from lovspor.legaltime.commencement import DecisionsLike, Timing, _citing, clause_timings
from lovspor.legaltime.document import Document
from lovspor.legaltime.instructions import Operation
from lovspor.legaltime.scopes import UNPLACED

Reading = tuple[tuple[str, ...], tuple[Operation, ...]]  # the law's clauses and operations


def _clause_days(law: Document, reading: Reading) -> set[date] | None:
    """The days the law's own clause states for any operation; None when one is unread."""
    days: set[date] = set()
    for timing in clause_timings(law, *reading).values():
        if timing.status == "unresolved":
            return None
        if timing.effective is not None:
            days.add(timing.effective)
    return days


def _decision_days(law: Document, decisions: DecisionsLike) -> set[date] | None:
    """Every day each decision citing the law states; None when one is not read whole."""
    days: set[date] = set()
    for read in _citing(law, decisions):
        if read.unreadable is not None or read.conditional:
            return None
        stated = {s.when for s in read.scopes} if read.scopes is not None else {read.full_date}
        published = read.document.header.published_at
        if None in stated or published is None or min(d for d in stated if d) < published.date():
            return None  # an undated or retroactive statement: the floor is not proven
        days |= {d for d in stated if d is not None}
    return days


def floor(law: Document, reading: Reading, decisions: DecisionsLike) -> date | None:
    """The earliest day any instrument states for the law, when every one is read whole."""
    own, decided = _clause_days(law, reading), _decision_days(law, decisions)
    if own is None or decided is None or not own | decided:
        return None
    return min(own | decided)


def floored(
    law: Document, reading: Reading, decisions: DecisionsLike, timings: dict[str, Timing]
) -> dict[str, Timing]:
    """``timings`` with ``not_before`` on every operation the placement refusal left open."""
    open_ids = [op_id for op_id, timing in timings.items() if timing.reason == UNPLACED]
    earliest = floor(law, reading, decisions) if open_ids else None
    if earliest is None:
        return timings
    update = {"not_before": earliest}
    return {**timings, **{op_id: timings[op_id].model_copy(update=update) for op_id in open_ids}}
