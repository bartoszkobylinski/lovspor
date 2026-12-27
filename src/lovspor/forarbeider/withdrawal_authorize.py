"""FC9 withdrawal v2, slice 2 (L3): fail-closed step 5 authorization of one withdrawal (#738).

:func:`authorize_withdrawal` checks one exact withdrawal attempt itself, at the
time it is given, immediately before a publication. Each check fails unless it
holds; the decision follows from the existing
:func:`~lovspor.forarbeider.publication_execution_models.decide` alone:

- ``withdrawal_proposal``: the clone holds a ``prepared`` journal of exactly
  this transaction and its read-back proves every byte; then the slice 1
  :func:`~lovspor.forarbeider.withdrawal_proposal.prepare_withdrawal`,
  recomputed now over the clone's base tree, yields the same transaction. A
  changed base, a changed proposal or a withdrawal already in the register fails;
- ``withdrawal_instruction``: the instruction verifies now, with the request's
  **current** revocations, and is the transaction's. The evidence records the
  digests of the revocation set checked;
- ``instruction_signature``: the owner signature recorded privately in the
  clone is the offered one, is the one the transaction binds, and verifies
  the instruction;
- ``remediation_authorization``: the owner's
  :class:`~lovspor.forarbeider.withdrawal_remediation.RemediationAuthorization`
  verifies now, is bound to this instruction (path A, this repository), is the
  one the transaction binds, and the transaction stays within its bounds;
- ``trust_root`` and ``publisher``: the trust root in use is the anchors', and
  the configured bot is an unrevoked bot key (the release check);
- ``stop_control``: the owner's STOP/RESUME chain verifies. ``not_stopped``
  passes; a verified owner STOP passes only when the authorization
  ``permits_under`` ``owner_stop``; a control error or an unverifiable chain fails;
- ``stop_latch``: the workspace's latch in force, read by this verifier. None
  passes; one passes only when every reason is on the allow-list
  (:data:`PASSABLE_LATCH`) and the authorization permits its condition. Any
  other reason (an unknown outcome, an integrity or foreign-commit halt, an
  unverifiable remote history, a receipt conflict, anything naming a
  revocation, anything unknown), the AR4b-1 single-file latch and a latch
  the adapter reports fail. In production it is ``unavailable``, as for releases;
- ``ledger_halt``: a withheld publication the ledger consumed (M14) halts it,
  unless the authorization ``permits_under`` ``withheld_halt``;
- ``remediation_budget``: the ledger holds no ``remediation`` entry spending
  this authorization, or exactly this transaction's (a retry). The ordinary
  budgets are not read: a remediation never spends them (decision D-D);
- ``ar6_withdrawal_manifest_signature``: the bot's signature on the proposed
  withdrawal manifest's exact bytes verifies (decision D-E,
  :mod:`~lovspor.forarbeider.withdrawal_manifest_signature`);
- ``remote_head``, ``path_identity`` (path A with the pinned App only; path B
  is never a remediation route), ``ar7_repository_settings``,
  ``ar5_control_anchor`` and ``ar5_ledger_anchor``: as for releases.

:func:`stale_reasons` is the send's re-check (L4): every check but the
remote and the adapter, made again under the send's locks, on the heads the
evidence was issued on.

Production is always denied (``production_execution_disabled`` when nothing
else is), and nothing here is waivable but what
:data:`~lovspor.forarbeider.publication_execution_models.WAIVABLE_IN_SIMULATION`
already names. The evidence is sealed by this verifier. Nothing is sent,
written or signed here, and nothing clears a STOP, a latch or a ledger halt:
the authorization only lets this one withdrawal through them.
"""

from collections.abc import Callable
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Final, Literal, NamedTuple, Self

from pydantic import model_validator

