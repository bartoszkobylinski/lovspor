"""FC9 withdrawal v2, slice 2 (L4): send one prepared withdrawal, path A, simulation only (#738).

:func:`execute_withdrawal` is the only way a withdrawal is sent, and, as a
release's :func:`~lovspor.forarbeider.publication_execute.execute`, it
authorizes **itself** immediately before sending:

1. **Locks.** The workspace, then the budget ledger (the release order).
   A transaction sent before is not sent again: ``unchanged`` once L5's
   recovery holds its ``published_authorized`` receipt, ``verification_required``
   while a ``published`` attempt or receipt is on record without one,
   ``recovery_required`` after a dangling ``prepared_to_send`` or an
   ``outcome_unknown``.
2. **Authorization.**
   :func:`~lovspor.forarbeider.withdrawal_authorize.authorize_withdrawal`, for
   the next attempt id, now.
3. **Denied:** recorded as a ``denied`` attempt and returned. Only a reason
   naming a revoked credential sets the latch, as for releases; the owner
   revoking the withdrawal's own instruction (``instruction_revoked``) is that
   instruction's end, not a credential revocation, and latches nothing.
4. **Otherwise** (:func:`publish_withdrawal_authorized`), under the same locks:

   1. the evidence is this verifier's sealed ``simulation_only`` decision for
      this transaction and attempt, and fresh
      (:data:`~lovspor.forarbeider.publication_execution_models.FRESH_SECONDS`);
   2. the **re-check at send**
      (:func:`~lovspor.forarbeider.withdrawal_authorize.stale_reasons`): the
      latch, the STOP control, the instruction with the request's current
      revocations, the remediation authorization and the ledger hold again,
      and the heads are the evidence's;
   3. the workspace identity's one writer slot is claimed;
   4. the ledger's ``remediation`` entry is recorded
      (:func:`~lovspor.forarbeider.publication_ledger.remediate_held`): the
      authorization is spent once, an exact retry is ``already_applied``;
   5. ``prepared_to_send`` is recorded and anchored. The
      :class:`~lovspor.forarbeider.publication_execution_models.AttemptRecord`
      is the release one: its ``release_manifest_sha256`` holds **the manifest
      the commit carries**, here the withdrawal manifest's digest;
   6. the pre-mutation recheck
      (:func:`~lovspor.forarbeider.publication_pre_mutation.recheck_attempt`),
      never waived;
   7. one ``createCommitOnBranch`` with ``expectedHeadOid`` = the base
      (:func:`~lovspor.forarbeider.publication_path_a.withdrawal_payload_of`).

**Outcomes** (an attempt record each): ``published``; ``refused`` (GitHub's
stale head, or the pre-mutation recheck: nothing published); or
``outcome_unknown`` (a lost or malformed answer), which sets the latch
``outcome_unknown`` as for releases. L5's recovery reads the remote for it;
nothing here sends twice.

**Path A only.** A path B withdrawal is refused before anything is read or
recorded (``withdrawal_path_b_not_a_remediation_route``). **Production is
disabled**: its authorization is always denied and nothing is sent.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

from pydantic import ValidationError

from lovspor.forarbeider import (
    publication_anchors,
    publication_attempts,
    publication_ledger,
    publication_path_a,
    publication_receipts,
    publication_sandbox,
    publication_source,
    publication_stage,
    workspace_writer,
)
from lovspor.forarbeider.control_plane_anchor import AnchorAuthority, verify
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.github_runner_report import produce_report
from lovspor.forarbeider.policy_trust import TrustRoot
from lovspor.forarbeider.publication_authorize import AdapterFacts
from lovspor.forarbeider.publication_execute import Production, Simulation, attempt_id_of
from lovspor.forarbeider.publication_execution_models import (
    FRESH_SECONDS,
    AttemptRecord,
    AttemptState,
    ExecutionStatus,
    evidence_digest,
)
from lovspor.forarbeider.publication_ledger import BudgetLedger
from lovspor.forarbeider.publication_manifest_signature import held_signature
from lovspor.forarbeider.publication_pre_mutation import Gate, recheck_attempt, unsent_if_expired
from lovspor.forarbeider.release_limits import LimitsMaterial, LimitsRequest, verify_limits
from lovspor.forarbeider.release_provenance import authentic
from lovspor.forarbeider.remediation_ledger import remediation_of
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.withdrawal_authorize import (
    WithdrawalAuthorizationContext,
    WithdrawalAuthorizationEvidence,
    WithdrawalAuthorizationInputs,
    authorize_withdrawal,
    stale_reasons,
)
from lovspor.forarbeider.withdrawal_models import WithdrawalInstruction
from lovspor.forarbeider.withdrawal_publication import held_instruction_signature
from lovspor.forarbeider.withdrawal_remediation import RemediationAuthorization
from lovspor.forarbeider.workspace_writer_models import WriterEvent

#: The one refusal of a withdrawal on path B (decision: path A only).
PATH_B_REFUSED = "withdrawal_path_b_not_a_remediation_route"


class WithdrawalExecutionRequest(NamedTuple):
    """One prepared withdrawal to send; nothing here is trusted until it is checked."""

    inputs: WithdrawalAuthorizationInputs
    root: TrustRoot
    clone: Path
    workspace: Path
    #: The independent anchor witness (AR5a); without one, authorization is denied.
    anchoring: AnchorAuthority | None = None
    #: The durable budget ledger the remediation entry is recorded in; without one, denied.
    ledger: BudgetLedger | None = None
    #: The owner's publication policy bytes and signed limits the ledger chain binds (M14):
    #: the remediation entry is linked to them, verified here at the send.
    policy: bytes | None = None
    limits: LimitsMaterial = LimitsMaterial()


class WithdrawalOutcome(NamedTuple):
    """As :class:`~lovspor.forarbeider.publication_execute.ExecutionOutcome`, with the
    withdrawal's evidence."""

    status: ExecutionStatus
    commit: str | None
    evidence: WithdrawalAuthorizationEvidence | None
    evidence_sha256: str | None
    attempt: AttemptRecord | None


