"""AR7b-2: the selected source log between the final check and the send (#1037, PR #1055).

The final check (``same_source``) runs after ``prepared_to_send``, under the
quarantine chain's lock. That lock stops :func:`log_source`, but
:func:`~lovspor.forarbeider.witness_checkpoint.advance` takes only the
checkpoint store's lock, and a witness key holder need not call either: it can
write the store and move the authority's pin itself.

Every log is a real AR7a log with a real bare Git authority; every checkpoint
is signed by ``ssh-keygen``; every send is a real simulated send (path A) or a
real push to a disposable bare remote (path B). The writers run in another
thread or another process, or write the store and the authority directly.
"""

import multiprocessing
import shutil
import threading
import time
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from lovspor.forarbeider import publication_attempts, publication_execute, witness_checkpoint
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.publication_execute import execute
from lovspor.forarbeider.publication_remote_recovery import recover
from lovspor.forarbeider.publication_source import source_authority
from lovspor.forarbeider.witness_checkpoint import Witnessing
from lovspor.forarbeider.witness_checkpoint_models import Checkpoint, parse_bootstrap, successor
from tests.unit.forarbeider_execution_support import WITNESS, KeySigner, Rig, make_rig
from tests.unit.test_forarbeider_quarantine_integration import environment_of

#: AR7c-6: these tests need a send; the pre-mutation recheck is the gate file's subject.
pytestmark = pytest.mark.usefixtures("pre_mutation_recheck_passes")

#: Long enough for an unblocked writer to finish many times over.
_WAIT = 3.0


@pytest.fixture(params=["A", "B"])
def rig(request: pytest.FixtureRequest, tmp_path: Path) -> Rig:
    return make_rig(tmp_path / request.param.lower(), request.param)


class Sent(NamedTuple):
    """What the remote received, and the source log's pin as the send happened."""

    status: str
    bound: int
    pinned_before: Checkpoint | None
    pinned_after: Checkpoint | None


def _log(chosen: Rig) -> Witnessing:
    assert chosen.source_log is not None
    return chosen.source_log


def _signer(chosen: Rig) -> KeySigner:
    return KeySigner(WITNESS, chosen.witness_key)


def _pinned(chosen: Rig) -> Checkpoint | None:
    return witness_checkpoint.current(_log(chosen)).pinned


def _authority(chosen: Rig) -> Path:
    bootstrap = parse_bootstrap(_log(chosen).log.bootstrap)
    return Path(bootstrap.authority.remote)


def _around_send(
    chosen: Rig, monkeypatch: pytest.MonkeyPatch, during: Any
) -> tuple[list[Sent], Any]:
    """Run ``during`` after the final check, then the real send; record what it saw."""
    real = publication_execute._send
    seen: list[Sent] = []

    def racing(request: Any, environment: Any, sealed: Any) -> Any:
        evidence = sealed[0]
        during()
        before = _pinned(chosen)
        sent = real(request, environment, sealed)
        bound = evidence.quarantine_source.checkpoint_sequence
        seen.append(Sent(sent.status, bound, before, _pinned(chosen)))
        return sent

    monkeypatch.setattr(publication_execute, "_send", racing)
    environment, _ = environment_of(chosen)
    return seen, environment


def bypass(chosen: Rig, entry: str = "e" * 64, *, move: bool = True) -> Checkpoint:
    """The witness key holder appends to the log without any engine writer or lock.

    It signs a genuine successor, writes it to the store and, unless ``move``
    is false (a crash before the pin), moves the authority's pin by CAS.
    """
    log = witness_checkpoint._bootstrap(_log(chosen).log, _log(chosen).at)
    assert not isinstance(log, str)
    verdict = witness_checkpoint.current(_log(chosen))
    assert verdict.status == "verified" and verdict.head is not None
    following = successor(verdict.head, entry)
    raw = witness_checkpoint._signed(following, _signer(chosen))
    witness_checkpoint._store_write(_log(chosen), following, raw)
    if move:
        witness_checkpoint._move(log, raw, verdict.pin_commit, _log(chosen).at)
    return following


def _latch_reasons(chosen: Rig) -> tuple[str, ...]:
    found = publication_attempts.effective_latch(chosen.workspace)
    return () if found is None else tuple(found.reasons)


def _advance_in_child(witnessing: Witnessing, signer: KeySigner, started: Path) -> None:
    """A parallel process: announce itself, then advance the selected log through the API."""
    started.write_text("started")
    witness_checkpoint.advance(witnessing, signer, "c" * 64)


# --- a writer that keeps the checkpoint store's lock --------------------------------------------


