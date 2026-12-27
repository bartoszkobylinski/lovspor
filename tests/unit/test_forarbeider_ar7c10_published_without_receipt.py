"""AR7c-10: a sent transaction counts as done only with its verified receipt (#738; §9.3, §9.3a).

``published`` on an attempt record is A6's own judgement: GraphQL answered
with a well-formed oid and ``main`` read as it (path A), or the push landed
(path B). It is not A7: :func:`~lovspor.forarbeider.publication_remote_recovery.recover`
alone verifies the commit on the remote, writes the receipt, settles the
ledger, and makes the publication attestable (A8).

So :func:`~lovspor.forarbeider.publication_execute.execute` reports
``unchanged`` only for a transaction whose sent commit has a
``published_authorized`` receipt. A ``published`` attempt with no such
receipt, or a receipt that did not authorize, is ``verification_required``:
nothing is sent again, nothing is written, the latch and the ledger are left
as they are, and the verdict stays recovery's.

Everything runs against the AR4b-1 sandbox with throwaway keys; no live GitHub.
"""

import shutil
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import (
    publication_attempts,
    publication_ledger,
    publication_receipts,
)
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.publication_attestation import attest
from lovspor.forarbeider.publication_execute import execute
from lovspor.forarbeider.publication_remote_recovery import recover
from lovspor.forarbeider.publication_sandbox import SimulatedCrash
from tests.unit.forarbeider_execution_support import (
    NOW,
    KeySigner,
    Rig,
    make_rig,
)
from tests.unit.forarbeider_publication_support import git
from tests.unit.forarbeider_release_control_support import BOT
from tests.unit.test_forarbeider_publication_remote_recovery import with_revocation
from tests.unit.test_forarbeider_publication_stale_authorization import Adapters

#: These tests need a send; the pre-mutation recheck is the AR7c-6 gate file's subject.
pytestmark = pytest.mark.usefixtures("pre_mutation_recheck_passes")

OTHER = "f" * 40


@pytest.fixture(params=["A", "B"])
def rig(request: pytest.FixtureRequest, tmp_path: Path) -> Rig:
    return make_rig(tmp_path / "rig", request.param)


@pytest.fixture
def rig_a(tmp_path: Path) -> Rig:
    return make_rig(tmp_path / "rig", "A")


def sends(rig: Rig, adapters: Adapters) -> int:
    """Every mutation the remote has seen: posts (A) or commits after the base (B)."""
    if rig.path == "A":
        return len(adapters.github.calls)
    return int(git(rig.bare, "rev-list", "--count", f"{rig.base}..main"))


def states(rig: Rig) -> list[str]:
    found = publication_attempts.records(rig.workspace, rig.transaction.transaction_id)
    return [r.state for r in found]


def operations(rig: Rig) -> list[str]:
    return [e.operation for e in publication_ledger.parsed(rig.ledger)]


def receipts(rig: Rig) -> list[Any]:
    return publication_receipts.receipts(rig.workspace)


def tags(rig: Rig, adapters: Adapters) -> int:
    if rig.path == "A":
        return len(adapters.github.refs)
    return len(git(rig.bare, "tag", "--list").split())


def refused(action: Callable[[], Any]) -> str:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        action()
    return raised.value.detail


def sent(rig: Rig, adapters: Adapters) -> str:
    """A6 once: the attempt is ``published``, and nothing has verified it yet."""
    outcome = execute(rig.request(), adapters.at(NOW))
    assert outcome.status == "published" and outcome.commit is not None
    assert receipts(rig) == []
    return outcome.commit


def written(rig: Rig) -> dict[str, bytes]:
    """Every durable record in the workspace and the ledger, by path."""
    roots = (rig.workspace, rig.ledger.root)
    return {
        str(p): p.read_bytes() for root in roots for p in sorted(root.rglob("*")) if p.is_file()
    }


