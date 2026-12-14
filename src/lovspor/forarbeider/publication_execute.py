"""AR4b-1: execute one prepared publication transaction, in simulation only (#738; §9.3).

:func:`execute` is the only way to send, and it authorizes **itself**,
immediately before sending; a caller cannot hand it a decision:

1. The transaction's attempt records and receipts are read and proved linked. Sent before:
   ``unchanged`` only with A7's ``published_authorized`` receipt for the sent commit, otherwise
   ``verification_required`` (AR7c-10); a ``prepared_to_send`` with nothing after it, or an
   ``outcome_unknown``: ``recovery_required``. Nothing is sent again or blindly (AR4b-2).
2. The attempt id is derived from the transaction and the next sequence number; the path-A
   runner reports for it (AR7c-8). Path B first builds and validates its local commit (B6, B7).
3. :func:`~lovspor.forarbeider.publication_authorize.authorize` runs every check now.
   ``denied`` is recorded and returned; a STOP, a revocation or an unknown
   outcome sets the persistent stop latch.
4. :func:`publish_authorized` requires the authorizing verifier's seal, the ``simulation_only``
   decision, this transaction and attempt and a fresh check time; re-reads, under the lock, the
   STOP state the evidence was issued against (latch, latch transitions, owner control records, the
   witness), so sealed evidence never outlives a later STOP (AR5b); claims the workspace identity's
   one writer slot at the witness (AR5d-1, :mod:`~lovspor.forarbeider.workspace_writer`), so a copy
   of the workspace never sends as a second writer; records ``prepared_to_send`` durably **before**
   the mutation; proves the claim still current; reads GitHub again, never waived (AR7c-6,
   :mod:`.publication_pre_mutation`); sends once, only while that read is fresh; records
   ``published``, ``refused`` or ``outcome_unknown``; and releases the claim.

**Production is disabled.** :class:`Production` carries no transport, no remote, no signer and no
runner credentials: its authorization is always denied (every AR5-AR7 check is unavailable) and
nothing can be sent. A :class:`Simulation` waives the AR1, FC7b and AR5-AR7 checks (not AR7c-6's),
so its label is no boundary: it sends only through :mod:`~lovspor.forarbeider.publication_sandbox`
adapters, proved before authorization, before ``prepared_to_send`` is recorded and again right
before the mutation. Path A: exactly the in-memory
:class:`~lovspor.forarbeider.publication_sandbox.SimulatedGitHub`, by type identity; any other
transport is refused before it is read or posted to. Path B: a
:class:`~lovspor.forarbeider.publication_sandbox.DisposableRemote` made fresh in a private sandbox
and re-verified on disk (no symlink or ``..``, exactly its configuration, no hooks or alternates,
its token); a signer over a throwaway key. :mod:`lovspor.git_publish` cannot reach a network remote
or force a push.

A document-local failure never reaches here: AR4a returns it to AR3 before a
proposal exists, and a clone without a ``prepared`` proposal is denied.
"""

from collections.abc import Callable, Iterator, Mapping
from contextlib import ExitStack, contextmanager, nullcontext
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

from lovspor.forarbeider import (
    publication_anchors,
    publication_attempts,
    publication_ledger,
    publication_path_a,
    publication_path_b,
    publication_receipts,
    publication_sandbox,
    publication_source,
    publication_stage,
    workspace_writer,
)
from lovspor.forarbeider.control_plane_anchor import AnchorAuthority, verify
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.policy_trust import TrustRoot
from lovspor.forarbeider.publication_authorize import (
    AdapterFacts,
    AuthorizationContext,
    AuthorizationInputs,
    authorize,
)
from lovspor.forarbeider.publication_cancel_models import CANCELLED
from lovspor.forarbeider.publication_execution_models import (
    FRESH_SECONDS,
    AttemptRecord,
    AttemptState,
    AuthorizationEvidence,
    ExecutionStatus,
    evidence_digest,
)
from lovspor.forarbeider.publication_ledger import BudgetLedger
from lovspor.forarbeider.publication_manifest_signature import (
    ManifestClaim,
    held_signature,
    verify_proposed,
)
from lovspor.forarbeider.publication_path_b import Signer
from lovspor.forarbeider.publication_pre_mutation import Gate, recheck_attempt, unsent_if_expired
from lovspor.forarbeider.publication_quarantine import (
    QuarantineClaim,
    WitnessedSource,
    quarantine_reasons,
)
from lovspor.forarbeider.publication_runner_report import RunnerCredentials, with_runner_report
from lovspor.forarbeider.publication_sandbox import DisposableRemote, SimulatedGitHub
from lovspor.forarbeider.publication_source import log_held, same_source, unproven_at_send
from lovspor.forarbeider.release_control import ControlRequest, verify_control
from lovspor.forarbeider.release_provenance import authentic
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.witness_checkpoint import Witnessing
from lovspor.forarbeider.workspace_writer_models import WriterEvent


