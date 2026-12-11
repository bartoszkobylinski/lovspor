"""AR4b-1: fail-closed publication authorization, made fresh for one exact attempt (#738).

:func:`authorize` takes only raw, signed or engine-sealed material and checks
it **itself**, at the time it is given, immediately before a publication:

- ``proposal``: the AR4a clone holds a ``prepared`` journal of exactly this
  transaction and its read-back still proves every byte;
- ``plan``, ``quarantine``, ``trust_root``: the sealed plan and quarantine
  assessment are this transaction's, from the trust root in use;
- ``policy``: the FC7b approvals, verified now against the trust root, with
  their revocations, for exactly the plan's policy;
- ``publisher``: the configured bot principal is a bot key of the root holding
  the release and publication namespaces;
- ``limits``: the owner-signed limits, verified now, are the plan's and keep
  this batch within their caps;
- ``stop_control`` and ``stop_latch``: the owner-signed STOP/RESUME chain,
  verified now, is not stopped, and the persistent latch is not in force (read
  by this verifier from the workspace, not only reported by the adapter; the
  adapter can add a STOP, never remove one). In production (AR7c-11) the
  workspace is not witnessed yet: a latch found there fails, a broken chain
  refuses, and an unset latch or a missing workspace is ``unavailable``;
- ``ar5_control_anchor`` (AR5b, simulation): the control history for the
  plan's policy, the latch transitions and this transaction's attempts all
  verify against the independent witness
  (:mod:`~lovspor.forarbeider.publication_anchors`); no simulation may waive it;
- ``budget``: the ledger, replayed now, holds a reservation for exactly this
  transaction, under this batch, covering it and one commit. In simulation the
  ledger read is the durable one (AR5c, :mod:`~lovspor.forarbeider.publication_ledger`),
  never the bytes a caller offers, and a publication of this workspace the
  ledger has not settled yet denies (``ledger_settlement_pending``). Production
  (AR7c-11) reads the durable ledger too, never the offered bytes: a missing,
  unreadable, short, foreign or contested one fails, and one that would pass
  is ``unavailable`` (no witness anchors it yet);
- ``ar5_ledger_anchor`` (AR5c, simulation): that durable ledger verifies
  against the independent witness; no simulation may waive it;
- ``ar5_quarantine_anchor`` (AR5 integration, simulation): the quarantine the
  sealed plan honours is the head of the anchored AR5d-4 chain, read and
  re-verified now with its owner exceptions
  (:mod:`~lovspor.forarbeider.publication_quarantine`), never the caller's
  sealed assessment alone; no simulation may waive it;
- ``ar7_quarantine_source`` (AR7b-2, simulation): that chain is the one the
  engine-selected witness log includes at its pinned checkpoint, under the
  request's trust root (:mod:`~lovspor.forarbeider.publication_source`); the
  binding is sealed in the evidence; no simulation may waive it, and production
  has no implementation;
- ``remote_head``: ``main`` read now is the expected base;
- ``path_identity``: the configured path is the transaction's, and on path A
  the transport's App identity is the pinned one;
- ``bot_signature`` (path B): the local commit is the proposal from the base,
  signed by the bot in the release namespace;
- ``ar6_release_manifest_signature`` (AR6a, both paths, both modes): the
  proposed manifest's exact bytes carry the bot's genuine detached signature,
  bound to this transaction, the plan's policy and the configured repository
  (:mod:`~lovspor.forarbeider.publication_manifest_signature`). On path A it
  verifies the proposed bytes only, never a commit GitHub has not made; on
  path B it is checked besides, never instead of, the local commit's signature.
  No simulation may waive it.

What no slice implements yet is ``unavailable``, never passed: the AR1 gate
verdict (no passing state until D10, D11 and the lineage anchors),
FC7b's pending blockers (D6, D10, D11, the missing integration and an
unpinned trust root), in production the AR5 anchors of the control chain,
the ledger and the quarantine (until AR7 provides a production witness), and
the AR7 settings verification while no protection evidence is offered or the
engine has no reader configuration (``ar7_repository_settings``, AR7c-5:
:mod:`~lovspor.forarbeider.publication_repository_settings`). Production needs
every check passed, so it is denied; a simulation may waive exactly those, by
name (:mod:`lovspor.forarbeider.publication_execution_models`).

The evidence is sealed by this verifier, so evidence built or edited by a
caller is refused where it is used. Nothing is sent, written or signed here.
"""

