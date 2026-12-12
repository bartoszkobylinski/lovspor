"""AR5 rollback gap, closed by the pinned witness (#738, #1037; M9-3).

Each test runs a real attack against AR5 (:func:`verify`) with genuine witness
signatures and real file operations, and asserts the property an independent,
monotonic checkpoint must give. The offline witness cannot give it: its
directory is all it has, and whoever holds it can copy or restore it. These
tests were ``xfail(strict=True)`` until AR5 adopted the AR7a checkpoint; they
now run against the pinned witness (:mod:`~lovspor.forarbeider.pinned_anchor_witness`),
whose stores are restored with the workspace while its pin is not. A refused
append is the pinned witness's answer to a rolled-back or cloned store.
"""

import shutil
from contextlib import suppress
from pathlib import Path

import pytest

from lovspor.forarbeider.control_plane_anchor import (
    AnchorPin,
    durable_append,
    verify,
)
from lovspor.forarbeider.control_plane_anchor_models import anchor_digest
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from tests.unit.forarbeider_pinned_witness_support import PinnedWorld
from tests.unit.test_forarbeider_control_plane_anchor import (
    REPOSITORY,
    World,
    appended,
    attempt,
)

pytestmark = pytest.mark.usefixtures("pre_mutation_recheck_passes")


@pytest.fixture
def world(tmp_path: Path) -> World:
    return PinnedWorld(tmp_path)


def _snapshot(world: World, name: str) -> tuple[Path, Path]:
    workspace, store = world.tmp / f"{name}-ws", world.tmp / f"{name}-store"
    shutil.copytree(world.workspace, workspace)
    shutil.copytree(world.store, store)
    return workspace, store


def _restore(world: World, saved: tuple[Path, Path]) -> None:
    for live, old in zip((world.workspace, world.store), saved, strict=True):
        shutil.rmtree(live)
        shutil.copytree(old, live)


def test_a_witness_and_store_rolled_back_together_are_not_current(world: World) -> None:
    records = appended(world, 1)
    saved = _snapshot(world, "t1")
    durable_append(world.workspace, attempt(2, records[0]), REPOSITORY, world.authority())
    _restore(world, saved)

    verdict = verify(world.attempts(), world.authority())

    assert verdict.status != "verified"


def test_a_pin_rolled_back_with_the_witness_is_not_current(world: World) -> None:
    records = appended(world, 1)
    latest = verify(world.attempts(), world.authority()).latest
    assert latest is not None
    old_pin = AnchorPin(latest.anchor_sequence, anchor_digest(latest))
    saved = _snapshot(world, "t1")
    durable_append(world.workspace, attempt(2, records[0]), REPOSITORY, world.authority())
    _restore(world, saved)

    verdict = verify(world.attempts(), world.authority(pin=old_pin))

    assert verdict.status != "verified"


def test_two_witness_stores_with_one_key_never_both_verify(world: World) -> None:
    records = appended(world, 1)
    clone_ws, clone_store = _snapshot(world, "clone")
    clone = world.witness_at(clone_store)
    durable_append(world.workspace, attempt(2, records[0]), REPOSITORY, world.authority())
    other = attempt(2, records[0], state="refused")
    with suppress(ForarbeiderRefusedError):
        held = world.authority(witness=clone, workspace=clone_ws)
        durable_append(clone_ws, other, REPOSITORY, held)

    original = verify(world.attempts(), world.authority())
    cloned = verify(world.attempts(clone_ws), world.authority(witness=clone, workspace=clone_ws))

    assert (original.status, cloned.status).count("verified") <= 1


def test_a_competing_signed_successor_never_replaces_the_witnessed_one(world: World) -> None:
    records = appended(world, 1)
    saved = _snapshot(world, "t1")
    durable_append(world.workspace, attempt(2, records[0]), REPOSITORY, world.authority())
    first = verify(world.attempts(), world.authority()).latest
    assert first is not None
    _restore(world, saved)
    competing = attempt(2, records[0], state="refused")
    with suppress(ForarbeiderRefusedError):
        durable_append(world.workspace, competing, REPOSITORY, world.authority())

    verdict = verify(world.attempts(), world.authority())

    assert verdict.status != "verified" or verdict.latest == first


def test_a_restart_remembers_the_newest_checkpoint_it_saw(world: World) -> None:
    """The pin outlives a restart: it is the authority's, not the process's memory."""
    records = appended(world, 1)
    saved = _snapshot(world, "t1")
    durable_append(world.workspace, attempt(2, records[0]), REPOSITORY, world.authority())
    assert verify(world.attempts(), world.authority()).status == "verified"
    _restore(world, saved)
    restarted = World.__new__(World)
    restarted.__dict__.update(world.__dict__)

    verdict = verify(restarted.attempts(), restarted.authority())

    assert verdict.status != "verified"