class ExecutionRequest(NamedTuple):
    inputs: AuthorizationInputs
    root: TrustRoot
    clone: Path
    workspace: Path
    #: The independent anchor witness (AR5a); without one, authorization is denied.
    anchoring: AnchorAuthority | None = None
    #: AR5c: the durable budget ledger; without one, a simulation is denied.
    ledger: BudgetLedger | None = None
    #: AR5 integration: the anchored quarantine chain; without one, a simulation is denied.
    quarantine: WitnessedSource | None = None
    #: AR7b-2: the witness log offered as the quarantine source; only the engine's registry
    #: makes it authoritative. Without a selected one, a simulation is denied.
    source_log: Witnessing | None = None


class Simulation(NamedTuple):
    """Explicit test adapters; production has none."""

    clock: Callable[[], datetime]
    transport: SimulatedGitHub | None = None
    remote: DisposableRemote | None = None
    signer: Signer | None = None
    runner: RunnerCredentials | None = None  # AR7c-8: the runner's own, loaded on its host


class Production(NamedTuple):
    """Production execution: no adapter exists, so it is always denied."""


Environment = Simulation | Production


class ExecutionOutcome(NamedTuple):
    status: ExecutionStatus
    commit: str | None
    evidence: AuthorizationEvidence | None
    evidence_sha256: str | None
    attempt: AttemptRecord | None


class _Step(NamedTuple):
    sequence: int
    previous: str | None
    attempt_id: str


def _not_eligible(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.RELEASE_NOT_ELIGIBLE, detail)


def attempt_id_of(transaction_id: str, sequence: int) -> str:
    """The id of a transaction's attempt at ``sequence``: derived, never chosen by a caller."""
    return sha256(f"publication-attempt/1:{transaction_id}:{sequence}".encode()).hexdigest()


def next_attempt_id(request: ExecutionRequest) -> str:
    return _step(request).attempt_id


def _step(request: ExecutionRequest) -> _Step:
    tid = request.inputs.transaction.transaction_id
    sequence, previous = publication_attempts.head(request.workspace, tid)
    return _Step(sequence, previous, attempt_id_of(tid, sequence))


def _record(
    request: ExecutionRequest, step: _Step, state: AttemptState, extra: Mapping[str, object]
) -> AttemptRecord:
    content = request.inputs.transaction.content
    fields: dict[str, object] = {
        "transaction_id": request.inputs.transaction.transaction_id,
        "release_manifest_sha256": content.release_manifest_sha256,
        "base_commit": content.publication.base_commit,
        "path": content.publication.path,
        "attempt_id": step.attempt_id,
        "sequence": step.sequence,
        "state": state,
        "previous_sha256": step.previous,
        "authorization_sha256": None,
        "commit": None,
    }
    record = AttemptRecord.model_validate({**fields, **extra})
    publication_attempts.append(request.workspace, record)
    publication_anchors.settle(request, "publication_attempts", record.transaction_id)
    return record


def _attempts_anchored(request: ExecutionRequest) -> bool:
    """Whether this transaction's attempts verify against their authoritative witness (AR5b,
    AR5d-3: the ledger's)."""
    authority = publication_anchors.attempts_authority_of(request)
    if authority is None:
        return False
    tid = request.inputs.transaction.transaction_id
    query = publication_anchors.workspace_query(
        request.inputs, request.workspace, "publication_attempts", tid
    )
    return verify(query, authority).status == "verified"


