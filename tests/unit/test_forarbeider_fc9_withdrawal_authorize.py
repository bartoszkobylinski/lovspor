"""FC9 withdrawal v2, slice 2 (L3): step 5 for a withdrawal, and its AR6 signature (#738).

Synthetic only: the slice 1 ``Desk`` (one batch published into a temporary Git
repository), a withdrawal prepared through the L1 journal, throwaway owner,
controller, bot and witness keys, an offline witness and a durable ledger in
pytest's directory. Nothing is sent: these tests call the verifier alone.
"""

from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import publication_attempts, publication_ledger, publication_stage
from lovspor.forarbeider.control_plane_anchor import (
    AnchorAuthority,
    AnchorQuery,
    anchor_pending,
    initialize,
    workspace_scope,
)
from lovspor.forarbeider.control_plane_chains import control_chain, ledger_chain, workspace_chain
from lovspor.forarbeider.control_plane_witness import OfflineAnchorWitness
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_trust import (
    ANCHOR_NAMESPACE,
    CHECKPOINT_NAMESPACE,
    LIMITS_NAMESPACE,
    POLICY_NAMESPACE,
    TrustRoot,
)
from lovspor.forarbeider.publication_authorize import (
    AdapterFacts,
    AuthorizationContext,
    authorize,
)
from lovspor.forarbeider.publication_execute import next_attempt_id
from lovspor.forarbeider.publication_ledger import BudgetLedger, initialize_ledger
from lovspor.forarbeider.publication_manifest_signature import SIGNATURES, parsed_manifest
from lovspor.forarbeider.publication_models import (
    CATALOGUE_FILE,
    INDEX_FILE,
    WithdrawalTransaction,
    publication_for,
)
from lovspor.forarbeider.publication_proposal import base_catalogue
from lovspor.forarbeider.publication_render import catalogue_bytes
from lovspor.forarbeider.release_contract_models import BudgetUsage, LimitsEvidence
from lovspor.forarbeider.release_ledger import entry_bytes, plan_entry
from lovspor.forarbeider.release_ledger_models import ConsumeOperation, LedgerOperation
from lovspor.forarbeider.release_limits import LimitsMaterial, LimitsRequest, verify_limits
from lovspor.forarbeider.release_provenance import authentic
from lovspor.forarbeider.remediation_ledger import remediation_of
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.version_release_models import digest_of
from lovspor.forarbeider.withdrawal_authorize import (
    WithdrawalAuthorizationContext,
    WithdrawalAuthorizationEvidence,
    WithdrawalAuthorizationInputs,
    authorize_withdrawal,
    latch_refusal,
)
from lovspor.forarbeider.withdrawal_manifest_signature import (
    WithdrawalManifestClaim,
    parsed_withdrawal_manifest,
    sign_withdrawal_manifest,
    verify_proposed_withdrawal,
)
from lovspor.forarbeider.withdrawal_models import WithdrawalInstruction, WithdrawalRevocation
from lovspor.forarbeider.withdrawal_proposal import prepare_withdrawal
from lovspor.forarbeider.withdrawal_publication import (
    WithdrawalPublicationRequest,
    _staged,
    withdrawal_transaction_of,
)
from lovspor.forarbeider.withdrawal_remediation import (
    RemediationAuthorization,
    verified_remediation,
)
from lovspor.forarbeider.workspace_identity import establish
from tests.unit.forarbeider_authorization_support import (
    BOT_NAMESPACES,
    Key,
    new_key,
    signer_line,
    trust_root,
)
from tests.unit.forarbeider_authorization_support import sign as ssh_sign
from tests.unit.forarbeider_execution_support import (
    APP,
    LEDGER_ID,
    NOW,
    WITNESS,
    KeySigner,
    Rig,
    control_history,
    make_rig,
    settings_for,
)
from tests.unit.forarbeider_release_control_support import (
    BOT,
    OWNER,
    OWNER_ALL,
    limits,
    policy_bytes,
    signed_by,
)
from tests.unit.test_forarbeider_fc9_withdrawal_publication import Room, prepared
from tests.unit.test_forarbeider_fc9_withdrawal_v2 import SIGNED

REPOSITORY = settings_for("A").repository
ATTEMPT = "a7" * 32
OTHER_RELEASE = "d1" * 32


def _private(path: Path) -> Path:
    path.mkdir(mode=0o700)
    return path