from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from lovspor.forarbeider import publication_attempts, publication_ledger, publication_stage
from lovspor.forarbeider.control_plane_anchor import AnchorAuthority
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_authorization import (
    AuthorizationRequest,
    SignedRecord,
    verify_authorization,
)
from lovspor.forarbeider.policy_authorization_models import PolicyAuthorization
from lovspor.forarbeider.policy_trust import PUBLICATION_NAMESPACE, RELEASE_NAMESPACE, TrustRoot
from lovspor.forarbeider.publication_anchors import anchor_reasons, attempts_witness
from lovspor.forarbeider.publication_execution_models import (
    AppIdentity,
    AuthorizationCheck,
    AuthorizationEvidence,
    CheckName,
    Mode,
    PublicationSettings,
    decide,
)
from lovspor.forarbeider.publication_ledger import BudgetLedger
from lovspor.forarbeider.publication_manifest_signature import (
    ManifestClaim,
    ManifestSignature,
    verify_proposed,
)
from lovspor.forarbeider.publication_models import ProposalCounts, PublicationTransaction
from lovspor.forarbeider.publication_quarantine import (
    QuarantineClaim,
    WitnessedSource,
    quarantine_reasons,
)
from lovspor.forarbeider.publication_repository_settings import (
    ProtectionOffer,
    SettingsClaim,
    repository_settings,
)
from lovspor.forarbeider.publication_source import SourceClaim, source_reasons
from lovspor.forarbeider.publication_source_models import PublicationSourceBinding
from lovspor.forarbeider.release_contract_models import (
    BudgetUsage,
    ControlEvidence,
    LedgerEvidence,
    LimitsEvidence,
    PlanEvidence,
)
from lovspor.forarbeider.release_control import ControlRequest, verify_control
from lovspor.forarbeider.release_ledger import LedgerRequest, verify_ledger
from lovspor.forarbeider.release_limits import LimitsMaterial, LimitsRequest, verify_limits
from lovspor.forarbeider.release_limits_models import ReleaseConstraints
from lovspor.forarbeider.release_plan_models import ReleasePlan
from lovspor.forarbeider.release_provenance import authentic, issue_provenance
from lovspor.forarbeider.release_quarantine_models import QuarantineEvidence
from lovspor.forarbeider.version_release_models import PolicyReference, digest_of
from lovspor.forarbeider.witness_checkpoint import Witnessing

#: What stays unavailable until its slice exists; each a separate, named check.
_PENDING: tuple[tuple[CheckName, str], ...] = (
    ("ar1_gate_verdict", "ar1_gate_verdict_has_no_passing_state_before_d10_d11_and_anchors"),
)


class AuthorizationInputs(NamedTuple):
    """What a caller offers; nothing here is trusted until :func:`authorize` verifies it."""

    transaction: PublicationTransaction
    plan: PlanEvidence
    quarantine: QuarantineEvidence
    policy: AuthorizationRequest
    limits: LimitsMaterial
    control: tuple[SignedRecord, ...]
    ledger: tuple[bytes, ...]
    settings: PublicationSettings
    #: AR7c-5: the protection evidence, its anchor and the runner's report; judged, never believed.
    protection: ProtectionOffer | None = None


class AdapterFacts(NamedTuple):
    """What the adapter shows: App identity (A), local commit check (B), the stop latch."""

    app: AppIdentity | None = None
    local_commit: str | None = None
    commit_reasons: tuple[str, ...] | None = None
    latched: bool = False


class AuthorizationContext(NamedTuple):
    inputs: AuthorizationInputs
    root: TrustRoot
    clone: Path
    remote: Callable[[], str | None]
    now: datetime
    attempt_id: str
    mode: Mode
    facts: AdapterFacts = AdapterFacts()
    #: AR5b: the independent witness and the workspace whose state it anchors.
    anchoring: AnchorAuthority | None = None
    workspace: Path | None = None
    #: AR5c: the durable budget ledger; in simulation the only ledger the budget reads.
    ledger: BudgetLedger | None = None
    #: AR5 integration: the anchored quarantine chain; in simulation the only quarantine.
    quarantine: WitnessedSource | None = None
    #: AR7b-2: the witness log offered as the quarantine source; the engine's registry decides.
    source_log: Witnessing | None = None


