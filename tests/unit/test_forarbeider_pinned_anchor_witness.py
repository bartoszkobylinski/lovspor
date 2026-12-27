"""M9-3: the pinned AR5 witness: correspondence, pending states and crash recovery (§§5-7).

The witness's anchor store is judged against the pinned ``anchors`` log on
every read: a pinned entry without its anchor, an equivocation, a second
unpinned anchor or a rolled-back checkpoint store each refuse with an existing
AR5 status; only P-A and P-B are accepted. Retries after each crash window
(W1, W2, W3), also with another family's anchor pinned in between, return the
stored bytes and never pin an entry twice. Keys are synthetic; the pin is an
in-memory stub authority with exact CAS.
"""

import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import anchor_witness_service
from lovspor.forarbeider.anchor_correspondence import Refusal, correspond
from lovspor.forarbeider.anchor_witness_service import AnchorWitnessService
from lovspor.forarbeider.control_plane_anchor import durable_append, initialize, verify
from lovspor.forarbeider.control_plane_anchor_models import (
    FAMILIES,
    ControlPlaneAnchor,
    WitnessedAnchor,
    anchor_digest,
)
from lovspor.forarbeider.control_plane_witness import (
    OfflineAnchorWitness,
    WitnessRefusedError,
    key_of,
)
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_trust import (
    ANCHOR_NAMESPACE,
    CHECKPOINT_NAMESPACE,
    LOG_NAMESPACE,
    TrustRoot,
)
from lovspor.forarbeider.publication_sandbox import SimulatedCrash
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.witness_checkpoint import advance, current
from lovspor.forarbeider.witness_checkpoint_models import GitHubRefLocator
from tests.unit.forarbeider_authorization_support import new_key, signer_line, trust_root
from tests.unit.forarbeider_execution_support import WITNESS, KeySigner
from tests.unit.forarbeider_github_pin_stub import PIN_REPO
from tests.unit.forarbeider_pinned_witness_support import (
    ANCHORS_REF,
    Keys,
    MemoryPinnedWorld,
    Pinned,
    genesis_anchor,
    memory_anchors_log,
    pinned_witness,
)
from tests.unit.test_forarbeider_control_plane_anchor import (
    REPOSITORY,
    appended,
    attempt,
)
from tests.unit.test_forarbeider_pin_authority_contract import MemoryAuthority

pytestmark = pytest.mark.usefixtures("pre_mutation_recheck_passes")

SCOPE = "a" * 64
OTHER = "b" * 64


@pytest.fixture(scope="module")
def trusted_keys(tmp_path_factory: pytest.TempPathFactory) -> tuple[Keys, TrustRoot]:
    tmp = tmp_path_factory.mktemp("keys")
    owner, witness = new_key(tmp, "owner"), new_key(tmp, "witness")
    lines = [
        signer_line(WITNESS, witness, f"{ANCHOR_NAMESPACE},{CHECKPOINT_NAMESPACE}"),
        signer_line("test-owner", owner, LOG_NAMESPACE),
    ]
    return Keys(owner, witness), trust_root(tmp / "root", lines)


@dataclass
class Bench:
    pinned: Pinned
    store: Path
    keys: Keys
    authority: MemoryAuthority

    @property
    def anchors(self) -> Path:
        return self.store / "anchors"

    def entries(self) -> list[str]:
        verdict = current(self.pinned.witnessing)
        return [c.entry_sha256 for c in verdict.chain[1:] if c.entry_sha256]

    def offline(self) -> OfflineAnchorWitness:
        """The bare store under the service: writes that bypass the log."""
        return OfflineAnchorWitness(self.anchors, KeySigner(WITNESS, self.keys.witness))

    def advance(self, digest: str) -> None:
        advance(self.pinned.witnessing, KeySigner(WITNESS, self.keys.witness), digest)

    def history(self, anchor: ControlPlaneAnchor) -> tuple[bytes, ...]:
        return self.pinned.witness.history(key_of(anchor))

    def lose_moves(self) -> None:
        """The pin still reads, but no move is confirmed: a crash after the checkpoint write."""
        self.authority.advance = lambda *_: "unknown"  # type: ignore[method-assign]

    def confirm_moves(self) -> None:
        vars(self.authority).pop("advance")

    def stored(self, anchor: ControlPlaneAnchor) -> bytes:
        found = correspond(self.pinned.witnessing, self.anchors)
        assert not isinstance(found, Refusal), found
        return found.stored[anchor_digest(anchor)].raw