from lovspor.forarbeider import (
    publication_attempts,
    publication_clone,
    publication_ledger,
    publication_stage,
)
from lovspor.forarbeider.control_plane_anchor import AnchorAuthority
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_authorization_models import Instant
from lovspor.forarbeider.policy_trust import TrustRoot
from lovspor.forarbeider.publication_anchors import anchor_reasons
from lovspor.forarbeider.publication_authorize import (
    AdapterFacts,
    _check,
    _unavailable,
    path_identity_check,
    publisher_check,
    remote_check,
)
from lovspor.forarbeider.publication_execution_models import (
    AuthorizationCheck,
    CheckName,
    Mode,
    PublicationSettings,
    decide,
)
from lovspor.forarbeider.publication_ledger import BudgetLedger
from lovspor.forarbeider.publication_manifest_signature import ManifestSignature
from lovspor.forarbeider.publication_models import (
    CommitId,
    PreparationJournal,
    WithdrawalFile,
    WithdrawalTransaction,
)
from lovspor.forarbeider.publication_repository_settings import (
    ProtectionOffer,
    SettingsClaim,
    repository_settings,
)
from lovspor.forarbeider.release_contract_models import ControlEvidence
from lovspor.forarbeider.release_control import ControlRequest, verify_control
from lovspor.forarbeider.release_provenance import Provenance, issue_provenance
from lovspor.forarbeider.remediation_ledger import earlier_remediations, remediations
from lovspor.forarbeider.version_models import Digest, Frozen, NonBlank
from lovspor.forarbeider.version_release_models import digest_of
from lovspor.forarbeider.withdrawal_manifest_signature import (
    WithdrawalManifestClaim,
    verify_proposed_withdrawal,
)
from lovspor.forarbeider.withdrawal_models import WithdrawalInstruction
from lovspor.forarbeider.withdrawal_proposal import (
    WithdrawalRequest,
    prepare_withdrawal,
    verified_instruction,
)
from lovspor.forarbeider.withdrawal_publication import (
    WithdrawalPublicationRequest,
    held_instruction_signature,
    withdrawal_transaction_of,
)
from lovspor.forarbeider.withdrawal_remediation import (
    PermittedCondition,
    RemediationAuthorization,
    verified_remediation,
)

WITHDRAWAL_AUTHORIZATION_VERSION: Final = "withdrawal-authorization/1"
#: The latch reasons a remediation may pass (decisions D-A, D-B), by prefix, and the
#: condition its authorization must permit for each. Anything else fails.
PASSABLE_LATCH: Final[tuple[tuple[str, PermittedCondition], ...]] = (
    ("owner_stop:", "owner_stop"),
    ("active_stop:", "owner_stop"),
    ("published_authorization_unknown:", "withheld_halt"),
    ("published_unauthorized:", "withheld_halt"),
)


class WithdrawalAuthorizationInputs(NamedTuple):
    """What a caller offers; nothing here is trusted until :func:`authorize_withdrawal` checks it.

    ``publication.withdrawal.revocations`` is the **current** revocation evidence;
    its ``root`` and ``checked_at`` are replaced by the context's.
    """

    transaction: WithdrawalTransaction
    publication: WithdrawalPublicationRequest
    control: tuple[SignedRecord, ...]
    settings: PublicationSettings
    protection: ProtectionOffer | None = None


class WithdrawalAuthorizationContext(NamedTuple):
    """One attempt, as :class:`~lovspor.forarbeider.publication_authorize.AuthorizationContext`.

    ``facts.latched`` is the adapter's own word: any latch it reports fails; the
    latch in the workspace is read by the verifier, with its reasons.
    """

    inputs: WithdrawalAuthorizationInputs
    root: TrustRoot
    clone: Path
    remote: Callable[[], str | None]
    now: datetime
    attempt_id: str
    mode: Mode
    facts: AdapterFacts = AdapterFacts()
    anchoring: AnchorAuthority | None = None
    workspace: Path | None = None
    ledger: BudgetLedger | None = None