class _Found(NamedTuple):
    """The verified evidence the checks rest on, for the record."""

    plan: ReleasePlan | None
    limits: LimitsEvidence
    control: ControlEvidence
    ledger: LedgerEvidence
    remote_head: str | None
    fingerprint: str | None
    manifest_signature: ManifestSignature
    source: PublicationSourceBinding | None = None


def _check(name: CheckName, reasons: list[str] | tuple[str, ...]) -> AuthorizationCheck:
    ordered = tuple(sorted(set(reasons)))
    return AuthorizationCheck(name=name, status="failed" if ordered else "passed", reasons=ordered)


def _unavailable(name: CheckName, reason: str) -> AuthorizationCheck:
    return AuthorizationCheck(name=name, status="unavailable", reasons=(reason,))


# --- the checks ----------------------------------------------------------------------------


def _proposal(context: AuthorizationContext) -> AuthorizationCheck:
    try:
        journal = publication_stage.pending_journal(context.clone)
        if journal is None or journal.state != "prepared":
            return _check("proposal", ["proposal_not_prepared"])
        if journal.transaction != context.inputs.transaction:
            return _check("proposal", ["proposal_not_this_transaction"])
        publication_stage.verify_proposal(context.clone, journal.transaction)
    except ForarbeiderRefusedError as error:
        return _check("proposal", [f"proposal:{error.detail}"])
    return _check("proposal", [])


def _plan_of(context: AuthorizationContext) -> ReleasePlan | None:
    evidence = context.inputs.plan
    plan = evidence.plan
    sealed = evidence.status == "verified" and authentic(evidence, "batch_plan")
    if plan is None or not sealed or evidence.plan_sha256 != digest_of(plan):
        return None
    return plan


def _plan(context: AuthorizationContext, plan: ReleasePlan | None) -> AuthorizationCheck:
    content = context.inputs.transaction.content
    if plan is None:
        return _check("plan", ["plan_unverified"])
    batch = next((b for b in plan.batches if b.batch_id == content.batch_id), None)
    documents = tuple(item.document_id for item in content.documents)
    reasons = [] if plan.plan_id == content.plan_id else ["plan_not_the_transactions"]
    if batch is None or batch.document_ids != documents:
        reasons.append("batch_not_the_transactions")
    return _check("plan", reasons)


def _quarantine(context: AuthorizationContext, plan: ReleasePlan | None) -> AuthorizationCheck:
    found = context.inputs.quarantine
    content = context.inputs.transaction.content
    sealed = found.status == "verified" and authentic(found, "quarantine_assessment")
    digest = digest_of(found.quarantine) if found.quarantine is not None else None
    same = digest is not None and digest == found.quarantine_sha256 == content.quarantine_sha256
    honoured = plan is not None and plan.basis.quarantine_sha256 == content.quarantine_sha256
    restricted = (
        {item.document_id for item in found.quarantine.documents} if found.quarantine else set()
    )
    reasons = [] if sealed and same and honoured else ["quarantine_not_the_transactions"]
    if restricted & {item.document_id for item in content.documents}:
        reasons.append("quarantined_document_in_transaction")
    return _check("quarantine", reasons)


def _trust_root(context: AuthorizationContext) -> AuthorizationCheck:
    """The plan, the quarantine and every anchor are verified under the one trust root in use."""
    root = context.root.sha256
    same = (
        context.inputs.plan.trust_root_sha256 == root == context.inputs.quarantine.trust_root_sha256
    )
    reasons = [] if same and context.root.entries else ["trust_root_not_the_plans"]
    anchoring = context.anchoring
    if anchoring is not None and anchoring.root.sha256 != root:
        reasons.append("anchor_trust_root_not_the_requests")
    return _check("trust_root", reasons)


def _approval_reasons(verdict: PolicyAuthorization) -> list[str]:
    found = [
        f"{label}:{reason}"
        for label, check in (
            ("policy_approval", verdict.policy_approval),
            ("automated_publication", verdict.automated_publication),
        )
        if check.status != "verified"
        for reason in check.reasons
    ]
    found += [
        f"revocation:{r}" for c in verdict.revocations if c.status != "verified" for r in c.reasons
    ]
    return found