@pytest.fixture
def bench(tmp_path: Path, trusted_keys: tuple[Keys, TrustRoot]) -> Bench:
    keys, root = trusted_keys
    log = memory_anchors_log(keys, root, REPOSITORY)
    authority = log.github(GitHubRefLocator(repository=PIN_REPO, ref=ANCHORS_REF))
    assert isinstance(authority, MemoryAuthority)
    pinned = pinned_witness(tmp_path / "store", log, keys.witness)
    return Bench(pinned, tmp_path / "store", keys, authority)


def _refused(call: Callable[[], Any], status: str) -> WitnessRefusedError:
    with pytest.raises(WitnessRefusedError) as caught:
        call()
    assert caught.value.status == status, caught.value
    return caught.value


# --- one witness for every family ---------------------------------------------------------------


def test_all_nine_families_go_through_the_one_pinned_witness(bench: Bench) -> None:
    anchors = [genesis_anchor(family, SCOPE) for family in FAMILIES]

    for anchor in anchors:
        bench.pinned.service.submit(anchor)

    assert len(anchors) == 9
    assert bench.entries() == [anchor_digest(anchor) for anchor in anchors]
    for anchor in anchors:
        assert bench.history(anchor) == (bench.stored(anchor),)


def test_a_pinned_history_is_the_stored_bytes_in_order(bench: Bench) -> None:
    first = genesis_anchor("stop_latch", SCOPE)
    second = genesis_anchor("stop_latch", SCOPE, first)
    for anchor in (first, second):
        bench.pinned.service.submit(anchor)

    assert bench.history(first) == (bench.stored(first), bench.stored(second))


# --- refusals (§5) ------------------------------------------------------------------------------


def test_a_pinned_anchor_missing_from_the_store_is_rolled_back(bench: Bench) -> None:
    anchor = genesis_anchor("budget_ledger", SCOPE)
    bench.pinned.service.submit(anchor)
    for record in bench.anchors.rglob("000001.json"):
        record.unlink()

    error = _refused(lambda: bench.history(anchor), "anchor_rolled_back")

    assert error.why == "pinned_anchor_missing"


def test_pinned_entries_out_of_sequence_are_diverged(bench: Bench) -> None:
    first = genesis_anchor("control_history", SCOPE)
    second = genesis_anchor("control_history", SCOPE, first)
    bench.offline().submit(first)
    bench.offline().submit(second)
    bench.advance(anchor_digest(second))
    bench.advance(anchor_digest(first))

    _refused(lambda: bench.history(first), "diverged")


def test_an_entry_pinned_twice_is_diverged(bench: Bench) -> None:
    anchor = genesis_anchor("quarantine_ledger", SCOPE)
    bench.pinned.service.submit(anchor)
    bench.pinned.service.submit(genesis_anchor("quarantine_ledger", OTHER))
    bench.advance(anchor_digest(anchor))

    _refused(lambda: bench.history(anchor), "diverged")


def test_two_unpinned_anchors_of_one_key_are_diverged(bench: Bench) -> None:
    first = genesis_anchor("workspace_identity", SCOPE)
    bench.offline().submit(first)
    bench.offline().submit(genesis_anchor("workspace_identity", SCOPE, first))

    error = _refused(lambda: bench.history(first), "diverged")

    assert error.why == "stored_anchor_not_pinned"


def test_an_unpinned_anchor_that_does_not_follow_the_pinned_one_is_diverged(
    bench: Bench,
) -> None:
    first = genesis_anchor("workspace_writer", SCOPE)
    second = genesis_anchor("workspace_writer", SCOPE, first)
    bench.offline().submit(first)
    bench.offline().submit(second)
    bench.advance(anchor_digest(second))

    _refused(lambda: bench.history(first), "diverged")