def forged(rig: Rig, **changes: str) -> None:
    """The workspace's one receipt replaced by a copy with ``changes``, chain re-linked."""
    (held,) = receipts(rig)
    shutil.rmtree(rig.workspace / "receipts")
    publication_receipts.append(rig.workspace, held.model_copy(update=changes))


# --- A6 published, A7 not yet run -------------------------------------------------------------


def test_a_published_attempt_without_a_receipt_requires_verification(rig: Rig) -> None:
    adapters = Adapters(rig)
    commit = sent(rig, adapters)
    before = written(rig)

    again = execute(rig.request(), adapters.at(NOW))

    assert again.status == "verification_required"
    assert again.commit == commit
    assert again.attempt is not None and again.attempt.state == "published"
    assert (again.evidence, again.evidence_sha256) == (None, None)
    assert sends(rig, adapters) == 1
    assert states(rig) == ["prepared_to_send", "published"]
    assert written(rig) == before
    assert not publication_attempts.latched(rig.workspace)


def test_repeated_execution_without_a_receipt_never_sends_again(rig: Rig) -> None:
    adapters = Adapters(rig)
    sent(rig, adapters)

    found = [execute(rig.request(), adapters.at(NOW)).status for _ in range(3)]

    assert found == ["verification_required"] * 3
    assert sends(rig, adapters) == 1
    assert states(rig) == ["prepared_to_send", "published"]


def test_without_a_receipt_the_reservation_stays_open_and_nothing_is_attested(rig: Rig) -> None:
    adapters = Adapters(rig)
    sent(rig, adapters)

    assert execute(rig.request(), adapters.at(NOW)).status == "verification_required"

    assert operations(rig) == ["reserve"]
    detail = refused(lambda: attest(rig.request(), adapters.at(NOW), KeySigner(BOT, rig.bot)))
    assert detail == "attestation_not_attestable:no_published_receipt"
    assert tags(rig, adapters) == 0


# --- A7 authorized: the publication is done ---------------------------------------------------


def test_an_authorized_receipt_is_unchanged_settled_once_and_never_resent(rig: Rig) -> None:
    adapters = Adapters(rig)
    commit = sent(rig, adapters)
    assert operations(rig) == ["reserve"]

    verified = recover(rig.request(), adapters.at(NOW))

    assert verified.classification == "published_authorized"
    assert verified.settlement is not None and verified.settlement.status == "settled"
    assert operations(rig) == ["reserve", "commit"]
    found = [execute(rig.request(), adapters.at(NOW)) for _ in range(2)]
    assert [(o.status, o.commit) for o in found] == [("unchanged", commit)] * 2
    assert operations(rig) == ["reserve", "commit"]
    assert sends(rig, adapters) == 1
    assert states(rig) == ["prepared_to_send", "published"]


