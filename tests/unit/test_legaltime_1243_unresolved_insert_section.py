"""#1243: an unresolved insertion of a new section is never lost.

ADR-0020 D7: an operation that may be in effect at D and cannot be pinned to a provision of the
state is an act-level problem. On the dated path an insertion creates its own section, which is
why #1241 exempted ``insert_section`` from the unresolved fallback. On the unresolved path it
creates nothing, so the exemption filed nothing: the section possibly in force at D was missing
from the state and nothing said so. The insertion is not applied, no section is invented, no
date is guessed; it is named at act level with its id, its section and its commencement reason.
"""

from datetime import date, datetime

import pytest

from lovspor.legaltime import replay, run
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.document import Ledd, Provision
from lovspor.legaltime.instructions import Address, Operation
from lovspor.legaltime.replay import Event, ReplayState
from tests.unit.test_legaltime_phase4_blanket import _load, _proven

ACT = "lov/2019-06-14-99"  # the blanket fixtures' act: §1, §2, §3, §4
ENACTED = Timing(status="dated", effective=date(2021, 1, 1))
AT = date(2023, 1, 1)
REASON = "partial decision outside the grammar"
UNRESOLVED = Timing(status="unresolved", reason=REASON, known_from=date(2019, 12, 6))
OP = "x#I:0.0"


def _new(key: str) -> Provision:
    return Provision(key=key, label=key, heading="", ledd=(Ledd(xml="Ny.", text="Ny."),))


def _insert(key: str | None, op_id: str = OP, act: str | None = ACT) -> Operation:
    return Operation(
        id=op_id, kind="insert_section", act=act, address=Address(section=key),
        instruction=f"Ny {key} skal lyde:", part="I", new_provision=_new(key or "§99"),
    )  # fmt: skip


def _event(op: Operation, timing: Timing, sequence: int = 0) -> Event:
    return Event(
        sequence=sequence, law="lov/2022-01-01-1", member="lti/2022/nl-20220101-001.xml",
        operation=op, timing=timing, published_at=datetime(2022, 1, 1, 12, 0),
    )  # fmt: skip


def _state(*events: Event, at: date = AT) -> ReplayState:
    return replay.replay(_load("enacting.xml"), ENACTED, list(events), at)


def _keys(state: ReplayState) -> set[str]:
    return {p.key for p in state.provisions}


def test_an_unresolved_insertion_of_an_absent_section_is_an_act_level_problem() -> None:
    state = _state(_event(_insert("§99"), UNRESOLVED))

    assert state.act_level_problems == (
        f"{OP}: target §99 not in the state, commencement {REASON}",
    )
    assert state.unresolved == ((OP, REASON),)
    assert state.applied == ()
    assert "§99" not in _keys(state)  # nothing invented
    assert _proven(state) == set()


def test_it_blanks_an_act_with_no_other_act_level_problem() -> None:
    """The clean replay proves sections, so the blanket is what takes them away."""
    assert _proven(_state()) and _state().act_level_problems == ()
    assert _proven(_state(_event(_insert("§99"), UNRESOLVED))) == set()


def test_an_insertion_between_neighbours_blanks_them_too() -> None:
    """§2a would sit between §2 and §3: neither neighbour is proven while it may be in force."""
    state = _state(_event(_insert("§2a"), UNRESOLVED))

    assert state.act_level_problems == (
        f"{OP}: target §2a not in the state, commencement {REASON}",
    )
    assert _proven(state) == set()
    assert [p.key for p in state.provisions] == [p.key for p in _state().provisions]


@pytest.mark.parametrize("at", [date(2019, 12, 5), AT])
def test_its_known_from_bounds_nothing(at: date) -> None:
    """#1198: known_from dates the evidence, not the effect."""
    later = UNRESOLVED.model_copy(update={"known_from": date(2024, 1, 1)})
    state = _state(_event(_insert("§99"), later), at=at)
    assert state.act_level_problems == (
        f"{OP}: target §99 not in the state, commencement {REASON}",
    )


def test_the_real_insertions_of_lov_2014_06_20_28_at_2020_are_each_named() -> None:
    """The #1243 example: §10-5, §4-1a and §4-7, unresolved, none in the state."""
    ops = [
        ("lov/2016-12-16-91#8:VIII:3.0", "§10-5"),
        ("lov/2019-12-06-77#4:IV:1.0", "§4-1a"),
        ("lov/2019-12-06-77#4:IV:3.0", "§4-7"),
    ]
    events = [_event(_insert(key, op_id), UNRESOLVED, n) for n, (op_id, key) in enumerate(ops)]
    state = _state(*events, at=date(2020, 1, 1))

    assert state.act_level_problems == tuple(
        f"{op_id}: target {key} not in the state, commencement {REASON}" for op_id, key in ops
    )
    assert state.unresolved == tuple((op_id, REASON) for op_id, _ in ops)


def test_an_insertion_whose_section_is_present_keeps_the_problem_on_it() -> None:
    state = _state(_event(_insert("§3"), UNRESOLVED))

    assert state.act_level_problems == ()
    (target,) = [p for p in state.provisions if p.key == "§3"]
    assert target.problems == (f"{OP}: commencement {REASON}",)


def test_an_earlier_dated_insertion_makes_the_unresolved_target_present() -> None:
    dated = _event(_insert("§99", "dated"), Timing(status="dated", effective=date(2022, 1, 1)))
    unresolved = _event(_insert("§99"), UNRESOLVED, sequence=1)
    state = _state(dated, unresolved)

    assert state.applied == ("dated",)
    assert state.unresolved == ((OP, REASON),)
    assert state.act_level_problems == ()
    (target,) = [p for p in state.provisions if p.key == "§99"]
    assert target.problems == (f"{OP}: commencement {REASON}",)


def test_an_insertion_naming_no_section_keeps_its_message() -> None:
    state = _state(_event(_insert(None), UNRESOLVED))
    assert state.act_level_problems == (f"{OP}: target unknown, commencement {REASON}",)


def test_an_unattributed_insertion_is_named_once() -> None:
    state = _state(_event(_insert("§99", act=None), UNRESOLVED))

    assert len(state.act_level_problems) == 1
    assert "unattributed operation, act unknown" in state.act_level_problems[0]


# existing rules, unchanged ---------------------------------------------------------------------


def test_a_pending_insertion_files_nothing() -> None:
    state = _state(_event(_insert("§99"), Timing(status="pending", known_from=date(2022, 1, 1))))

    assert state.act_level_problems == () and state.pending == (OP,)
    assert "§99" not in _keys(state) and _proven(state)


def test_a_future_insertion_files_nothing() -> None:
    state = _state(_event(_insert("§99"), Timing(status="dated", effective=date(2024, 1, 1))))

    assert state.act_level_problems == () and state.future == (OP,)
    assert "§99" not in _keys(state)


def test_a_dated_insertion_creates_its_section() -> None:
    state = _state(_event(_insert("§99"), Timing(status="dated", effective=date(2022, 1, 1))))

    assert state.act_level_problems == () and state.applied == (OP,)
    assert "§99" in _keys(state)


def test_a_dated_insertion_headed_otherwise_is_an_act_level_problem() -> None:
    op = _insert("§99").model_copy(update={"new_provision": _new("§98")})
    state = _state(_event(op, Timing(status="dated", effective=date(2022, 1, 1))))

    assert state.act_level_problems == (f"{OP}: new text is headed §98, not §99",)


def test_the_replay_version_moves() -> None:
    assert run.REPLAY_VERSION == "legaltime-replay-58"