class Gate:
    """One prepared, signed withdrawal; its trust root, witness, workspace and ledger."""

    def __init__(
        self, tmp: Path, permits: tuple[str, ...] = (), remediation_until: datetime | None = None
    ) -> None:
        self.room = Room(tmp)
        desk = self.room.desk
        keys = tmp / "keys"
        self.controller, self.witness_key, self.stranger = (
            new_key(keys, name) for name in ("controller", "witness", "stranger")
        )
        self.root = self.root_of(tmp / "gate-root")
        desk.root = self.root
        self.record = desk.instruction(1)
        remediation = self.room.remediation(
            self.record,
            permits_under=permits,
            valid_until=remediation_until or SIGNED + timedelta(days=7),
        )
        self.request = self.room.request(self.record, remediation)
        outcome = self.room.prepare(self.request)
        self.transaction = prepared(outcome)
        self.clone = outcome.clone
        sign_withdrawal_manifest(self.clone, self.transaction, KeySigner(BOT, desk.bot))
        signer = KeySigner(WITNESS, self.witness_key)
        self.witness = OfflineAnchorWitness(_private(tmp / "witness"), signer)
        self.workspace = _private(tmp / "attempts")
        self.ledger = BudgetLedger(tmp / "ledger", LEDGER_ID)
        self.control = control_history(self.controller)
        self.limits = self._limits()
        self._anchor()

    def root_of(self, folder: Path, revoked: tuple[Key, ...] = ()) -> TrustRoot:
        desk = self.room.desk
        lines = [
            signer_line("owner", desk.owner, POLICY_NAMESPACE),
            signer_line(OWNER, self.controller, OWNER_ALL),
            signer_line(BOT, desk.bot, BOT_NAMESPACES),
            signer_line(WITNESS, self.witness_key, f"{ANCHOR_NAMESPACE},{CHECKPOINT_NAMESPACE}"),
        ]
        return trust_root(folder, lines, revoked)

    @property
    def base(self) -> str:
        return self.transaction.content.publication.base_commit

    @property
    def policy_id(self) -> str:
        return WithdrawalInstruction.model_validate_json(self.record).policy.policy_id

    def anchoring(self, **changes: Any) -> AnchorAuthority:
        fields: dict[str, Any] = {
            "witness": self.witness,
            "root": self.root,
            "checked_at": NOW,
            "workspace": self.workspace,
        }
        return AnchorAuthority(**(fields | changes))

    def _limits(self) -> LimitsEvidence:
        material = LimitsMaterial(records=(signed_by(limits(), self.controller, LIMITS_NAMESPACE),))
        evidence = verify_limits(LimitsRequest(policy_bytes(), material, NOW), self.root)
        assert evidence.status == "verified", evidence.reasons
        return evidence

    def _anchor(self) -> None:
        authority = self.anchoring()
        assert establish(self.workspace, REPOSITORY, authority, NOW).status == "established"
        assert initialize_ledger(self.ledger, authority, REPOSITORY).status == "verified"
        empty = AnchorQuery(
            "control_history", REPOSITORY, self.policy_id, control_chain((), self.policy_id)
        )
        assert initialize(empty, authority).status == "verified"
        self.anchor_control(self.control, 0)
        tid = self.transaction.transaction_id
        chain = workspace_chain("publication_attempts", self.workspace, tid)
        attempts = AnchorQuery("publication_attempts", REPOSITORY, tid, chain)
        assert initialize(attempts, authority).status == "verified"

    def anchor_control(self, history: tuple[SignedRecord, ...], anchored: int) -> None:
        self.control = history
        for count in range(anchored + 1, len(history) + 1):
            chain = control_chain(history[:count], self.policy_id)
            query = AnchorQuery("control_history", REPOSITORY, self.policy_id, chain)
            assert anchor_pending(query, self.anchoring()).status == "verified"

    def stop(self) -> None:
        """The owner signs a STOP; the latch records it as ``record_stop`` does."""
        self.anchor_control(control_history(self.controller, stopped=True), len(self.control))
        self.latch(f"owner_stop:{sha256(self.control[-1].record).hexdigest()}")

    def latch(self, *reasons: str) -> None:
        tid = self.transaction.transaction_id
        publication_attempts.latch(self.workspace, reasons, NOW, tid)
        scope = workspace_scope(self.workspace, REPOSITORY, self.anchoring())
        chain = workspace_chain("stop_latch", self.workspace, scope)
        query = AnchorQuery("stop_latch", REPOSITORY, scope, chain)
        assert anchor_pending(query, self.anchoring()).status == "verified"

    def append(self, raw: bytes) -> None:
        """Test setup: one ledger entry stored and anchored, as the ledger's own writer does."""
        publication_ledger.append_entry(self.ledger, raw)
        held = publication_ledger.entries(self.ledger)
        query = AnchorQuery("budget_ledger", REPOSITORY, LEDGER_ID, ledger_chain(held, LEDGER_ID))
        authority = self.anchoring(workspace=self.ledger.root)
        assert anchor_pending(query, authority).status == "verified"

    def planned(self, operation: Any) -> None:
        found = plan_entry(publication_ledger.entries(self.ledger), operation, self.limits)
        assert found.entry is not None, found.reasons
        self.append(entry_bytes(found.entry))

    def remediate(self, transaction: WithdrawalTransaction) -> None:
        sha = self.transaction.content.remediation_sha256
        operation = remediation_of(transaction, sha, LEDGER_ID, NOW - timedelta(minutes=1))
        anchoring = (self.anchoring(), REPOSITORY)
        outcome = publication_ledger.remediate(self.ledger, operation, self.limits, anchoring)
        assert outcome.status == "appended", outcome

    def inputs(self, **changes: Any) -> WithdrawalAuthorizationInputs:
        fields: dict[str, Any] = {
            "transaction": self.transaction,
            "publication": self.request,
            "control": self.control,
            "settings": settings_for("A"),
        }
        return WithdrawalAuthorizationInputs(**(fields | changes))

    def context(self, **changes: Any) -> WithdrawalAuthorizationContext:
        fields: dict[str, Any] = {
            "inputs": self.inputs(),
            "root": self.root,
            "clone": self.clone,
            "remote": lambda: self.base,
            "now": NOW,
            "attempt_id": ATTEMPT,
            "mode": "simulation",
            "facts": AdapterFacts(app=APP),
            "anchoring": self.anchoring(),
            "workspace": self.workspace,
            "ledger": self.ledger,
        }
        return WithdrawalAuthorizationContext(**(fields | changes))

    def authorize(self, **changes: Any) -> WithdrawalAuthorizationEvidence:
        return authorize_withdrawal(self.context(**changes))

    def offering(self, **changes: Any) -> WithdrawalAuthorizationEvidence:
        """Authorized with ``changes`` to the publication request the caller offers."""
        offered = self.request._replace(**changes)
        return self.authorize(inputs=self.inputs(publication=offered))

    def withdrawal(self, **changes: Any) -> WithdrawalPublicationRequest:
        return self.request._replace(withdrawal=self.request.withdrawal._replace(**changes))


