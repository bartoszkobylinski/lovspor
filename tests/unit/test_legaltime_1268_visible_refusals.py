"""#1268: a refused operation's reason is always in the audit; its legal effect follows timing.

``Operation.refusal`` (#1098, #1279, #1264) used to be read only on the dated apply path, so a
refused replacement with pending or unresolved timing never said why its text could not be
read (pinned: lov/2017-06-21-97 I:38.0, lov/2025-06-20-106 13:26.0). Owner decision
2026-12-12 separates DIAGNOSTICS from LEGAL EFFECT:

- every operation record carries ``refusal`` whatever the timing (the audit trail);
- pending: the operation is only postponed, so the refusal adds no provision or act-level
  problem and changes no verdict by itself;
- unresolved: the operation may be in effect at D (ADR-0020 D7), so the refusal is a problem
  on the provision it names, or act-level when that provision is not in the state;
- dated: the refusal is recorded exactly once, by the apply path, with no text change.
"""

from datetime import date

from lovspor.legaltime import replay, run
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.instructions import Address, Operation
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
ABSENT = "§ 9 første ledd første og annet punktum skal lyde:"  # refused, § 9 not in the state
PENDING = Timing(status="pending", reason="commencement delegated to the King")
UNRESOLVED = Timing(status="unresolved", reason="commencement sentence outside the grammar")
DATED = Timing(status="dated", effective=date(2022, 1, 1))


def _refused_pair(replace: str = RANGE) -> tuple[Operation, ...]:
    ops = _ops(_bvl(replace=replace))
    assert ops[0].refusal == REFUSED
    return ops


def _state(timing: Timing, replace: str = RANGE) -> ReplayState:
    events = [
        Event(sequence=i, law=LAW, member="m", operation=op, timing=timing, published_at=None)
        for i, op in enumerate(_refused_pair(replace))
    ]
    return replay.replay(_baseline(), ENACTED, events, date(2023, 1, 1))


def _section_one(state: ReplayState) -> ProvisionState:
    return next(p for p in state.provisions if p.key == "§1")


def _mentions(problems: tuple[str, ...], op: Operation) -> list[str]:
    return [p for p in problems if p == f"{op.id}: {REFUSED}"]


# pending: diagnostics only ------------------------------------------------------------------


def test_a_pending_refusal_adds_no_provision_or_act_level_problem() -> None:
    state = _state(PENDING)
    replaced = _refused_pair()[0]
    assert _mentions(_section_one(state).problems, replaced) == []
    assert _mentions(state.act_level_problems, replaced) == []
    assert replaced.id in state.pending and replaced.id not in state.applied
    assert _section_one(state).ledd[0].text == f"{FIRST} {SECOND} {THIRD}"


def test_a_pending_refusal_of_an_absent_section_adds_no_act_level_problem() -> None:
    state = _state(PENDING, ABSENT)
    replaced = _refused_pair(ABSENT)[0]
    assert _mentions(state.act_level_problems, replaced) == []


def test_a_pending_refusal_leaves_the_status_a_pending_operation_would_have() -> None:
    """The refusal alone changes no verdict: same status as an unrefused pending op."""
    plain = _ops(_bvl(replace=RANGE))[0].model_copy(update={"refusal": None})
    event = Event(
        sequence=0, law=LAW, member="m", operation=plain, timing=PENDING, published_at=None
    )
    unrefused = replay.replay(_baseline(), ENACTED, [event], date(2023, 1, 1))
    refused = _state(PENDING)
    assert _section_one(refused).status == _section_one(unrefused).status
    assert refused.act_level_problems == unrefused.act_level_problems


# unresolved: D7 ----------------------------------------------------------------------------


def test_an_unresolved_refusal_is_on_the_provision_beside_the_timing() -> None:
    state = _state(UNRESOLVED)
    replaced = _refused_pair()[0]
    problems = _section_one(state).problems
    assert len(_mentions(problems, replaced)) == 1
    assert f"{replaced.id}: commencement {UNRESOLVED.reason}" in problems
    assert _mentions(state.act_level_problems, replaced) == []
    assert _section_one(state).ledd[0].text == f"{FIRST} {SECOND} {THIRD}"


