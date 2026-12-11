"""FC9 withdrawal v2, slice 2 (L4): the path A send of one withdrawal, in simulation (#738).

Synthetic only: the L3 ``Gate`` (one prepared, signed withdrawal, its trust
root, witness, workspace and durable ledger in pytest's directory) and the
in-memory :class:`~lovspor.forarbeider.publication_sandbox.SimulatedGitHub`,
seeded with the base tree. The engine's pre-mutation GitHub read is the
``pre_mutation_recheck_passes`` double; everything else runs.
"""

import base64
from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from lovspor.forarbeider import publication_attempts, publication_ledger, withdrawal_execute
from lovspor.forarbeider.control_plane_anchor import AnchorQuery, initialize
from lovspor.forarbeider.control_plane_chains import workspace_chain
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_trust import LIMITS_NAMESPACE
from lovspor.forarbeider.publication_authorize import AdapterFacts
from lovspor.forarbeider.publication_execute import (
    ExecutionRequest,
    Production,
    Simulation,
    execute,
)
from lovspor.forarbeider.publication_ledger import BudgetLedger
from lovspor.forarbeider.publication_models import (
    WithdrawalTransaction,
    instruction_signature_path,
    publication_for,
    withdrawal_signature_path,
)
from lovspor.forarbeider.publication_path_a import withdrawal_payload_of
from lovspor.forarbeider.publication_remote import github_reader
from lovspor.forarbeider.publication_sandbox import SimulatedGitHub
from lovspor.forarbeider.publication_succession import succeed
from lovspor.forarbeider.release_contract_models import BudgetUsage
from lovspor.forarbeider.release_ledger_models import (
    LedgerOperation,
    RemediationEntry,
    RemediationOperation,
)
from lovspor.forarbeider.release_ledger_succession import parsed
from lovspor.forarbeider.release_limits import LimitsMaterial, LimitsRequest, verify_limits
from lovspor.forarbeider.remediation_ledger import remediation_of
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.version_release_models import digest_of
from lovspor.forarbeider.withdrawal_authorize import (
    WithdrawalAuthorizationEvidence,
    authorize_withdrawal,
)
from lovspor.forarbeider.withdrawal_execute import (
    PATH_B_REFUSED,
    WithdrawalExecutionRequest,
    WithdrawalOutcome,
    execute_withdrawal,
    next_withdrawal_attempt_id,
    publish_withdrawal_authorized,
)
from lovspor.forarbeider.withdrawal_manifest_signature import sign_withdrawal_manifest
from lovspor.forarbeider.withdrawal_models import WithdrawalInstruction, WithdrawalRevocation
from lovspor.forarbeider.withdrawal_publication import held_instruction_signature
from lovspor.forarbeider.withdrawal_remediation import RemediationAuthorization
from lovspor.forarbeider.workspace_writer_models import LEASE
from tests.unit.forarbeider_authorization_support import sign as ssh_sign
from tests.unit.forarbeider_execution_support import (
    APP,
    LEDGER_ID,
    NOW,
    KeySigner,
    control_history,
    make_rig,
    settings_for,
)
from tests.unit.forarbeider_release_control_support import BOT, limits, policy_bytes, signed_by
from tests.unit.forarbeider_release_plan_support import document
from tests.unit.test_forarbeider_fc9_withdrawal_authorize import (
    OTHER_RELEASE,
    REPOSITORY,
    Gate,
    _private,
    _withheld,
)
from tests.unit.test_forarbeider_fc9_withdrawal_publication import prepared
from tests.unit.test_forarbeider_fc9_withdrawal_v2 import SIGNED, Desk, _span

pytestmark = pytest.mark.usefixtures("pre_mutation_recheck_passes")