@pytest.fixture
def gate(tmp_path: Path) -> Gate:
    return Gate(tmp_path)


def failing(evidence: WithdrawalAuthorizationEvidence) -> dict[str, tuple[str, ...]]:
    return {c.name: c.reasons for c in evidence.checks if c.status == "failed"}


def reasons_of(evidence: WithdrawalAuthorizationEvidence, name: str) -> tuple[str, ...]:
    return next(c.reasons for c in evidence.checks if c.name == name)


def denied_by(evidence: WithdrawalAuthorizationEvidence, *names: str) -> None:
    assert evidence.decision == "denied"
    assert set(names) <= set(evidence.denied_by), (names, failing(evidence))


def permitted(evidence: WithdrawalAuthorizationEvidence) -> None:
    assert evidence.decision == "simulation_only", failing(evidence)
    assert evidence.waived == ("ar7_repository_settings",)


# --- a clean withdrawal ----------------------------------------------------------------------


def test_a_clean_withdrawal_is_authorized_for_simulation_only(gate: Gate) -> None:
    evidence = gate.authorize()

    permitted(evidence)
    content = gate.transaction.content
    assert authentic(evidence, "withdrawal_authorization")
    assert evidence.production_authorized is False
    assert evidence.transaction_id == gate.transaction.transaction_id
    assert (
        evidence.instruction_sha256 == content.instruction_sha256 == sha256(gate.record).hexdigest()
    )
    assert evidence.remediation_sha256 == content.remediation_sha256
    assert evidence.files == content.files and evidence.path == "A"
    assert evidence.base_commit == evidence.remote_head == gate.base
    assert evidence.revocations_checked == ()
    assert evidence.stop_latch_reasons == () and evidence.permits_under == ()
    assert evidence.control_state == "not_stopped"
    assert evidence.withdrawal_manifest_signature_sha256 is not None
    names = {c.name for c in evidence.checks}
    assert {
        "withdrawal_proposal",
        "withdrawal_instruction",
        "instruction_signature",
        "remediation_authorization",
        "trust_root",
        "publisher",
        "stop_control",
        "stop_latch",
        "ledger_halt",
        "remediation_budget",
        "ar6_withdrawal_manifest_signature",
        "remote_head",
        "path_identity",
        "ar7_repository_settings",
        "ar5_control_anchor",
        "ar5_ledger_anchor",
    } == names


def test_evidence_edited_outside_the_verifier_is_not_authentic(gate: Gate) -> None:
    evidence = gate.authorize()

    edited = evidence.model_copy(update={"remote_head": "0" * 40})

    assert not authentic(edited, "withdrawal_authorization")
    assert not authentic(evidence, "publication_authorization")


def test_the_revocations_checked_are_recorded(gate: Gate) -> None:
    other = canonical_text(
        WithdrawalRevocation(
            instruction_sha256="0" * 64, signer_principal="owner", signed_at=SIGNED
        )
    ).encode()
    signed = SignedRecord(other, ssh_sign(gate.room.desk.owner, other))

    evidence = gate.offering(withdrawal=gate.request.withdrawal._replace(revocations=(signed,)))

    permitted(evidence)
    assert evidence.revocations_checked == (sha256(other).hexdigest(),)