class WithdrawalAuthorizationEvidence(Frozen):
    """What the engine found for one withdrawal attempt, just before sending; sealed."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_withdrawal_authorization"] = (
        "forarbeider_withdrawal_authorization"
    )
    authorization_version: Literal["withdrawal-authorization/1"] = WITHDRAWAL_AUTHORIZATION_VERSION
    mode: Mode
    attempt_id: Digest
    transaction_id: Digest
    instruction_sha256: Digest
    instruction_signature_sha256: Digest
    remediation_sha256: Digest
    #: The digests of the revocation records the instruction was checked against.
    revocations_checked: tuple[Digest, ...]
    withdrawal_manifest_path: NonBlank
    withdrawal_manifest_sha256: Digest
    files: tuple[WithdrawalFile, ...]
    proposal_sha256: Digest
    path: Literal["A", "B"]
    base_commit: CommitId
    remote_head: str | None
    trust_root_sha256: Digest
    publisher_principal: NonBlank
    publisher_fingerprint: str | None
    control_state: Literal["stopped", "not_stopped"]
    control_head_sha256: Digest | None
    stop_latch_head_sha256: Digest | None
    #: The reasons of the latch in force when authorized; empty for none.
    stop_latch_reasons: tuple[NonBlank, ...]
    #: What the verified remediation authorization permits; empty when it did not verify.
    permits_under: tuple[PermittedCondition, ...]
    withdrawal_manifest_signature_sha256: Digest | None
    checked_at: Instant
    checks: tuple[AuthorizationCheck, ...]
    decision: Literal["denied", "simulation_only"]
    denied_by: tuple[NonBlank, ...]
    waived: tuple[NonBlank, ...]
    production_authorized: Literal[False] = False
    provenance: Provenance | None = None

    @model_validator(mode="after")
    def _decided_by_the_checks(self) -> Self:
        if (self.decision, self.denied_by, self.waived) != decide(self.checks, self.mode):
            raise ValueError("the decision follows from the checks and the mode alone")
        return self


class _Owner(NamedTuple):
    """The owner material that verified: the instruction and the remediation authorization."""

    instruction: WithdrawalInstruction | None
    remediation: RemediationAuthorization | None

    @property
    def permits(self) -> tuple[PermittedCondition, ...]:
        return () if self.remediation is None else self.remediation.permits_under

    @property
    def policy_id(self) -> str | None:
        return None if self.instruction is None else self.instruction.policy.policy_id


class _Found(NamedTuple):
    """The verified state the checks rest on, for the record."""

    owner: _Owner
    control: ControlEvidence
    latch: tuple[str, ...]
    fingerprint: str | None
    manifest_signature: ManifestSignature
    remote_head: str | None


# --- the owner's material ----------------------------------------------------------------------


def _request(context: WithdrawalAuthorizationContext) -> WithdrawalRequest:
    """The slice 1 request as checked now: this trust root, this time, the current revocations."""
    withdrawal = context.inputs.publication.withdrawal
    return withdrawal._replace(root=context.root, checked_at=context.now)


def _instruction(
    context: WithdrawalAuthorizationContext,
) -> tuple[AuthorizationCheck, WithdrawalInstruction | None]:
    try:
        record, digest = verified_instruction(_request(context))
    except ForarbeiderRefusedError as error:
        return _check("withdrawal_instruction", [f"instruction:{error.detail}"]), None
    if digest != context.inputs.transaction.content.instruction_sha256:
        return _check("withdrawal_instruction", ["instruction_not_the_transactions"]), None
    return _check("withdrawal_instruction", []), record


def _signature_reasons(context: WithdrawalAuthorizationContext, held: bytes) -> list[str]:
    """Whether the recorded bytes verify the instruction as the owner's signature, now."""
    request = _request(context)
    signed = SignedRecord(request.instruction.record, held)
    try:
        verified_instruction(request._replace(instruction=signed))
    except ForarbeiderRefusedError as error:
        return [f"instruction_signature:{error.detail}"]
    return []


def _instruction_signature(context: WithdrawalAuthorizationContext) -> AuthorizationCheck:
    content = context.inputs.transaction.content
    try:
        held = held_instruction_signature(context.clone, content.instruction_sha256)
    except ForarbeiderRefusedError:
        return _check("instruction_signature", ["instruction_signature_unreadable"])
    if held is None:
        return _check("instruction_signature", ["instruction_signature_missing"])
    offered = context.inputs.publication.instruction_signature
    reasons = [] if held == offered else ["instruction_signature_not_the_offered"]
    if sha256(held).hexdigest() != content.instruction_signature_sha256:
        reasons.append("instruction_signature_not_the_transactions")
    return _check("instruction_signature", reasons + _signature_reasons(context, held))