def _set_latch(request: ExecutionRequest, reasons: tuple[str, ...], at: datetime) -> None:
    """Set the latch at once, whatever the witness says; then anchor it when it can."""
    tid = request.inputs.transaction.transaction_id
    publication_attempts.latch(request.workspace, reasons, at, tid)
    publication_anchors.settle(request, "stop_latch")


def _cancelled(request: ExecutionRequest) -> AttemptRecord | None:
    """AR5d-3: the owner's cancellation of this transaction, once on record; it never sends."""
    tid = request.inputs.transaction.transaction_id
    found = [
        r for r in publication_attempts.records(request.workspace, tid) if CANCELLED in r.reasons
    ]
    return found[-1] if found else None


def _fenced(request: ExecutionRequest) -> ExecutionOutcome | None:
    """AR5d-3: ``refused``, nothing sent, once the owner cancelled the reservation."""
    cancelled = _cancelled(request)
    return None if cancelled is None else ExecutionOutcome("refused", None, None, None, cancelled)


def _settled(request: ExecutionRequest) -> ExecutionOutcome | None:
    """AR7c-10: ``published`` is A6's word; only recovery's ``published_authorized`` receipt
    for the sent commit is ``unchanged``. Without one: ``verification_required``, never a resend."""
    tid = request.inputs.transaction.transaction_id
    found = publication_attempts.records(request.workspace, tid)
    last = found[-1] if found else None
    sent = [r.commit for r in found if r.state == "published"]
    held = [r for r in publication_receipts.receipts(request.workspace) if r.transaction_id == tid]
    verified = [
        r.commit
        for r in held
        if r.classification == "published_authorized" and (not sent or r.commit in sent)
    ]
    if verified:
        return ExecutionOutcome("unchanged", verified[0], None, None, last)
    shown = sent + [r.commit for r in held if r.published]
    if shown:
        return ExecutionOutcome("verification_required", shown[0], None, None, last)
    if last is not None and last.state in ("prepared_to_send", "outcome_unknown"):
        return ExecutionOutcome("recovery_required", last.commit, None, None, last)
    return None


# --- adapters ------------------------------------------------------------------------------


def _files(request: ExecutionRequest) -> dict[str, bytes]:
    """The proposed bytes as the clone holds them, each re-hashed against the transaction.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible: proposal_bytes``.
    """
    found = {}
    for item in request.inputs.transaction.content.files:
        data = publication_stage.read_file(request.clone, item.path)
        if sha256(data).hexdigest() != item.sha256:
            raise _not_eligible("proposal_bytes")
        found[item.path] = data
    return found


def _manifest_signature(request: ExecutionRequest) -> bytes:
    """AR6b: the manifest's recorded signature, to be published with the commit.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible: manifest_signature_missing``
            when none is recorded; ``unsafe_output_path`` for an unsafe record.
    """
    digest = request.inputs.transaction.content.release_manifest_sha256
    held = held_signature(request.clone, digest)
    if not held:
        raise _not_eligible("manifest_signature_missing")
    return held


def _sealed_signature(request: ExecutionRequest, evidence: AuthorizationEvidence) -> bytes:
    """The recorded signature, read once, and exactly the one the evidence sealed.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible:
            authorization_stale:manifest_signature:not_the_evidences``.
    """
    try:
        held = _manifest_signature(request)
    except ForarbeiderRefusedError as error:
        raise _not_eligible("authorization_stale:manifest_signature:missing") from error
    if sha256(held).hexdigest() != evidence.release_manifest_signature_sha256:
        raise _not_eligible("authorization_stale:manifest_signature:not_the_evidences")
    return held