# --- the owner's STOP and the withheld halt ----------------------------------------------------


def test_an_owner_stop_denies_a_remediation_that_does_not_permit_it(gate: Gate) -> None:
    gate.stop()

    evidence = gate.authorize()

    denied_by(evidence, "stop_control", "stop_latch")
    assert "owner_stop_not_permitted" in reasons_of(evidence, "stop_control")
    assert evidence.control_state == "stopped"


def test_an_owner_stop_passes_only_with_permits_under_owner_stop(tmp_path: Path) -> None:
    gate = Gate(tmp_path, ("owner_stop",))
    gate.stop()

    evidence = gate.authorize()

    permitted(evidence)
    assert evidence.permits_under == ("owner_stop",)
    assert evidence.control_state == "stopped"
    assert evidence.stop_latch_reasons[0].startswith("owner_stop:")


def test_owner_stop_permission_does_not_pass_a_withheld_latch(tmp_path: Path) -> None:
    gate = Gate(tmp_path, ("owner_stop",))
    gate.latch("published_authorization_unknown:" + "c" * 40)

    denied_by(gate.authorize(), "stop_latch")


def _withheld(gate: Gate) -> None:
    usage = BudgetUsage(documents=1, files=3, bytes=100, commits=1)
    common: dict[str, Any] = {
        "ledger_id": LEDGER_ID,
        "day": NOW.date(),
        "release_id": OTHER_RELEASE,
        "batch_id": "synthetic-batch-1",
        "amounts": usage,
    }
    gate.planned(
        LedgerOperation(operation="reserve", recorded_at=NOW - timedelta(minutes=10), **common)
    )
    consume = ConsumeOperation(
        recorded_at=NOW - timedelta(minutes=5),
        commit="c" * 40,
        receipt_sha256="e" * 64,
        receipt_classification="published_authorization_unknown",
        instruction_sha256="f" * 64,
        **common,
    )
    gate.planned(consume)
    gate.latch(f"published_authorization_unknown:{'c' * 40}")


def test_a_withheld_latch_and_ledger_halt_deny_without_withheld_halt(tmp_path: Path) -> None:
    gate = Gate(tmp_path, ("owner_stop",))
    _withheld(gate)
    assert publication_ledger.withheld_unresolved(publication_ledger.entries(gate.ledger))

    evidence = gate.authorize()

    denied_by(evidence, "ledger_halt", "stop_latch")
    assert reasons_of(evidence, "ledger_halt") == (f"ledger_withheld_unresolved:{OTHER_RELEASE}",)


def test_a_withheld_latch_and_ledger_halt_pass_with_withheld_halt(tmp_path: Path) -> None:
    gate = Gate(tmp_path, ("withheld_halt",))
    _withheld(gate)

    evidence = gate.authorize()

    permitted(evidence)
    assert evidence.stop_latch_reasons == (f"published_authorization_unknown:{'c' * 40}",)


@pytest.mark.parametrize(
    "reason",
    [
        "outcome_unknown",
        f"halted_integrity_failed:{'c' * 40}",
        f"halted_foreign_commit:{'c' * 40}",
        "remote_history_unverifiable:history_too_long",
        "receipt_conflict",
        "active_stop:key_revoked",
        "publisher_not_a_listed_bot_key_revoked",
        "something_no_slice_names",
    ],
)
def test_a_latch_no_remediation_may_pass_denies(tmp_path: Path, reason: str) -> None:
    gate = Gate(tmp_path, ("owner_stop", "withheld_halt"))
    gate.latch(reason)

    evidence = gate.authorize()

    denied_by(evidence, "stop_latch")
    assert reasons_of(evidence, "stop_latch") == (f"latch_not_passable:{reason}",)


def test_a_latch_with_one_impassable_reason_among_passable_ones_denies(tmp_path: Path) -> None:
    gate = Gate(tmp_path, ("owner_stop", "withheld_halt"))
    gate.latch(f"owner_stop:{'b' * 64}", "outcome_unknown")

    denied_by(gate.authorize(), "stop_latch")


def test_the_legacy_single_file_latch_denies(tmp_path: Path) -> None:
    gate = Gate(tmp_path, ("owner_stop", "withheld_halt"))
    (gate.workspace / "stop-latch.json").write_bytes(b"{}")

    evidence = gate.authorize()

    denied_by(evidence, "stop_latch")
    assert reasons_of(evidence, "stop_latch") == (
        f"latch_not_passable:{publication_attempts.LEGACY_LATCH_REASON}",
    )
    assert publication_attempts.latch_reasons(gate.workspace) == (
        publication_attempts.LEGACY_LATCH_REASON,
    )