def _remediation(
    context: WithdrawalAuthorizationContext,
) -> tuple[AuthorizationCheck, RemediationAuthorization | None]:
    content = context.inputs.transaction.content
    offered = context.inputs.publication.remediation
    try:
        record, digest = verified_remediation(
            context.root, offered, content.instruction_sha256, context.now
        )
    except ForarbeiderRefusedError as error:
        return _check("remediation_authorization", [f"remediation:{error.detail}"]), None
    reasons = [] if digest == content.remediation_sha256 else ["remediation_not_the_transactions"]
    if content.counts.files > record.max_files or content.counts.bytes > record.max_bytes:
        reasons.append("remediation_limits_exceeded")
    return _check("remediation_authorization", reasons), None if reasons else record


# --- the proposal ------------------------------------------------------------------------------


def _recomputed_reasons(
    context: WithdrawalAuthorizationContext, journal: PreparationJournal
) -> list[str]:
    """The slice 1 proposal over the clone's base tree, now, must be this exact transaction.

    Every path the journal changes must hold, in the base it read, exactly the
    bytes the base commit's own tree holds there (or be absent from both): the
    staged previous bytes are proved against Git's objects, not only against the
    journal's digests. Every other path is the base commit's by the read-back.
    """
    offered = context.inputs.publication
    base = publication_stage.base_files(context.clone, journal)
    commit = context.inputs.transaction.content.publication.base_commit
    paths = [item.path for item in journal.operations]
    committed = publication_clone.committed_files(context.clone, commit, paths)
    if any(base.get(path) != committed.get(path) for path in paths):
        return ["proposal_base_not_the_base_commit"]
    proposal = prepare_withdrawal(_request(context)._replace(base=base))
    if proposal.status != "prepared":
        return ["proposal_already_withdrawn"]
    recomputed = withdrawal_transaction_of(
        proposal,
        sha256(offered.instruction_signature).hexdigest(),
        sha256(offered.remediation.record).hexdigest(),
    )
    return [] if recomputed == context.inputs.transaction else ["proposal_not_the_recomputed_one"]


def _proposal(context: WithdrawalAuthorizationContext) -> AuthorizationCheck:
    transaction = context.inputs.transaction
    try:
        journal = publication_stage.pending_journal(context.clone)
        if journal is None or journal.state != "prepared":
            return _check("withdrawal_proposal", ["proposal_not_prepared"])
        if journal.transaction != transaction:
            return _check("withdrawal_proposal", ["proposal_not_this_transaction"])
        publication_stage.verify_proposal(context.clone, transaction)
        reasons = _recomputed_reasons(context, journal)
    except ForarbeiderRefusedError as error:
        return _check("withdrawal_proposal", [f"proposal:{error.detail}"])
    return _check("withdrawal_proposal", reasons)


# --- the stop: control, latch and the ledger halt ----------------------------------------------


def _control(
    context: WithdrawalAuthorizationContext, owner: _Owner
) -> tuple[AuthorizationCheck, ControlEvidence]:
    """``not_stopped`` passes; a verified owner STOP only when the authorization permits it."""
    request = ControlRequest(context.inputs.control, owner.policy_id, context.now)
    evidence = verify_control(request, context.root)
    permitted = evidence.status == "verified" and "owner_stop" in owner.permits
    if evidence.state == "not_stopped" or permitted:
        return _check("stop_control", []), evidence
    reasons = [f"control:{r}" for r in evidence.reasons]
    reasons += [f"active_stop:{s}" for s in evidence.active_stops]
    if evidence.status == "verified":
        reasons.append("owner_stop_not_permitted")
    return _check("stop_control", reasons or ["stopped"]), evidence


def latch_refusal(reason: str, permits: tuple[PermittedCondition, ...]) -> str | None:
    """Why one latch reason stops this remediation; ``None`` when it may pass."""
    needed = next((c for prefix, c in PASSABLE_LATCH if reason.startswith(prefix)), None)
    if needed is None or "revoked" in reason:
        return f"latch_not_passable:{reason}"
    return None if needed in permits else f"latch_not_permitted:{reason}"