def _remote(request: ExecutionRequest, environment: Simulation) -> Callable[[], str | None]:
    """The read of the remote ``main``, through an adapter proved sandboxed first.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible`` for a missing adapter,
            a transport that is not the in-memory endpoint, or a remote that is
            not a verified disposable one.
    """
    settings = request.inputs.settings
    if request.inputs.transaction.content.publication.path == "A":
        if environment.transport is None:
            raise _not_eligible("adapter")
        transport = publication_sandbox.verified_transport(environment.transport)
        return lambda: transport.head(settings.repository, settings.branch)
    if environment.remote is None or environment.signer is None:
        raise _not_eligible("adapter")
    bare = publication_sandbox.verified_remote(environment.remote)
    return lambda: publication_path_b.remote_head(bare)


def _facts(request: ExecutionRequest, environment: Simulation, now: datetime) -> AdapterFacts:
    latched = publication_attempts.latched(request.workspace)
    transaction = request.inputs.transaction
    if transaction.content.publication.path == "A":
        transport = environment.transport
        return AdapterFacts(app=transport.identity if transport else None, latched=latched)
    signer = environment.signer
    if signer is None:
        raise _not_eligible("adapter")
    try:
        check = _local_commit(request, signer, now)
    except ForarbeiderRefusedError as error:
        return AdapterFacts(
            local_commit=None, commit_reasons=(f"local_commit:{error.detail}",), latched=latched
        )
    return AdapterFacts(local_commit=check.commit, commit_reasons=check.reasons, latched=latched)


def _local_commit(
    request: ExecutionRequest, signer: Signer, now: datetime
) -> publication_path_b.CommitCheck:
    """B6 and B7: the bot-signed commit of the proposal and its manifest signature, checked."""
    transaction = request.inputs.transaction
    files = _files(request)
    signature = _manifest_signature(request)
    commit = publication_path_b.build_commit(request.clone, transaction, (signer, now), signature)
    trust = (request.root, request.inputs.settings.bot_principal, now)
    context = (transaction, files, signature)
    return publication_path_b.verify_commit(request.clone, commit, context, trust)


# --- execution -----------------------------------------------------------------------------


def _latch_reasons(evidence: AuthorizationEvidence) -> tuple[str, ...]:
    found = [
        f"{check.name}:{reason}"
        for check in evidence.checks
        if check.status == "failed"
        for reason in check.reasons
        if "revoked" in reason or reason.startswith("active_stop:")
    ]
    return tuple(sorted(found))


def execute(request: ExecutionRequest, environment: Environment) -> ExecutionOutcome:
    """Authorize now, record, send once, record; never twice, never blindly.

    Raises:
        ForarbeiderRefusedError: ``corpus_locked: workspace`` while another
            execution or a recovery holds the workspace; forged attempt records;
            a simulation without the adapter its path needs.
    """
    with publication_attempts.workspace_lock(request.workspace), _ledger_held(request):
        settled = _fenced(request) or _settled(request)
        if settled is not None:
            return settled
        step = _step(request)
        request = with_runner_report(request, environment, step.attempt_id)  # AR7c-8
        evidence = authorize(_context(request, environment, step))
        if evidence.decision == "denied":
            return _denied(request, step, evidence)
        return _publish(evidence, request, environment)


def _context(
    request: ExecutionRequest, environment: Environment, step: _Step
) -> AuthorizationContext:
    base = (request.inputs, request.root, request.clone)
    if isinstance(environment, Production):  # AR7c-11: the verifier reads latch and ledger
        at = (lambda: None, _utc_now(), step.attempt_id)
        work, ledger = request.workspace, request.ledger
        return AuthorizationContext(*base, *at, "production", workspace=work, ledger=ledger)
    remote, now = _remote(request, environment), environment.clock()
    return AuthorizationContext(
        *base,
        remote,
        now,
        step.attempt_id,
        "simulation",
        _facts(request, environment, now),
        publication_anchors.authority_of(request),
        request.workspace,
        request.ledger,
        request.quarantine,
        request.source_log,
    )