def test_a_latch_the_adapter_reports_denies(tmp_path: Path) -> None:
    gate = Gate(tmp_path, ("owner_stop", "withheld_halt"))

    evidence = gate.authorize(facts=AdapterFacts(app=APP, latched=True))

    denied_by(evidence, "stop_latch")


def test_the_latch_allow_list_needs_the_matching_permission() -> None:
    assert latch_refusal(f"owner_stop:{'b' * 64}", ("owner_stop",)) is None
    assert latch_refusal(f"active_stop:{'b' * 64}", ("owner_stop",)) is None
    assert latch_refusal(f"published_unauthorized:{'c' * 40}", ("withheld_halt",)) is None
    assert latch_refusal(f"published_unauthorized:{'c' * 40}", ("owner_stop",)) is not None
    assert latch_refusal(f"owner_stop:{'b' * 64}", ("withheld_halt",)) is not None


def test_latch_reasons_reads_the_latch_in_force(gate: Gate) -> None:
    assert publication_attempts.latch_reasons(gate.workspace) == ()

    gate.latch("outcome_unknown", "receipt_conflict")

    assert publication_attempts.latch_reasons(gate.workspace) == (
        "outcome_unknown",
        "receipt_conflict",
    )


def test_a_broken_control_chain_denies_even_with_owner_stop_permitted(tmp_path: Path) -> None:
    gate = Gate(tmp_path, ("owner_stop",))
    forged = signed_by_stranger(gate)

    evidence = gate.authorize(inputs=gate.inputs(control=(forged,)))

    denied_by(evidence, "stop_control")
    assert "owner_stop_not_permitted" not in reasons_of(evidence, "stop_control")


def signed_by_stranger(gate: Gate) -> SignedRecord:
    record = gate.control[0].record
    return SignedRecord(record, ssh_sign(gate.stranger, record))


# --- the instruction ---------------------------------------------------------------------------


def test_a_forged_instruction_denies(gate: Gate) -> None:
    forged = SignedRecord(gate.record, ssh_sign(gate.stranger, gate.record))

    evidence = gate.offering(withdrawal=gate.request.withdrawal._replace(instruction=forged))

    denied_by(evidence, "withdrawal_instruction")
    assert reasons_of(evidence, "withdrawal_instruction")[0].startswith(
        "instruction:instruction_invalid"
    )


def test_an_expired_instruction_denies(gate: Gate) -> None:
    evidence = gate.authorize(now=SIGNED + timedelta(days=1))

    denied_by(evidence, "withdrawal_instruction")
    assert reasons_of(evidence, "withdrawal_instruction") == ("instruction:instruction_expired",)


def test_a_currently_revoked_instruction_denies(gate: Gate) -> None:
    revocation = canonical_text(
        WithdrawalRevocation(
            instruction_sha256=sha256(gate.record).hexdigest(),
            signer_principal="owner",
            signed_at=SIGNED,
        )
    ).encode()
    signed = SignedRecord(revocation, ssh_sign(gate.room.desk.owner, revocation))

    evidence = gate.offering(withdrawal=gate.request.withdrawal._replace(revocations=(signed,)))

    denied_by(evidence, "withdrawal_instruction")
    assert reasons_of(evidence, "withdrawal_instruction") == ("instruction:instruction_revoked",)
    assert evidence.revocations_checked == (sha256(revocation).hexdigest(),)


def test_a_foreign_instruction_denies(gate: Gate) -> None:
    record = gate.room.desk.instruction(1, repository="someone/elsewhere")
    foreign = SignedRecord(record, ssh_sign(gate.room.desk.owner, record))

    evidence = gate.offering(withdrawal=gate.request.withdrawal._replace(instruction=foreign))

    denied_by(evidence, "withdrawal_instruction")
    assert reasons_of(evidence, "withdrawal_instruction") == ("instruction:instruction_foreign",)


def test_an_instruction_signature_not_the_recorded_one_denies(gate: Gate) -> None:
    evidence = gate.offering(instruction_signature=b"not the recorded signature")

    denied_by(evidence, "instruction_signature")
    assert "instruction_signature_not_the_offered" in reasons_of(evidence, "instruction_signature")


def test_a_missing_or_forged_private_instruction_signature_denies(gate: Gate) -> None:
    sha = gate.transaction.content.instruction_sha256
    record = gate.clone / ".git" / "lovspor-withdrawal-instructions" / f"{sha}.sig"
    record.write_bytes(ssh_sign(gate.stranger, gate.record))

    forged = gate.authorize()
    record.unlink()
    missing = gate.authorize()

    denied_by(forged, "instruction_signature")
    assert any(
        r.startswith("instruction_signature:") for r in reasons_of(forged, "instruction_signature")
    )
    denied_by(missing, "instruction_signature")
    assert reasons_of(missing, "instruction_signature") == ("instruction_signature_missing",)