def _latch(
    context: WithdrawalAuthorizationContext, owner: _Owner
) -> tuple[AuthorizationCheck, tuple[str, ...]]:
    held = context.workspace
    try:
        found = () if held is None else publication_attempts.latch_reasons(held)
    except ForarbeiderRefusedError:
        return _check("stop_latch", ["stop_latch_unreadable"]), ()
    reasons = [r for r in (latch_refusal(x, owner.permits) for x in found) if r is not None]
    if context.facts.latched:
        reasons.append("stop_latch_reported_by_the_adapter")
    if reasons or context.mode != "production":
        return _check("stop_latch", reasons), found
    if held is None:
        return _unavailable("stop_latch", "stop_latch_workspace_missing"), found
    return _unavailable("stop_latch", "stop_latch_unanchored_production_witness_ar7_pending"), found


def _latch_head(context: WithdrawalAuthorizationContext) -> str | None:
    held = context.workspace
    try:
        return None if held is None else publication_attempts.latch_head(held)[1]
    except ForarbeiderRefusedError:
        return None


def _held(context: WithdrawalAuthorizationContext) -> tuple[bytes, ...] | str:
    """The durable ledger's entries; a withdrawal never reads offered ledger bytes."""
    if context.ledger is None:
        return "ledger_store_missing"
    try:
        return publication_ledger.entries(context.ledger)
    except (ForarbeiderRefusedError, OSError):
        return "ledger:unreadable"


def _ledgered(name: CheckName, reasons: list[str], mode: Mode) -> AuthorizationCheck:
    """AR7c-11: no witness anchors production's ledger yet, so it can deny, never pass."""
    if mode == "production" and not reasons:
        return _unavailable(name, f"{name}_unanchored_production_witness_ar7_pending")
    return _check(name, reasons)


def _ledger_halt(
    context: WithdrawalAuthorizationContext, held: tuple[bytes, ...] | str, owner: _Owner
) -> AuthorizationCheck:
    if isinstance(held, str):
        return _check("ledger_halt", [held])
    halted = publication_ledger.withheld_unresolved(held)
    permitted = "withheld_halt" in owner.permits
    reasons = [] if permitted else [f"ledger_withheld_unresolved:{r}" for r in halted]
    return _ledgered("ledger_halt", reasons, context.mode)


def _earlier(context: WithdrawalAuthorizationContext) -> dict[str, frozenset[str]]:
    """The authorizations the ledger's verified predecessors spent (an M14 succession)."""
    if context.ledger is None:
        return {}
    repository = context.inputs.settings.repository
    return earlier_remediations(context.ledger, context.anchoring, repository)


def _remediation_budget(
    context: WithdrawalAuthorizationContext, held: tuple[bytes, ...] | str
) -> AuthorizationCheck:
    """Single use: no entry spends this authorization, or exactly this transaction's does.

    Read across the ledger's verified lineage: a predecessor's spend counts.
    """
    if isinstance(held, str):
        return _check("remediation_budget", [held])
    transaction = context.inputs.transaction
    sha = transaction.content.remediation_sha256
    try:
        earlier = _earlier(context)
    except (ForarbeiderRefusedError, OSError) as error:
        detail = getattr(error, "detail", None) or "unreadable"
        return _check("remediation_budget", [f"remediation_lineage:{detail}"])
    spent_on = remediations(held).get(sha, frozenset()) | earlier.get(sha, frozenset())
    retry = spent_on <= {transaction.transaction_id}
    reasons = [] if retry else ["remediation_authorization_spent"]
    return _ledgered("remediation_budget", reasons, context.mode)


# --- as for releases -------------------------------------------------------------------------


def _trust_root(context: WithdrawalAuthorizationContext) -> AuthorizationCheck:
    reasons = [] if context.root.entries else ["trust_root_empty"]
    anchoring = context.anchoring
    if anchoring is not None and anchoring.root.sha256 != context.root.sha256:
        reasons.append("anchor_trust_root_not_the_requests")
    return _check("trust_root", reasons)