class Sender:
    """One prepared withdrawal (the L3 ``Gate``) and the endpoint holding its base tree."""

    def __init__(
        self, tmp: Path, permits: tuple[str, ...] = (), remediation_until: datetime | None = None
    ) -> None:
        self.gate = Gate(tmp, permits, remediation_until)
        desk = self.gate.room.desk
        self.base_tree = dict(desk.base)
        self.github = SimulatedGitHub(
            head_oid=self.gate.base, identity=APP, now=NOW, files=dict(self.base_tree)
        )
        signed = signed_by(limits(), self.gate.controller, LIMITS_NAMESPACE)
        self.material = LimitsMaterial(records=(signed,))

    @property
    def transaction(self) -> WithdrawalTransaction:
        return self.gate.transaction

    def request(self, **changes: Any) -> WithdrawalExecutionRequest:
        gate = self.gate
        fields: dict[str, Any] = {
            "inputs": gate.inputs(),
            "root": gate.root,
            "clone": gate.clone,
            "workspace": gate.workspace,
            "anchoring": gate.anchoring(),
            "ledger": gate.ledger,
            "policy": policy_bytes(),
            "limits": self.material,
        }
        return WithdrawalExecutionRequest(**(fields | changes))

    def offered(self, **changes: Any) -> WithdrawalExecutionRequest:
        """The request with ``changes`` to the publication request the caller offers."""
        publication = self.gate.request._replace(**changes)
        return self.request(inputs=self.gate.inputs(publication=publication))

    def simulation(self, **changes: Any) -> Simulation:
        return Simulation(**({"clock": lambda: NOW, "transport": self.github} | changes))

    def execute(self, **changes: Any) -> WithdrawalOutcome:
        return execute_withdrawal(self.request(**changes), self.simulation())

    def records(self) -> list[Any]:
        tid = self.transaction.transaction_id
        return publication_attempts.records(self.gate.workspace, tid)

    def remediation_entries(self) -> list[RemediationEntry]:
        held = publication_ledger.entries(self.gate.ledger)
        return [e for e in map(parsed, held) if isinstance(e, RemediationEntry)]

    def latch(self) -> tuple[str, ...]:
        return publication_attempts.latch_reasons(self.gate.workspace)

    def expected_tree(self) -> dict[str, bytes]:
        """The base tree with the withdrawal applied: written, removed and both signatures."""
        content = self.transaction.content
        clone = self.gate.clone
        tree = dict(self.base_tree)
        for item in content.files:
            if item.sha256 is None:
                del tree[item.path]
            else:
                tree[item.path] = (clone / item.path).read_bytes()
        manifest = content.withdrawal_manifest_sha256
        bot = clone / ".git" / "lovspor-release-manifest-signatures" / f"{manifest}.sig"
        tree[withdrawal_signature_path(manifest)] = bot.read_bytes()
        owner = held_instruction_signature(clone, content.instruction_sha256)
        assert owner is not None
        tree[instruction_signature_path(manifest)] = owner
        return tree


@pytest.fixture
def sender(tmp_path: Path) -> Sender:
    return Sender(tmp_path)


def published(outcome: WithdrawalOutcome) -> None:
    assert outcome.status == "published", (
        outcome.evidence.denied_by if outcome.evidence else outcome
    )
    assert outcome.commit is not None


def denied(outcome: WithdrawalOutcome, *names: str) -> None:
    assert outcome.status == "denied" and outcome.evidence is not None
    assert set(names) <= set(outcome.evidence.denied_by), outcome.evidence.denied_by


# --- a clean withdrawal ------------------------------------------------------------------------


def test_a_clean_withdrawal_is_published_with_exactly_its_tree(sender: Sender) -> None:
    outcome = sender.execute()

    published(outcome)
    assert sender.github.files == sender.expected_tree()
    removed = [i.path for i in sender.transaction.content.files if i.sha256 is None]
    assert removed and all(path not in sender.github.files for path in removed)
    assert [r.state for r in sender.records()] == ["prepared_to_send", "published"]
    assert len(sender.remediation_entries()) == 1
    assert sender.latch() == ()


def test_the_commit_changes_exactly_the_transactions_files_and_both_signatures(
    sender: Sender,
) -> None:
    outcome = sender.execute()

    assert outcome.commit is not None
    commit = github_reader(sender.github, settings_for("A")).commit(outcome.commit)
    assert commit is not None
    content = sender.transaction.content
    manifest = content.withdrawal_manifest_sha256
    expected = {i.path for i in content.files} | {
        withdrawal_signature_path(manifest),
        instruction_signature_path(manifest),
    }
    assert set(commit.files) == expected
    assert {p for p, data in commit.files.items() if data is None} == {
        i.path for i in content.files if i.sha256 is None
    }
    assert commit.parents == (content.publication.base_commit,)
    assert commit.headline == f"forarbeider withdrawal {manifest}"
    assert commit.body == (
        f"transaction {sender.transaction.transaction_id}\ninstruction "
        f"{content.instruction_sha256}\nremediation {content.remediation_sha256}\npath A\n"
    )
    assert commit.signature_reasons == ()


def test_the_payload_deletes_removals_and_adds_everything_else(sender: Sender) -> None:
    sender.execute()

    given = sender.github.calls[-1]["variables"]["input"]
    content = sender.transaction.content
    assert given["expectedHeadOid"] == content.publication.base_commit
    removed = sorted(i.path for i in content.files if i.sha256 is None)
    assert given["fileChanges"]["deletions"] == [{"path": p} for p in removed]
    added = {
        item["path"]: base64.b64decode(item["contents"])
        for item in given["fileChanges"]["additions"]
    }
    assert not set(added) & set(removed)
    tree = sender.expected_tree()
    assert added == {path: tree[path] for path in added}