def _policy(
    context: AuthorizationContext, plan: ReleasePlan | None
) -> tuple[AuthorizationCheck, AuthorizationCheck]:
    request = replace(context.inputs.policy, checked_at=context.now)
    try:
        verdict = verify_authorization(request, context.root)
    except ForarbeiderRefusedError as error:
        pending = _unavailable("fc7b_pending_blockers", "policy_unreadable")
        return _check("policy", [f"policy:{error.detail}"]), pending
    reasons = _approval_reasons(verdict)
    ours = PolicyReference(
        policy_id=verdict.policy_id,
        policy_version=verdict.policy_version,
        policy_sha256=verdict.policy_sha256,
    )
    if plan is None or plan.basis.policy != ours:
        reasons.append("policy_not_the_plans")
    pending = _unavailable("fc7b_pending_blockers", ",".join(verdict.blockers))
    return _check("policy", reasons), pending


def _publisher(context: AuthorizationContext) -> tuple[AuthorizationCheck, str | None]:
    return publisher_check(context.root, context.inputs.settings.bot_principal)


def publisher_check(root: TrustRoot, principal: str) -> tuple[AuthorizationCheck, str | None]:
    """``publisher``: an unrevoked bot key of ``root`` in the release and publication namespaces."""
    entry = next((e for e in root.entries if e.principal == principal), None)
    wanted = {RELEASE_NAMESPACE, PUBLICATION_NAMESPACE}
    good = entry is not None and entry.role == "bot_execution" and wanted <= set(entry.namespaces)
    revoked = entry is not None and entry.key_blob in root.revoked_blobs
    reasons = [] if good and not revoked else ["publisher_not_a_listed_bot_key"]
    return _check("publisher", reasons), None if entry is None else entry.fingerprint


def _within(counts: ProposalCounts, caps: ReleaseConstraints) -> bool:
    return (
        counts.documents <= caps.max_documents_per_batch
        and counts.files <= caps.max_files_per_batch
        and counts.bytes <= caps.max_bytes_per_batch
    )


def _limits(
    context: AuthorizationContext, plan: ReleasePlan | None
) -> tuple[AuthorizationCheck, LimitsEvidence]:
    policy = context.inputs.policy.policy
    request = LimitsRequest(policy, context.inputs.limits, context.now)
    evidence = verify_limits(request, context.root)
    reasons = [f"limits:{r}" for r in evidence.reasons]
    if evidence.status != "verified" or evidence.constraints is None:
        return _check("limits", reasons or ["limits_unverified"]), evidence
    if plan is None or evidence.limits_sha256 != plan.basis.limits_sha256:
        reasons.append("limits_not_the_plans")
    if not _within(context.inputs.transaction.content.counts, evidence.constraints):
        reasons.append("batch_over_limits")
    return _check("limits", reasons), evidence


def _control(
    context: AuthorizationContext, plan: ReleasePlan | None
) -> tuple[AuthorizationCheck, ControlEvidence]:
    policy_id = plan.basis.policy.policy_id if plan else None
    request = ControlRequest(context.inputs.control, policy_id, context.now)
    evidence = verify_control(request, context.root)
    if evidence.state == "not_stopped":
        return _check("stop_control", []), evidence
    reasons = [f"control:{r}" for r in evidence.reasons]
    reasons += [f"active_stop:{s}" for s in evidence.active_stops]
    return _check("stop_control", reasons or ["stopped"]), evidence


def batch_usage(transaction: PublicationTransaction) -> BudgetUsage:
    counts = transaction.content.counts
    return BudgetUsage(
        documents=counts.documents, files=counts.files, bytes=counts.bytes, commits=1
    )


def _covers(reserved: BudgetUsage | None, wanted: BudgetUsage) -> bool:
    names = ("documents", "files", "bytes", "commits")
    return reserved is not None and all(getattr(reserved, n) >= getattr(wanted, n) for n in names)


def _ledger_entries(context: AuthorizationContext) -> tuple[bytes, ...] | str:
    """The entries the budget reads: the durable ledger. Production never reads offered bytes
    (AR7c-11); a simulation without a durable ledger reads them, and its ledger anchor denies."""
    if context.ledger is None:
        missing = context.mode == "production"
        return "ledger:durable_ledger_missing" if missing else context.inputs.ledger
    try:
        return publication_ledger.entries(context.ledger)
    except (ForarbeiderRefusedError, OSError):
        return "ledger:unreadable"