def _path_identity(context: WithdrawalAuthorizationContext) -> AuthorizationCheck:
    path = context.inputs.transaction.content.publication.path
    found = path_identity_check(context.inputs.settings, path, context.facts.app)
    reasons = list(found.reasons)
    if path != "A":
        reasons.append("withdrawal_path_b_not_a_remediation_route")
    return _check("path_identity", reasons)


def _manifest_signature(
    context: WithdrawalAuthorizationContext,
) -> tuple[AuthorizationCheck, ManifestSignature]:
    """AR6 (D-E): the bot's signature on the proposed withdrawal manifest; never waived."""
    settings = context.inputs.settings
    claim = WithdrawalManifestClaim(
        context.inputs.transaction, settings.repository, settings.bot_principal
    )
    found = verify_proposed_withdrawal(context.clone, claim, context.root, context.now)
    return _check("ar6_withdrawal_manifest_signature", found.reasons), found


def _anchors(context: WithdrawalAuthorizationContext, owner: _Owner) -> list[AuthorizationCheck]:
    """AR5: the control history, latch and attempts, and the ledger, against the witness."""
    if context.mode == "production":
        return [
            _unavailable("ar5_control_anchor", "control_anchor_production_witness_ar7_pending"),
            _unavailable("ar5_ledger_anchor", "ledger_anchor_production_witness_ar7_pending"),
        ]
    held = (context.anchoring, context.ledger)
    found = anchor_reasons(held, context.workspace, context.inputs, owner.policy_id)
    repository = context.inputs.settings.repository
    ledger = publication_ledger.anchor_reasons(context.ledger, context.anchoring, repository)
    return [_check("ar5_control_anchor", found), _check("ar5_ledger_anchor", ledger)]


def _repository_settings(context: WithdrawalAuthorizationContext) -> AuthorizationCheck:
    """AR7c-5: the engine's own recheck of GitHub, for this attempt."""
    transaction = context.inputs.transaction
    claim = SettingsClaim(context.inputs.settings, context.attempt_id, transaction.transaction_id)
    return repository_settings(context.inputs.protection, claim)


# --- the evidence ------------------------------------------------------------------------------


def _owner_checks(
    context: WithdrawalAuthorizationContext,
) -> tuple[list[AuthorizationCheck], _Owner]:
    instruction_check, instruction = _instruction(context)
    remediation_check, remediation = _remediation(context)
    owner = _Owner(instruction, remediation)
    held = _held(context)
    checks = [
        _proposal(context),
        instruction_check,
        _instruction_signature(context),
        remediation_check,
        _ledger_halt(context, held, owner),
        _remediation_budget(context, held),
    ]
    return checks, owner


def _checks(context: WithdrawalAuthorizationContext) -> tuple[list[AuthorizationCheck], _Found]:
    checks, owner = _owner_checks(context)
    control_check, control = _control(context, owner)
    latch_check, latch = _latch(context, owner)
    publisher, fingerprint = publisher_check(context.root, context.inputs.settings.bot_principal)
    manifest_check, manifest = _manifest_signature(context)
    base = context.inputs.transaction.content.publication.base_commit
    remote, head = remote_check(context.remote, base)
    checks += [control_check, latch_check, publisher, manifest_check, remote]
    checks += [_trust_root(context), _path_identity(context), _repository_settings(context)]
    checks += _anchors(context, owner)
    return checks, _Found(owner, control, latch, fingerprint, manifest, head)


def _bound(context: WithdrawalAuthorizationContext) -> dict[str, object]:
    """What the evidence binds besides the checks: the attempt, the transaction and the owner."""
    transaction = context.inputs.transaction
    content = transaction.content
    revocations = context.inputs.publication.withdrawal.revocations
    return {
        "mode": context.mode,
        "attempt_id": context.attempt_id,
        "transaction_id": transaction.transaction_id,
        "instruction_sha256": content.instruction_sha256,
        "instruction_signature_sha256": content.instruction_signature_sha256,
        "remediation_sha256": content.remediation_sha256,
        "revocations_checked": tuple(sorted({sha256(r.record).hexdigest() for r in revocations})),
        "withdrawal_manifest_path": content.withdrawal_manifest_path,
        "withdrawal_manifest_sha256": content.withdrawal_manifest_sha256,
        "files": content.files,
        "proposal_sha256": digest_of(*content.files),
        "path": content.publication.path,
        "base_commit": content.publication.base_commit,
        "checked_at": context.now,
    }