def test_the_attempt_record_names_the_withdrawal_manifest(sender: Sender) -> None:
    outcome = sender.execute()

    assert outcome.attempt is not None and outcome.evidence is not None
    content = sender.transaction.content
    for record in sender.records():
        assert record.release_manifest_sha256 == content.withdrawal_manifest_sha256
        assert record.base_commit == content.publication.base_commit
        assert record.path == "A"
        assert record.authorization_sha256 == outcome.evidence_sha256
    assert outcome.attempt.commit == outcome.commit


def test_a_span_withdrawal_publishes_the_re_rendered_document(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plain = Desk.instruction
    span = _span(1, f"{document(1)}-ch2")

    def spanned(desk: Desk, number: int, *scopes: Any, **changes: Any) -> bytes:
        return plain(desk, number, *(scopes or (span,)), **changes)

    monkeypatch.setattr(Desk, "instruction", spanned)
    sender = Sender(tmp_path)
    content = sender.transaction.content
    rendered = [i for i in content.files if i.role == "document"]
    assert rendered and all(i.sha256 is not None for i in rendered)

    published(sender.execute())

    assert sender.github.files == sender.expected_tree()
    assert sender.github.calls[-1]["variables"]["input"]["fileChanges"]["deletions"] == []


# --- STOP, withheld halt and the latch ---------------------------------------------------------


def test_an_owner_stop_publishes_with_owner_stop_permitted(tmp_path: Path) -> None:
    sender = Sender(tmp_path, ("owner_stop",))
    sender.gate.stop()
    before = sender.latch()

    published(sender.execute())

    assert sender.latch() == before  # nothing cleared, nothing added
    assert sender.github.files == sender.expected_tree()


def test_an_owner_stop_denies_without_owner_stop(sender: Sender) -> None:
    sender.gate.stop()
    before = publication_attempts.latch_events(sender.gate.workspace)

    outcome = sender.execute()

    denied(outcome, "stop_control", "stop_latch")
    assert sender.github.calls == []
    assert sender.remediation_entries() == []
    assert publication_attempts.latch_events(sender.gate.workspace) == before  # not re-latched
    assert [r.state for r in sender.records()] == ["denied"]


def test_an_owner_stop_denial_sets_no_latch_of_its_own(sender: Sender) -> None:
    gate = sender.gate
    gate.anchor_control(control_history(gate.controller, stopped=True), len(gate.control))
    assert sender.latch() == ()

    denied(sender.execute(), "stop_control")

    assert sender.latch() == ()  # only a revoked credential latches a denial
    assert sender.github.calls == []


def test_a_withheld_halt_publishes_with_withheld_halt_permitted(tmp_path: Path) -> None:
    sender = Sender(tmp_path, ("withheld_halt",))
    _withheld(sender.gate)

    published(sender.execute())

    held = publication_ledger.entries(sender.gate.ledger)
    assert publication_ledger.withheld_unresolved(held) == (OTHER_RELEASE,)
    assert len(sender.remediation_entries()) == 1


def test_a_withheld_halt_denies_without_withheld_halt(tmp_path: Path) -> None:
    sender = Sender(tmp_path, ("owner_stop",))
    _withheld(sender.gate)

    denied(sender.execute(), "ledger_halt", "stop_latch")
    assert sender.github.calls == []


@pytest.mark.parametrize(
    "reason",
    [f"halted_integrity_failed:{'c' * 40}", f"halted_foreign_commit:{'c' * 40}", "outcome_unknown"],
)
def test_a_latch_no_remediation_may_pass_denies(tmp_path: Path, reason: str) -> None:
    sender = Sender(tmp_path, ("owner_stop", "withheld_halt"))
    sender.gate.latch(reason)

    outcome = sender.execute()

    denied(outcome, "stop_latch")
    assert sender.github.calls == [] and sender.remediation_entries() == []


def test_a_revoked_bot_denies_and_latches(sender: Sender) -> None:
    gate = sender.gate
    revoked = gate.root_of(gate.room.tmp / "revoked-root", (gate.room.desk.bot,))

    outcome = sender.execute(root=revoked, anchoring=gate.anchoring(root=revoked))

    denied(outcome, "publisher")
    assert sender.github.calls == []
    assert sender.latch() and all("revoked" in r for r in sender.latch())


# --- the remediation budget --------------------------------------------------------------------


def test_a_spent_authorization_denies(sender: Sender) -> None:
    content = sender.transaction.content.model_copy(
        update={"instruction_signature_sha256": "e1" * 32}
    )
    sender.gate.remediate(WithdrawalTransaction(transaction_id=digest_of(content), content=content))

    denied(sender.execute(), "remediation_budget")
    assert sender.github.calls == []


def test_an_exhausted_ordinary_budget_still_publishes(sender: Sender) -> None:
    exhausted = BudgetUsage(documents=2, files=4, bytes=20_000, commits=3)
    sender.gate.planned(
        LedgerOperation(
            operation="reserve",
            ledger_id=LEDGER_ID,
            day=NOW.date(),
            release_id=OTHER_RELEASE,
            batch_id="synthetic-batch-1",
            amounts=exhausted,
            recorded_at=NOW - timedelta(minutes=10),
        )
    )

    published(sender.execute())
    assert len(sender.remediation_entries()) == 1


def test_a_stale_base_is_refused_and_a_retry_spends_the_authorization_once(
    sender: Sender,
) -> None:
    github = sender.github
    github.reported_head, github.head_oid = sender.gate.base, "f" * 40  # main moved under us

    refused = sender.execute()

    assert refused.status == "refused" and refused.commit is None
    assert refused.attempt is not None and refused.attempt.reasons == ("expected_head_mismatch",)
    assert github.files == sender.base_tree and github.commits == {}
    assert len(sender.remediation_entries()) == 1
    github.reported_head, github.head_oid = None, sender.gate.base

    published(sender.execute())

    entries = sender.remediation_entries()
    assert len(entries) == 1 and entries[0].transaction_id == sender.transaction.transaction_id
    assert [r.state for r in sender.records()] == [
        "prepared_to_send",
        "refused",
        "prepared_to_send",
        "published",
    ]


def test_without_the_owners_limits_nothing_is_recorded_or_sent(sender: Sender) -> None:
    with pytest.raises(ForarbeiderRefusedError, match="ledger:limits_unverified"):
        sender.execute(policy=None)

    assert sender.github.calls == [] and sender.remediation_entries() == []
    assert sender.records() == []


# --- outcomes after the send -------------------------------------------------------------------


def test_a_lost_response_is_outcome_unknown_latched_and_never_resent(sender: Sender) -> None:
    sender.github.fault = "lost"

    outcome = sender.execute()

    assert outcome.status == "outcome_unknown"
    assert sender.latch() == ("outcome_unknown",)
    assert len(sender.github.calls) == 1 and sender.github.head_oid != sender.gate.base
    sender.github.fault = None
    again = sender.execute()
    assert again.status == "recovery_required"
    assert len(sender.github.calls) == 1


def test_a_published_withdrawal_is_never_sent_again(sender: Sender) -> None:
    first = sender.execute()

    again = sender.execute()

    assert again.status == "verification_required" and again.commit == first.commit
    assert len(sender.github.calls) == 1 and len(sender.remediation_entries()) == 1


# --- the route and production ------------------------------------------------------------------


def test_path_b_is_refused_before_anything(sender: Sender) -> None:
    content = sender.transaction.content
    path_b = content.model_copy(update={"publication": publication_for("B", sender.gate.base)})
    transaction = WithdrawalTransaction(transaction_id=digest_of(path_b), content=path_b)
    inputs = sender.gate.inputs(transaction=transaction, settings=settings_for("B"))

    with pytest.raises(ForarbeiderRefusedError, match=PATH_B_REFUSED):
        sender.execute(inputs=inputs)

    assert sender.github.calls == []
    assert publication_attempts.records(sender.gate.workspace, transaction.transaction_id) == []


def test_production_is_always_denied(sender: Sender) -> None:
    outcome = execute_withdrawal(sender.request(), Production())

    assert outcome.status == "denied" and outcome.evidence is not None
    assert outcome.evidence.production_authorized is False
    assert sender.github.calls == [] and sender.remediation_entries() == []


# --- the instruction at step 5 -----------------------------------------------------------------


def _revocation(sender: Sender) -> SignedRecord:
    record = canonical_text(
        WithdrawalRevocation(
            instruction_sha256=sha256(sender.gate.record).hexdigest(),
            signer_principal="owner",
            signed_at=SIGNED,
        )
    ).encode()
    return SignedRecord(record, ssh_sign(sender.gate.room.desk.owner, record))


def _forged(sender: Sender) -> SignedRecord:
    return SignedRecord(sender.gate.record, ssh_sign(sender.gate.stranger, sender.gate.record))


def _foreign(sender: Sender) -> SignedRecord:
    record = sender.gate.room.desk.instruction(1, repository="someone/elsewhere")
    return SignedRecord(record, ssh_sign(sender.gate.room.desk.owner, record))


@pytest.mark.parametrize("kind", ["forged", "revoked", "foreign"])
def test_an_instruction_that_does_not_verify_denies_at_step_5(sender: Sender, kind: str) -> None:
    withdrawal = sender.gate.request.withdrawal
    changed = {
        "forged": lambda: withdrawal._replace(instruction=_forged(sender)),
        "revoked": lambda: withdrawal._replace(revocations=(_revocation(sender),)),
        "foreign": lambda: withdrawal._replace(instruction=_foreign(sender)),
    }[kind]()

    outcome = execute_withdrawal(sender.offered(withdrawal=changed), sender.simulation())

    denied(outcome, "withdrawal_instruction")
    assert sender.github.calls == [] and sender.remediation_entries() == []
    assert sender.latch() == ()  # the owner's own revocation of the instruction latches nothing


def test_an_expired_instruction_denies_at_step_5(sender: Sender) -> None:
    later = NOW + timedelta(days=1)

    outcome = execute_withdrawal(sender.request(), sender.simulation(clock=lambda: later))

    denied(outcome, "withdrawal_instruction")
    assert sender.github.calls == []


# --- the re-check at send ----------------------------------------------------------------------


def _authorized(sender: Sender) -> WithdrawalAuthorizationEvidence:
    """Evidence for the very next attempt, as the executor would make it now."""
    attempt = next_withdrawal_attempt_id(sender.request())
    evidence = authorize_withdrawal(
        sender.gate.context(
            attempt_id=attempt,
            remote=lambda: sender.github.head(sender.github.repository, "main"),
            facts=AdapterFacts(app=APP),
        )
    )
    assert evidence.decision == "simulation_only", evidence.denied_by
    return evidence


def test_a_revocation_landing_after_authorization_is_denied_at_the_recheck(
    sender: Sender,
) -> None:
    evidence = _authorized(sender)
    withdrawal = sender.gate.request.withdrawal._replace(revocations=(_revocation(sender),))

    with pytest.raises(ForarbeiderRefusedError) as raised:
        publish_withdrawal_authorized(
            evidence, sender.offered(withdrawal=withdrawal), sender.simulation()
        )

    assert raised.value.detail.startswith("authorization_stale:")
    assert "withdrawal_instruction:instruction:instruction_revoked" in raised.value.detail
    assert sender.github.calls == [] and sender.remediation_entries() == []
    assert sender.records() == []


def test_a_bot_revoked_after_authorization_is_denied_at_the_recheck(sender: Sender) -> None:
    evidence = _authorized(sender)
    gate = sender.gate
    revoked = gate.root_of(gate.room.tmp / "revoked-late", (gate.room.desk.bot,))

    with pytest.raises(ForarbeiderRefusedError) as raised:
        publish_withdrawal_authorized(
            evidence,
            sender.request(root=revoked, anchoring=gate.anchoring(root=revoked)),
            sender.simulation(),
        )

    assert "publisher:" in raised.value.detail
    assert sender.github.calls == [] and sender.remediation_entries() == []


def test_a_proposal_byte_changed_after_authorization_spends_nothing(sender: Sender) -> None:
    evidence = _authorized(sender)
    written = next(i for i in sender.transaction.content.files if i.sha256 is not None)
    (sender.gate.clone / written.path).write_bytes(b"edited after authorization\n")

    with pytest.raises(ForarbeiderRefusedError):
        publish_withdrawal_authorized(evidence, sender.offered(), sender.simulation())

    assert sender.github.calls == [] and sender.remediation_entries() == []
    assert sender.records() == []


def test_a_stop_landing_after_authorization_is_denied_at_the_recheck(sender: Sender) -> None:
    evidence = _authorized(sender)
    sender.gate.stop()

    with pytest.raises(ForarbeiderRefusedError, match="authorization_stale:.*stop_control"):
        publish_withdrawal_authorized(evidence, sender.request(), sender.simulation())

    assert sender.github.calls == [] and sender.remediation_entries() == []


def test_a_passable_latch_set_after_authorization_is_denied_at_the_recheck(
    tmp_path: Path,
) -> None:
    sender = Sender(tmp_path, ("owner_stop",))
    evidence = _authorized(sender)
    sender.gate.latch(f"owner_stop:{'b' * 64}")  # passable, but not the latch it was issued on

    with pytest.raises(ForarbeiderRefusedError) as raised:
        publish_withdrawal_authorized(evidence, sender.request(), sender.simulation())

    assert raised.value.detail == "authorization_stale:stop_latch_moved"
    assert sender.github.calls == []


def test_authorized_evidence_publishes_once_when_nothing_moved(sender: Sender) -> None:
    evidence = _authorized(sender)

    published(publish_withdrawal_authorized(evidence, sender.request(), sender.simulation()))


def test_evidence_edited_outside_the_verifier_is_refused(sender: Sender) -> None:
    evidence = _authorized(sender).model_copy(update={"permits_under": ("owner_stop",)})

    with pytest.raises(ForarbeiderRefusedError, match="authorization_not_authentic"):
        publish_withdrawal_authorized(evidence, sender.request(), sender.simulation())

    assert sender.github.calls == []


def test_stale_evidence_is_refused(sender: Sender) -> None:
    evidence = _authorized(sender)
    late = sender.simulation(clock=lambda: NOW + timedelta(minutes=3))

    with pytest.raises(ForarbeiderRefusedError, match="authorization_not_fresh"):
        publish_withdrawal_authorized(evidence, sender.request(), late)


# --- releases are unchanged --------------------------------------------------------------------


def test_a_release_in_the_same_stop_state_is_still_denied(tmp_path: Path) -> None:
    rig = make_rig(_private(tmp_path / "rig"), "A")
    stopped = control_history(rig.owner, stopped=True)
    stopped_rig = replace(rig, inputs=rig.inputs._replace(control=stopped))
    publication_attempts.latch(
        rig.workspace,
        (f"owner_stop:{sha256(stopped[-1].record).hexdigest()}",),
        NOW,
        rig.transaction.transaction_id,
    )
    github = SimulatedGitHub(head_oid=rig.base, identity=APP, now=NOW)

    outcome = execute(stopped_rig.request(), Simulation(clock=lambda: NOW, transport=github))

    assert outcome.status == "denied" and outcome.evidence is not None
    assert {"stop_control", "stop_latch"} <= set(outcome.evidence.denied_by)
    assert github.calls == []


def test_a_release_payload_has_no_deletions_and_a_withdrawal_payload_its_own(
    sender: Sender,
) -> None:
    content = sender.transaction.content
    files = {
        i.path: (sender.gate.clone / i.path).read_bytes()
        for i in content.files
        if i.sha256 is not None
    }

    payload = withdrawal_payload_of(sender.transaction, files, settings_for("A"), (b"b", b"o"))

    given = payload["variables"]["input"]
    paths = {item["path"] for item in given["fileChanges"]["additions"]}
    manifest = content.withdrawal_manifest_sha256
    assert {withdrawal_signature_path(manifest), instruction_signature_path(manifest)} <= paths
    assert not any(p.startswith("releases/") for p in paths)


def test_the_simulator_removes_a_deleted_path_and_reports_it_as_none() -> None:
    github = SimulatedGitHub(head_oid="a" * 40, identity=APP, files={"x": b"1", "y": b"2"})
    given = {
        "branch": {},
        "message": {"headline": "h", "body": "b"},
        "expectedHeadOid": "a" * 40,
        "fileChanges": {
            "additions": [{"path": "y", "contents": base64.b64encode(b"3").decode()}],
            "deletions": [{"path": "x"}],
        },
    }

    answer = github.post({"variables": {"input": given}})

    oid = answer["data"]["createCommitOnBranch"]["commit"]["oid"]
    assert github.files == {"y": b"3"}
    commit = github_reader(github, settings_for("A")).commit(oid)
    assert commit is not None and commit.files == {"x": None, "y": b"3"}


# --- review P1-2: single use across ledger succession ------------------------------------------


SUCCESSOR_LEDGER = "synthetic-ledger-next"


def _succeeded(sender: Sender) -> BudgetLedger:
    """A valid M14 succession of the gate's ledger, under the owner's new signed limits."""
    gate = sender.gate
    record = limits(limits_id="synthetic-limits-2")
    material = LimitsMaterial(records=(signed_by(record, gate.controller, LIMITS_NAMESPACE),))
    request = SimpleNamespace(
        ledger=gate.ledger,
        anchoring=gate.anchoring(),
        workspace=gate.workspace,
        root=gate.root,
        inputs=SimpleNamespace(
            policy=SimpleNamespace(policy=policy_bytes()),
            limits=material,
            settings=settings_for("A"),
        ),
    )
    outcome = succeed(cast("ExecutionRequest", request), SUCCESSOR_LEDGER, NOW)
    assert outcome.status == "succeeded"
    sender.material = material
    return BudgetLedger(gate.ledger.root, SUCCESSOR_LEDGER, gate.ledger.witness)


def _rebased(sender: Sender) -> None:
    """An unrelated commit advances the base; the same withdrawal is prepared again over it.

    The instruction and the remediation authorization are the same; the
    transaction differs (its base commit does).
    """
    gate = sender.gate
    desk = gate.room.desk
    desk.commit({"NOTES.md": b"An unrelated change.\n"}, (), "unrelated")
    gate.request = gate.room.request(gate.record, gate.request.remediation)
    outcome = gate.room.prepare(gate.request)
    gate.transaction, gate.clone = prepared(outcome), outcome.clone
    sign_withdrawal_manifest(gate.clone, gate.transaction, KeySigner(BOT, desk.bot))
    tid = gate.transaction.transaction_id
    chain = workspace_chain("publication_attempts", gate.workspace, tid)
    query = AnchorQuery("publication_attempts", REPOSITORY, tid, chain)
    assert initialize(query, gate.anchoring()).status == "verified"
    sender.base_tree = dict(desk.base)
    sender.github.head_oid, sender.github.files = gate.base, dict(sender.base_tree)


def test_a_spent_authorization_is_refused_across_ledger_succession(sender: Sender) -> None:
    github = sender.github
    first = sender.transaction.transaction_id
    github.reported_head, github.head_oid = sender.gate.base, "f" * 40  # main moved under us
    refused = sender.execute()
    assert refused.status == "refused" and github.commits == {}  # spent, nothing published
    assert [e.transaction_id for e in sender.remediation_entries()] == [first]
    github.reported_head = None
    successor = _succeeded(sender)
    _rebased(sender)
    assert sender.transaction.transaction_id != first

    outcome = sender.execute(ledger=successor)

    denied(outcome, "remediation_budget")
    assert github.commits == {}
    assert not any(
        isinstance(parsed(raw), RemediationEntry) for raw in publication_ledger.entries(successor)
    )


def test_the_successor_ledger_refuses_a_second_spend_itself(sender: Sender) -> None:
    sender.gate.remediate(sender.transaction)
    successor = _succeeded(sender)
    _rebased(sender)
    sha = sender.transaction.content.remediation_sha256
    operation = remediation_of(sender.transaction, sha, SUCCESSOR_LEDGER, NOW)
    anchoring = (sender.gate.anchoring(), REPOSITORY)
    evidence = verify_limits(LimitsRequest(policy_bytes(), sender.material, NOW), sender.gate.root)

    with pytest.raises(ForarbeiderRefusedError, match="ledger:remediation_authorization_spent"):
        publication_ledger.remediate(successor, operation, evidence, anchoring)


def test_an_exact_retry_after_succession_still_publishes(sender: Sender) -> None:
    github = sender.github
    github.reported_head, github.head_oid = sender.gate.base, "f" * 40
    assert sender.execute().status == "refused"
    github.reported_head, github.head_oid = None, sender.gate.base
    successor = _succeeded(sender)

    published(sender.execute(ledger=successor))
    # review P2-1: the predecessor already accounted it; the successor writes no second spend
    assert not any(
        isinstance(parsed(raw), RemediationEntry) for raw in publication_ledger.entries(successor)
    )
    assert [e.transaction_id for e in sender.remediation_entries()] == [
        sender.transaction.transaction_id
    ]


def _successor_retry(sender: Sender) -> tuple[BudgetLedger, RemediationOperation, Any]:
    """The withdrawal spent on the gate's ledger, then the same operation on its successor."""
    sender.gate.remediate(sender.transaction)
    successor = _succeeded(sender)
    sha = sender.transaction.content.remediation_sha256
    operation = remediation_of(sender.transaction, sha, SUCCESSOR_LEDGER, NOW)
    evidence = verify_limits(LimitsRequest(policy_bytes(), sender.material, NOW), sender.gate.root)
    return successor, operation, evidence


def test_an_exact_retry_on_a_successor_is_the_predecessors_entry(sender: Sender) -> None:
    successor, operation, evidence = _successor_retry(sender)
    anchoring = (sender.gate.anchoring(), REPOSITORY)

    outcome = publication_ledger.remediate(successor, operation, evidence, anchoring)

    assert outcome.status == "already_applied"
    assert outcome.entry == sender.remediation_entries()[0]
    assert outcome.entry.ledger_id == sender.gate.ledger.ledger_id
    assert not any(
        isinstance(parsed(raw), RemediationEntry) for raw in publication_ledger.entries(successor)
    )


@pytest.mark.parametrize(
    "altered",
    [
        {"instruction_sha256": "e" * 64},
        {"amounts": BudgetUsage(documents=0, files=1, bytes=1, commits=1)},
    ],
    ids=["instruction", "amounts"],
)
def test_a_retry_differing_from_the_predecessors_entry_is_refused(
    sender: Sender, altered: dict[str, Any]
) -> None:
    successor, operation, evidence = _successor_retry(sender)
    anchoring = (sender.gate.anchoring(), REPOSITORY)
    changed = operation.model_copy(update=altered)

    with pytest.raises(ForarbeiderRefusedError, match="ledger:remediation_authorization_spent"):
        publication_ledger.remediate(successor, changed, evidence, anchoring)


# --- review P1-3: the owner's deadlines hold at the send itself ---------------------------------


def _expiring_after_the_recheck(
    monkeypatch: pytest.MonkeyPatch, sender: Sender, deadline: datetime
) -> WithdrawalOutcome:
    """The clock reads ``NOW`` through every recheck, then ``deadline`` from there on.

    It moves once the last gate before the mutation (the pre-mutation recheck,
    here its passing double) has answered, so ``_still_current``, the ledger
    spend and the writer's lease all ran at ``NOW``.
    """
    moment = [NOW]
    recheck = withdrawal_execute.recheck_attempt

    def rechecked(*args: Any) -> Any:
        gate = recheck(*args)
        moment[0] = deadline
        return gate

    monkeypatch.setattr(withdrawal_execute, "recheck_attempt", rechecked)
    return execute_withdrawal(sender.request(), sender.simulation(clock=lambda: moment[0]))


@pytest.mark.parametrize("expiring", ["instruction", "remediation"])
def test_an_owner_record_expiring_before_the_mutation_sends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, expiring: str
) -> None:
    remediation_until = NOW + timedelta(minutes=5) if expiring == "remediation" else None
    sender = Sender(tmp_path, remediation_until=remediation_until)
    publication = sender.gate.request
    instruction = WithdrawalInstruction.model_validate_json(
        publication.withdrawal.instruction.record
    )
    remediation = RemediationAuthorization.model_validate_json(publication.remediation.record)
    deadline = instruction.valid_until if expiring == "instruction" else remediation.valid_until
    other = remediation.valid_until if expiring == "instruction" else instruction.valid_until
    assert NOW < deadline < other  # exactly one record expires, at its deadline

    outcome = _expiring_after_the_recheck(monkeypatch, sender, deadline)

    assert outcome.status == "refused" and outcome.commit is None
    assert outcome.attempt is not None
    assert outcome.attempt.reasons == (f"{expiring}_expired_at_send",)
    assert sender.github.calls == []


