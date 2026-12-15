"""FC9 slice 3a (#738): the publication audit verifies withdrawal commits from the remote alone.

Before slice 3 the auditor classed every withdrawal commit as ``foreign_commit``.
It now re-derives the withdrawal from the commit and the owner's trust root
(:mod:`~lovspor.forarbeider.withdrawal_verify`), never from a receipt or the
runner's workspace, and checks the register's history across the window.
"""

from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider.publication_attestation import Expected, derive_facts
from lovspor.forarbeider.publication_audit import AuditRequest, audit_remote
from lovspor.forarbeider.publication_audit_models import AUDIT_VERSION, AuditReport
from lovspor.forarbeider.publication_models import REGISTER_FILE
from lovspor.forarbeider.publication_path_a import withdrawal_payload_of
from lovspor.forarbeider.withdrawal_verify import WithdrawalFacts, folded
from tests.unit import forarbeider_audit_support as support
from tests.unit.forarbeider_execution_support import NOW, make_rig, settings_for
from tests.unit.test_forarbeider_fc9_withdrawal_execute import Sender, published
from tests.unit.test_forarbeider_fc9_withdrawal_recovery import (
    Edit,
    _bad_bot_signature,
    _bot_signature_dropped,
    _extra_file,
    _missing_deletion,
    _post,
    _signatures,
    _tampered_manifest,
)

pytestmark = pytest.mark.usefixtures("pre_mutation_recheck_passes")


@pytest.fixture
def sender(tmp_path: Path) -> Sender:
    return Sender(tmp_path)


def _audited(sender: Sender) -> AuditReport:
    expected = Expected(sender.gate.root, settings_for("A"))
    request = AuditRequest(expected, sender.gate.base)
    return audit_remote(sender.simulation(), request, NOW)


def test_a_published_withdrawal_is_verified_not_foreign(sender: Sender) -> None:
    outcome = sender.execute()
    published(outcome)
    content = sender.transaction.content

    report = _audited(sender)

    assert report.audit_version == AUDIT_VERSION == "publication-history-audit/2"
    (commit,) = report.commits
    assert commit.commit == outcome.commit
    assert (commit.classification, commit.reasons) == ("withdrawal", ())
    assert commit.withdrawal_manifest_sha256 == content.withdrawal_manifest_sha256
    assert commit.instruction_sha256 == content.instruction_sha256
    register = sender.github.files[REGISTER_FILE]
    assert commit.register_sha256 == sha256(register).hexdigest()
    assert commit.tombstone_ids and all(t.encode() in register for t in commit.tombstone_ids)
    assert (report.counts.withdrawals, report.counts.foreign) == (1, 0)
    assert (report.anomalies, report.verdict) == ((), "verified_window")


@pytest.mark.parametrize(
    ("edit", "reason"),
    [
        (_tampered_manifest, "manifest_digest_mismatch"),
        (_bad_bot_signature, "manifest_signature:"),
        (_bot_signature_dropped, "manifest_signature_not_published"),
        (_extra_file, "changed_files_not_the_manifests"),
        (_missing_deletion, "changed_files_not_the_manifests"),
    ],
)
def test_a_withdrawal_commit_the_remote_contradicts_is_an_anomaly(
    sender: Sender, edit: Callable[[Sender], Edit], reason: str
) -> None:
    oid = _post(sender, edit(sender))

    report = _audited(sender)

    (commit,) = report.commits
    assert (commit.commit, commit.classification) == (oid, "withdrawal_invalid")
    assert any(found.startswith(reason) for found in commit.reasons), commit.reasons
    assert report.anomalies == (f"withdrawal_invalid:{oid}",)
    assert report.verdict == "anomalies_found"
    assert report.counts.invalid_withdrawals == 1


def test_the_withdrawal_must_name_its_manifest_in_the_headline(sender: Sender) -> None:
    """The same files posted under another headline are not the pipeline's withdrawal."""
    files = {
        i.path: (sender.gate.clone / i.path).read_bytes()
        for i in sender.transaction.content.files
        if i.sha256 is not None
    }
    payload = withdrawal_payload_of(
        sender.transaction, files, settings_for("A"), _signatures(sender)
    )
    payload["variables"]["input"]["message"]["headline"] = "an ordinary commit"
    oid = sender.github.post(payload)["data"]["createCommitOnBranch"]["commit"]["oid"]

    (commit,) = _audited(sender).commits

    assert commit.commit == oid and "message_not_the_manifests" in commit.reasons


def test_the_register_must_hold_the_manifests_tombstones(sender: Sender) -> None:
    oid = _post(sender, lambda changes: support_drop(changes, REGISTER_FILE))

    (commit,) = _audited(sender).commits

    assert commit.commit == oid and commit.classification == "withdrawal_invalid"
    assert "register_not_the_manifests" in commit.reasons


def support_drop(changes: dict[str, Any], path: str) -> None:
    changes["additions"] = [i for i in changes["additions"] if i["path"] != path]


def _facts(name: str, own: tuple[str, ...], held: set[str]) -> WithdrawalFacts:
    digest = sha256(name.encode()).hexdigest()
    return WithdrawalFacts(name, name, digest, digest, own, frozenset(held), digest)


def test_a_register_folds_exactly_the_withdrawals_own_tombstones() -> None:
    older = _facts("a", ("t1",), {"t1"})

    assert folded(older, _facts("b", ("t2",), {"t1", "t2"}))
    assert not folded(older, _facts("b", ("t2",), {"t2"}))  # t1 erased
    assert not folded(older, _facts("b", ("t2",), {"t1", "t2", "t3"}))  # t3 from nowhere
    assert not folded(older, _facts("b", ("t1",), {"t1"}))  # t1 written twice


def test_a_release_that_touches_withdrawals_is_invalid(tmp_path: Path) -> None:
    """A release never changes the register or ``withdrawals/``; a signed one that does fails."""
    rig = make_rig(tmp_path)
    history = support.first_release(rig)
    commit = support.writer(rig, history.adapters).main.commit(history.commits[0])
    assert commit is not None
    touched = commit._replace(files={**commit.files, REGISTER_FILE: None})

    facts, reasons = derive_facts(touched, support.expected(rig), NOW)

    assert facts is None and "release_touches_withdrawals" in reasons
    assert derive_facts(commit, support.expected(rig), NOW)[0] is not None