def _verified(context: WithdrawalAuthorizationContext, found: _Found) -> dict[str, object]:
    """The verified state behind the checks: root, publisher, control, latch, AR6."""
    return {
        "remote_head": found.remote_head,
        "trust_root_sha256": context.root.sha256,
        "publisher_principal": context.inputs.settings.bot_principal,
        "publisher_fingerprint": found.fingerprint,
        "control_state": found.control.state,
        "control_head_sha256": found.control.head_sha256,
        "stop_latch_head_sha256": _latch_head(context),
        "stop_latch_reasons": found.latch,
        "permits_under": found.owner.permits,
        "withdrawal_manifest_signature_sha256": found.manifest_signature.signature_sha256,
    }


# --- the send-time re-check (L4) -----------------------------------------------------------------


def _send_checks(
    context: WithdrawalAuthorizationContext,
) -> tuple[list[AuthorizationCheck], ControlEvidence, ManifestSignature]:
    """The checks a send repeats under its locks.

    Not repeated here: the remote head (``expectedHeadOid`` enforces it at
    GitHub), the path identity (the adapter's App, checked by the verified
    transport) and the repository settings (the pre-mutation gate re-reads them
    for this attempt just before the send).
    """
    checks, owner = _owner_checks(context)
    control_check, control = _control(context, owner)
    latch_check, _ = _latch(context, owner)
    manifest_check, manifest = _manifest_signature(context)
    publisher, _ = publisher_check(context.root, context.inputs.settings.bot_principal)
    checks += [control_check, latch_check, manifest_check, publisher, _trust_root(context)]
    return checks + _anchors(context, owner), control, manifest


def stale_reasons(
    context: WithdrawalAuthorizationContext, evidence: WithdrawalAuthorizationEvidence
) -> tuple[str, ...]:
    """Why ``evidence`` no longer holds at ``context.now``; empty when the send may go ahead.

    The send's re-check (L4), read from the clone, the workspace, the owner's
    records, the ledger and the witness, never from the evidence: the
    instruction against the request's **current** revocations, the owner's
    signature, the remediation authorization (validity, binding, bounds, single
    use), the STOP control, the latch, the ledger halt, the AR6 signature and
    the anchors must each pass again, and the trust root, control head, latch
    head and manifest signature must be the ones the evidence was issued on.
    """
    checks, control, manifest = _send_checks(context)
    reasons = [
        f"{check.name}:{reason}"
        for check in checks
        if check.status != "passed"
        for reason in check.reasons
    ]
    moved = (
        ("trust_root", context.root.sha256, evidence.trust_root_sha256),
        ("control_history", control.head_sha256, evidence.control_head_sha256),
        ("stop_latch", _latch_head(context), evidence.stop_latch_head_sha256),
        (
            "manifest_signature",
            manifest.signature_sha256,
            evidence.withdrawal_manifest_signature_sha256,
        ),
    )
    return tuple(reasons + [f"{name}_moved" for name, now, then in moved if now != then])


def authorize_withdrawal(
    context: WithdrawalAuthorizationContext,
) -> WithdrawalAuthorizationEvidence:
    """Every check for one exact withdrawal attempt, made now; the decision follows from them."""
    checks, found = _checks(context)
    ordered = tuple(sorted(checks, key=lambda item: item.name))
    decision, denied_by, waived = decide(ordered, context.mode)
    evidence = WithdrawalAuthorizationEvidence.model_validate(
        {
            **_bound(context),
            **_verified(context, found),
            "checks": ordered,
            "decision": decision,
            "denied_by": denied_by,
            "waived": waived,
        }
    )
    return issue_provenance(evidence, "withdrawal_authorization")
