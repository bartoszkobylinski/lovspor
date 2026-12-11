"""#1268: a refused punktum replacement says why on its provision, whatever its timing.

``Operation.refusal`` (#1098, #1279) used to be read only for dated operations. A refused
replacement whose timing was pending or unresolved showed only its timing reason, or nothing,
so the provision never said that its text could not be read (pinned: lov/2017-06-21-97 I:38.0,
lov/2025-06-20-106 13:26.0). It was never applied either way; this makes the reason visible.
The operation record carries the refusal too, so a report reader can see it.
"""

from datetime import date

from lovspor.legaltime import replay, run
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.instructions import Operation
from lovspor.legaltime.replay import Event, ProvisionState, ReplayState
from tests.unit.test_legaltime_1098_punktum_insertion import (
    ENACTED,
    FIRST,
    LAW,
    REFUSED,
    SECOND,
    THIRD,
    _baseline,
    _bvl,
    _ops,
)  # fmt: skip

RANGE = "§ 1 første ledd første og annet punktum skal lyde:"  # refused: two punktum rewritten
PENDING = Timing(status="pending", reason="commencement delegated to the King")
UNRESOLVED = Timing(status="unresolved", reason="commencement sentence outside the grammar")


def _refused_pair() -> tuple[Operation, ...]:
    ops = _ops(_bvl(replace=RANGE))
    assert ops[0].refusal == REFUSED
    return ops


def _state(timing: Timing) -> ReplayState:
    events = [
        Event(sequence=i, law=LAW, member="m", operation=op, timing=timing, published_at=None)
        for i, op in enumerate(_refused_pair())
    ]
    return replay.replay(_baseline(), ENACTED, events, date(2023, 1, 1))


def _section_one(state: ReplayState) -> ProvisionState:
    return next(p for p in state.provisions if p.key == "§1")


def test_a_refusal_with_pending_timing_is_on_the_provision() -> None:
    state = _state(PENDING)
    replaced = _refused_pair()[0]
    assert f"{replaced.id}: {REFUSED}" in _section_one(state).problems
    assert _section_one(state).ledd[0].text == f"{FIRST} {SECOND} {THIRD}"
    assert replaced.id in state.pending and replaced.id not in state.applied


def test_a_refusal_with_unresolved_timing_is_on_the_provision_beside_the_timing() -> None:
    state = _state(UNRESOLVED)
    replaced = _refused_pair()[0]
    problems = _section_one(state).problems
    assert f"{replaced.id}: {REFUSED}" in problems
    assert f"{replaced.id}: commencement {UNRESOLVED.reason}" in problems
    assert _section_one(state).ledd[0].text == f"{FIRST} {SECOND} {THIRD}"


def test_the_renumbering_of_a_refused_pair_is_not_absorbed() -> None:
    ops = _refused_pair()
    assert ops[1].kind == "renumber" and ops[1].absorbed_by is None
    dated = Timing(status="dated", effective=date(2022, 1, 1))
    events = [
        Event(sequence=i, law=LAW, member="m", operation=op, timing=dated, published_at=None)
        for i, op in enumerate(ops)
    ]
    state = replay.replay(_baseline(), ENACTED, events, date(2023, 1, 1))
    assert (ops[1].id, "renumbering not implied by the operation before it") in state.unresolved


def test_a_dated_refusal_is_recorded_once() -> None:
    dated = Timing(status="dated", effective=date(2022, 1, 1))
    state = _state(dated)
    replaced = _refused_pair()[0]
    assert _section_one(state).problems.count(f"{replaced.id}: {REFUSED}") == 1


def test_the_operation_record_carries_the_refusal() -> None:
    replaced, renumber = _refused_pair()
    assert run._operation_record(replaced)["refusal"] == REFUSED
    assert run._operation_record(renumber)["refusal"] is None


def test_a_refusal_whose_section_is_not_in_the_state_is_an_act_level_problem() -> None:
    replace = "§ 9 første ledd første og annet punktum skal lyde:"
    ops = _ops(_bvl(replace=replace))
    assert ops[0].refusal == REFUSED
    events = [
        Event(sequence=i, law=LAW, member="m", operation=op, timing=PENDING, published_at=None)
        for i, op in enumerate(ops)
    ]
    state = replay.replay(_baseline(), ENACTED, events, date(2023, 1, 1))
    assert f"{ops[0].id}: {REFUSED}" in state.act_level_problems


def test_a_refusal_on_its_provision_is_not_also_act_level() -> None:
    state = _state(PENDING)
    assert not any(REFUSED in problem for problem in state.act_level_problems)


def test_an_operation_without_a_refusal_gets_no_refusal_problem() -> None:
    ops = _ops(_bvl())  # the § 14-22 shape: an insertion, nothing refused
    events = [
        Event(sequence=i, law=LAW, member="m", operation=op, timing=PENDING, published_at=None)
        for i, op in enumerate(ops)
    ]
    state = replay.replay(_baseline(), ENACTED, events, date(2023, 1, 1))
    assert _section_one(state).problems == ()
    assert state.act_level_problems == ()
