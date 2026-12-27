"""Regression checks for withdrawal history audit boundaries and register folding."""

from pathlib import Path

import pytest

from lovspor.forarbeider.publication_attestation import Expected
from lovspor.forarbeider.publication_audit import AuditRequest, AuditSource, audit, audit_remote
from lovspor.forarbeider.publication_remote import RemoteCommit
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.withdrawal_verify import WithdrawalFacts
from tests.unit.forarbeider_execution_support import NOW, settings_for
from tests.unit.test_forarbeider_fc9_withdrawal_execute import Sender, published

pytestmark = pytest.mark.usefixtures("pre_mutation_recheck_passes")


def test_version_one_prior_report_cannot_bound_audit(tmp_path: Path) -> None:
    sender = Sender(tmp_path)
    published(sender.execute())
    expected = Expected(sender.gate.root, settings_for("A"))
    earlier = audit_remote(sender.simulation(), AuditRequest(expected, sender.gate.base), NOW)
    assert earlier.verdict == "verified_window"
    old_report = (
        canonical_text(earlier)
        .replace('"publication-history-audit/2"', '"publication-history-audit/1"')
        .encode()
    )

    report = audit_remote(
        sender.simulation(), AuditRequest(expected, earlier.observed_head, old_report), NOW
    )

    assert "boundary_report_unreadable" in report.gaps
    assert report.verdict == "incomplete"


@pytest.mark.parametrize("new_ids, anomaly", [({"a" * 64, "b" * 64}, False), ({"b" * 64}, True)])
def test_audit_reports_register_history_break(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, new_ids: set[str], anomaly: bool
) -> None:
    sender = Sender(tmp_path)
    expected = Expected(sender.gate.root, settings_for("A"))
    base, old, new = "1" * 40, "2" * 40, "3" * 40
    path = f"withdrawals/{'a' * 64}.json"
    commits = {
        old: RemoteCommit(old, (base,), "", "", {path: b""}, (), NOW),
        new: RemoteCommit(new, (old,), "", "", {path: b""}, (), NOW),
    }
    digest = "a" * 64
    facts = {
        old: WithdrawalFacts(old, base, digest, digest, ("a" * 64,), frozenset({"a" * 64}), digest),
        new: WithdrawalFacts(new, old, digest, digest, ("b" * 64,), frozenset(new_ids), digest),
    }
    monkeypatch.setattr(
        "lovspor.forarbeider.publication_audit.withdrawal_facts",
        lambda commit, expected, at: (facts[commit.oid], ()),
    )
    source = AuditSource(lambda: new, commits.get, lambda _tag, _at: None)

    report = audit(source, AuditRequest(expected, base), NOW)

    assert [commit.classification for commit in report.commits] == ["withdrawal", "withdrawal"]
    assert report.counts.withdrawals == 2
    assert report.anomalies == ((f"register_not_folded:{new}",) if anomaly else ())
    assert report.verdict == ("anomalies_found" if anomaly else "verified_window")