# --- the remediation authorization -------------------------------------------------------------


def _remediation(gate: Gate, key: Key | None = None, **changes: Any) -> SignedRecord:
    fields: dict[str, Any] = {"valid_until": SIGNED + timedelta(days=7)}
    return gate.room.remediation(gate.record, key, **(fields | changes))


def test_a_forged_remediation_denies(gate: Gate) -> None:
    evidence = gate.offering(remediation=_remediation(gate, gate.stranger))

    denied_by(evidence, "remediation_authorization")
    assert reasons_of(evidence, "remediation_authorization")[0].startswith(
        "remediation:remediation_invalid"
    )


def test_an_expired_remediation_denies(gate: Gate) -> None:
    short = _remediation(gate, valid_until=SIGNED + timedelta(hours=2))

    evidence = gate.offering(remediation=short)
    later = gate.authorize(
        inputs=gate.inputs(publication=gate.request._replace(remediation=short)),
        now=SIGNED + timedelta(hours=2),
    )

    assert "remediation_not_the_transactions" in reasons_of(evidence, "remediation_authorization")
    denied_by(later, "remediation_authorization")
    assert reasons_of(later, "remediation_authorization") == ("remediation:remediation_expired",)


def test_a_remediation_for_another_instruction_denies(gate: Gate) -> None:
    other = _remediation(gate, instruction_sha256="0" * 64)

    evidence = gate.offering(remediation=other)

    assert reasons_of(evidence, "remediation_authorization") == (
        "remediation:remediation_not_this_instruction",
    )


def test_a_remediation_for_another_repository_denies(gate: Gate) -> None:
    evidence = gate.offering(remediation=_remediation(gate, repository="someone/elsewhere"))

    assert reasons_of(evidence, "remediation_authorization") == ("remediation:remediation_foreign",)


def test_a_remediation_whose_limits_the_withdrawal_exceeds_denies(gate: Gate) -> None:
    files = gate.transaction.content.counts.files
    small = _remediation(gate, max_files=files - 1)

    evidence = gate.offering(remediation=small)

    denied_by(evidence, "remediation_authorization")
    assert "remediation_limits_exceeded" in reasons_of(evidence, "remediation_authorization")


@pytest.mark.parametrize(
    "changes",
    [
        {"max_files": 0},
        {"max_files": 17},
        {"max_bytes": 0},
        {"max_bytes": 4 * 1024 * 1024 + 1},
        {"valid_until": SIGNED},
        {"valid_until": SIGNED + timedelta(days=7, microseconds=1)},
        {"permits_under": ("owner_stop", "owner_stop")},
        {"permits_under": ("withheld_halt", "owner_stop")},
        {"path": "B"},
    ],
)
def test_remediation_authorization_rejects_out_of_contract_bounds(
    gate: Gate, changes: dict[str, Any]
) -> None:
    record, _ = verified_remediation(
        gate.root, gate.request.remediation, gate.transaction.content.instruction_sha256, NOW
    )

    with pytest.raises(ValueError):
        RemediationAuthorization.model_validate(record.model_dump() | changes)


def test_a_spent_authorization_denies_and_an_exact_retry_passes(tmp_path: Path) -> None:
    spent, retried = Gate(_private(tmp_path / "spent")), Gate(_private(tmp_path / "retry"))
    content = spent.transaction.content.model_copy(
        update={"instruction_signature_sha256": "e1" * 32}
    )
    other = WithdrawalTransaction(transaction_id=digest_of(content), content=content)
    spent.remediate(other)
    retried.remediate(retried.transaction)

    denied = spent.authorize()
    retry = retried.authorize()

    denied_by(denied, "remediation_budget")
    assert reasons_of(denied, "remediation_budget") == ("remediation_authorization_spent",)
    permitted(retry)