def test_an_advance_in_another_thread_waits_for_the_send(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``witness_checkpoint.advance`` during the send window: the remote sees the bound pin."""
    writer: list[threading.Thread] = []

    def during() -> None:
        thread = threading.Thread(
            target=witness_checkpoint.advance, args=(_log(rig), _signer(rig), "a" * 64)
        )
        thread.start()
        thread.join(_WAIT)
        writer.append(thread)

    seen, environment = _around_send(rig, monkeypatch, during)

    outcome = execute(rig.request(), environment)

    writer[0].join(30)
    assert outcome.status == "published"
    assert [s.status for s in seen] == ["published"]
    assert seen[0].pinned_before is not None and seen[0].pinned_after is not None
    assert seen[0].pinned_before.sequence == seen[0].bound, "sent with a stale binding"
    assert seen[0].pinned_after.sequence == seen[0].bound, "the pin moved during the send"
    assert not writer[0].is_alive()
    after = _pinned(rig)
    assert after is not None and after.sequence == seen[0].bound + 1
    assert _latch_reasons(rig) == ()


def test_an_advance_in_a_parallel_process_waits_for_the_send(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    context = multiprocessing.get_context("spawn")
    started = rig.tmp / "child-started"
    child: list[Any] = []

    def during() -> None:
        process = context.Process(target=_advance_in_child, args=(_log(rig), _signer(rig), started))
        process.start()
        child.append(process)
        deadline = time.monotonic() + 60
        while not started.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert started.exists()
        process.join(_WAIT)

    seen, environment = _around_send(rig, monkeypatch, during)

    outcome = execute(rig.request(), environment)

    child[0].join(60)
    assert outcome.status == "published"
    assert seen[0].pinned_before is not None
    assert seen[0].pinned_before.sequence == seen[0].bound, "sent with a stale binding"
    assert child[0].exitcode == 0
    after = _pinned(rig)
    assert after is not None and after.sequence == seen[0].bound + 1


# --- a key holder outside every engine writer ---------------------------------------------------


def test_a_pin_moved_outside_every_writer_during_the_send_sets_the_latch(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No lock binds this writer. The send cannot be stopped; it is detected and latched."""
    seen, environment = _around_send(rig, monkeypatch, lambda: bypass(rig))

    outcome = execute(rig.request(), environment)

    assert outcome.status == "published"
    assert seen[0].pinned_before is not None
    assert seen[0].pinned_before.sequence == seen[0].bound + 1
    assert _latch_reasons(rig) == (
        "quarantine_source_unproven_at_send:quarantine_source_behind_log",
    )
    assert execute(rig.request(), environment).status != "published"
    recovered = recover(rig.request(), environment)
    assert recovered.receipt is not None and recovered.receipt.published
    assert recovered.source_authority == "verified"


def test_a_pending_advance_during_the_send_sets_the_latch(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The key holder writes the store and stops before the pin: ``pending_advance``."""
    seen, environment = _around_send(rig, monkeypatch, lambda: bypass(rig, move=False))

    outcome = execute(rig.request(), environment)

    assert outcome.status == "published"
    assert seen[0].pinned_before is not None
    assert seen[0].pinned_before.sequence == seen[0].bound
    assert witness_checkpoint.current(_log(rig)).status == "pending_advance"
    assert _latch_reasons(rig) == (
        "quarantine_source_unproven_at_send:log_selection_log_not_current",
    )


def test_an_authority_unavailable_after_the_final_check_sets_the_latch(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    authority = _authority(rig)
    away = authority.with_name(authority.name + "-away")

    def during() -> None:
        authority.rename(away)

    seen, environment = _around_send(rig, monkeypatch, during)
    try:
        outcome = execute(rig.request(), environment)
    finally:
        if away.exists():
            away.rename(authority)

    assert outcome.status == "published"
    assert [s.status for s in seen] == ["published"]
    assert _latch_reasons(rig) == (
        "quarantine_source_unproven_at_send:log_selection_log_not_current",
    )


def test_a_diverging_successor_is_rejected_by_the_authoritys_cas(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two key holders race from one pin: the second, diverging successor never lands."""
    base = witness_checkpoint.current(_log(rig))
    head = base.head
    assert head is not None
    rejected: list[str] = []

    def during() -> None:
        first = bypass(rig)
        log = witness_checkpoint._bootstrap(_log(rig).log, _log(rig).at)
        assert not isinstance(log, str)
        diverging = successor(head, "d" * 64)
        raw = witness_checkpoint._signed(diverging, _signer(rig))
        with pytest.raises(ForarbeiderRefusedError) as raised:
            witness_checkpoint._move(log, raw, base.pin_commit, _log(rig).at)
        rejected.append(raised.value.detail)
        assert _pinned(rig) == first

    seen, environment = _around_send(rig, monkeypatch, during)

    outcome = execute(rig.request(), environment)

    assert rejected == ["checkpoint_authority_moved"]
    assert outcome.status == "published"
    assert seen[0].pinned_before is not None and seen[0].pinned_before.entry_sha256 == "e" * 64
    assert _latch_reasons(rig) == (
        "quarantine_source_unproven_at_send:quarantine_source_behind_log",
    )


# --- after the send: an append-only successor keeps the evidence historically included ---------


def test_an_append_only_successor_after_the_send_keeps_the_binding_included(rig: Rig) -> None:
    environment, _ = environment_of(rig)
    outcome = execute(rig.request(), environment)
    assert outcome.status == "published" and outcome.evidence is not None
    binding = outcome.evidence.quarantine_source
    assert binding is not None

    witness_checkpoint.advance(_log(rig), _signer(rig), "f" * 64)

    assert source_authority(_log(rig), binding) == ("verified", ())
    recovered = recover(rig.request(), environment)
    assert recovered.receipt is not None and recovered.receipt.published
    assert recovered.source_authority == "verified"
    assert _latch_reasons(rig) == ()


def test_a_rewritten_authority_after_the_send_never_unpublishes(rig: Rig) -> None:
    """The pin's whole history replaced: the publication stays one; recovery says so."""
    environment, _ = environment_of(rig)
    outcome = execute(rig.request(), environment)
    assert outcome.status == "published"
    authority = _authority(rig)
    shutil.rmtree(authority)

    recovered = recover(rig.request(), environment)

    assert recovered.receipt is not None and recovered.receipt.published
    assert recovered.source_authority == "unknown"