@contextmanager
def _ledger_held(request: ExecutionRequest) -> Iterator[None]:
    """AR5c: the budget ledger's lock, taken inside the workspace lock (never the reverse).

    Then the quarantine chain's lock (AR5 integration): no successor is
    anchored between the final check and the send. Order: workspace, budget
    ledger, quarantine chain, the source log's store from the final check to
    the end of the send (AR7b-2), witness (a leaf); a successor's writer takes
    only the chain and the witness.
    """
    budget = (
        nullcontext() if request.ledger is None else publication_ledger.ledger_lock(request.ledger)
    )
    found = request.quarantine
    chain = (
        nullcontext()
        if found is None
        else publication_ledger.ledger_lock(BudgetLedger(found.store.root, found.store.ledger_id))
    )
    with budget, chain:
        yield


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _denied(
    request: ExecutionRequest, step: _Step, evidence: AuthorizationEvidence
) -> ExecutionOutcome:
    digest = evidence_digest(evidence)
    reasons = tuple(sorted(evidence.denied_by))
    record = None
    if not publication_anchors.identified(request):
        return ExecutionOutcome("denied", None, evidence, digest, None)
    if request.anchoring is None or _attempts_anchored(request):
        extra = {"authorization_sha256": digest, "reasons": reasons}
        record = _record(request, step, "denied", {**extra, "recorded_at": evidence.checked_at})
    latch = _latch_reasons(evidence)
    if latch:
        _set_latch(request, latch, evidence.checked_at)
    return ExecutionOutcome("denied", None, evidence, digest, record)


def _require_authorized(
    evidence: AuthorizationEvidence,
    request: ExecutionRequest,
    environment: Environment,
    step: _Step,
) -> datetime:
    if not isinstance(environment, Simulation):
        raise _not_eligible("production_execution_disabled")
    if (
        not authentic(evidence, "publication_authorization")
        or evidence.decision != "simulation_only"
    ):
        raise _not_eligible("authorization_not_authentic")
    if (evidence.transaction_id, evidence.attempt_id) != (
        request.inputs.transaction.transaction_id,
        step.attempt_id,
    ):
        raise _not_eligible("authorization_not_this_attempt")
    now = environment.clock()
    age = (now - evidence.checked_at).total_seconds()
    if not 0 <= age <= FRESH_SECONDS:
        raise _not_eligible("authorization_not_fresh")
    return now


def publish_authorized(
    evidence: AuthorizationEvidence, request: ExecutionRequest, environment: Environment
) -> ExecutionOutcome:
    """Record ``prepared_to_send``, send once through the simulation adapter, record the outcome.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible`` for evidence that is not
            this verifier's, not ``simulation_only``, not this attempt's or not fresh;
            ``corpus_locked: workspace`` while another execution or a recovery holds it.
    """
    with publication_attempts.workspace_lock(request.workspace), _ledger_held(request):
        return _publish(evidence, request, environment)


def _publish(
    evidence: AuthorizationEvidence, request: ExecutionRequest, environment: Environment
) -> ExecutionOutcome:
    """:func:`publish_authorized` under the workspace lock its caller holds."""
    if _cancelled(request) is not None:
        raise _not_eligible("reservation_cancelled")
    step = _step(request)
    now = _require_authorized(evidence, request, environment, step)
    if not isinstance(environment, Simulation):  # _require_authorized proved it is
        raise _not_eligible("production_execution_disabled")
    _still_current(evidence, request, now)
    signature = _sealed_signature(request, evidence)
    _sandboxed(environment, evidence.path)
    claim = workspace_writer.claim(request, step.attempt_id, now)
    try:
        _prepared(evidence, request, environment, (step, claim, now))
    except ForarbeiderRefusedError:
        workspace_writer.release(request, claim, environment.clock())
        raise
    sent = _sent_held(request, environment, (evidence, signature, claim))
    outcome = _after(request, environment, evidence, sent)
    workspace_writer.release(request, claim, environment.clock())
    return outcome