def test_an_exhausted_ordinary_budget_does_not_deny(gate: Gate) -> None:
    exhausted = BudgetUsage(documents=2, files=4, bytes=20_000, commits=3)
    gate.planned(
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

    permitted(gate.authorize())


def test_a_withdrawal_without_a_durable_ledger_denies(gate: Gate) -> None:
    evidence = gate.authorize(ledger=None)

    denied_by(evidence, "ledger_halt", "remediation_budget")


# --- the proposal, the base and the AR6 signature ----------------------------------------------


def test_a_moved_remote_head_denies(gate: Gate) -> None:
    evidence = gate.authorize(remote=lambda: "0" * 40)

    denied_by(evidence, "remote_head")
    assert evidence.remote_head == "0" * 40


def test_a_tampered_clone_file_denies(gate: Gate) -> None:
    (gate.clone / INDEX_FILE).write_bytes(b"tampered\n")

    evidence = gate.authorize()

    denied_by(evidence, "withdrawal_proposal")


def test_a_transaction_not_the_recomputed_one_denies(gate: Gate) -> None:
    evidence = gate.offering(withdrawal=gate.request.withdrawal._replace(base_commit="0" * 40))

    denied_by(evidence, "withdrawal_proposal")
    assert reasons_of(evidence, "withdrawal_proposal") == ("proposal_not_the_recomputed_one",)


def test_a_transaction_other_than_the_journals_denies(gate: Gate) -> None:
    content = gate.transaction.content.model_copy(update={"remediation_sha256": "e2" * 32})
    other = WithdrawalTransaction(transaction_id=digest_of(content), content=content)

    evidence = gate.authorize(inputs=gate.inputs(transaction=other))

    denied_by(evidence, "withdrawal_proposal")
    assert reasons_of(evidence, "withdrawal_proposal") == ("proposal_not_this_transaction",)


def _signature_record(gate: Gate) -> Path:
    sha = gate.transaction.content.withdrawal_manifest_sha256
    return gate.clone / SIGNATURES / f"{sha}.sig"


def test_a_bad_bot_signature_denies(gate: Gate) -> None:
    record = _signature_record(gate)
    manifest = (gate.clone / gate.transaction.content.withdrawal_manifest_path).read_bytes()
    record.write_bytes(ssh_sign(gate.stranger, manifest, "lovspor-forarbeider-release"))

    evidence = gate.authorize()

    denied_by(evidence, "ar6_withdrawal_manifest_signature")


def test_a_missing_bot_signature_denies(gate: Gate) -> None:
    _signature_record(gate).unlink()

    evidence = gate.authorize()

    denied_by(evidence, "ar6_withdrawal_manifest_signature")
    assert reasons_of(evidence, "ar6_withdrawal_manifest_signature") == (
        "manifest_signature_missing",
    )


def test_a_revoked_bot_denies(gate: Gate) -> None:
    revoked = gate.root_of(gate.room.tmp / "revoked-root", (gate.room.desk.bot,))

    evidence = gate.authorize(root=revoked, anchoring=gate.anchoring(root=revoked))

    denied_by(evidence, "publisher", "ar6_withdrawal_manifest_signature")


def test_path_b_is_never_a_remediation_route(gate: Gate) -> None:
    content = gate.transaction.content
    path_b = content.model_copy(update={"publication": publication_for("B", gate.base)})
    transaction = WithdrawalTransaction(transaction_id=digest_of(path_b), content=path_b)
    inputs = gate.inputs(transaction=transaction, settings=settings_for("B"))

    evidence = gate.authorize(inputs=inputs, facts=AdapterFacts())

    denied_by(evidence, "path_identity")
    assert reasons_of(evidence, "path_identity") == ("withdrawal_path_b_not_a_remediation_route",)


def test_production_is_always_denied(gate: Gate) -> None:
    evidence = gate.authorize(mode="production")

    assert evidence.decision == "denied" and evidence.production_authorized is False
    unavailable = {c.name for c in evidence.checks if c.status == "unavailable"}
    assert {
        "stop_latch",
        "ledger_halt",
        "remediation_budget",
        "ar5_control_anchor",
        "ar5_ledger_anchor",
    } <= unavailable
    assert set(evidence.denied_by) >= unavailable


def test_production_with_everything_else_passing_stays_denied(tmp_path: Path) -> None:
    gate = Gate(tmp_path, ("owner_stop", "withheld_halt"))

    evidence = gate.authorize(mode="production")

    assert evidence.decision == "denied"
    assert failing(evidence) == {}
    assert evidence.waived == ()


# --- AR6: signing, and the domain separation from releases ------------------------------------


def test_the_withdrawal_manifest_signature_verifies_and_is_create_only(gate: Gate) -> None:
    claim = WithdrawalManifestClaim(gate.transaction, REPOSITORY, BOT)
    before = _signature_record(gate).read_bytes()

    again = sign_withdrawal_manifest(
        gate.clone, gate.transaction, KeySigner(BOT, gate.room.desk.bot)
    )

    assert again == before == _signature_record(gate).read_bytes()
    assert verify_proposed_withdrawal(gate.clone, claim, gate.root, NOW).verified
    with pytest.raises(ForarbeiderRefusedError, match="manifest_signature_exists"):
        sign_withdrawal_manifest(gate.clone, gate.transaction, KeySigner(BOT, gate.stranger))


def test_only_the_prepared_transaction_is_signed(gate: Gate) -> None:
    content = gate.transaction.content.model_copy(update={"remediation_sha256": "e2" * 32})
    other = WithdrawalTransaction(transaction_id=digest_of(content), content=content)

    with pytest.raises(ForarbeiderRefusedError, match="withdrawal_refused: manifest_not_prepared"):
        sign_withdrawal_manifest(gate.clone, other, KeySigner(BOT, gate.room.desk.bot))


def test_a_withdrawal_and_a_release_manifest_never_verify_as_each_other(gate: Gate) -> None:
    desk = gate.room.desk
    release = desk.base[f"releases/{desk.release}.json"]
    withdrawal = (gate.clone / gate.transaction.content.withdrawal_manifest_path).read_bytes()

    assert parsed_manifest(withdrawal) == "manifest_unreadable"
    assert parsed_withdrawal_manifest(release) == "manifest_unreadable"
    assert parsed_withdrawal_manifest(withdrawal) != "manifest_unreadable"


# --- releases are unchanged --------------------------------------------------------------------


def test_a_release_in_the_same_state_is_still_denied(tmp_path: Path) -> None:
    rig = make_rig(tmp_path / "rig", "A")
    stopped = control_history(rig.owner, stopped=True)
    stopped_rig = replace(rig, inputs=rig.inputs._replace(control=stopped))
    publication_attempts.latch(
        rig.workspace,
        (f"owner_stop:{sha256(stopped[-1].record).hexdigest()}",),
        NOW,
        rig.transaction.transaction_id,
    )
    remediation = _owner_remediation(rig)
    assert verified_remediation(rig.root, remediation, "b1" * 32, NOW)[0].permits_under == (
        "owner_stop",
        "withheld_halt",
    )

    evidence = authorize(_release_context(stopped_rig))

    assert evidence.decision == "denied"
    assert {"stop_control", "stop_latch"} <= set(evidence.denied_by)


def _owner_remediation(rig: Rig) -> SignedRecord:
    record = RemediationAuthorization(
        authorization_id="synthetic-remediation-1",
        repository=REPOSITORY,
        instruction_sha256="b1" * 32,
        max_files=16,
        max_bytes=4 * 1024 * 1024,
        permits_under=("owner_stop", "withheld_halt"),
        signer_principal=OWNER,
        signed_at=NOW - timedelta(minutes=1),
        valid_until=NOW + timedelta(days=1),
    )
    return signed_by(record, rig.owner, POLICY_NAMESPACE)


def _release_context(rig: Rig) -> AuthorizationContext:
    request = rig.request()
    return AuthorizationContext(
        rig.inputs,
        rig.root,
        rig.clone,
        lambda: rig.base,
        NOW,
        next_attempt_id(request),
        "simulation",
        AdapterFacts(app=APP),
        rig.anchoring(),
        rig.workspace,
        rig.ledger,
        rig.quarantine,
        rig.source_log,
    )


# --- review P1-1: the previous bytes are the base commit's ------------------------------------


def _substituted_base(gate: Gate) -> WithdrawalTransaction:
    """A consistent re-preparation over a base whose catalogue alters an unrelated document.

    The journal, the staged previous bytes, the clone's files, the transaction
    and the bot signature all agree with each other; only the base commit's own
    tree disagrees with the staged previous catalogue.
    """
    journal = publication_stage.pending_journal(gate.clone)
    assert journal is not None
    base = publication_stage.base_files(gate.clone, journal)
    publication_stage.roll_back(gate.clone, journal)
    catalogue = base_catalogue(base)
    documents = tuple(
        d if d.document_id == "regjeringen-9000001" else d.model_copy(update={"title": "Swapped"})
        for d in catalogue.documents
    )
    swapped = catalogue.model_copy(update={"documents": documents})
    altered = base | {CATALOGUE_FILE: catalogue_bytes(swapped)}
    proposal = prepare_withdrawal(gate.request.withdrawal._replace(base=altered))
    transaction = withdrawal_transaction_of(
        proposal,
        sha256(gate.request.instruction_signature).hexdigest(),
        sha256(gate.request.remediation.record).hexdigest(),
    )
    (gate.clone / CATALOGUE_FILE).write_bytes(altered[CATALOGUE_FILE])
    journal = publication_stage.begin(gate.clone, transaction, _staged(proposal, altered))
    publication_stage.read_back(gate.clone, publication_stage.write_all(gate.clone, journal))
    sign_withdrawal_manifest(gate.clone, transaction, KeySigner(BOT, gate.room.desk.bot))
    tid = transaction.transaction_id
    chain = workspace_chain("publication_attempts", gate.workspace, tid)
    query = AnchorQuery("publication_attempts", REPOSITORY, tid, chain)
    assert initialize(query, gate.anchoring()).status == "verified"
    return transaction


def test_substituted_previous_bytes_of_the_base_deny(gate: Gate) -> None:
    transaction = _substituted_base(gate)
    assert transaction != gate.transaction

    evidence = gate.authorize(inputs=gate.inputs(transaction=transaction))

    denied_by(evidence, "withdrawal_proposal")
    assert reasons_of(evidence, "withdrawal_proposal") == ("proposal_base_not_the_base_commit",)
