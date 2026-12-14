"""M14 slice 2: every crash boundary of a succession, and its deterministic recovery (#738).

A succession writes three things, each anchored before the next: the seal, the
successor's empty scope, the genesis. A crash can stop it before or after each
write and before or after each anchor. Every such state must be named by the
witness, keep both ledgers from spending, and be completed by retrying the same
succession, to the very bytes an uninterrupted run writes; any other retry is
refused and writes nothing.
"""

from collections.abc import Callable
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from types import ModuleType
from typing import Any, NamedTuple

import pytest

from lovspor.forarbeider import publication_ledger, publication_succession
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.publication_sandbox import SimulatedCrash
from lovspor.forarbeider.release_ledger import entry_bytes
from lovspor.forarbeider.release_ledger_models import GenesisEntry, entry_from_json
from lovspor.forarbeider.release_ledger_succession import genesis_of
from tests.unit.forarbeider_execution_support import NOW, Rig, make_rig, write_entry
from tests.unit.forarbeider_succession_support import (
    LATER,
    checked_status,
    evidence_of,
    new_material,
    newcomer,
    operations_of,
    record_on,
    rig_on,
    status_of,
    stored,
    succeeded,
    successor_of,
)

pytestmark = [pytest.mark.filterwarnings("ignore::DeprecationWarning")]

RETRY = LATER + timedelta(minutes=30)


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return make_rig(tmp_path / "a", "A")


def refused(action: Callable[[], Any]) -> str:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        action()
    return raised.value.detail


class Boundary(NamedTuple):
    module: ModuleType
    name: str
    #: which call of ``name`` dies: the first is the predecessor's, the second the successor's
    nth: int
    predecessor: tuple[list[str], str]
    successor: tuple[list[str], str]
    #: whether the seal was written before the crash (its time is then the crashed run's)
    sealed: bool


BOUNDARIES = {
    "before_the_seal_is_written": Boundary(
        publication_ledger, "append_entry", 1, (["reserve"], "verified"), ([], "unanchored"), False
    ),
    "after_the_seal_before_its_anchor": Boundary(
        publication_succession,
        "anchor_pending",
        1,
        (["reserve", "seal"], "pending_anchor"),
        ([], "unanchored"),
        True,
    ),
    "after_the_seal_before_the_successor_scope": Boundary(
        publication_succession,
        "initialize",
        1,
        (["reserve", "seal"], "verified"),
        ([], "unanchored"),
        True,
    ),
    "after_the_successor_scope_before_the_genesis": Boundary(
        publication_ledger,
        "append_entry",
        2,
        (["reserve", "seal"], "verified"),
        ([], "verified"),
        True,
    ),
    "after_the_genesis_before_its_anchor": Boundary(
        publication_succession,
        "anchor_pending",
        2,
        (["reserve", "seal"], "verified"),
        (["genesis"], "pending_anchor"),
        True,
    ),
}


