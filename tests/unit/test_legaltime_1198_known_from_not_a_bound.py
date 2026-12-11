"""#1198: known_from is a provenance fact, never a bound on when an operation may be in effect.

ADR-0020 D9 (owner ruling 2026-12-07, confirmed for #1198 on 2026-12-10): a law published
later may act retroactively, so the date its uncertainty became known proves nothing about
whether an operation of unknown timing was already in effect at D. Under D7 such an operation
keeps the state unproven at every D: an untargeted unresolved operation is an act-level
problem (#858), and so is an unattributed unresolved one. known_from stays in the timing and
in the report as the day the uncertainty became knowable.
"""

from datetime import date, datetime

import pytest

from lovspor.legaltime import replay, run
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.instructions import Address, Operation
from lovspor.legaltime.replay import Event, ReplayState
from tests.unit.test_legaltime_phase4_blanket import _load, _proven

ENACTED = Timing(status="dated", effective=date(2021, 1, 1))
REASON = "partial decision outside the grammar"
LATE = Timing(status="unresolved", reason=REASON, known_from=date(2025, 4, 25))
MEMBER = "lti/2025/nl-20250425-012.xml"


def _event(act: str | None, timing: Timing, address: Address | None = None) -> Event:
    op = Operation(
        id="x#I:0.0", kind="unsupported", act=act, address=address or Address(), instruction="i",
        part="I",
    )  # fmt: skip
    return Event(
        sequence=0, law="lov/2025-04-25-12", member=MEMBER, operation=op, timing=timing,
        published_at=datetime(2025, 4, 25, 12, 0),
    )  # fmt: skip


def _state(event: Event, at: date) -> ReplayState:
    return replay.replay(_load("enacting.xml"), ENACTED, [event], at)


@pytest.mark.parametrize("at", [date(2021, 6, 1), date(2023, 1, 1), date(2025, 4, 24)])
def test_an_untargeted_unresolved_op_blankets_states_before_its_known_from(at: date) -> None:
    state = _state(_event("lov/2019-06-14-99", LATE), at)
    assert state.act_level_problems == (f"x#I:0.0: target unknown, commencement {REASON}",)
    assert _proven(state) == set()


@pytest.mark.parametrize("at", [date(2021, 6, 1), date(2023, 1, 1), date(2025, 4, 24)])
def test_an_unattributed_unresolved_op_blankets_states_before_its_known_from(at: date) -> None:
    state = _state(_event(None, LATE), at)
    assert state.act_level_problems == (
        f"x#I:0.0: unattributed operation, act unknown ({MEMBER}); commencement {REASON}",
    )
    assert _proven(state) == set()


def test_after_its_known_from_nothing_changes() -> None:
    state = _state(_event("lov/2019-06-14-99", LATE), date(2026, 1, 1))
    assert state.act_level_problems == (f"x#I:0.0: target unknown, commencement {REASON}",)


@pytest.mark.parametrize(
    "timing",
    [
        Timing(status="pending", known_from=date(2025, 4, 25)),
        Timing(status="dated", effective=date(2030, 1, 1), known_from=date(2025, 4, 25)),
    ],
)
@pytest.mark.parametrize("act", ["lov/2019-06-14-99", None])
def test_pending_and_future_operations_are_still_not_blanketed(
    timing: Timing, act: str | None
) -> None:
    state = _state(_event(act, timing), date(2023, 1, 1))
    assert state.act_level_problems == ()


def test_a_named_target_keeps_the_problem_on_its_section() -> None:
    state = _state(_event("lov/2019-06-14-99", LATE, Address(section="§1")), date(2023, 1, 1))
    assert state.act_level_problems == ()
    (one,) = [p for p in state.provisions if p.key == "§1"]
    assert one.problems == (f"x#I:0.0: commencement {REASON}",)
    assert "§1" not in _proven(state)


def test_known_from_stays_in_the_report() -> None:
    record = run._event_record(_event("lov/2019-06-14-99", LATE))
    assert record["timing"]["known_from"] == "2025-04-25"


def test_the_replay_version_moves() -> None:
    assert run.REPLAY_VERSION == "legaltime-replay-33"