def _unsettled(context: AuthorizationContext, held: tuple[bytes, ...]) -> list[str]:
    """AR5c: another release's open reservation, from any workspace, blocks spending.

    M14: so does a withheld publication the ledger consumed, its own included,
    until a separate owner decision resolves it (architecture §9.3a).
    """
    if context.ledger is None:
        return []
    pending = publication_ledger.outstanding(held, context.inputs.transaction.transaction_id)
    halted = publication_ledger.withheld_unresolved(held)
    return [f"ledger_settlement_pending:{other}" for other in pending] + [
        f"ledger_withheld_unresolved:{release}" for release in halted
    ]


def _budget(
    context: AuthorizationContext, limits: LimitsEvidence
) -> tuple[AuthorizationCheck, LedgerEvidence]:
    transaction = context.inputs.transaction
    day, release = context.now.date(), transaction.transaction_id
    held = _ledger_entries(context)
    if isinstance(held, str):
        missing = LedgerEvidence(status="invalid", source=None, reasons=(held,))
        return _check("budget", [held, "budget_not_reserved_for_this_transaction"]), missing
    evidence = verify_ledger(LedgerRequest(held, limits, day, release))
    reasons = [f"ledger:{r}" for r in evidence.reasons] + _unsettled(context, held)
    if evidence.status != "verified" or evidence.release_state != "reserved":
        reasons.append("budget_not_reserved_for_this_transaction")
    elif not _covers(evidence.release_reserved, batch_usage(transaction)):
        reasons.append("reservation_smaller_than_the_batch")
    if evidence.release_state == "reserved" and context.ledger is not None:
        batch = publication_ledger.reservation_batch(held, release)
        if batch != transaction.content.batch_id:
            reasons.append("reservation_not_this_batch")
    return _budget_check(context, reasons), evidence


def _budget_check(context: AuthorizationContext, reasons: list[str]) -> AuthorizationCheck:
    """AR7c-11: no witness anchors production's ledger yet, so it can deny, never pass."""
    if context.mode == "production" and not reasons:
        return _unavailable("budget", "budget_ledger_unanchored_production_witness_ar7_pending")
    return _check("budget", reasons)


def _remote(context: AuthorizationContext) -> tuple[AuthorizationCheck, str | None]:
    base = context.inputs.transaction.content.publication.base_commit
    return remote_check(context.remote, base)


def remote_check(
    remote: Callable[[], str | None], base: str
) -> tuple[AuthorizationCheck, str | None]:
    """``remote_head``: ``main`` read now is ``base``; the head read, ``None`` when unreadable."""
    try:
        head = remote()
    except Exception:
        return _check("remote_head", ["remote_unreadable"]), None
    return _check("remote_head", [] if head == base else ["remote_head_not_the_base"]), head


def _path_identity(context: AuthorizationContext) -> AuthorizationCheck:
    path = context.inputs.transaction.content.publication.path
    return path_identity_check(context.inputs.settings, path, context.facts.app)


def path_identity_check(
    settings: PublicationSettings, path: str, app: AppIdentity | None
) -> AuthorizationCheck:
    """``path_identity``: the configured path is ``path``; on A the App is the pinned one."""
    reasons = [] if settings.path == path else ["configured_path_not_the_transactions"]
    if path == "A" and (app is None or app != settings.app):
        reasons.append("app_identity_not_the_pinned_one")
    if path == "B" and app is not None:
        reasons.append("path_b_has_no_app")
    return _check("path_identity", reasons)


def _manifest_signature(
    context: AuthorizationContext, plan: ReleasePlan | None
) -> tuple[AuthorizationCheck, ManifestSignature]:
    """AR6a: the bot's signature on the proposed manifest's exact bytes; never waived."""
    settings = context.inputs.settings
    policy = None if plan is None else plan.basis.policy
    claim = ManifestClaim(
        context.inputs.transaction, policy, settings.repository, settings.bot_principal
    )
    found = verify_proposed(context.clone, claim, context.root, context.now)
    return _check("ar6_release_manifest_signature", found.reasons), found