def test_an_unresolved_refusal_of_an_absent_section_is_act_level() -> None:
    state = _state(UNRESOLVED, ABSENT)
    replaced = _refused_pair(ABSENT)[0]
    assert len(_mentions(state.act_level_problems, replaced)) == 1


def test_an_unresolved_refusal_without_a_named_target_is_act_level() -> None:
    op = _refused_pair()[0].model_copy(update={"address": Address()})
    event = Event(
        sequence=0, law=LAW, member="m", operation=op, timing=UNRESOLVED, published_at=None
    )
    state = replay.replay(_baseline(), ENACTED, [event], date(2023, 1, 1))

    assert _mentions(state.act_level_problems, op) == [f"{op.id}: {REFUSED}"]
    assert f"{op.id}: target unknown, commencement {UNRESOLVED.reason}" in state.act_level_problems
    assert all(not _mentions(provision.problems, op) for provision in state.provisions)


def test_an_unresolved_refusal_is_recorded_on_each_present_target() -> None:
    op = _refused_pair()[0].model_copy(update={"destination": "§2"})
    event = Event(
        sequence=0, law=LAW, member="m", operation=op, timing=UNRESOLVED, published_at=None
    )
    state = replay.replay(_baseline(), ENACTED, [event], date(2023, 1, 1))

    for provision in state.provisions:
        expected = [f"{op.id}: {REFUSED}"] if provision.key in {"§1", "§2"} else []
        assert _mentions(provision.problems, op) == expected
    assert _mentions(state.act_level_problems, op) == []


# dated: exactly once, no text change ---------------------------------------------------------


def test_a_dated_refusal_is_recorded_once_and_changes_no_text() -> None:
    state = _state(DATED)
    replaced = _refused_pair()[0]
    assert len(_mentions(_section_one(state).problems, replaced)) == 1
    assert _mentions(state.act_level_problems, replaced) == []
    assert _section_one(state).ledd[0].text == f"{FIRST} {SECOND} {THIRD}"


def test_a_dated_refusal_of_an_absent_section_is_act_level_once() -> None:
    state = _state(DATED, ABSENT)
    replaced = _refused_pair(ABSENT)[0]
    assert len(_mentions(state.act_level_problems, replaced)) == 1


def test_an_operation_without_a_refusal_gets_no_refusal_problem() -> None:
    ops = _ops(_bvl())  # the § 14-22 shape: an insertion, nothing refused
    events = [
        Event(sequence=i, law=LAW, member="m", operation=op, timing=UNRESOLVED, published_at=None)
        for i, op in enumerate(ops)
    ]
    state = replay.replay(_baseline(), ENACTED, events, date(2023, 1, 1))
    commencement = {f"{op.id}: commencement {UNRESOLVED.reason}" for op in ops}
    assert set(_section_one(state).problems) <= commencement  # nothing else, no "None"


def test_the_renumbering_of_a_refused_pair_is_not_absorbed() -> None:
    ops = _refused_pair()
    assert ops[1].kind == "renumber" and ops[1].absorbed_by is None
    state = _state(DATED)
    assert (ops[1].id, "renumbering not implied by the operation before it") in state.unresolved


# the audit trail, whatever the timing ------------------------------------------------------


def test_the_operation_record_carries_the_refusal() -> None:
    replaced, renumber = _refused_pair()
    assert run._operation_record(replaced)["refusal"] == REFUSED
    assert run._operation_record(renumber)["refusal"] is None


def test_a_future_refusal_stays_in_the_event_record_without_affecting_the_state() -> None:
    replaced = _refused_pair()[0]
    timing = Timing(status="dated", effective=date(2024, 1, 1))
    event = Event(
        sequence=0, law=LAW, member="m", operation=replaced, timing=timing, published_at=None
    )
    state = replay.replay(_baseline(), ENACTED, [event], date(2023, 1, 1))

    assert run._event_record(event)["operation"]["refusal"] == REFUSED
    assert replaced.id in state.future and replaced.id not in state.applied
    assert _mentions(_section_one(state).problems, replaced) == []
    assert _mentions(state.act_level_problems, replaced) == []
    assert _section_one(state).ledd[0].text == f"{FIRST} {SECOND} {THIRD}"


def test_the_replay_version_moves() -> None:
    assert run.REPLAY_VERSION == "legaltime-replay-43"