def _sent_held(
    request: ExecutionRequest,
    environment: Simulation,
    held: tuple[AuthorizationEvidence, bytes, WriterEvent],
) -> tuple[publication_path_a.Sent | publication_path_b.Sent, tuple[str, ...]]:
    """AR7b-2/AR7c-6: the final checks, GitHub read last, the send, the source proved again."""
    evidence, signature, claim = held
    with ExitStack() as still:
        try:
            still.enter_context(log_held(request.source_log))
            same_source(request, evidence, environment.clock())
            gate = recheck_attempt(request, evidence, environment.clock())
        except ForarbeiderRefusedError:
            workspace_writer.release(request, claim, environment.clock())
            raise
        if gate.refused:
            return publication_path_a.Sent("refused", None, gate.refused), ()
        sent = _send(request, environment, (evidence, signature, gate))
        unproven = unproven_at_send(lambda: same_source(request, evidence, environment.clock()))
    return sent, unproven


def _prepared(
    evidence: AuthorizationEvidence,
    request: ExecutionRequest,
    environment: Simulation,
    held: tuple[_Step, WriterEvent, datetime],
) -> None:
    """Record ``prepared_to_send``, then prove the attempt, the latch and the writer claim hold."""
    step, claim, now = held
    digest = evidence_digest(evidence)
    publication_source.seal_evidence(request.workspace, digest, canonical_text(evidence).encode())
    before = {"authorization_sha256": digest, "commit": evidence.local_commit, "recorded_at": now}
    _record(request, step, "prepared_to_send", before)
    if not _attempts_anchored(request):
        raise _not_eligible("anchor:publication_attempts_unanchored")
    if publication_attempts.latched(request.workspace):
        raise _not_eligible("stop_latch_set")
    workspace_writer.require_current(request, claim, environment.clock())


def _still_current(
    evidence: AuthorizationEvidence, request: ExecutionRequest, now: datetime
) -> None:
    """Under the locks: the STOP state and the reservation the evidence rests on still hold now.

    Sealed evidence stays fresh for a while; an owner STOP, a latch transition
    or an advanced control history since it was issued makes it stale. Read
    here from the workspace, the owner's records and the witness, never from
    the evidence or the caller.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible`` with
            ``authorization_stale:trust_root`` (the request's trust root, or its
            witness authority's, is not the one the evidence was issued under),
            ``stop_latch_set``,
            ``authorization_stale:stop_latch``, ``stop_control:<why>``,
            ``authorization_stale:control_history``, ``anchor:<family>:<status>`` or
            ``authorization_stale:reservation:<why>`` (AR5c: cancelled, settled,
            another batch, smaller than the batch, over the caps, another open one),
            ``authorization_stale:quarantine:<why>`` or
            ``authorization_stale:manifest_signature:<why>`` (AR6a: the held
            signature no longer verifies now, or is not the one the evidence was
            issued on).
    """
    held = request.workspace
    _same_root(request, evidence)
    if publication_attempts.latched(held):
        raise _not_eligible("stop_latch_set")
    if publication_attempts.latch_head(held)[1] != evidence.stop_latch_head_sha256:
        raise _not_eligible("authorization_stale:stop_latch")
    policy_id = evidence.policy.policy_id if evidence.policy is not None else None
    control = verify_control(ControlRequest(request.inputs.control, policy_id, now), request.root)
    if control.state != "not_stopped":
        raise _not_eligible(f"stop_control:{','.join(control.reasons) or 'stopped'}")
    if control.head_sha256 != evidence.control_head_sha256:
        raise _not_eligible("authorization_stale:control_history")
    found = _anchor_reasons(request, policy_id)
    if found:
        raise _not_eligible(f"anchor:{','.join(found)}")
    reservation = publication_ledger.reservation_reasons(request, now)
    if reservation:
        raise _not_eligible(f"authorization_stale:reservation:{','.join(reservation)}")
    _same_quarantine(request, evidence, now)
    _same_manifest_signature(request, evidence, now)


def _same_manifest_signature(
    request: ExecutionRequest, evidence: AuthorizationEvidence, now: datetime
) -> None:
    """AR6a: the held manifest signature still verifies now, and is the evidence's."""
    settings = request.inputs.settings
    claim = ManifestClaim(
        request.inputs.transaction, evidence.policy, settings.repository, settings.bot_principal
    )
    found = verify_proposed(request.clone, claim, request.root, now)
    reasons = list(found.reasons)
    if found.signature_sha256 != evidence.release_manifest_signature_sha256:
        reasons.append("not_the_evidences")
    if reasons:
        raise _not_eligible(f"authorization_stale:manifest_signature:{','.join(reasons)}")