Environment = Simulation | Production


class _Step(NamedTuple):
    sequence: int
    previous: str | None
    attempt_id: str


def _refused(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.WITHDRAWAL_REFUSED, detail)


def _step(request: WithdrawalExecutionRequest) -> _Step:
    tid = request.inputs.transaction.transaction_id
    sequence, previous = publication_attempts.head(request.workspace, tid)
    return _Step(sequence, previous, attempt_id_of(tid, sequence))


def next_withdrawal_attempt_id(request: WithdrawalExecutionRequest) -> str:
    """The id of the transaction's next attempt: derived, never chosen by a caller."""
    return _step(request).attempt_id


def _record(
    request: WithdrawalExecutionRequest, step: _Step, state: AttemptState, extra: dict[str, object]
) -> AttemptRecord:
    """Append one attempt record and anchor it; the manifest is the one the commit carries."""
    transaction = request.inputs.transaction
    content = transaction.content
    fields: dict[str, object] = {
        "transaction_id": transaction.transaction_id,
        "release_manifest_sha256": content.withdrawal_manifest_sha256,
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


def _attempts_anchored(request: WithdrawalExecutionRequest) -> bool:
    authority = publication_anchors.attempts_authority_of(request)
    if authority is None:
        return False
    tid = request.inputs.transaction.transaction_id
    query = publication_anchors.workspace_query(
        request.inputs, request.workspace, "publication_attempts", tid
    )
    return verify(query, authority).status == "verified"


def _set_latch(request: WithdrawalExecutionRequest, reasons: tuple[str, ...], at: datetime) -> None:
    """Set the latch at once, whatever the witness says; then anchor it when it can."""
    tid = request.inputs.transaction.transaction_id
    publication_attempts.latch(request.workspace, reasons, at, tid)
    publication_anchors.settle(request, "stop_latch")


def _settled(request: WithdrawalExecutionRequest) -> WithdrawalOutcome | None:
    """Sent before: never again. Only L5's ``published_authorized`` receipt is ``unchanged``."""
    tid = request.inputs.transaction.transaction_id
    found = publication_attempts.records(request.workspace, tid)
    last = found[-1] if found else None
    sent = [r.commit for r in found if r.state == "published"]
    held = [r for r in publication_receipts.receipts(request.workspace) if r.transaction_id == tid]
    verified = [r.commit for r in held if r.classification == "published_authorized"]
    if verified:
        return WithdrawalOutcome("unchanged", verified[0], None, None, last)
    shown = sent + [r.commit for r in held if r.published]
    if shown:
        return WithdrawalOutcome("verification_required", shown[0], None, None, last)
    if last is not None and last.state in ("prepared_to_send", "outcome_unknown"):
        return WithdrawalOutcome("recovery_required", last.commit, None, None, last)
    return None


def _require_route(request: WithdrawalExecutionRequest) -> None:
    if request.inputs.transaction.content.publication.path != "A":
        raise _refused(PATH_B_REFUSED)


@contextmanager
def _locked(request: WithdrawalExecutionRequest) -> Iterator[None]:
    """The workspace, then the budget ledger: the release order, never the reverse."""
    ledger = request.ledger
    budget = nullcontext() if ledger is None else publication_ledger.ledger_lock(ledger)
    with publication_attempts.workspace_lock(request.workspace), budget:
        yield


# --- authorization -----------------------------------------------------------------------------


def execute_withdrawal(
    request: WithdrawalExecutionRequest, environment: Environment
) -> WithdrawalOutcome:
    """Authorize now, record, send once through path A, record; never twice, never blindly.

    Raises:
        ForarbeiderRefusedError: ``withdrawal_refused`` with
            ``withdrawal_path_b_not_a_remediation_route``, ``adapter`` or
            ``authorization_stale:<why>``; ``corpus_locked`` while another
            execution holds the workspace or the ledger; the ledger's and the
            writer slot's own refusals. Nothing is sent.
    """
    _require_route(request)
    with _locked(request):
        settled = _settled(request)
        if settled is not None:
            return settled
        step = _step(request)
        request = _with_runner_report(request, environment, step.attempt_id)
        evidence = authorize_withdrawal(_context(request, environment, step))
        if evidence.decision == "denied":
            return _denied(request, step, evidence)
        return _publish(evidence, request, environment)


def _with_runner_report(
    request: WithdrawalExecutionRequest, environment: Environment, attempt_id: str
) -> WithdrawalExecutionRequest:
    """AR7c-8, as for releases: the runner's own report for this attempt, in the offer."""
    inputs = request.inputs
    offer = inputs.protection
    if offer is None or not isinstance(environment, Simulation):
        return request
    runner = environment.runner
    tid = inputs.transaction.transaction_id
    report = None if runner is None else produce_report(attempt_id, tid, runner)
    reported = inputs._replace(protection=offer._replace(runner_report=report))
    return request._replace(inputs=reported)


def _remote(
    request: WithdrawalExecutionRequest, environment: Simulation
) -> Callable[[], str | None]:
    """The read of the remote ``main``, through the in-memory endpoint only."""
    if environment.transport is None:
        raise _refused("adapter")
    transport = publication_sandbox.verified_transport(environment.transport)
    settings = request.inputs.settings
    return lambda: transport.head(settings.repository, settings.branch)


def _context(
    request: WithdrawalExecutionRequest, environment: Environment, step: _Step
) -> WithdrawalAuthorizationContext:
    base = (request.inputs, request.root, request.clone)
    work, ledger = request.workspace, request.ledger
    if isinstance(environment, Production):  # the verifier reads latch and ledger
        now = datetime.now(UTC)
        return WithdrawalAuthorizationContext(
            *base, lambda: None, now, step.attempt_id, "production", workspace=work, ledger=ledger
        )
    transport = environment.transport
    facts = AdapterFacts(app=transport.identity if transport is not None else None)
    remote, now = _remote(request, environment), environment.clock()
    authority = publication_anchors.authority_of(request)
    return WithdrawalAuthorizationContext(
        *base, remote, now, step.attempt_id, "simulation", facts, authority, work, ledger
    )


def _latch_reasons(evidence: WithdrawalAuthorizationEvidence) -> tuple[str, ...]:
    """A revoked credential latches, as for releases; the instruction's own revocation does not."""
    found = [
        f"{check.name}:{reason}"
        for check in evidence.checks
        if check.status == "failed"
        for reason in check.reasons
        if "revoked" in reason and not reason.endswith("instruction_revoked")
    ]
    return tuple(sorted(found))


def _denied(
    request: WithdrawalExecutionRequest, step: _Step, evidence: WithdrawalAuthorizationEvidence
) -> WithdrawalOutcome:
    digest = evidence_digest(evidence)
    record = None
    if not publication_anchors.identified(request):
        return WithdrawalOutcome("denied", None, evidence, digest, None)
    if request.anchoring is None or _attempts_anchored(request):
        reasons = tuple(sorted(evidence.denied_by))
        extra = {"authorization_sha256": digest, "reasons": reasons}
        record = _record(request, step, "denied", {**extra, "recorded_at": evidence.checked_at})
    latch = _latch_reasons(evidence)
    if latch:
        _set_latch(request, latch, evidence.checked_at)
    return WithdrawalOutcome("denied", None, evidence, digest, record)


# --- the send ----------------------------------------------------------------------------------


def publish_withdrawal_authorized(
    evidence: WithdrawalAuthorizationEvidence,
    request: WithdrawalExecutionRequest,
    environment: Environment,
) -> WithdrawalOutcome:
    """Re-check, account, record ``prepared_to_send``, send once, record the outcome.

    As :func:`execute_withdrawal`, a transaction sent before, or with an attempt
    pending or of unknown outcome, is never sent again: its settled outcome is
    returned (``unchanged``, ``verification_required`` or ``recovery_required``).

    Raises:
        ForarbeiderRefusedError: ``withdrawal_refused`` for evidence that is not
            this verifier's, not ``simulation_only``, not this attempt's, not
            fresh or no longer current (``authorization_stale:<why>``), and on
            path B; ``corpus_locked`` while another execution holds the locks.
    """
    _require_route(request)
    with _locked(request):
        settled = _settled(request)
        if settled is not None:
            return settled
        return _publish(evidence, request, environment)


def _simulation(environment: Environment) -> Simulation:
    if not isinstance(environment, Simulation):
        raise _refused("production_execution_disabled")
    return environment


def _require_authorized(
    evidence: WithdrawalAuthorizationEvidence,
    request: WithdrawalExecutionRequest,
    environment: Simulation,
    step: _Step,
) -> datetime:
    if (
        not authentic(evidence, "withdrawal_authorization")
        or evidence.decision != "simulation_only"
    ):
        raise _refused("authorization_not_authentic")
    tid = request.inputs.transaction.transaction_id
    if (evidence.transaction_id, evidence.attempt_id) != (tid, step.attempt_id):
        raise _refused("authorization_not_this_attempt")
    now = environment.clock()
    if not 0 <= (now - evidence.checked_at).total_seconds() <= FRESH_SECONDS:
        raise _refused("authorization_not_fresh")
    return now


def _still_current(
    evidence: WithdrawalAuthorizationEvidence, request: WithdrawalExecutionRequest, now: datetime
) -> None:
    """Under the locks: every send-time check holds again now, on the evidence's heads.

    Raises:
        ForarbeiderRefusedError: ``withdrawal_refused: authorization_stale:<why>``.
    """
    context = WithdrawalAuthorizationContext(
        request.inputs,
        request.root,
        request.clone,
        lambda: None,
        now,
        evidence.attempt_id,
        "simulation",
        AdapterFacts(),
        publication_anchors.authority_of(request),
        request.workspace,
        request.ledger,
    )
    found = stale_reasons(context, evidence)
    if found:
        raise _refused(f"authorization_stale:{','.join(found)}")


def _publish(
    evidence: WithdrawalAuthorizationEvidence,
    request: WithdrawalExecutionRequest,
    environment: Environment,
) -> WithdrawalOutcome:
    """:func:`publish_withdrawal_authorized` under the locks its caller holds."""
    simulation = _simulation(environment)
    step = _step(request)
    now = _require_authorized(evidence, request, simulation, step)
    _still_current(evidence, request, now)
    signatures = _sealed_signatures(request, evidence)
    publication_sandbox.verified_transport(simulation.transport)
    claim = workspace_writer.claim(request, step.attempt_id, now)
    try:
        files = _files(request)  # before the authorization is spent: a bad byte spends nothing
        _prepared(evidence, request, simulation, (step, claim, now))
        gate = recheck_attempt(request, evidence, simulation.clock())
    except ForarbeiderRefusedError:
        workspace_writer.release(request, claim, simulation.clock())
        raise
    sent = _send(request, simulation, (signatures, gate), files)
    outcome = _after(request, simulation, evidence, sent)
    workspace_writer.release(request, claim, simulation.clock())
    return outcome


def _sealed_signatures(
    request: WithdrawalExecutionRequest, evidence: WithdrawalAuthorizationEvidence
) -> tuple[bytes, bytes]:
    """The bot's manifest signature the evidence sealed, and the owner's the transaction binds.

    Raises:
        ForarbeiderRefusedError: ``withdrawal_refused: authorization_stale:``
            ``manifest_signature`` or ``instruction_signature``.
    """
    content = request.inputs.transaction.content
    bot = held_signature(request.clone, content.withdrawal_manifest_sha256)
    if bot is None or _digest(bot) != evidence.withdrawal_manifest_signature_sha256:
        raise _refused("authorization_stale:manifest_signature")
    owner = held_instruction_signature(request.clone, content.instruction_sha256)
    if owner is None or _digest(owner) != content.instruction_signature_sha256:
        raise _refused("authorization_stale:instruction_signature")
    return bot, owner


def _digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def _remediated(request: WithdrawalExecutionRequest, now: datetime) -> None:
    """Spend the remediation authorization once in the ledger; an exact retry is idempotent.

    Raises:
        ForarbeiderRefusedError: ``withdrawal_refused: ledger_store_missing``;
            the ledger's refusals (``ledger:remediation_authorization_spent``,
            ``ledger:limits_unverified``, ``anchor:budget_ledger:<status>``).
    """
    ledger, anchoring = request.ledger, request.anchoring
    if ledger is None or anchoring is None:
        raise _refused("ledger_store_missing")
    transaction = request.inputs.transaction
    sha = transaction.content.remediation_sha256
    operation = remediation_of(transaction, sha, ledger.ledger_id, now)
    limits = verify_limits(LimitsRequest(request.policy, request.limits, now), request.root)
    held = (anchoring, request.inputs.settings.repository)
    publication_ledger.remediate_held(ledger, operation, limits, held)


def _prepared(
    evidence: WithdrawalAuthorizationEvidence,
    request: WithdrawalExecutionRequest,
    environment: Simulation,
    held: tuple[_Step, WriterEvent, datetime],
) -> None:
    """Account, record ``prepared_to_send``, then prove the attempt, latch and claim hold."""
    step, claim, now = held
    _remediated(request, now)
    digest = evidence_digest(evidence)
    publication_source.seal_evidence(request.workspace, digest, canonical_text(evidence).encode())
    _record(request, step, "prepared_to_send", {"authorization_sha256": digest, "recorded_at": now})
    if not _attempts_anchored(request):
        raise _refused("anchor:publication_attempts_unanchored")
    if publication_attempts.latch_head(request.workspace)[1] != evidence.stop_latch_head_sha256:
        raise _refused("authorization_stale:stop_latch")
    workspace_writer.require_current(request, claim, environment.clock())


def _files(request: WithdrawalExecutionRequest) -> dict[str, bytes]:
    """The written bytes as the clone holds them, re-hashed; each removed path proved absent.

    Raises:
        ForarbeiderRefusedError: ``withdrawal_refused: proposal_bytes``.
    """
    found = {}
    for item in request.inputs.transaction.content.files:
        if item.sha256 is None:
            if publication_stage.current(request.clone, item.path) is not None:
                raise _refused("proposal_bytes")
            continue
        data = publication_stage.read_file(request.clone, item.path)
        if _digest(data) != item.sha256:
            raise _refused("proposal_bytes")
        found[item.path] = data
    return found


def _send(
    request: WithdrawalExecutionRequest,
    environment: Simulation,
    sealed: tuple[tuple[bytes, bytes], Gate],
    files: dict[str, bytes],
) -> publication_path_a.Sent:
    """Send once, only after a passed recheck and while its read is fresh."""
    signatures, gate = sealed
    if gate.refused:
        return publication_path_a.Sent("refused", None, gate.refused)
    transport = publication_sandbox.verified_transport(environment.transport)
    settings = request.inputs.settings
    transaction = request.inputs.transaction
    payload = publication_path_a.withdrawal_payload_of(transaction, files, settings, signatures)
    return (
        unsent_if_expired(gate)
        or _unsent_if_owner_expired(request, environment.clock())
        or publication_path_a.send(transport, payload, settings)
    )


def _unsent_if_owner_expired(
    request: WithdrawalExecutionRequest, now: datetime
) -> publication_path_a.Sent | None:
    """The ``refused`` send once the instruction or the remediation authorization has expired.

    Read on the engine clock immediately before the mutation, after every other
    check: neither owner record authorizes a mutation at or past its
    ``valid_until``, however recently the send-time recheck passed. A record
    that no longer parses refuses as well.
    """
    publication = request.inputs.publication
    try:
        instruction = WithdrawalInstruction.model_validate_json(
            publication.withdrawal.instruction.record
        )
        remediation = RemediationAuthorization.model_validate_json(publication.remediation.record)
    except ValidationError:
        return publication_path_a.Sent("refused", None, ("owner_record_unreadable_at_send",))
    reasons = tuple(
        f"{name}_expired_at_send"
        for name, until in (
            ("instruction", instruction.valid_until),
            ("remediation", remediation.valid_until),
        )
        if now >= until
    )
    return publication_path_a.Sent("refused", None, reasons) if reasons else None


def _after(
    request: WithdrawalExecutionRequest,
    environment: Simulation,
    evidence: WithdrawalAuthorizationEvidence,
    sent: publication_path_a.Sent,
) -> WithdrawalOutcome:
    """Record what the send proved; an unknown outcome sets the latch, as for releases."""
    tid = evidence.transaction_id
    digest = evidence_digest(evidence)
    step = _Step(*publication_attempts.head(request.workspace, tid), evidence.attempt_id)
    at = environment.clock()
    extra = {"commit": sent.commit, "reasons": sent.reasons, "authorization_sha256": digest}
    record = _record(request, step, sent.status, {**extra, "recorded_at": at})
    if sent.status == "outcome_unknown":
        _set_latch(request, ("outcome_unknown",), at)
    return WithdrawalOutcome(sent.status, sent.commit, evidence, digest, record)
