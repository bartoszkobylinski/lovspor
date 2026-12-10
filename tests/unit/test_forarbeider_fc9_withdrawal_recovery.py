"""FC9 withdrawal v2, slice 2 (L5): withdrawal commit integrity, receipts and recovery (#738).

Synthetic only: the L4 ``Sender`` (one prepared, signed withdrawal, its trust
root, witness, workspace and durable ledger in pytest's directory, and the
in-memory :class:`~lovspor.forarbeider.publication_sandbox.SimulatedGitHub`
holding its base tree). Tampered commits are posted to that endpoint as
someone holding the App would; release recovery runs on a release rig's
request placed on the same remote and workspace. The engine's pre-mutation
GitHub read is the ``pre_mutation_recheck_passes`` double.
"""

import base64
import os
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from lovspor.forarbeider import (
    publication_attempts,
    publication_ledger,
    publication_path_a,
    publication_receipts,
    withdrawal_recovery,
)
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_trust import LIMITS_NAMESPACE, POLICY_NAMESPACE, RELEASE_NAMESPACE
from lovspor.forarbeider.publication_execute import ExecutionRequest, Production
from lovspor.forarbeider.publication_integrity import Verdict
from lovspor.forarbeider.publication_models import (
    PublicationTransaction,
    WithdrawalTransaction,
    instruction_signature_path,
    publication_for,
    withdrawal_signature_path,
)
from lovspor.forarbeider.publication_path_a import withdrawal_payload_of
from lovspor.forarbeider.publication_recovery_models import RecoveryReceipt
from lovspor.forarbeider.publication_remote import RemoteCommit, github_reader
from lovspor.forarbeider.publication_remote_recovery import recover
from lovspor.forarbeider.publication_sandbox import SimulatedCrash
from lovspor.forarbeider.publication_succession import succeed
from lovspor.forarbeider.release_limits import LimitsMaterial
from lovspor.forarbeider.remediation_ledger import remediation_of, remediations
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.version_release_models import digest_of
from lovspor.forarbeider.withdrawal_execute import PATH_B_REFUSED
from lovspor.forarbeider.withdrawal_integrity import (
    WITHDRAWAL_CHECKS,
    integrity,
    withdrawal_commit_holds,
    withdrawal_receipt,
)
from lovspor.forarbeider.withdrawal_models import (
    WithdrawalInstruction,
    WithdrawalManifestFile,
    WithdrawalRevocation,
)
from lovspor.forarbeider.withdrawal_recovery import WithdrawalRecoveryOutcome, recover_withdrawal
from tests.unit.forarbeider_authorization_support import sign as ssh_sign
from tests.unit.forarbeider_execution_support import APP, LEDGER_ID, NOW, make_rig, settings_for
from tests.unit.forarbeider_release_control_support import BOT, limits, policy_bytes, signed_by
from tests.unit.forarbeider_succession_support import operations_of
from tests.unit.test_forarbeider_fc9_withdrawal_authorize import _private
from tests.unit.test_forarbeider_fc9_withdrawal_execute import Sender, published
from tests.unit.test_forarbeider_fc9_withdrawal_v2 import SIGNED

pytestmark = pytest.mark.usefixtures("pre_mutation_recheck_passes")

SUCCESSOR = "synthetic-ledger-next"


@pytest.fixture
def sender(tmp_path: Path) -> Sender:
    return Sender(tmp_path)


def recovered(sender: Sender, **changes: Any) -> WithdrawalRecoveryOutcome:
    return recover_withdrawal(sender.request(**changes), sender.simulation())


def chain(sender: Sender) -> list[bytes]:
    return [raw for _, raw in publication_receipts.chain(sender.gate.workspace)]


def receipts(sender: Sender) -> list[RecoveryReceipt]:
    return publication_receipts.receipts(sender.gate.workspace)


def states(sender: Sender) -> list[str]:
    return [record.state for record in sender.records()]


def failed(receipt: RecoveryReceipt | None) -> set[str]:
    assert receipt is not None
    return {check.name for check in receipt.integrity_checks if check.status == "failed"}


# --- a clean withdrawal ------------------------------------------------------------------------


def test_a_published_withdrawal_is_receipted_once_as_authorized(sender: Sender) -> None:
    outcome = sender.execute()
    published(outcome)

    found = recovered(sender)

    receipt = found.receipt
    assert found.classification == "published_authorized" and receipt is not None
    content = sender.transaction.content
    assert receipt.commit == outcome.commit and receipt.ours and receipt.published
    assert receipt.transaction_id == sender.transaction.transaction_id
    assert receipt.release_manifest_sha256 == content.withdrawal_manifest_sha256
    assert receipt.parent == receipt.base_commit == content.publication.base_commit
    assert receipt.recovered_from_remote is False
    assert tuple(c.name for c in receipt.integrity_checks) == WITHDRAWAL_CHECKS
    assert all(c.status == "passed" for c in receipt.integrity_checks)
    assert receipt.bot_fingerprint is not None and receipt.manifest_signature_sha256 is not None
    assert outcome.attempt is not None and receipt.attempt_id == outcome.attempt.attempt_id
    assert withdrawal_receipt(receipt)
    assert receipts(sender) == [receipt]
    assert states(sender) == ["prepared_to_send", "published"]
    assert sender.latch() == ()
    assert len(sender.remediation_entries()) == 1


def test_a_receipted_withdrawal_is_unchanged_and_never_sent_again(sender: Sender) -> None:
    first = sender.execute()
    recovered(sender)

    again = sender.execute()

    assert (again.status, again.commit) == ("unchanged", first.commit)
    assert len(sender.github.calls) == 1 and len(sender.remediation_entries()) == 1


# --- crashes and a lost answer -----------------------------------------------------------------


def _dies(*_: Any) -> Any:
    raise SimulatedCrash