def _same_root(request: ExecutionRequest, evidence: AuthorizationEvidence) -> None:
    """The request's trust root, and its witness authority's, are the evidence's."""
    roots = {request.root.sha256}
    if request.anchoring is not None:
        roots.add(request.anchoring.root.sha256)
    if roots != {evidence.trust_root_sha256}:
        raise _not_eligible("authorization_stale:trust_root")


def _same_quarantine(
    request: ExecutionRequest, evidence: AuthorizationEvidence, now: datetime
) -> None:
    """The anchored quarantine head is still the one the evidence was issued on."""
    authority = publication_anchors.attempts_authority_of(request)
    claim = QuarantineClaim(
        request.inputs.settings.repository, (evidence.quarantine_sha256,), evidence.policy
    )
    found = quarantine_reasons((request.quarantine, authority), claim, now)
    if found:
        raise _not_eligible(f"authorization_stale:quarantine:{','.join(found)}")
    same_source(request, evidence, now)  # AR7b-2: and still the selected log's source


def _anchor_reasons(request: ExecutionRequest, policy_id: str | None) -> tuple[str, ...]:
    """Why the anchored families or the ledger are not verified now; empty when they are."""
    authority = publication_anchors.authority_of(request)
    held = (authority, request.ledger)
    found = publication_anchors.anchor_reasons(held, request.workspace, request.inputs, policy_id)
    repository = request.inputs.settings.repository
    return found + publication_ledger.anchor_reasons(request.ledger, authority, repository)


def _sandboxed(environment: Simulation, path: str) -> None:
    """Prove the adapter sandboxed before anything is recorded; :func:`_send` proves it again."""
    if path == "A":
        publication_sandbox.verified_transport(environment.transport)
    else:
        publication_sandbox.verified_remote(environment.remote)


def _after(
    request: ExecutionRequest,
    environment: Simulation,
    evidence: AuthorizationEvidence,
    held: tuple[publication_path_a.Sent | publication_path_b.Sent, tuple[str, ...]],
) -> ExecutionOutcome:
    """Record what the send proved; an unknown outcome or an unproven source sets the latch."""
    sent, unproven = held
    tid = evidence.transaction_id
    digest = evidence_digest(evidence)
    step = _Step(*publication_attempts.head(request.workspace, tid), evidence.attempt_id)
    at = environment.clock()
    extra = {"commit": sent.commit, "reasons": sent.reasons, "authorization_sha256": digest}
    record = _record(request, step, sent.status, {**extra, "recorded_at": at})
    latch = (("outcome_unknown",) if sent.status == "outcome_unknown" else ()) + unproven
    if latch:
        _set_latch(request, latch, at)
    return ExecutionOutcome(sent.status, sent.commit, evidence, digest, record)


def _send(
    request: ExecutionRequest,
    environment: Simulation,
    sealed: tuple[AuthorizationEvidence, bytes, Gate],
) -> publication_path_a.Sent | publication_path_b.Sent:
    """Send once, only while the recheck's read is fresh; ``sealed`` adds the signature (AR6b)."""
    evidence, signature, gate = sealed
    if evidence.path == "A":
        if environment.transport is None:
            raise _not_eligible("adapter")
        transport = publication_sandbox.verified_transport(environment.transport)
        payload = publication_path_a.payload_of(
            request.inputs.transaction, _files(request), request.inputs.settings, signature
        )
        return unsent_if_expired(gate) or publication_path_a.send(
            transport, payload, request.inputs.settings
        )
    if environment.remote is None or evidence.local_commit is None:
        raise _not_eligible("adapter")
    bare = publication_sandbox.verified_remote(environment.remote)
    commit, at = evidence.local_commit, environment.clock()
    return unsent_if_expired(gate) or publication_path_b.push(request.clone, bare, commit, at)
