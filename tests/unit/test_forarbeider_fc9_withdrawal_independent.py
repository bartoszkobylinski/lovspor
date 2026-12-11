"""FC9 slice 3b (#738): the ``independently_verified`` record of a published withdrawal.

A reader other than the runner re-runs the slice-1 preparation from the
instruction the commit carries, over its own base tree and artifacts, and holds
the commit only when it is exactly that proposal. A commit the remote facts
accept (bot-signed, carrying exactly its manifest's bytes) but that the
instruction does not produce is refused.
"""

from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_trust import RELEASE_NAMESPACE
from lovspor.forarbeider.publication_attestation import Expected
from lovspor.forarbeider.publication_audit import audit_source
from lovspor.forarbeider.publication_models import (
    REGISTER_FILE,
    instruction_signature_path,
    withdrawal_signature_path,
)
from lovspor.forarbeider.publication_remote import RemoteCommit
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.version_release_models import digest_of
from lovspor.forarbeider.withdrawal_independent import (
    VERIFIER,
    Evidence,
    Verified,
    WithdrawalVerification,
    verify_independently,
)
from lovspor.forarbeider.withdrawal_models import (
    WithdrawalInstruction,
    WithdrawalManifestFile,
    WithdrawalRevocation,
)
from lovspor.forarbeider.withdrawal_verify import withdrawal_facts
from tests.unit.forarbeider_authorization_support import sign as ssh_sign
from tests.unit.forarbeider_execution_support import NOW, settings_for
from tests.unit.test_forarbeider_fc9_withdrawal_execute import Sender, published
from tests.unit.test_forarbeider_fc9_withdrawal_recovery import _post, _tampered_manifest
from tests.unit.test_forarbeider_fc9_withdrawal_v2 import SIGNED

pytestmark = pytest.mark.usefixtures("pre_mutation_recheck_passes")


@pytest.fixture
def sender(tmp_path: Path) -> Sender:
    return Sender(tmp_path)


def _expected(sender: Sender) -> Expected:
    return Expected(sender.gate.root, settings_for("A"))


def _commit(sender: Sender, oid: str) -> RemoteCommit:
    found = audit_source(sender.simulation(), _expected(sender)).commit(oid)
    assert found is not None
    return found


def _evidence(sender: Sender, **changes: Any) -> Evidence:
    withdrawal = sender.gate.request.withdrawal
    fields: dict[str, Any] = {
        "expected": _expected(sender),
        "base": sender.base_tree,
        "artifacts": withdrawal.artifacts,
    }
    return Evidence(**(fields | changes))


def _published(sender: Sender) -> RemoteCommit:
    outcome = sender.execute()
    published(outcome)
    assert outcome.commit is not None
    return _commit(sender, outcome.commit)


def _refused(verified: Verified, reason: str) -> None:
    assert (verified.record, verified.record_sha256) == (None, None)
    assert any(found.startswith(reason) for found in verified.reasons), verified.reasons


def test_a_published_withdrawal_is_independently_verified(sender: Sender) -> None:
    commit = _published(sender)
    content = sender.transaction.content

    verified = verify_independently(commit, _evidence(sender), NOW)

    record = verified.record
    assert isinstance(record, WithdrawalVerification)
    assert verified.reasons == ()
    assert verified.record_sha256 == digest_of(record)
    assert (record.stage, record.verifier) == ("independently_verified", VERIFIER)
    assert (record.commit, record.base_commit) == (commit.oid, sender.gate.base)
    assert record.withdrawal_manifest_sha256 == content.withdrawal_manifest_sha256
    assert record.instruction_sha256 == content.instruction_sha256
    register = commit.files[REGISTER_FILE] or b""
    assert record.register_sha256 == sha256(register).hexdigest()
    raw = commit.files[content.withdrawal_manifest_path] or b""
    manifest = WithdrawalManifestFile.model_validate_json(raw)
    assert record.tombstone_ids == tuple(sorted(t.tombstone_id for t in manifest.tombstones))
    instruction = WithdrawalInstruction.model_validate_json(sender.gate.record)
    assert (record.rederived_at, record.verified_at) == (instruction.signed_at, NOW)
    assert record.authorization_at_publication == "not_verified"
    assert record.withdrawn_bytes_erased is False


def test_a_commit_the_remote_contradicts_is_refused_before_rederiving(sender: Sender) -> None:
    oid = _post(sender, _tampered_manifest(sender))

    _refused(verify_independently(_commit(sender, oid), _evidence(sender), NOW), "manifest_")