def crash_at(monkeypatch: pytest.MonkeyPatch, boundary: Boundary) -> None:
    real = getattr(boundary.module, boundary.name)
    calls: list[int] = []

    def dying(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == boundary.nth:
            raise SimulatedCrash
        return real(*args, **kwargs)

    monkeypatch.setattr(boundary.module, boundary.name, dying)


def crashed(rig: Rig, material: Any, boundary: Boundary, at: datetime = LATER) -> None:
    with pytest.MonkeyPatch.context() as patched:
        crash_at(patched, boundary)
        with pytest.raises(SimulatedCrash):
            succeeded(rig, material, at=at)


def spends_nowhere(rig: Rig, material: Any) -> None:
    """Neither ledger accepts a reservation from anyone while the succession is incomplete."""
    old, new = evidence_of(rig, rig.inputs.limits), evidence_of(rig, material)
    successor = successor_of(rig)
    assert refused(lambda: record_on(rig, rig.ledger, newcomer(rig.ledger), old))
    assert refused(lambda: record_on(rig, successor, newcomer(successor), new))


@pytest.mark.parametrize("where", list(BOUNDARIES))
def test_each_crash_leaves_a_named_state_that_spends_nowhere(rig: Rig, where: str) -> None:
    boundary = BOUNDARIES[where]
    material = new_material(rig)

    crashed(rig, material, boundary)

    assert (operations_of(rig.ledger), status_of(rig, rig.ledger)) == boundary.predecessor
    successor = successor_of(rig)
    assert (operations_of(successor), status_of(rig, successor)) == boundary.successor
    spends_nowhere(rig, material)


@pytest.mark.parametrize("where", list(BOUNDARIES))
def test_retrying_the_same_succession_completes_it_deterministically(rig: Rig, where: str) -> None:
    boundary = BOUNDARIES[where]
    material = new_material(rig)
    crashed(rig, material, boundary)

    outcome = succeeded(rig, material, at=RETRY)

    assert outcome.status == "succeeded"
    successor = successor_of(rig)
    assert operations_of(rig.ledger) == ["reserve", "seal"]
    assert operations_of(successor) == ["genesis"]
    assert status_of(rig, rig.ledger) == status_of(rig, successor) == "verified"
    assert checked_status(rig, successor) == "verified"
    assert outcome.seal.recorded_at == (LATER if boundary.sealed else RETRY)
    recomputed = genesis_of(stored(rig.ledger))
    assert isinstance(recomputed, GenesisEntry)
    assert stored(successor) == (entry_bytes(recomputed),)
    assert outcome.genesis.recorded_at == outcome.seal.recorded_at
    assert succeeded(rig, material, at=RETRY + timedelta(hours=1)).status == "already_succeeded"


@pytest.mark.parametrize("where", [w for w, b in BOUNDARIES.items() if b.sealed])
def test_after_a_crash_another_successor_or_other_limits_are_refused(rig: Rig, where: str) -> None:
    material = new_material(rig)
    crashed(rig, material, BOUNDARIES[where])
    before = (stored(rig.ledger), stored(successor_of(rig)))

    other_successor = refused(
        lambda: succeeded(rig, material, at=RETRY, name="synthetic-ledger-fork")
    )
    other_limits = refused(
        lambda: succeeded(rig, new_material(rig, max_files_per_day=150), at=RETRY)
    )

    assert other_successor == "succession:ledger_sealed_for_another_successor"
    assert other_limits == "succession:ledger_sealed_for_other_limits"
    assert (stored(rig.ledger), stored(successor_of(rig))) == before


def test_a_pending_seal_from_the_future_is_not_completed(rig: Rig) -> None:
    material = new_material(rig)
    crashed(rig, material, BOUNDARIES["after_the_seal_before_its_anchor"], at=RETRY)

    detail = refused(lambda: succeeded(rig, material, at=LATER))

    assert detail == "succession:predecessor_pending"
    assert status_of(rig, rig.ledger) == "pending_anchor"


def test_a_pending_entry_that_is_not_the_seal_is_not_completed(rig: Rig) -> None:
    material = new_material(rig)
    reservation = entry_from_json(stored(rig.ledger)[0])
    stray = reservation.model_copy(
        update={
            "operation": "cancel",
            "sequence": 2,
            "previous_sha256": sha256(stored(rig.ledger)[0]).hexdigest(),
            "recorded_at": LATER,
        }
    )
    write_entry(rig, entry_bytes(stray))

    assert refused(lambda: succeeded(rig, material)) == "succession:predecessor_pending"
    assert operations_of(successor_of(rig)) == []


def test_a_pending_seal_once_the_successor_is_used_is_not_completed(rig: Rig) -> None:
    material = new_material(rig)
    crashed(rig, material, BOUNDARIES["after_the_seal_before_its_anchor"])
    successor = successor_of(rig)
    publication_ledger.initialize_ledger(successor, rig.anchoring(), rig.inputs.settings.repository)

    detail = refused(lambda: succeeded(rig, material, at=RETRY))

    assert detail == "succession:successor_not_fresh:verified"
    assert status_of(rig, rig.ledger) == "pending_anchor"


def test_an_altered_pending_genesis_is_never_anchored(rig: Rig) -> None:
    material = new_material(rig)
    crashed(rig, material, BOUNDARIES["after_the_genesis_before_its_anchor"])
    successor = successor_of(rig)
    path = successor.root / successor.ledger_id / "000001.json"
    honest = GenesisEntry.model_validate_json(path.read_bytes())
    path.write_bytes(entry_bytes(honest.model_copy(update={"reservations": ()})))

    detail = refused(lambda: succeeded(rig, material, at=RETRY))

    assert detail == "succession:successor_genesis_mismatch"
    assert status_of(rig, successor) == "pending_anchor"
    assert checked_status(rig, successor) == "ledger_lineage_genesis_mismatch"
    assert refused(
        lambda: record_on(rig, successor, newcomer(successor), evidence_of(rig, material))
    )


def test_the_empty_successor_takes_no_first_entry_but_its_genesis(rig: Rig) -> None:
    material = new_material(rig)
    crashed(rig, material, BOUNDARIES["after_the_successor_scope_before_the_genesis"])
    successor = successor_of(rig)

    detail = refused(
        lambda: record_on(rig, successor, newcomer(successor), evidence_of(rig, material))
    )
    reserved = refused(
        lambda: publication_ledger.reserve(
            rig_on(rig, successor).request(inputs=rig.inputs._replace(limits=material)), LATER
        )
    )

    assert detail == f"anchor:budget_ledger:succession_incomplete:{rig.ledger.ledger_id}"
    assert "succession_incomplete" in reserved
    assert operations_of(successor) == []
    assert succeeded(rig, material, at=RETRY).status == "succeeded"
    assert NOW < RETRY
