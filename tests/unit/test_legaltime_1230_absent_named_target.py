"""#1230 N1: an unresolved operation naming a provision the state does not hold is never lost.

ADR-0020 D7: an operation that may be in effect at D and cannot be pinned to a provision of the
state is an act-level problem. The dated path already does this: the handler fails on the
absent target and, with no target to carry the problem, ``_apply`` files it at act level. The
unresolved path filed an act-level problem only for an operation that names no target (#858);
one that names a provision the state does not hold was recorded in ``unresolved`` and nowhere
else, so no section and no blanket saw it. A wrong section taken from markup (#1197 E2) would
have been lost the same way.
"""

from datetime import date, datetime

import pytest

from lovspor.legaltime import replay, run
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.instructions import Address, Operation
from lovspor.legaltime.replay import Event, ReplayState
from tests.unit.test_legaltime_phase4_blanket import _load, _proven

ACT = "lov/2019-06-14-99"  # the blanket fixtures' act: §1, §2, §3, §4
ENACTED = Timing(status="dated", effective=date(2021, 1, 1))
AT = date(2023, 1, 1)
REASON = "commencement sentence outside the grammar"
UNRESOLVED = Timing(status="unresolved", reason=REASON)
DATED = Timing(status="dated", effective=date(2022, 1, 1))


def _event(kind: str, address: Address, timing: Timing) -> Event:
    op = Operation(
        id="x#I:0.0", kind=kind, act=ACT, address=address, instruction="i", part="I",  # type: ignore[arg-type]
    )  # fmt: skip
    return Event(
        sequence=0, law="lov/2022-01-01-1", member="lti/2022/nl-20220101-001.xml", operation=op,
        timing=timing, published_at=datetime(2022, 1, 1, 12, 0),
    )  # fmt: skip


def _state(event: Event, at: date = AT) -> ReplayState:
    return replay.replay(_load("enacting.xml"), ENACTED, [event], at)


ABSENT = [
    ("replace_section", Address(section="§99")),
    ("replace_ledd", Address(section="§99", ledd=1)),
    ("repeal_section", Address(section="§99")),
    ("renumber", Address(section="§99")),
    ("replace_punktum", Address(section="§99", ledd=1, punktum=1)),
]


@pytest.mark.parametrize(("kind", "address"), ABSENT)
def test_an_unresolved_op_on_an_absent_named_target_is_an_act_level_problem(
    kind: str, address: Address
) -> None:
    state = _state(_event(kind, address, UNRESOLVED))
    assert state.act_level_problems == (
        f"x#I:0.0: target §99 not in the state, commencement {REASON}",
    )
    assert state.unresolved == (("x#I:0.0", REASON),)
    assert _proven(state) == set()


@pytest.mark.parametrize(("kind", "address"), ABSENT)
def test_the_dated_path_already_files_it_at_act_level(kind: str, address: Address) -> None:
    state = _state(_event(kind, address, DATED))
    assert len(state.act_level_problems) == 1
    assert state.act_level_problems[0].startswith("x#I:0.0: ")
    assert _proven(state) == set()


def test_before_its_known_from_too() -> None:
    """#1198: known_from dates the evidence, not the effect, so it bounds nothing."""
    timing = UNRESOLVED.model_copy(update={"known_from": date(2024, 1, 1)})
    event = _event("replace_section", Address(section="§99"), timing)
    assert len(_state(event).act_level_problems) == 1
    assert len(_state(event, at=date(2024, 1, 1)).act_level_problems) == 1


@pytest.mark.parametrize(
    ("timing", "bucket"),
    [
        (Timing(status="pending", known_from=date(2022, 1, 1)), "pending"),
        (Timing(status="dated", effective=date(2024, 1, 1)), "future"),
    ],
)
def test_absent_target_not_yet_in_effect_does_not_blanket_the_act(
    timing: Timing, bucket: str
) -> None:
    state = _state(_event("replace_section", Address(section="§99"), timing))
    assert state.act_level_problems == ()
    assert getattr(state, bucket) == ("x#I:0.0",)
    assert state.unresolved == ()
    assert _proven(state)


def test_a_present_target_keeps_the_problem_on_its_provision() -> None:
    state = _state(_event("replace_section", Address(section="§3"), UNRESOLVED))
    assert state.act_level_problems == ()
    (target,) = [p for p in state.provisions if p.key == "§3"]
    assert target.problems == (f"x#I:0.0: commencement {REASON}",)
    assert _proven(state)


def test_an_unresolved_insertion_of_a_new_section_is_an_act_level_problem() -> None:
    # #1243: unresolved, it creates nothing, so the section may be missing at D
    state = _state(_event("insert_section", Address(section="§99"), UNRESOLVED))
    assert state.act_level_problems == (
        f"x#I:0.0: target §99 not in the state, commencement {REASON}",
    )


def test_an_unnamed_target_keeps_its_message() -> None:
    state = _state(_event("unsupported", Address(), UNRESOLVED))
    assert state.act_level_problems == (f"x#I:0.0: target unknown, commencement {REASON}",)


def test_the_replay_version_moves() -> None:
    assert run.REPLAY_VERSION == "legaltime-replay-48"