def _forged(sender: Sender, commit: RemoteCommit) -> RemoteCommit:
    """The index re-rendered otherwise, the manifest restated and re-signed by the bot."""
    old = sender.transaction.content.withdrawal_manifest_sha256
    manifest = WithdrawalManifestFile.model_validate_json(
        commit.files[f"withdrawals/{old}.json"] or b""
    )
    target = next(item for item in manifest.files if item.role == "index" and item.sha256)
    data = (commit.files[target.path] or b"") + b"\n"
    item = target.model_copy(update={"sha256": sha256(data).hexdigest(), "size_bytes": len(data)})
    files = tuple(item if f.path == target.path else f for f in manifest.files)
    raw = canonical_text(manifest.model_copy(update={"files": files})).encode()
    new = sha256(raw).hexdigest()
    changed = {
        path: value
        for path, value in commit.files.items()
        if not path.startswith(f"withdrawals/{old}")
    }
    changed |= {
        target.path: data,
        f"withdrawals/{new}.json": raw,
        withdrawal_signature_path(new): ssh_sign(sender.gate.room.desk.bot, raw, RELEASE_NAMESPACE),
        instruction_signature_path(new): commit.files[instruction_signature_path(old)],
    }
    return commit._replace(files=changed, headline=f"forarbeider withdrawal {new}")


def test_a_bot_signed_commit_the_instruction_does_not_produce_is_refused(sender: Sender) -> None:
    forged = _forged(sender, _published(sender))
    facts, _ = withdrawal_facts(forged, _expected(sender), NOW)
    assert facts is not None  # the remote facts alone (slice 3a) accept it

    verified = verify_independently(forged, _evidence(sender), NOW)

    _refused(verified, "rederivation_differs:")
    assert not any(
        r.startswith(("manifest_", "changed_files", "commit_")) for r in verified.reasons
    )


def test_without_the_artifacts_nothing_is_verified(sender: Sender) -> None:
    commit = _published(sender)

    _refused(
        verify_independently(commit, _evidence(sender, artifacts={}), NOW), "rederivation_refused:"
    )


def test_a_base_other_than_the_parents_is_refused(sender: Sender) -> None:
    commit = _published(sender)
    other = {path: data + b"\n" for path, data in sender.base_tree.items()}

    _refused(verify_independently(commit, _evidence(sender, base=other), NOW), "rederivation_")


def test_a_revoked_instruction_is_not_verified(sender: Sender) -> None:
    commit = _published(sender)
    revocation = WithdrawalRevocation(
        instruction_sha256=sender.transaction.content.instruction_sha256,
        signer_principal="owner",
        signed_at=SIGNED,
    )
    raw = canonical_text(revocation).encode()
    signed = SignedRecord(raw, ssh_sign(sender.gate.room.desk.owner, raw))

    verified = verify_independently(commit, _evidence(sender, revocations=(signed,)), NOW)

    assert verified.reasons == ("instruction_revoked",)


def test_only_a_verified_revocation_of_this_instruction_refuses(sender: Sender) -> None:
    commit = _published(sender)
    revocation = WithdrawalRevocation(
        instruction_sha256=sender.transaction.content.instruction_sha256,
        signer_principal="owner",
        signed_at=SIGNED,
    )
    raw = canonical_text(revocation).encode()
    unsigned = SignedRecord(raw, None)
    unrelated = revocation.model_copy(update={"instruction_sha256": "0" * 64})
    unrelated_raw = canonical_text(unrelated).encode()
    signed_unrelated = SignedRecord(
        unrelated_raw, ssh_sign(sender.gate.room.desk.owner, unrelated_raw)
    )
    evidence = _evidence(sender, revocations=(unsigned, signed_unrelated))

    baseline = verify_independently(commit, _evidence(sender), NOW)
    verified = verify_independently(commit, evidence, NOW)

    assert baseline.record is not None
    assert verified == baseline


def test_matching_revocation_is_found_after_unrelated_records(sender: Sender) -> None:
    commit = _published(sender)
    revocation = WithdrawalRevocation(
        instruction_sha256=sender.transaction.content.instruction_sha256,
        signer_principal="owner",
        signed_at=SIGNED,
    )
    raw = canonical_text(revocation).encode()
    signed = SignedRecord(raw, ssh_sign(sender.gate.room.desk.owner, raw))

    verified = verify_independently(
        commit, _evidence(sender, revocations=(SignedRecord(raw, None), signed)), NOW
    )

    assert verified == Verified(None, None, ("instruction_revoked",))