def test_a_rolled_back_checkpoint_store_is_unavailable(bench: Bench) -> None:
    first = genesis_anchor("publication_attempts", SCOPE)
    bench.pinned.service.submit(first)
    checkpoints = bench.store / "checkpoints"
    saved = bench.store.parent / "saved-checkpoints"
    shutil.copytree(checkpoints, saved)
    bench.pinned.service.submit(genesis_anchor("publication_attempts", SCOPE, first))
    shutil.rmtree(checkpoints)
    shutil.copytree(saved, checkpoints)

    error = _refused(lambda: bench.history(first), "store_unavailable")

    assert error.why == "checkpoint_store_rolled_back"


def test_an_unreachable_pin_refuses_reads_and_writes_without_fallback(bench: Bench) -> None:
    anchor = genesis_anchor("recovery_receipts", SCOPE)
    bench.pinned.service.submit(anchor)
    bench.authority.reachable = False

    read = _refused(lambda: bench.history(anchor), "store_unavailable")
    later = genesis_anchor("stop_latch", SCOPE)
    _refused(lambda: bench.pinned.service.submit(later), "store_unavailable")

    assert read.why == "checkpoint_authority_unavailable"
    assert not list(bench.anchors.glob("stop_latch"))


# --- the accepted pending states ---------------------------------------------------------------


def test_one_unpinned_anchor_is_pending_and_counts_as_not_anchored(bench: Bench) -> None:
    anchor = genesis_anchor("quarantine_succession", SCOPE)
    bench.offline().submit(anchor)

    found = correspond(bench.pinned.witnessing, bench.anchors)

    assert not isinstance(found, Refusal)
    assert found.pending == {key_of(anchor): anchor_digest(anchor)}
    assert bench.history(anchor) == ()


def test_a_pending_checkpoint_of_the_pending_anchor_is_accepted(bench: Bench) -> None:
    anchor = genesis_anchor("budget_ledger", SCOPE)
    bench.offline().submit(anchor)
    bench.lose_moves()
    with pytest.raises(ForarbeiderRefusedError, match="checkpoint_authority_unavailable"):
        bench.advance(anchor_digest(anchor))
    bench.confirm_moves()

    assert current(bench.pinned.witnessing).status == "pending_advance"
    assert bench.history(anchor) == ()


def test_a_pending_checkpoint_of_anything_else_is_diverged(bench: Bench) -> None:
    anchor = genesis_anchor("budget_ledger", SCOPE)
    bench.pinned.service.submit(anchor)
    bench.lose_moves()
    with pytest.raises(ForarbeiderRefusedError, match="checkpoint_authority_unavailable"):
        bench.advance("f" * 64)
    bench.confirm_moves()

    error = _refused(lambda: bench.history(anchor), "diverged")

    assert error.why == "pending_checkpoint_not_a_pending_anchor"


def test_another_anchor_for_a_key_with_a_pending_one_is_refused(bench: Bench) -> None:
    first = genesis_anchor("stop_latch", SCOPE)
    bench.offline().submit(first)

    with pytest.raises(ForarbeiderRefusedError, match="anchor_head_moved"):
        bench.pinned.service.submit(genesis_anchor("stop_latch", SCOPE, first))


# --- crash windows (§6) ---------------------------------------------------------------------------


def _crash_once(monkeypatch: pytest.MonkeyPatch) -> None:
    real = anchor_witness_service.advance
    calls: list[str] = []

    def crashing(*args: Any) -> Any:
        calls.append("advance")
        if len(calls) == 1:
            raise SimulatedCrash("after the store write")
        return real(*args)

    monkeypatch.setattr(anchor_witness_service, "advance", crashing)


def _w1(bench: Bench, anchor: ControlPlaneAnchor, monkeypatch: pytest.MonkeyPatch) -> None:
    _crash_once(monkeypatch)
    with pytest.raises(SimulatedCrash):
        bench.pinned.service.submit(anchor)
    assert anchor_digest(anchor) not in bench.entries()