# --- review: the public entry point keeps execute_withdrawal's retry restrictions ---------------


def test_the_public_entry_point_never_resends_a_pending_attempt(
    sender: Sender, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A crash after ``prepared_to_send``: the send may or may not have left; never again."""

    def crash(*_: Any) -> Any:
        raise RuntimeError("crash between the record and the send")

    monkeypatch.setattr(withdrawal_execute, "_send", crash)
    with pytest.raises(RuntimeError):
        sender.execute()
    monkeypatch.undo()
    assert [r.state for r in sender.records()] == ["prepared_to_send"]
    later = NOW + LEASE + timedelta(seconds=1)  # the crashed writer's lease has run out
    attempt = next_withdrawal_attempt_id(sender.request())
    remote = lambda: sender.github.head(sender.github.repository, "main")  # noqa: E731
    evidence = authorize_withdrawal(
        sender.gate.context(attempt_id=attempt, now=later, remote=remote)
    )
    assert evidence.decision == "simulation_only"  # nothing latched: step 5 alone passes

    outcome = publish_withdrawal_authorized(
        evidence, sender.request(), sender.simulation(clock=lambda: later)
    )

    assert outcome.status == "recovery_required"
    assert sender.github.calls == []
    assert [r.state for r in sender.records()] == ["prepared_to_send"]


def test_the_public_entry_point_never_resends_an_unknown_outcome(sender: Sender) -> None:
    sender.github.fault = "lost"
    assert sender.execute().status == "outcome_unknown"
    sender.github.fault = None
    attempt = next_withdrawal_attempt_id(sender.request())
    evidence = authorize_withdrawal(sender.gate.context(attempt_id=attempt))
    assert evidence.decision == "denied"  # the latch: no fresh evidence can pass

    outcome = publish_withdrawal_authorized(evidence, sender.request(), sender.simulation())

    assert outcome.status == "recovery_required"
    assert len(sender.github.calls) == 1


def test_the_public_entry_point_never_resends_a_published_withdrawal(sender: Sender) -> None:
    evidence = _authorized(sender)
    first = publish_withdrawal_authorized(evidence, sender.request(), sender.simulation())
    published(first)

    again = publish_withdrawal_authorized(evidence, sender.request(), sender.simulation())

    assert again.status == "verification_required" and again.commit == first.commit
    assert len(sender.github.calls) == 1