def _bot_signature(context: AuthorizationContext) -> Iterator[AuthorizationCheck]:
    if context.inputs.transaction.content.publication.path != "B":
        return
    facts = context.facts
    if facts.local_commit is None or facts.commit_reasons is None:
        yield _check("bot_signature", ["local_commit_missing"])
    else:
        yield _check("bot_signature", list(facts.commit_reasons))


# --- the evidence --------------------------------------------------------------------------


def _checks(context: AuthorizationContext) -> tuple[list[AuthorizationCheck], _Found]:
    plan = _plan_of(context)
    policy, pending = _policy(context, plan)
    publisher, fingerprint = _publisher(context)
    limits_check, limits = _limits(context, plan)
    control_check, control = _control(context, plan)
    budget_check, ledger = _budget(context, limits)
    manifest_check, manifest = _manifest_signature(context, plan)
    remote_check, head = _remote(context)
    latch = _stop_latch(context)
    anchors = _control_anchor(context, plan)
    ledger_anchor = _ledger_anchor(context)
    found = [policy, pending, publisher, limits_check, control_check, latch, anchors, budget_check]
    source_check, source = _quarantine_source(context, plan)
    found += [ledger_anchor, _quarantine_anchor(context, plan), source_check, manifest_check]
    return [*_bindings(context, plan), *found, remote_check, *_execution(context)], _Found(
        plan, limits, control, ledger, head, fingerprint, manifest, source
    )


def _stop_latch(context: AuthorizationContext) -> AuthorizationCheck:
    """The verifier's own reading of the workspace's latch; the adapter's word only adds a STOP.

    AR7c-11: in production the workspace is a caller's path no witness anchors yet, so a
    latch found there denies, and an unset or unreadable one is never passed.
    """
    held = context.workspace
    if context.facts.latched or (held is not None and publication_attempts.latched(held)):
        return _check("stop_latch", ["stop_latch_set"])
    if context.mode != "production":
        return _check("stop_latch", [])
    if held is None:
        return _unavailable("stop_latch", "stop_latch_workspace_missing")
    return _unavailable("stop_latch", "stop_latch_unanchored_production_witness_ar7_pending")


def _latch_head(context: AuthorizationContext) -> str | None:
    """The latch transition the evidence is issued against (AR5b)."""
    held = context.workspace
    return None if held is None else publication_attempts.latch_head(held)[1]


def _control_anchor(context: AuthorizationContext, plan: ReleasePlan | None) -> AuthorizationCheck:
    """AR5b: the control history, the latch and the attempts, verified against the witness."""
    if context.mode == "production":
        return _unavailable("ar5_control_anchor", "control_anchor_production_witness_ar7_pending")
    policy_id = plan.basis.policy.policy_id if plan is not None else None
    found = anchor_reasons(
        (context.anchoring, context.ledger), context.workspace, context.inputs, policy_id
    )
    return _check("ar5_control_anchor", found)


def _ledger_anchor(context: AuthorizationContext) -> AuthorizationCheck:
    """AR5c: the durable budget ledger, verified against the witness; never waived."""
    if context.mode == "production":
        return _unavailable("ar5_ledger_anchor", "ledger_anchor_production_witness_ar7_pending")
    repository = context.inputs.settings.repository
    found = publication_ledger.anchor_reasons(context.ledger, context.anchoring, repository)
    return _check("ar5_ledger_anchor", found)


def _quarantine_anchor(
    context: AuthorizationContext, plan: ReleasePlan | None
) -> AuthorizationCheck:
    """AR5: the plan's quarantine is the anchored chain's head, re-verified now; never waived."""
    if context.mode == "production":
        return _unavailable(
            "ar5_quarantine_anchor", "quarantine_anchor_production_witness_ar7_pending"
        )
    anchoring = context.anchoring
    authority = None if anchoring is None else attempts_witness(anchoring, context.ledger)
    bound = (
        context.inputs.quarantine.quarantine_sha256,
        None if plan is None else plan.basis.quarantine_sha256,
    )
    policy = None if plan is None else plan.basis.policy
    claim = QuarantineClaim(context.inputs.settings.repository, bound, policy)
    found = quarantine_reasons((context.quarantine, authority), claim, context.now)
    return _check("ar5_quarantine_anchor", found)