def _w2(bench: Bench, anchor: ControlPlaneAnchor, _: pytest.MonkeyPatch) -> None:
    bench.lose_moves()
    with pytest.raises(ForarbeiderRefusedError, match="checkpoint_authority_unavailable"):
        bench.pinned.service.submit(anchor)
    bench.confirm_moves()
    assert current(bench.pinned.witnessing).status == "pending_advance"


def _w3(bench: Bench, anchor: ControlPlaneAnchor, _: pytest.MonkeyPatch) -> None:
    bench.pinned.service.submit(anchor)  # the reply is lost


@pytest.mark.parametrize("interleaved", [False, True], ids=["alone", "interleaved"])
@pytest.mark.parametrize("window", [_w1, _w2, _w3], ids=["W1", "W2", "W3"])
def test_a_retry_after_each_crash_window_returns_the_stored_bytes_once(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    window: Callable[[Bench, ControlPlaneAnchor, pytest.MonkeyPatch], None],
    interleaved: bool,
) -> None:
    anchor = genesis_anchor("publication_attempts", SCOPE)
    window(bench, anchor, monkeypatch)
    if interleaved:
        bench.pinned.service.submit(genesis_anchor("budget_ledger", OTHER))

    retried = bench.pinned.service.submit(anchor)
    again = bench.pinned.service.submit(anchor)

    raw = bench.stored(anchor)
    assert canonical_text(retried).encode() == raw == canonical_text(again).encode()
    entries = bench.entries()
    assert entries.count(anchor_digest(anchor)) == 1
    assert len(entries) == len(set(entries)) == (2 if interleaved else 1)
    assert bench.history(anchor) == (raw,)


def test_start_completes_what_a_crash_left_pending(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    anchor = genesis_anchor("control_history", SCOPE)
    _w1(bench, anchor, monkeypatch)
    _w2(bench, genesis_anchor("budget_ledger", OTHER), monkeypatch)
    monkeypatch.undo()

    service = bench.pinned.service
    completed = AnchorWitnessService(service._config, service._signer).recover()

    assert completed == 2
    assert sorted(bench.entries()) == sorted(
        [anchor_digest(anchor), anchor_digest(genesis_anchor("budget_ledger", OTHER))]
    )
    assert current(bench.pinned.witnessing).status == "verified"


def test_a_retried_anchor_is_a_valid_witnessed_anchor(bench: Bench) -> None:
    anchor = genesis_anchor("stop_latch", SCOPE)

    first = bench.pinned.service.submit(anchor)

    assert WitnessedAnchor.model_validate_json(bench.stored(anchor)) == first


# --- AR5 through the pinned witness -------------------------------------------------------------


@pytest.fixture
def world(tmp_path: Path) -> MemoryPinnedWorld:
    return MemoryPinnedWorld(tmp_path)


def test_ar5_reports_a_missing_pinned_anchor_as_rolled_back(world: MemoryPinnedWorld) -> None:
    appended(world, 1)
    for record in world.anchors.joinpath("publication_attempts").rglob("*.json"):
        record.unlink()

    verdict = verify(world.attempts(), world.authority())

    assert verdict.status == "anchor_rolled_back"
    assert verdict.reasons == ("pinned_anchor_missing",)


def test_ar5_appends_verify_and_initialize_refuses_an_anchored_scope(
    world: MemoryPinnedWorld,
) -> None:
    records = appended(world, 1)
    durable_append(world.workspace, attempt(2, records[0]), REPOSITORY, world.authority())

    assert verify(world.attempts(), world.authority()).status == "verified"
    with pytest.raises(ForarbeiderRefusedError, match="already_anchored"):
        initialize(world.attempts(), world.authority())


def test_ar5_refuses_when_the_pin_is_unreachable(world: MemoryPinnedWorld) -> None:
    appended(world, 1)
    world.authority_of_log().reachable = False

    verdict = verify(world.attempts(), world.authority())

    assert verdict.status == "store_unavailable"
    assert verdict.reasons == ("checkpoint_authority_unavailable",)