def test_a7_failing_midway_leaves_verification_required_until_it_completes(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapters = Adapters(rig)
    sent(rig, adapters)

    def die(*args: Any) -> None:
        raise SimulatedCrash

    monkeypatch.setattr(publication_receipts, "append", die)
    with pytest.raises(SimulatedCrash):
        recover(rig.request(), adapters.at(NOW))
    monkeypatch.undo()

    assert receipts(rig) == []
    assert execute(rig.request(), adapters.at(NOW)).status == "verification_required"
    assert operations(rig) == ["reserve"]
    assert recover(rig.request(), adapters.at(NOW)).classification == "published_authorized"
    assert execute(rig.request(), adapters.at(NOW)).status == "unchanged"
    assert operations(rig) == ["reserve", "commit"]
    assert sends(rig, adapters) == 1


# --- A7 did not authorize: recovery's verdict stands ------------------------------------------


def test_an_unknown_authorization_receipt_is_not_a_finished_publication(rig_a: Rig) -> None:
    adapters = Adapters(rig_a)
    adapters.github.now = None  # GitHub kept no record of the ref update
    sent(rig_a, adapters)
    verdict = recover(rig_a.request(), adapters.at(NOW))
    assert verdict.classification == "published_authorization_unknown"
    assert publication_attempts.latched(rig_a.workspace)
    before = written(rig_a)

    again = execute(rig_a.request(), adapters.at(NOW))

    assert again.status == "verification_required"
    assert operations(rig_a) == ["reserve"]
    assert written(rig_a) == before
    assert len(adapters.github.calls) == 1


def test_an_unauthorized_receipt_is_not_a_finished_publication(rig_a: Rig) -> None:
    adapters = Adapters(rig_a)
    sent(rig_a, adapters)
    revoked = with_revocation(rig_a, -timedelta(minutes=30))
    verdict = recover(rig_a.request(inputs=revoked), adapters.at(NOW))
    assert verdict.classification == "published_unauthorized"

    again = execute(rig_a.request(), adapters.at(NOW))

    assert again.status == "verification_required"
    assert publication_attempts.latched(rig_a.workspace)
    assert operations(rig_a) == ["reserve"]
    assert len(adapters.github.calls) == 1


# --- receipt provenance -----------------------------------------------------------------------


def test_an_authorized_receipt_for_another_commit_does_not_verify_the_sent_one(
    rig_a: Rig,
) -> None:
    adapters = Adapters(rig_a)
    sent(rig_a, adapters)
    recover(rig_a.request(), adapters.at(NOW))
    forged(rig_a, commit=OTHER)

    again = execute(rig_a.request(), adapters.at(NOW))

    assert again.status == "verification_required"
    assert len(adapters.github.calls) == 1


def test_an_authorized_receipt_for_another_transaction_does_not_count(rig_a: Rig) -> None:
    adapters = Adapters(rig_a)
    sent(rig_a, adapters)
    recover(rig_a.request(), adapters.at(NOW))
    forged(rig_a, transaction_id="e" * 64)

    again = execute(rig_a.request(), adapters.at(NOW))

    assert again.status == "verification_required"
    assert len(adapters.github.calls) == 1


def test_a_tampered_receipt_chain_refuses_and_sends_nothing(rig_a: Rig) -> None:
    adapters = Adapters(rig_a)
    sent(rig_a, adapters)
    recover(rig_a.request(), adapters.at(NOW))
    (first,) = sorted((rig_a.workspace / "receipts").iterdir())
    first.write_bytes(first.read_bytes() + b" ")  # no longer its canonical bytes

    detail = refused(lambda: execute(rig_a.request(), adapters.at(NOW)))

    assert detail == "receipts"
    assert len(adapters.github.calls) == 1
    assert states(rig_a) == ["prepared_to_send", "published"]


# --- unresolved sends are unchanged: recovery, never a resend ---------------------------------


def test_an_unknown_outcome_still_requires_recovery_and_never_resends(rig_a: Rig) -> None:
    adapters = Adapters(rig_a)
    adapters.github.fault = "lost"
    assert execute(rig_a.request(), adapters.at(NOW)).status == "outcome_unknown"
    adapters.github.fault = None

    assert execute(rig_a.request(), adapters.at(NOW)).status == "recovery_required"
    assert len(adapters.github.calls) == 1
    assert publication_attempts.latched(rig_a.workspace)


def test_a_dangling_prepared_to_send_still_requires_recovery(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapters = Adapters(rig)
    original = publication_attempts.append

    def die(workspace: Path, record: Any) -> None:
        original(workspace, record)
        if record.state == "prepared_to_send":
            raise SimulatedCrash

    monkeypatch.setattr(publication_attempts, "append", die)
    with pytest.raises(SimulatedCrash):
        execute(rig.request(), adapters.at(NOW))
    monkeypatch.undo()

    assert execute(rig.request(), adapters.at(NOW)).status == "recovery_required"
    assert sends(rig, adapters) == 0
    assert states(rig) == ["prepared_to_send"]