def _source_claim(context: AuthorizationContext, plan: ReleasePlan | None) -> SourceClaim:
    transaction = context.inputs.transaction
    return SourceClaim(
        repository=context.inputs.settings.repository,
        trust_root_sha256=context.root.sha256,
        bound=(
            context.inputs.quarantine.quarantine_sha256,
            None if plan is None else plan.basis.quarantine_sha256,
        ),
        transaction_id=transaction.transaction_id,
        plan_id=transaction.content.plan_id,
        policy=None if plan is None else plan.basis.policy,
    )


def _quarantine_source(
    context: AuthorizationContext, plan: ReleasePlan | None
) -> tuple[AuthorizationCheck, PublicationSourceBinding | None]:
    """AR7b-2: the quarantine chain is the engine-selected log's, at its pinned checkpoint."""
    if context.mode == "production":
        return _unavailable(
            "ar7_quarantine_source", "quarantine_source_production_ar7_pending"
        ), None
    anchoring = context.anchoring
    authority = None if anchoring is None else attempts_witness(anchoring, context.ledger)
    claim = _source_claim(context, plan)
    held = (context.quarantine, authority)
    binding, reasons = source_reasons(context.source_log, held, claim, context.now)
    return _check("ar7_quarantine_source", reasons), binding


def _bindings(context: AuthorizationContext, plan: ReleasePlan | None) -> list[AuthorizationCheck]:
    return [
        _proposal(context),
        _plan(context, plan),
        _quarantine(context, plan),
        _trust_root(context),
    ]


def _repository_settings(context: AuthorizationContext) -> AuthorizationCheck:
    """AR7c-5: the engine's own recheck of GitHub, for this attempt; never the caller's verdict."""
    transaction = context.inputs.transaction
    claim = SettingsClaim(context.inputs.settings, context.attempt_id, transaction.transaction_id)
    return repository_settings(context.inputs.protection, claim)


def _execution(context: AuthorizationContext) -> list[AuthorizationCheck]:
    return [
        _path_identity(context),
        *_bot_signature(context),
        _repository_settings(context),
        *(_unavailable(name, reason) for name, reason in _PENDING),
    ]


def _bound(context: AuthorizationContext, found: _Found) -> dict[str, object]:
    """What the evidence binds besides the checks: the attempt, proposal, path and evidence."""
    transaction = context.inputs.transaction
    content = transaction.content
    return {
        "mode": context.mode,
        "attempt_id": context.attempt_id,
        "transaction_id": transaction.transaction_id,
        "plan_id": content.plan_id,
        "batch_id": content.batch_id,
        "release_manifest_path": content.release_manifest_path,
        "release_manifest_sha256": content.release_manifest_sha256,
        "files": content.files,
        "proposal_sha256": digest_of(*content.files),
        "path": content.publication.path,
        "base_commit": content.publication.base_commit,
        "remote_head": found.remote_head,
        "local_commit": context.facts.local_commit,
        "checked_at": context.now,
        "stop_latch_head_sha256": _latch_head(context),
        "release_manifest_signature_sha256": found.manifest_signature.signature_sha256,
    }


def _verified(context: AuthorizationContext, found: _Found) -> dict[str, object]:
    """The verified state behind the checks: policy, root, publisher, control, budget."""
    return {
        "policy": found.plan.basis.policy if found.plan else None,
        "trust_root_sha256": context.root.sha256,
        "publisher_principal": context.inputs.settings.bot_principal,
        "publisher_fingerprint": found.fingerprint,
        "control_state": found.control.state,
        "control_head_sha256": found.control.head_sha256,
        "quarantine_sha256": context.inputs.quarantine.quarantine_sha256,
        "quarantine_source": found.source,
        "limits_sha256": found.limits.limits_sha256,
        "budget_state": found.ledger.release_state,
        "budget_reserved": found.ledger.release_reserved,
    }


def authorize(context: AuthorizationContext) -> AuthorizationEvidence:
    """Every check for one exact attempt, made now; the decision follows from them alone."""
    checks, found = _checks(context)
    ordered = tuple(sorted(checks, key=lambda item: item.name))
    decision, denied_by, waived = decide(ordered, context.mode)
    evidence = AuthorizationEvidence.model_validate(
        {
            **_bound(context, found),
            **_verified(context, found),
            "checks": ordered,
            "decision": decision,
            "denied_by": denied_by,
            "waived": waived,
        }
    )
    return issue_provenance(evidence, "publication_authorization")