def test_a_crash_before_the_mutation_publishes_nothing_and_recovery_closes_the_attempt(
    sender: Sender, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(publication_path_a, "send", _dies)
    with pytest.raises(SimulatedCrash):
        sender.execute()
    monkeypatch.undo()
    assert states(sender) == ["prepared_to_send"]

    found = recovered(sender)

    assert (found.classification, found.receipt) == ("not_published", None)
    assert sender.github.calls == [] and sender.github.files == sender.base_tree
    assert states(sender) == ["prepared_to_send", "refused"]
    assert sender.records()[-1].reasons == ("recovered_not_published",)
    assert receipts(sender) == [] and sender.latch() == ()
    assert len(sender.remediation_entries()) == 1


def test_a_crash_after_the_mutation_is_recovered_once_from_the_remote(sender: Sender) -> None:
    sender.github.fault = "crash"
    with pytest.raises(SimulatedCrash):
        sender.execute()
    sender.github.fault = None
    assert states(sender) == ["prepared_to_send"]

    found = recovered(sender)

    receipt = found.receipt
    assert found.classification == "published_authorized" and receipt is not None
    assert receipt.recovered_from_remote is True
    assert receipt.commit == sender.github.head_oid
    assert states(sender) == ["prepared_to_send", "published"]
    assert sender.records()[-1].reasons == ("recovered_from_remote",)
    assert sender.records()[-1].commit == receipt.commit
    assert len(receipts(sender)) == 1 and len(sender.remediation_entries()) == 1
    assert len(sender.github.calls) == 1


def test_a_second_recovery_is_already_receipted_and_accounts_nothing_twice(
    sender: Sender,
) -> None:
    sender.github.fault = "crash"
    with pytest.raises(SimulatedCrash):
        sender.execute()
    sender.github.fault = None
    recovered(sender)
    held = (chain(sender), sender.records(), publication_ledger.entries(sender.gate.ledger))

    again = recovered(sender)

    assert again.classification == "already_receipted"
    assert again.receipt is not None
    assert canonical_text(again.receipt).encode() == held[0][0]
    assert (chain(sender), sender.records()) == held[:2]
    assert publication_ledger.entries(sender.gate.ledger) == held[2]
    assert len(sender.github.calls) == 1


def test_a_lost_answer_is_recovered_and_the_latch_is_never_cleared(sender: Sender) -> None:
    sender.github.fault = "lost"
    assert sender.execute().status == "outcome_unknown"
    sender.github.fault = None

    found = recovered(sender)

    assert found.classification == "published_authorized" and found.receipt is not None
    assert found.receipt.recovered_from_remote is True
    assert sender.latch() == ("outcome_unknown",)
    assert states(sender) == ["prepared_to_send", "outcome_unknown", "published"]
    assert len(sender.remediation_entries()) == 1
    assert sender.execute().status == "unchanged"
    assert len(sender.github.calls) == 1


def test_nothing_on_the_remote_closes_a_lost_answer_as_refused(sender: Sender) -> None:
    sender.github.fault = "lost"
    sender.execute()
    sender.github.fault = None
    sender.github.head_oid = sender.gate.base  # the endpoint lost the commit, not only the answer
    sender.github.commits.clear()

    found = recovered(sender)

    assert found.classification == "not_published"
    assert states(sender) == ["prepared_to_send", "outcome_unknown", "refused"]
    assert sender.latch() == ("outcome_unknown",)


# --- replays -----------------------------------------------------------------------------------


def _fold(sender: Sender) -> None:
    """The test's stand-in for the source catching up with the remote: one more commit."""
    desk = sender.gate.room.desk
    tree = sender.github.files
    removed = tuple(path for path in desk.base if path not in tree)
    changed = {path: data for path, data in tree.items() if desk.base.get(path) != data}
    desk.commit(changed, removed, "the remote's withdrawal")


def test_a_replay_after_publication_is_already_withdrawn_at_preparation(sender: Sender) -> None:
    published(sender.execute())
    recovered(sender)
    _fold(sender)
    room = sender.gate.room

    replay = room.prepare(room.request(sender.gate.record, sender.gate.request.remediation))

    assert (replay.status, replay.transaction) == ("already_withdrawn", None)
    proposal = room.desk.withdraw(sender.gate.record, base=sender.github.files)
    assert proposal.status == "already_withdrawn"


def test_a_replay_under_the_spent_authorization_is_refused_by_the_ledger(sender: Sender) -> None:
    published(sender.execute())
    recovered(sender)
    content = sender.transaction.content.model_copy(
        update={"instruction_signature_sha256": "e1" * 32}
    )
    other = WithdrawalTransaction(transaction_id=digest_of(content), content=content)
    gate = sender.gate
    operation = remediation_of(other, content.remediation_sha256, LEDGER_ID, NOW)

    with pytest.raises(ForarbeiderRefusedError, match="remediation_authorization_spent"):
        publication_ledger.remediate(gate.ledger, operation, gate.limits, (gate.anchoring(), _REPO))

    assert len(sender.remediation_entries()) == 1


_REPO = settings_for("A").repository


def _successor(sender: Sender) -> publication_ledger.BudgetLedger:
    """Seal the gate's ledger and open its successor under new owner-signed limits (M14)."""
    gate = sender.gate
    record = limits(limits_id="synthetic-limits-2")
    material = LimitsMaterial(records=(signed_by(record, gate.controller, LIMITS_NAMESPACE),))
    inputs = SimpleNamespace(
        policy=SimpleNamespace(policy=policy_bytes()), limits=material, settings=settings_for("A")
    )
    request: Any = SimpleNamespace(
        inputs=inputs,
        root=gate.root,
        ledger=gate.ledger,
        anchoring=gate.anchoring(),
        workspace=gate.workspace,
    )
    assert succeed(request, SUCCESSOR, NOW + timedelta(minutes=1)).status == "succeeded"
    return publication_ledger.BudgetLedger(gate.ledger.root, SUCCESSOR, gate.ledger.witness)


def test_a_replay_across_a_ledger_succession_is_stopped_by_the_register(sender: Sender) -> None:
    published(sender.execute())
    recovered(sender)
    successor = _successor(sender)
    assert remediations(publication_ledger.entries(successor)) == {}
    assert operations_of(successor) == ["genesis"]  # the spend is not carried over: the
    _fold(sender)  # ledger cannot stop the replay, the register must

    room = sender.gate.room
    replay = room.prepare(room.request(sender.gate.record, sender.gate.request.remediation))
    proposal = sender.gate.room.desk.withdraw(sender.gate.record, base=sender.github.files)

    assert (replay.status, replay.transaction) == ("already_withdrawn", None)
    assert proposal.status == "already_withdrawn"  # step 5: ``proposal_already_withdrawn``


# --- invalid integrity -------------------------------------------------------------------------


def _signatures(sender: Sender) -> tuple[bytes, bytes]:
    tree = sender.expected_tree()
    manifest = sender.transaction.content.withdrawal_manifest_sha256
    return tree[withdrawal_signature_path(manifest)], tree[instruction_signature_path(manifest)]


Edit = Callable[[dict[str, Any]], None]


def _post(sender: Sender, edit: Edit, transaction: WithdrawalTransaction | None = None) -> str:
    """Someone holding the App posts the withdrawal commit with ``edit`` applied to its files."""
    chosen = transaction or sender.transaction
    files = {
        i.path: (sender.gate.clone / i.path).read_bytes()
        for i in chosen.content.files
        if i.sha256 is not None
    }
    payload = withdrawal_payload_of(chosen, files, settings_for("A"), _signatures(sender))
    edit(payload["variables"]["input"]["fileChanges"])
    payload["variables"]["input"]["expectedHeadOid"] = sender.github.head_oid
    answer = sender.github.post(payload)
    return str(answer["data"]["createCommitOnBranch"]["commit"]["oid"])


def _put(changes: dict[str, Any], path: str, data: bytes) -> None:
    additions = [item for item in changes["additions"] if item["path"] != path]
    additions.append({"path": path, "contents": base64.b64encode(data).decode()})
    changes["additions"] = additions


def _manifest_path(sender: Sender) -> str:
    return sender.transaction.content.withdrawal_manifest_path


def _tampered_manifest(sender: Sender) -> Edit:
    raw = (sender.gate.clone / _manifest_path(sender)).read_bytes()
    return lambda changes: _put(changes, _manifest_path(sender), raw.replace(b"privacy", b"other"))


def _bad_bot_signature(sender: Sender) -> Edit:
    raw = (sender.gate.clone / _manifest_path(sender)).read_bytes()
    forged = ssh_sign(sender.gate.stranger, raw, RELEASE_NAMESPACE)
    sha = sender.transaction.content.withdrawal_manifest_sha256
    return lambda changes: _put(changes, withdrawal_signature_path(sha), forged)


def _extra_file(_: Sender) -> Edit:
    return lambda changes: _put(changes, "extra/file.txt", b"not the withdrawal\n")


def _missing_deletion(_: Sender) -> Edit:
    return lambda changes: changes.update(deletions=[])


def _bot_signature_dropped(sender: Sender) -> Edit:
    sha = sender.transaction.content.withdrawal_manifest_sha256
    return lambda changes: changes.update(
        additions=[i for i in changes["additions"] if i["path"] != withdrawal_signature_path(sha)]
    )


@pytest.mark.parametrize(
    ("make", "check"),
    [
        (_tampered_manifest, "withdrawal_manifest"),
        (_bad_bot_signature, "ar6_withdrawal_manifest_signature"),
        (_extra_file, "files"),
        (_missing_deletion, "files"),
        (_bot_signature_dropped, "files"),
    ],
)
def test_an_invalid_withdrawal_commit_halts_and_latches(
    sender: Sender, make: Callable[[Sender], Edit], check: str
) -> None:
    oid = _post(sender, make(sender))

    found = recovered(sender)

    assert found.classification == "halted_integrity_failed"
    assert found.receipt is not None and found.receipt.commit == oid and found.receipt.ours
    assert check in failed(found.receipt)
    assert not withdrawal_receipt(found.receipt)
    assert f"halted_integrity_failed:{oid}" in sender.latch()


def _owner_signed_by_stranger(sender: Sender) -> WithdrawalTransaction:
    """The transaction as if it bound a stranger's instruction signature, which it publishes."""
    forged = ssh_sign(sender.gate.stranger, sender.gate.record, POLICY_NAMESPACE)
    content = sender.transaction.content.model_copy(
        update={"instruction_signature_sha256": sha256(forged).hexdigest()}
    )
    sha = content.withdrawal_manifest_sha256
    transaction = WithdrawalTransaction(transaction_id=digest_of(content), content=content)
    _post(
        sender, lambda changes: _put(changes, instruction_signature_path(sha), forged), transaction
    )
    return transaction


def test_an_owner_signature_that_does_not_verify_halts(sender: Sender) -> None:
    transaction = _owner_signed_by_stranger(sender)
    inputs = sender.gate.inputs(transaction=transaction)

    found = recover_withdrawal(sender.request(inputs=inputs), sender.simulation())

    assert found.classification == "halted_integrity_failed"
    assert failed(found.receipt) == {"instruction_signature"}
    assert found.receipt is not None
    reasons = next(c for c in found.receipt.integrity_checks if c.name == "instruction_signature")
    assert reasons.reasons[0].startswith("instruction_signature:")
    assert any(r.startswith("halted_integrity_failed:") for r in sender.latch())


def test_an_owner_signature_not_the_transactions_halts(sender: Sender) -> None:
    forged = ssh_sign(sender.gate.stranger, sender.gate.record, POLICY_NAMESPACE)
    sha = sender.transaction.content.withdrawal_manifest_sha256
    _post(sender, lambda changes: _put(changes, instruction_signature_path(sha), forged))

    found = recovered(sender)

    assert found.classification == "halted_integrity_failed"
    assert failed(found.receipt) == {"instruction_signature"}
    assert found.receipt is not None
    held = next(c for c in found.receipt.integrity_checks if c.name == "instruction_signature")
    assert held.reasons == ("instruction_signature_not_the_transactions",)


def test_a_foreign_commit_after_the_base_halts(sender: Sender) -> None:
    oid = sender.github.advance({"note.txt": b"someone\n"}, ("note", ""), (APP, True))

    found = recovered(sender)

    assert found.classification == "halted_foreign_commit"
    assert found.receipt is not None and not found.receipt.ours
    assert {"message", "files", "withdrawal_manifest"} <= failed(found.receipt)
    assert found.receipt.authorization_reasons == ("not_a_pipeline_commit",)
    assert sender.latch() == (f"halted_foreign_commit:{oid}",)


def test_a_second_commit_after_a_published_withdrawal_is_foreign(sender: Sender) -> None:
    published(sender.execute())
    oid = sender.github.advance({"note.txt": b"someone\n"}, ("note", ""), (APP, True))

    found = recovered(sender)

    assert found.classification == "halted_foreign_commit"
    assert [r.classification for r in receipts(sender)] == [
        "published_authorized",
        "halted_foreign_commit",
    ]
    assert sender.latch() == (f"halted_foreign_commit:{oid}",)


def test_a_commit_not_signed_by_the_app_halts(sender: Sender) -> None:
    oid = _post(sender, lambda _: None)
    sender.github.commits[oid] = replace(sender.github.commits[oid], verified=False)

    found = recovered(sender)

    assert found.classification == "halted_integrity_failed"
    assert failed(found.receipt) == {"signature_class"}


def test_a_halted_commit_is_receipted_once_and_earlier_receipts_stay_byte_identical(
    sender: Sender,
) -> None:
    _post(sender, _extra_file(sender))
    recovered(sender)
    before = chain(sender)

    again = recovered(sender)

    assert again.classification == "already_receipted"
    assert chain(sender) == before


# --- release recovery meeting a withdrawal commit ----------------------------------------------


def _release_on(
    sender: Sender, tmp: Path, *, same_root: bool = True, witnessed: bool = True
) -> ExecutionRequest:
    """A release transaction on the withdrawal's base, sharing its workspace, remote and witness.

    One pipeline has one trust root: by default the release trusts the withdrawal's.
    """
    rig = make_rig(_private(tmp / "rig"), "A")
    content = rig.transaction.content.model_copy(
        update={"publication": publication_for("A", sender.gate.base)}
    )
    transaction = PublicationTransaction(transaction_id=digest_of(content), content=content)
    settings = sender.gate.inputs().settings if same_root else rig.inputs.settings
    inputs = rig.inputs._replace(transaction=transaction, settings=settings)
    root = sender.gate.root if same_root else rig.root
    workspace = sender.gate.workspace
    anchoring = sender.gate.anchoring() if witnessed else None
    return rig.request(
        inputs=inputs,
        root=root,
        workspace=workspace,
        anchoring=anchoring,
        ledger=sender.gate.ledger,
    )


def test_release_recovery_skips_a_receipted_withdrawal(sender: Sender, tmp_path: Path) -> None:
    published(sender.execute())
    recovered(sender)
    before = (chain(sender), sender.latch())
    release = _release_on(sender, tmp_path)

    found = recover(release, sender.simulation())

    assert (found.classification, found.receipt) == ("not_published", None)
    assert (chain(sender), sender.latch()) == before


def test_release_recovery_halts_on_a_withdrawal_its_root_cannot_verify(
    sender: Sender, tmp_path: Path
) -> None:
    """The receipt alone never suffices: the remote commit is re-derived against the root."""
    outcome = sender.execute()
    published(outcome)
    recovered(sender)
    release = _release_on(sender, tmp_path, same_root=False)

    found = recover(release, sender.simulation())

    assert found.classification == "halted_foreign_commit"


def test_release_recovery_halts_on_a_halted_withdrawal(sender: Sender, tmp_path: Path) -> None:
    """A withdrawal its own recovery halted on (unknown authorization) is not passed over."""
    oid = _post(sender, lambda _: None)
    assert recovered(sender).classification == "published_authorization_unknown"
    release = _release_on(sender, tmp_path)

    found = recover(release, sender.simulation())

    assert found.classification == "halted_foreign_commit"
    assert found.receipt is not None and found.receipt.commit == oid


def test_release_recovery_halts_on_an_unreceipted_withdrawal(
    sender: Sender, tmp_path: Path
) -> None:
    outcome = sender.execute()
    published(outcome)
    before = chain(sender)
    release = _release_on(sender, tmp_path)

    found = recover(release, sender.simulation())

    assert found.classification == "halted_foreign_commit"
    assert f"halted_foreign_commit:{outcome.commit}" in sender.latch()
    assert chain(sender)[: len(before)] == before


def test_release_recovery_halts_on_a_withdrawal_whose_receipt_is_a_halt(
    sender: Sender, tmp_path: Path
) -> None:
    oid = _post(sender, _extra_file(sender))
    recovered(sender)
    before = chain(sender)
    release = _release_on(sender, tmp_path)

    found = recover(release, sender.simulation())

    assert found.classification == "halted_foreign_commit"
    assert found.receipt is not None and found.receipt.commit == oid
    assert sender.latch() == (f"halted_integrity_failed:{oid}",)  # set once, never replaced
    assert chain(sender)[: len(before)] == before  # the withdrawal's halt is never relabelled
    assert len(chain(sender)) == len(before) + 1


# --- the withdrawal commit class, check by check -----------------------------------------------


def _genuine(sender: Sender) -> RemoteCommit:
    outcome = sender.execute()
    published(outcome)
    assert outcome.commit is not None
    commit = github_reader(sender.github, settings_for("A")).commit(outcome.commit)
    assert commit is not None
    return commit


def _failing(
    sender: Sender, commit: RemoteCommit, transaction: WithdrawalTransaction | None = None
) -> dict[str, tuple[str, ...]]:
    inputs = sender.gate.inputs(transaction=transaction or sender.transaction)
    found = integrity(commit, inputs, (sender.gate.root, NOW))
    assert tuple(c.name for c in found.checks) == WITHDRAWAL_CHECKS
    return {c.name: c.reasons for c in found.checks if c.status == "failed"}


def _with(commit: RemoteCommit, **files: bytes | None) -> RemoteCommit:
    return commit._replace(files={**commit.files, **files})


def _without(commit: RemoteCommit, path: str) -> RemoteCommit:
    return commit._replace(files={p: d for p, d in commit.files.items() if p != path})


def _removed(sender: Sender) -> str:
    return next(i.path for i in sender.transaction.content.files if i.sha256 is None)


def _written(sender: Sender) -> str:
    return next(
        i.path
        for i in sender.transaction.content.files
        if i.sha256 is not None and i.role != "withdrawal_manifest"
    )


def test_the_genuine_commit_passes_every_check(sender: Sender) -> None:
    assert _failing(sender, _genuine(sender)) == {}


def test_a_commit_whose_parent_is_not_the_base_fails_ancestry(sender: Sender) -> None:
    commit = _genuine(sender)._replace(parents=("f" * 40,))

    assert _failing(sender, commit) == {"ancestry": ("parent_not_the_base",)}


def test_a_commit_github_did_not_verify_fails_the_signature_class(sender: Sender) -> None:
    commit = _genuine(sender)._replace(signature_reasons=("github_signature_not_verified",))

    assert _failing(sender, commit) == {"signature_class": ("github_signature_not_verified",)}


def test_a_path_b_withdrawal_fails_the_signature_class(sender: Sender) -> None:
    commit = _genuine(sender)
    content = sender.transaction.content
    path_b = content.model_copy(update={"publication": publication_for("B", sender.gate.base)})
    transaction = WithdrawalTransaction(transaction_id=digest_of(path_b), content=path_b)

    found = _failing(sender, commit, transaction)

    assert found["signature_class"] == ("withdrawal_not_path_a",)


def test_another_message_fails_the_message(sender: Sender) -> None:
    commit = _genuine(sender)._replace(headline="forarbeider withdrawal " + "0" * 64)

    assert _failing(sender, commit) == {"message": ("message_not_the_transactions",)}


@pytest.mark.parametrize(
    ("change", "reasons"),
    [
        (lambda s, c: _with(c, **{"extra/file.txt": b"x"}), ("files_not_the_proposal",)),
        (lambda s, c: _without(c, _removed(s)), ("files_not_the_proposal",)),
        (lambda s, c: _with(c, **{_removed(s): b"kept"}), ("removal_not_deleted",)),
        (lambda s, c: _with(c, **{_written(s): b"edited"}), ("file_bytes_not_the_proposal",)),
        (lambda s, c: _with(c, **{_written(s): None}), ("file_bytes_not_the_proposal",)),
    ],
)
def test_changed_paths_and_bytes_fail_the_files(
    sender: Sender, change: Callable[[Sender, RemoteCommit], RemoteCommit], reasons: tuple[str, ...]
) -> None:
    found = _failing(sender, change(sender, _genuine(sender)))

    assert found["files"] == reasons
    assert set(found) == {"files"}


def _manifest_of(sender: Sender) -> WithdrawalManifestFile:
    raw = (sender.gate.clone / _manifest_path(sender)).read_bytes()
    return WithdrawalManifestFile.model_validate_json(raw)


def _carrying(
    sender: Sender, commit: RemoteCommit, raw: bytes, **content: Any
) -> tuple[RemoteCommit, WithdrawalTransaction]:
    """The commit and a transaction both carrying ``raw`` as the withdrawal manifest."""
    held = sender.transaction.content
    sha = sha256(raw).hexdigest()
    path = f"withdrawals/{sha}.json"
    files = tuple(
        i.model_copy(update={"path": path, "sha256": sha, "size_bytes": len(raw)})
        if i.role == "withdrawal_manifest"
        else i
        for i in held.files
    )
    counts = held.counts.model_copy(update={"bytes": sum(i.size_bytes or 0 for i in files)})
    fields = {
        "withdrawal_manifest_sha256": sha,
        "withdrawal_manifest_path": path,
        "files": files,
        "counts": counts,
    }
    changed = held.model_copy(update=fields | content)
    transaction = WithdrawalTransaction(transaction_id=digest_of(changed), content=changed)
    moved = _without(commit, held.withdrawal_manifest_path)
    companions = {
        withdrawal_signature_path(sha): commit.files[
            withdrawal_signature_path(held.withdrawal_manifest_sha256)
        ],
        instruction_signature_path(sha): commit.files[
            instruction_signature_path(held.withdrawal_manifest_sha256)
        ],
    }
    for old in (
        withdrawal_signature_path(held.withdrawal_manifest_sha256),
        instruction_signature_path(held.withdrawal_manifest_sha256),
    ):
        moved = _without(moved, old)
    return _with(moved, **{path: raw}, **companions), transaction


def _manifest_reasons(sender: Sender, raw: bytes, **content: Any) -> tuple[str, ...]:
    commit, transaction = _carrying(sender, _genuine(sender), raw, **content)
    return _failing(sender, commit, transaction).get("withdrawal_manifest", ())


def test_a_second_withdrawal_manifest_fails_the_manifest(sender: Sender) -> None:
    commit = _with(_genuine(sender), **{f"withdrawals/{'0' * 64}.json": b"{}"})

    found = _failing(sender, commit)

    assert found["withdrawal_manifest"] == ("manifest_not_the_one_withdrawal_file",)


def test_manifest_bytes_not_the_transactions_fail_the_manifest(sender: Sender) -> None:
    commit = _genuine(sender)
    raw = commit.files[_manifest_path(sender)] or b""

    found = _failing(sender, _with(commit, **{_manifest_path(sender): raw + b"\n"}))

    assert found["withdrawal_manifest"] == ("manifest_digest_mismatch",)


def test_a_non_canonical_manifest_fails_the_manifest(sender: Sender) -> None:
    raw = canonical_text(_manifest_of(sender)).encode() + b"\n"

    assert _manifest_reasons(sender, raw) == ("manifest_not_canonical",)


def test_a_manifest_listing_other_files_fails_the_manifest(sender: Sender) -> None:
    manifest = _manifest_of(sender)
    raw = canonical_text(manifest.model_copy(update={"files": manifest.files[1:]})).encode()

    assert _manifest_reasons(sender, raw) == ("manifest_files_not_the_transactions",)


def test_a_manifest_naming_another_instruction_fails_the_manifest(sender: Sender) -> None:
    manifest = _manifest_of(sender)
    raw = canonical_text(manifest.model_copy(update={"instruction_sha256": "0" * 64})).encode()

    assert "manifest_instruction_mismatch" in _manifest_reasons(sender, raw)


def test_a_bot_signature_not_on_the_manifest_fails_ar6(sender: Sender) -> None:
    commit = _genuine(sender)
    sha = sender.transaction.content.withdrawal_manifest_sha256
    forged = ssh_sign(
        sender.gate.stranger, commit.files[_manifest_path(sender)] or b"", RELEASE_NAMESPACE
    )

    found = _failing(sender, _with(commit, **{withdrawal_signature_path(sha): forged}))

    assert set(found) == {"ar6_withdrawal_manifest_signature"}


def test_a_missing_owner_signature_fails_the_instruction_signature(sender: Sender) -> None:
    commit = _genuine(sender)
    sha = sender.transaction.content.withdrawal_manifest_sha256

    found = _failing(sender, _with(commit, **{instruction_signature_path(sha): b""}))

    assert found["instruction_signature"] == ("instruction_signature_not_published",)


def test_an_owner_signature_on_another_instruction_fails_the_instruction_signature(
    sender: Sender,
) -> None:
    """The manifest carries another owner-signed instruction under this instruction's digest."""
    desk = sender.gate.room.desk
    other = desk.instruction(1, instruction_id="synthetic-withdrawal-2")
    signature = ssh_sign(desk.owner, other, POLICY_NAMESPACE)
    manifest = _manifest_of(sender)
    instruction = WithdrawalInstruction.model_validate_json(other)
    raw = canonical_text(manifest.model_copy(update={"instruction": instruction})).encode()
    commit, transaction = _carrying(
        sender,
        _genuine(sender),
        raw,
        instruction_signature_sha256=sha256(signature).hexdigest(),
    )
    sha = transaction.content.withdrawal_manifest_sha256
    commit = _with(commit, **{instruction_signature_path(sha): signature})

    found = _failing(sender, commit, transaction)

    assert found["instruction_signature"] == ("instruction_not_the_manifests",)


def test_a_key_revoked_since_does_not_fail_integrity(sender: Sender) -> None:
    commit = _genuine(sender)
    gate = sender.gate
    revoked = gate.root_of(
        gate.room.tmp / "revoked-since", (gate.room.desk.owner, gate.room.desk.bot)
    )

    found = integrity(commit, gate.inputs(), (revoked, NOW))

    assert all(c.status == "passed" for c in found.checks)


# --- the authorization, from the attempt record ------------------------------------------------


def test_a_withdrawal_no_attempt_recorded_is_published_authorization_unknown(
    sender: Sender,
) -> None:
    oid = _post(sender, lambda _: None)

    found = recovered(sender)

    assert found.classification == "published_authorization_unknown"
    assert found.receipt is not None and found.receipt.published
    assert found.receipt.authorization_reasons == ("attempt_record_missing",)
    assert sender.latch() == (f"published_authorization_unknown:{oid}",)
    assert not withdrawal_receipt(found.receipt)  # halted on: never one to pass over


def test_a_bot_revoked_since_is_published_authorization_unknown(sender: Sender) -> None:
    published(sender.execute())
    gate = sender.gate
    revoked = gate.root_of(gate.room.tmp / "revoked-bot", (gate.room.desk.bot,))

    found = recovered(sender, root=revoked, anchoring=gate.anchoring(root=revoked))

    assert found.classification == "published_authorization_unknown"
    assert found.receipt is not None
    assert found.receipt.authorization_reasons == ("untimed_key_revocation",)
    assert found.receipt.integrity == "integrity_verified"


def test_an_instruction_revoked_before_the_attempt_is_published_unauthorized(
    sender: Sender,
) -> None:
    published(sender.execute())
    withdrawal = sender.gate.request.withdrawal._replace(revocations=(_revocation(sender),))

    found = recover_withdrawal(sender.offered(withdrawal=withdrawal), sender.simulation())

    assert found.classification == "published_unauthorized"
    assert found.receipt is not None
    assert found.receipt.authorization_reasons == ("remediation_not_valid_at_attempt",)
    assert any(r.startswith("published_unauthorized:") for r in sender.latch())


def test_a_revocation_signed_after_the_publication_does_not_count(sender: Sender) -> None:
    published(sender.execute())
    later = _revocation(sender, NOW + timedelta(hours=1))
    withdrawal = sender.gate.request.withdrawal._replace(revocations=(later,))

    found = recover_withdrawal(sender.offered(withdrawal=withdrawal), sender.simulation())

    assert found.classification == "published_authorized"


def test_an_owner_stop_permitted_by_the_remediation_is_authorized(tmp_path: Path) -> None:
    sender = Sender(tmp_path, ("owner_stop",))
    sender.gate.stop()
    published(sender.execute())

    found = recovered(sender)

    assert found.classification == "published_authorized"


def _revocation(sender: Sender, at: Any = None) -> SignedRecord:
    record = canonical_text(
        WithdrawalRevocation(
            instruction_sha256=sha256(sender.gate.record).hexdigest(),
            signer_principal="owner",
            signed_at=at or SIGNED,
        )
    ).encode()
    return SignedRecord(record, ssh_sign(sender.gate.room.desk.owner, record, POLICY_NAMESPACE))


# --- the route ---------------------------------------------------------------------------------


def test_recovery_refuses_path_b_and_production(sender: Sender) -> None:
    content = sender.transaction.content
    path_b = content.model_copy(update={"publication": publication_for("B", sender.gate.base)})
    transaction = WithdrawalTransaction(transaction_id=digest_of(path_b), content=path_b)
    inputs = sender.gate.inputs(transaction=transaction, settings=settings_for("B"))

    with pytest.raises(ForarbeiderRefusedError, match=PATH_B_REFUSED):
        recover_withdrawal(sender.request(inputs=inputs), sender.simulation())
    with pytest.raises(ForarbeiderRefusedError, match="recovery_needs_a_sandboxed_adapter"):
        recover_withdrawal(sender.request(), Production())
    assert receipts(sender) == []


def test_a_history_that_cannot_be_read_halts_without_a_receipt(sender: Sender) -> None:
    sender.github.head_oid = "f" * 40  # main names a commit the remote cannot show

    found = recovered(sender)

    assert (found.classification, found.receipt) == ("halted_history_unverifiable", None)
    assert receipts(sender) == []
    assert len(sender.latch()) == 1
    assert sender.latch()[0].startswith("remote_history_unverifiable:")


def test_a_missing_bot_signature_fails_ar6_as_not_published(sender: Sender) -> None:
    commit = _genuine(sender)
    sha = sender.transaction.content.withdrawal_manifest_sha256

    found = _failing(sender, _without(commit, withdrawal_signature_path(sha)))

    assert found["ar6_withdrawal_manifest_signature"] == ("manifest_signature_not_published",)


def test_the_same_withdrawal_again_after_its_publication_is_foreign(sender: Sender) -> None:
    """A second commit naming this withdrawal, on top of its publication, is never ours."""
    published(sender.execute())
    oid = _post(sender, lambda _: None)  # the same message and files, on the new head

    recovered(sender)

    second = receipts(sender)[-1]
    assert second.commit == oid
    assert (second.classification, second.ours) == ("halted_foreign_commit", False)
    assert sender.latch() == (f"halted_foreign_commit:{oid}",)


# --- review P2: what lets release recovery pass over a withdrawal commit -----------------------


def _receipted(sender: Sender) -> tuple[RemoteCommit, RecoveryReceipt]:
    """The genuine published withdrawal commit and its ``published_authorized`` receipt."""
    commit = _genuine(sender)
    assert recovered(sender).classification == "published_authorized"
    receipt = next(r for r in receipts(sender) if r.commit == commit.oid)
    return commit, receipt


def _holds(sender: Sender, commit: RemoteCommit, receipt: RecoveryReceipt) -> bool:
    return withdrawal_commit_holds(commit, receipt, sender.gate.root, BOT)


def test_the_genuine_receipted_withdrawal_commit_holds(sender: Sender) -> None:
    commit, receipt = _receipted(sender)

    assert _holds(sender, commit, receipt)


@pytest.mark.parametrize(
    "edit",
    [
        "unrelated_file_changed",
        "removal_not_deleted",
        "written_bytes_changed",
        "instruction_signature_dropped",
        "instruction_signature_forged",
        "not_verified_by_github",
    ],
)
def test_a_withdrawal_commit_carrying_more_or_less_than_its_manifest_does_not_hold(
    sender: Sender, edit: str
) -> None:
    commit, receipt = _receipted(sender)
    sha = receipt.release_manifest_sha256
    owner = instruction_signature_path(sha)
    edits: dict[str, Callable[[], RemoteCommit]] = {
        "unrelated_file_changed": lambda: _with(
            commit, **{"documents/regjeringen-9000002.md": b"rewritten\n"}
        ),
        "removal_not_deleted": lambda: _with(commit, **{_removed(sender): b"kept\n"}),
        "written_bytes_changed": lambda: _with(commit, **{_written(sender): b"edited\n"}),
        "instruction_signature_dropped": lambda: _without(commit, owner),
        "instruction_signature_forged": lambda: _with(
            commit, **{owner: ssh_sign(sender.gate.stranger, b"other", POLICY_NAMESPACE)}
        ),
        "not_verified_by_github": lambda: commit._replace(signature_reasons=("unsigned",)),
    }

    assert not _holds(sender, edits[edit](), receipt)


def test_release_recovery_without_a_witness_passes_no_withdrawal_over(
    sender: Sender, tmp_path: Path
) -> None:
    """Unwitnessed, the receipt store proves nothing: the withdrawal commit is foreign."""
    outcome = sender.execute()
    published(outcome)
    assert recovered(sender).classification == "published_authorized"
    release = _release_on(sender, tmp_path, witnessed=False)

    found = recover(release, sender.simulation())

    assert found.classification == "halted_foreign_commit"
    assert found.receipt is not None and found.receipt.commit == outcome.commit


# --- review P2-2: a receipt settlement anchors is not proof of its authorization ---------------


def _pending_receipt(sender: Sender, monkeypatch: pytest.MonkeyPatch) -> None:
    """Withdrawal recovery appends its receipt locally, then dies before anchoring it (AR5b)."""
    append = publication_receipts.append

    def appended_then_dies(workspace: Path, receipt: RecoveryReceipt) -> None:
        append(workspace, receipt)
        raise SimulatedCrash

    with monkeypatch.context() as patch:
        patch.setattr(publication_receipts, "append", appended_then_dies)
        with pytest.raises(SimulatedCrash):
            recovered(sender)


def test_a_settled_receipt_claiming_an_unproved_authorization_passes_nothing_over(
    sender: Sender, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Posted without the pipeline: no ``prepared_to_send``, no remediation spend on the ledger.

    The receipt is structurally valid and claims ``authorized`` (here: its
    classifier is mistaken); settlement anchors it, which proves its chain,
    never its authorization.
    """
    oid = _post(sender, lambda _: None)
    authorized = Verdict("authorized", (), None)
    with monkeypatch.context() as patch:
        patch.setattr(withdrawal_recovery, "authorization", lambda *_: authorized)
        _pending_receipt(sender, monkeypatch)
    assert [r.classification for r in receipts(sender)] == ["published_authorized"]
    release = _release_on(sender, tmp_path)

    found = recover(release, sender.simulation())

    assert found.classification == "halted_foreign_commit"
    assert found.receipt is not None and found.receipt.commit == oid


def test_a_genuine_crash_pending_receipt_still_passes_its_withdrawal_over(
    sender: Sender, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    published(sender.execute())
    _pending_receipt(sender, monkeypatch)
    before = chain(sender)
    release = _release_on(sender, tmp_path)

    found = recover(release, sender.simulation())

    assert (found.classification, found.receipt) == ("not_published", None)
    assert chain(sender) == before


def test_a_spend_without_the_attempt_that_prepared_this_commit_passes_nothing_over(
    sender: Sender, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ledger spend binds a transaction; only its witnessed attempt binds the commit.

    The remediation is spent for the transaction, but no ``prepared_to_send``
    of it names this commit's manifest on this parent: the pipeline never sent it.
    """
    sender.gate.remediate(sender.transaction)
    oid = _post(sender, lambda _: None)
    authorized = Verdict("authorized", (), None)
    with monkeypatch.context() as patch:
        patch.setattr(withdrawal_recovery, "authorization", lambda *_: authorized)
        _pending_receipt(sender, monkeypatch)
    release = _release_on(sender, tmp_path)

    found = recover(release, sender.simulation())

    assert found.classification == "halted_foreign_commit"
    assert found.receipt is not None and found.receipt.commit == oid


# --- review round 3: the attempt evidence is the relevant attempt, and it did not fail --------


def _forged(sender: Sender, monkeypatch: pytest.MonkeyPatch, pick: int = -1, **change: Any) -> None:
    """A misleading pending ``published_authorized`` receipt naming a witnessed attempt.

    ``pick`` chooses which ``prepared_to_send`` it names (the last by default);
    ``change`` alters what the receipt says of it.
    """

    def claimed(inputs: Any, root: Any, records: list[Any], event_at: Any) -> Verdict:
        prepared = [r for r in records if r.state == "prepared_to_send"]
        attempt = prepared[pick].model_copy(update=change) if prepared else None
        return Verdict("authorized", (), attempt)

    with monkeypatch.context() as patch:
        patch.setattr(withdrawal_recovery, "authorization", claimed)
        _pending_receipt(sender, monkeypatch)


def _passed_over(sender: Sender, tmp_path: Path) -> bool:
    found = recover(_release_on(sender, tmp_path), sender.simulation())
    assert found.classification in ("not_published", "halted_foreign_commit")
    return found.classification == "not_published"


def _refused_attempt(sender: Sender) -> None:
    github = sender.github
    github.reported_head, github.head_oid = sender.gate.base, "f" * 40  # main moved under us
    assert sender.execute().status == "refused"
    github.reported_head, github.head_oid = None, sender.gate.base


def test_a_commit_posted_after_a_refused_attempt_is_not_passed_over(
    sender: Sender, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Case 1: spend and ``prepared_to_send`` anchored, then an anchored ``refused``."""
    _refused_attempt(sender)
    assert states(sender) == ["prepared_to_send", "refused"]
    _post(sender, lambda _: None)
    _forged(sender, monkeypatch)

    assert not _passed_over(sender, tmp_path)


def test_an_older_refused_attempt_never_stands_for_the_later_one(
    sender: Sender, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Case 2: the receipt names the first, refused attempt; a later attempt exists."""
    _refused_attempt(sender)
    monkeypatch.setattr(publication_path_a, "send", _dies)
    with pytest.raises(SimulatedCrash):
        sender.execute()
    monkeypatch.undo()
    assert states(sender) == ["prepared_to_send", "refused", "prepared_to_send"]
    _post(sender, lambda _: None)
    _forged(sender, monkeypatch, pick=0)

    assert not _passed_over(sender, tmp_path)


@pytest.mark.parametrize(
    "change",
    [{"attempt_id": "0" * 64}, {"recorded_at": NOW - timedelta(hours=1)}],
    ids=["attempt_id", "attempt_at"],
)
def test_a_receipt_contradicting_the_witnessed_attempt_is_not_passed_over(
    sender: Sender, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: dict[str, Any]
) -> None:
    """Case 3: the attempt the receipt names is not the one the witness holds."""
    sender.github.fault = "crash"
    with pytest.raises(SimulatedCrash):
        sender.execute()
    sender.github.fault = None
    _forged(sender, monkeypatch, **change)

    assert not _passed_over(sender, tmp_path)


def test_a_pending_spend_passes_nothing_over(
    sender: Sender, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Case 4a: the remediation entry is written but never anchored; nothing was sent."""
    with monkeypatch.context() as patch:
        patch.setattr(publication_ledger, "anchor_pending", _dies)
        with pytest.raises(SimulatedCrash):
            sender.execute()
    assert len(sender.remediation_entries()) == 1 and states(sender) == []
    _post(sender, lambda _: None)
    _forged(sender, monkeypatch)

    assert not _passed_over(sender, tmp_path)


def test_a_pending_prepared_attempt_passes_nothing_over(
    sender: Sender, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Case 4b: ``prepared_to_send`` written, never anchored; the send never ran.

    Withdrawal recovery's own settlement (AR5b) anchors it afterwards: that
    anchoring is not evidence that the attempt was ever sent.
    """
    append = publication_attempts.append

    def appended_then_dies(workspace: Path, record: Any) -> None:
        append(workspace, record)
        if record.state == "prepared_to_send":
            raise SimulatedCrash

    with monkeypatch.context() as patch:
        patch.setattr(publication_attempts, "append", appended_then_dies)
        with pytest.raises(SimulatedCrash):
            sender.execute()
    assert states(sender) == ["prepared_to_send"] and sender.github.calls == []
    _post(sender, lambda _: None)
    _forged(sender, monkeypatch)

    assert not _passed_over(sender, tmp_path)


@pytest.mark.parametrize("fault", ["crash", "lost", None])
def test_a_genuine_withdrawal_is_still_passed_over(
    sender: Sender, tmp_path: Path, fault: str | None
) -> None:
    """Case 5: crash after the mutation, a lost answer, and a plain published withdrawal."""
    sender.github.fault = fault
    if fault == "crash":
        with pytest.raises(SimulatedCrash):
            sender.execute()
    else:
        sender.execute()
    sender.github.fault = None
    assert recovered(sender).classification == "published_authorized"

    assert _passed_over(sender, tmp_path)


def test_a_crash_before_the_prepared_record_is_anchored_is_closed_once_as_unsent(
    sender: Sender, monkeypatch: pytest.MonkeyPatch
) -> None:
    append = publication_attempts.append

    def appended_then_dies(workspace: Path, record: Any) -> None:
        append(workspace, record)
        if record.state == "prepared_to_send":
            raise SimulatedCrash

    with monkeypatch.context() as patch:
        patch.setattr(publication_attempts, "append", appended_then_dies)
        with pytest.raises(SimulatedCrash):
            sender.execute()

    found = recovered(sender)

    assert (found.classification, found.receipt) == ("not_published", None)
    assert states(sender) == ["prepared_to_send", "refused"]
    assert sender.records()[-1].reasons == ("recovered_not_sent",)
    assert sender.github.calls == [] and receipts(sender) == []
    assert recovered(sender).classification == "not_published"
    assert states(sender) == ["prepared_to_send", "refused"]  # closed once


@pytest.mark.parametrize("refusal", ["refused", "unsent"])
def test_withdrawal_recovery_never_authorizes_a_commit_after_its_attempt_failed(
    sender: Sender, monkeypatch: pytest.MonkeyPatch, refusal: str
) -> None:
    """Round 3, withdrawal recovery's own class: a failed attempt published nothing.

    ``refused``: GitHub refused the send (anchored). ``unsent``: the
    ``prepared_to_send`` was never anchored, so recovery closed it unsent. A
    commit posted afterwards outside the pipeline is not that attempt's.
    """
    if refusal == "refused":
        _refused_attempt(sender)
    else:
        append = publication_attempts.append

        def appended_then_dies(workspace: Path, record: Any) -> None:
            append(workspace, record)
            if record.state == "prepared_to_send":
                raise SimulatedCrash

        with monkeypatch.context() as patch:
            patch.setattr(publication_attempts, "append", appended_then_dies)
            with pytest.raises(SimulatedCrash):
                sender.execute()
        assert recovered(sender).classification == "not_published"
    oid = _post(sender, lambda _: None)

    found = recovered(sender)

    assert found.classification == "published_unauthorized"
    assert found.receipt is not None and found.receipt.commit == oid
    assert found.receipt.authorization_reasons == ("attempt_failed",)
    assert sender.latch() == (f"published_unauthorized:{oid}",)


def test_the_unsent_disposition_survives_recovery_interrupted_twice(
    sender: Sender, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round 4: recovery itself dies before settling, then between settling and closing.

    Once settled, the anchored ``prepared_to_send`` alone reads like a crash
    after the mutation; the unsent disposition must survive both interruptions.
    """
    append = publication_attempts.append

    def appended_then_dies(workspace: Path, record: Any) -> None:
        append(workspace, record)
        if record.state == "prepared_to_send":
            raise SimulatedCrash

    with monkeypatch.context() as patch:
        patch.setattr(publication_attempts, "append", appended_then_dies)
        with pytest.raises(SimulatedCrash):
            sender.execute()
    for dies_at in ("_settle_pending", "_attempt"):
        with monkeypatch.context() as patch:
            patch.setattr(withdrawal_recovery, dies_at, _dies)
            with pytest.raises(SimulatedCrash):
                recovered(sender)
    assert states(sender) == ["prepared_to_send"] and sender.github.calls == []
    oid = _post(sender, lambda _: None)

    found = recovered(sender)

    assert states(sender)[:2] == ["prepared_to_send", "refused"]
    assert sender.records()[1].reasons == ("recovered_not_sent",)
    assert found.classification == "published_unauthorized"
    assert found.receipt is not None and found.receipt.authorization_reasons == ("attempt_failed",)
    assert not _passed_over(sender, tmp_path)
    assert found.receipt.commit == oid


@pytest.mark.parametrize("left_by_an_earlier_run", [False, True])
def test_the_unsent_mark_is_synced_before_the_attempt_is_settled(
    sender: Sender, monkeypatch: pytest.MonkeyPatch, left_by_an_earlier_run: bool
) -> None:
    """Final round: the mark must outlive a power loss once settling anchors the attempt.

    The witness keeps the anchor whatever the workspace loses, so the mark's
    directory entries must be on disk before :func:`_settle_pending` runs: the
    folder's entry in the workspace on first creation, and the mark's entry in
    the folder, also when an earlier interrupted run left them unsynced.
    """
    append = publication_attempts.append

    def appended_then_dies(workspace: Path, record: Any) -> None:
        append(workspace, record)
        if record.state == "prepared_to_send":
            raise SimulatedCrash

    with monkeypatch.context() as patch:
        patch.setattr(publication_attempts, "append", appended_then_dies)
        with pytest.raises(SimulatedCrash):
            sender.execute()
    workspace = sender.gate.workspace
    folder = workspace / withdrawal_recovery.UNSENT_FOLDER
    if left_by_an_earlier_run:
        last = publication_attempts.head(workspace, sender.records()[-1].transaction_id)[1]
        folder.mkdir(mode=0o700)
        (folder / f"{last}.json").write_bytes(b"recovered_not_sent\n")
    synced: set[int] = set()
    fsync = os.fsync

    def recorded(descriptor: int) -> None:
        synced.add(os.fstat(descriptor).st_ino)
        fsync(descriptor)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", recorded)
        patch.setattr(withdrawal_recovery, "_settle_pending", _dies)
        with pytest.raises(SimulatedCrash):
            recovered(sender)

    assert workspace.stat().st_ino in synced
    assert folder.stat().st_ino in synced
