"""AR4b-2: recovery from the remote history (#738; §9.3a).

:func:`recover` decides what happened to a transaction from the **remote
``main``**, never from the local attempt records or an API answer alone, and
it never sends: it holds no transport call, no push and no execution.

1. The adapter is proved sandboxed (AR4b-1) and the remote history after the
   transaction's base is read, oldest first. ``main`` that does not descend
   from the base, a merge, an unreadable commit or a history too long to read
   halts: ``halted_history_unverifiable``, the stop latch is set.
2. Nothing after the base: ``not_published``. An attempt left at
   ``prepared_to_send`` or ``outcome_unknown`` is closed as ``refused``
   (provably nothing published), so a later attempt may run once every other
   check, the stop latch included, allows it.
3. The first commit after the base is classified by **integrity** and,
   separately, **authorization** (:mod:`~lovspor.forarbeider.publication_integrity`):
   - integrity verified: it is recorded as **published** (a receipt, and a
     ``published`` attempt record if the journal has none), never republished
     and counted once; any authorization other than ``authorized`` sets the latch;
   - integrity failed: ``halted_integrity_failed`` when it names this
     transaction, ``halted_foreign_commit`` otherwise; the latch is set.
4. Any commit after a published one is not this transaction's: it is
   receipted as foreign and the latch is set.

FC9 slice 2: a commit a verified **withdrawal** receipt on record already
accounts for (:func:`~lovspor.forarbeider.withdrawal_integrity.receipted_withdrawals`)
is skipped, neither this transaction's nor foreign; without that receipt it is
foreign, as before. Earlier receipts are never relabelled.

``main`` is read before and after the walk; one that moved, or that cannot be
read the second time, is ``halted_history_unverifiable`` too, with no receipt.
The whole recovery, from the first remote read through the receipts, the
attempt records and the latch, runs under the workspace lock
(:func:`~lovspor.forarbeider.publication_attempts.workspace_lock`), which an
execution holds as well: a second recovery, or an execution, is refused
(``corpus_locked``) rather than interleaved, and retried later it finds the
receipts already written.

Receipts are deterministic from these facts. A receipt already on record is
re-derived and must match exactly; one the remote contradicts is refused
(``receipt_conflict``) and sets the latch. Recovery may run while a STOP is in
force and while the latch is set; it never clears either (AR5 resumes).

AR5c: with a durable ledger, a ``published_authorized`` receipt is settled
exactly once (:func:`~lovspor.forarbeider.publication_ledger.settle`), under
the ledger lock taken inside the workspace lock; any other classification is
withheld and its reservation stays open. A repeated recovery settles nothing
twice and sends nothing.
"""

from datetime import datetime
from typing import Any, Final, Literal, NamedTuple

from lovspor.forarbeider import (
    publication_anchors,
    publication_attempts,
    publication_ledger,
    publication_receipts,
)
from lovspor.forarbeider import release_ledger_succession as succession
from lovspor.forarbeider.control_plane_anchor import verify
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.publication_anchors import AnchoredRequest
from lovspor.forarbeider.publication_attestation import (
    Expected,
    PublicationProof,
    attestation_of,
    public_source,
    verify_publication,
)
from lovspor.forarbeider.publication_authorize import batch_usage
from lovspor.forarbeider.publication_execute import (
    Environment,
    ExecutionRequest,
    Simulation,
    attempt_id_of,
)
from lovspor.forarbeider.publication_execution_models import AttemptRecord, AttemptState
from lovspor.forarbeider.publication_integrity import (
    AUTHORIZATION_UNAVAILABLE,
    ManifestSignatureFinding,
    Verdict,
    authorization,
    integrity_checks,
    manifest_signature_check,
    ours,
)
from lovspor.forarbeider.publication_ledger import Settlement
from lovspor.forarbeider.publication_recovery_models import (
    Classification,
    RecoveryReceipt,
    classification_of,
    integrity_of,
)
from lovspor.forarbeider.publication_remote import (
    Reader,
    RemoteCommit,
    bare_reader,
    github_reader,
    history,
)
from lovspor.forarbeider.publication_source import (
    SourceAuthority,
    sealed_binding,
    source_authority,
)
from lovspor.forarbeider.release_ledger import plan_entry
from lovspor.forarbeider.release_ledger_models import LedgerEntry, LedgerOperation, LedgerPlan
from lovspor.forarbeider.release_limits import LimitsRequest, verify_limits
from lovspor.forarbeider.remediation_ledger import witnessed_remediations
from lovspor.forarbeider.withdrawal_integrity import (
    spent_on,
    withdrawal_commit_holds,
    withdrawal_receipt,
)

OutcomeClass = (
    Classification | Literal["not_published", "already_receipted", "halted_history_unverifiable"]
)
_DERIVED_ONLY = {"sequence", "previous_sha256"}


AttestationState = Literal["attested", "missing", "invalid", "not_attestable"]


class RecoveryOutcome(NamedTuple):
    classification: OutcomeClass
    receipt: RecoveryReceipt | None
    ledger: LedgerPlan | None
    reasons: tuple[str, ...]
    #: AR5c: the durable settlement of a verified publication, when a ledger is given.
    settlement: Settlement | None = None
    #: AR6b: the published commit's attestation, read from the remote; ``None`` when
    #: nothing verified was published.
    attestation: AttestationState | None = None
    #: AR7b-2: whether the selected log still proves the published commit's quarantine
    #: source (``verified``), contradicts it (``conflicting``, latch set) or cannot be
    #: shown to (``unknown``); ``None`` when nothing is published. It never changes the
    #: classification: a publication stays one.
    source_authority: SourceAuthority | None = None
    source_reasons: tuple[str, ...] = ()


def _not_eligible(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.RELEASE_NOT_ELIGIBLE, detail)


def reader_of(request: ExecutionRequest, environment: Environment) -> Reader:
    if not isinstance(environment, Simulation):
        raise _not_eligible("recovery_needs_a_sandboxed_adapter")
    settings = request.inputs.settings
    if request.inputs.transaction.content.publication.path == "A":
        if environment.transport is None:
            raise _not_eligible("adapter")
        return github_reader(environment.transport, settings)
    if environment.remote is None:
        raise _not_eligible("adapter")
    return bare_reader(environment.remote, request.root, settings)


def _halt(request: AnchoredRequest, reasons: tuple[str, ...], at: datetime) -> None:
    tid = request.inputs.transaction.transaction_id
    publication_attempts.latch(request.workspace, reasons, at, tid)
    publication_anchors.settle(request, "stop_latch")


def _settle_pending(request: AnchoredRequest) -> None:
    """Complete a record a crash left unanchored (AR5b), before recovery appends any."""
    tid = request.inputs.transaction.transaction_id
    publication_anchors.settle(request, "publication_attempts", tid)
    publication_anchors.settle(request, "recovery_receipts")
    publication_anchors.settle(request, "stop_latch")


# --- deriving receipts from the remote -------------------------------------------------------


def _recovered(records: list[AttemptRecord], commit: str) -> bool:
    """Whether no execution recorded this commit as published before recovery saw it."""
    return not any(
        r.state == "published" and r.commit == commit and "recovered_from_remote" not in r.reasons
        for r in records
    )


def _verdict(
    request: ExecutionRequest, commit: RemoteCommit, records: list[AttemptRecord]
) -> Verdict:
    if not ours(commit, request.inputs):
        return Verdict("authorization_unknown", ("not_a_pipeline_commit",), None)
    return authorization(request.inputs, request.root, records, commit.event_at)


def _authorization_fields(verdict: Verdict) -> dict[str, Any]:
    attempt = verdict.attempt
    return {
        "attempt_id": attempt.attempt_id if attempt else None,
        "attempt_at": attempt.recorded_at if attempt else None,
        "authorization": verdict.authorization,
        "authorization_reasons": verdict.reasons,
        "authorization_waived": AUTHORIZATION_UNAVAILABLE,
    }


def _signature(
    request: ExecutionRequest, commit: RemoteCommit, verdict: Verdict, at: datetime
) -> ManifestSignatureFinding:
    """AR6b: the published signature, at the attempt's time when there is one, else the
    remote's, else recovery's. Nothing is read from the runner's clone."""
    attempt = verdict.attempt
    when = attempt.recorded_at if attempt else (commit.event_at or at)
    return manifest_signature_check(commit, request.inputs, (request.root, when))


def _signer_fields(finding: ManifestSignatureFinding) -> dict[str, Any]:
    found = finding.found
    verified = found is not None and found.verified
    return {
        "manifest_signature_sha256": found.signature_sha256 if verified and found else None,
        "bot_fingerprint": found.fingerprint if verified and found else None,
    }


def _draft(
    request: ExecutionRequest, commit: RemoteCommit, records: list[AttemptRecord], at: datetime
) -> dict[str, Any]:
    """Every receipt field but its place in the chain, from verified facts only."""
    verdict = _verdict(request, commit, records)
    finding = _signature(request, commit, verdict, at)
    checks = integrity_checks(commit, request.inputs, finding.check)
    integrity, waived = integrity_of(checks)
    mine = ours(commit, request.inputs)
    return (
        _authorization_fields(verdict)
        | _signer_fields(finding)
        | _commit_fields(request, commit)
        | {
            "integrity": integrity,
            "integrity_checks": checks,
            "waived": waived,
            "ours": mine,
            "classification": classification_of(integrity, verdict.authorization, mine),
            "recovered_from_remote": _recovered(records, commit.oid),
        }
    )


def _commit_fields(request: ExecutionRequest, commit: RemoteCommit) -> dict[str, Any]:
    content = request.inputs.transaction.content
    return {
        "transaction_id": request.inputs.transaction.transaction_id,
        "release_manifest_sha256": content.release_manifest_sha256,
        "path": content.publication.path,
        "base_commit": content.publication.base_commit,
        "commit": commit.oid,
        "parent": commit.parents[0] if len(commit.parents) == 1 else None,
        "remote_event_at": commit.event_at,
    }


def _drafts(
    request: ExecutionRequest,
    commits: tuple[RemoteCommit, ...],
    records: list[AttemptRecord],
    at: datetime,
) -> list[dict[str, Any]]:
    """The first commit, and after a publication the next one; recovery stops at a halt."""
    drafts: list[dict[str, Any]] = []
    for commit in commits:
        draft = _draft(request, commit, records, at)
        if drafts:
            draft = draft | {"ours": False, "classification": "halted_foreign_commit"}
        drafts.append(draft)
        if draft["integrity"] != "integrity_verified" or len(drafts) > 1:
            break
    return drafts


# --- reconciling with the receipts on record ---------------------------------------------------


def _conflict(request: AnchoredRequest, at: datetime) -> ForarbeiderRefusedError:
    _halt(request, ("receipt_conflict",), at)
    return _not_eligible("receipt_conflict")


def _reconcile(
    request: AnchoredRequest, drafts: list[dict[str, Any]], at: datetime
) -> list[RecoveryReceipt | dict[str, Any]]:
    """Each draft, as the receipt on record when there is one; a contradiction refuses."""
    tid = request.inputs.transaction.transaction_id
    held = [r for r in publication_receipts.receipts(request.workspace) if r.transaction_id == tid]
    by_commit = {r.commit: r for r in held}
    if set(by_commit) - {d["commit"] for d in drafts}:
        raise _conflict(request, at)
    found: list[RecoveryReceipt | dict[str, Any]] = []
    for draft in drafts:
        known = by_commit.get(draft["commit"])
        if known is not None and known.model_dump(exclude=_DERIVED_ONLY) != _dumped(draft):
            raise _conflict(request, at)
        found.append(known if known is not None else draft)
    return found


def _dumped(draft: dict[str, Any]) -> dict[str, Any]:
    probe = RecoveryReceipt.model_validate({**draft, "sequence": 1, "previous_sha256": None})
    return probe.model_dump(exclude=_DERIVED_ONLY)


def _written(request: AnchoredRequest, draft: dict[str, Any]) -> RecoveryReceipt:
    sequence, previous = publication_receipts.head(request.workspace)
    fields = {**draft, "sequence": sequence, "previous_sha256": previous}
    receipt = RecoveryReceipt.model_validate(fields)
    publication_receipts.append(request.workspace, receipt)
    publication_anchors.settle(request, "recovery_receipts")
    return receipt


# --- consequences ------------------------------------------------------------------------------


def _attempt(
    request: ExecutionRequest, state: AttemptState, extra: dict[str, Any], at: datetime
) -> None:
    tid = request.inputs.transaction.transaction_id
    content = request.inputs.transaction.content
    sequence, previous = publication_attempts.head(request.workspace, tid)
    found = publication_attempts.records(request.workspace, tid)
    last = found[-1] if found else None
    fields = {
        "transaction_id": tid,
        "release_manifest_sha256": content.release_manifest_sha256,
        "base_commit": content.publication.base_commit,
        "path": content.publication.path,
        "attempt_id": last.attempt_id if last else attempt_id_of(tid, sequence),
        "sequence": sequence,
        "state": state,
        "recorded_at": at,
        "authorization_sha256": last.authorization_sha256 if last else None,
        "previous_sha256": previous,
        "commit": None,
    }
    _append_attempt(request, AttemptRecord.model_validate(fields | extra))


def _append_attempt(request: ExecutionRequest, record: AttemptRecord) -> None:
    publication_attempts.append(request.workspace, record)
    publication_anchors.settle(request, "publication_attempts", record.transaction_id)


def _record_published(request: ExecutionRequest, receipt: RecoveryReceipt, at: datetime) -> None:
    tid = request.inputs.transaction.transaction_id
    found = publication_attempts.records(request.workspace, tid)
    if any(r.state == "published" and r.commit == receipt.commit for r in found):
        return
    extra = {"commit": receipt.commit, "reasons": ("recovered_from_remote",)}
    _attempt(request, "published", extra, at)


def _reservation(request: ExecutionRequest) -> LedgerEntry | None:
    tid = request.inputs.transaction.transaction_id
    found = [entry for raw in request.inputs.ledger if (entry := succession.parsed(raw))]
    slot = succession.reservation_entry(found, tid)
    # A reservation a genesis carried keeps its original ledger id; it settles in this one.
    held = found[0].ledger_id if found else None
    return None if slot is None or held is None else slot.model_copy(update={"ledger_id": held})


def _ledger(request: ExecutionRequest, receipt: RecoveryReceipt) -> LedgerPlan:
    """The budget settlement for a published batch: planned once, already applied after."""
    inputs = request.inputs
    slot = _reservation(request)
    if slot is None:
        return LedgerPlan(outcome="refused", reasons=("ledger_reservation_missing",), entry=None)
    at = max(receipt.remote_event_at or receipt.attempt_at or slot.recorded_at, slot.recorded_at)
    operation = LedgerOperation(
        operation="commit",
        ledger_id=slot.ledger_id,
        day=slot.day,
        release_id=inputs.transaction.transaction_id,
        batch_id=slot.batch_id,
        amounts=batch_usage(inputs.transaction),
        recorded_at=at,
    )
    limits = verify_limits(LimitsRequest(inputs.policy.policy, inputs.limits, at), request.root)
    return plan_entry(tuple(inputs.ledger), operation, limits)


# --- recovery ----------------------------------------------------------------------------------


def _not_published(request: ExecutionRequest, at: datetime) -> RecoveryOutcome:
    tid = request.inputs.transaction.transaction_id
    found = publication_attempts.records(request.workspace, tid)
    if found and found[-1].state in ("prepared_to_send", "outcome_unknown"):
        _attempt(request, "refused", {"reasons": ("recovered_not_published",)}, at)
    return RecoveryOutcome("not_published", None, None, ())


def _settle(
    request: ExecutionRequest, receipts: list[RecoveryReceipt], fresh: bool, at: datetime
) -> RecoveryOutcome:
    published = next((r for r in receipts if r.published), None)
    halts = [r for r in receipts if r.classification != "published_authorized"]
    if published is not None:
        _record_published(request, published, at)
    if halts:
        reasons = tuple(f"{r.classification}:{r.commit}" for r in halts)
        _halt(request, reasons, at)
    ledger = _ledger(request, published) if published is not None else None
    settlement = None
    if published is not None and request.ledger is not None:
        settlement = publication_ledger.settle(request, published, at)
    primary = published or receipts[0]
    chosen = halts[-1].classification if halts else primary.classification
    classification: OutcomeClass = chosen if fresh else "already_receipted"
    return RecoveryOutcome(classification, primary, ledger, (), settlement)


def recover(request: ExecutionRequest, environment: Environment) -> RecoveryOutcome:
    """Classify the transaction from the remote history; never send, never clear the latch.

    Raises:
        ForarbeiderRefusedError: an adapter not sandboxed (``release_not_eligible``);
            another execution or recovery holding the workspace
            (``corpus_locked: workspace``); forged or truncated attempt records or receipts
            (``corpus_tree_mismatch``); a receipt the remote contradicts
            (``release_not_eligible: receipt_conflict``, latch set); with a
            witness, a workspace without its anchored identity
            (``release_not_eligible: workspace_identity:<why>``, nothing written).
    """
    reader = reader_of(request, environment)
    assert isinstance(environment, Simulation)  # noqa: S101 - reader_of proved it
    with publication_attempts.workspace_lock(request.workspace):
        return _recover(request, environment, reader)


_FAILED: Final = ("refused", "denied")


def _unreceipted(
    request: ExecutionRequest, commits: tuple[RemoteCommit, ...]
) -> tuple[RemoteCommit, ...]:
    """FC9 slice 2: the commits but those a verified withdrawal receipt on record accounts for.

    A withdrawal commit (:mod:`~lovspor.forarbeider.withdrawal_recovery`) is not
    this release's and not foreign: once receipted it is skipped, never re-classified.
    Without that receipt it is foreign, as before. The receipt must be in the
    witnessed receipt chain (:func:`~lovspor.forarbeider.publication_ledger.anchored_receipts`):
    a receipt only in the local store, or any receipt read without a witness,
    passes nothing over. Anchoring (AR5b settles a pending receipt) proves the
    chain, never the classification (review P2-2): the ledger's witnessed
    remediation spend must account the receipt's transaction and instruction,
    and that transaction's witnessed attempts must have prepared this commit.
    """
    if not any(withdrawal_receipt(r) for r in publication_receipts.receipts(request.workspace)):
        return commits
    witnessed = publication_ledger.anchored_receipts(request)
    found = [] if isinstance(witnessed, str) else [receipt for receipt, _ in witnessed]
    receipted = {r.commit: r for r in found if withdrawal_receipt(r)}
    spends = _spends(request)
    principal = request.inputs.settings.bot_principal
    return tuple(
        commit
        for commit in commits
        if commit.oid not in receipted
        or not withdrawal_commit_holds(commit, receipted[commit.oid], request.root, principal)
        or not spent_on(commit, receipted[commit.oid], spends)
        or not _prepared(request, receipted[commit.oid], commit)
    )


def _prepared(request: ExecutionRequest, receipt: RecoveryReceipt, commit: RemoteCommit) -> bool:
    """The withdrawal's last witnessed attempt prepared this commit, is the receipt's, and stands.

    Review P2-2: the spend binds a transaction; this binds the commit to it.
    Review round 3: only the last ``prepared_to_send`` counts, the receipt
    must name exactly it (id and time), and no record refuses or denies it
    (any local one suffices to refuse: it can only fail closed).
    """
    found = _witnessed_attempts(request, receipt.transaction_id)
    if found is None:
        return False
    held, local = found
    prepared = [r for r in held if r.state == "prepared_to_send"]
    if not prepared:
        return False
    last = prepared[-1]
    claims = (receipt.release_manifest_sha256, commit.parents, receipt.attempt_id)
    if claims != (last.release_manifest_sha256, (last.base_commit,), last.attempt_id):
        return False
    if receipt.attempt_at != last.recorded_at:
        return False
    return not any(r.attempt_id == last.attempt_id and r.state in _FAILED for r in local)


def _witnessed_attempts(
    request: ExecutionRequest, tid: str
) -> tuple[list[AttemptRecord], list[AttemptRecord]] | None:
    """The transaction's attempt records the witness holds, and every local one; a pending last
    record is not yet held. ``None`` when the witness verifies neither."""
    authority = publication_anchors.attempts_authority_of(request)
    if authority is None:
        return None
    found = publication_anchors.workspace_query(
        request.inputs, request.workspace, "publication_attempts", tid
    )
    status = verify(found, authority).status
    if status not in ("verified", "pending_anchor"):
        return None
    local = publication_attempts.records(request.workspace, tid)
    return local[: len(found.local.digests) - (status == "pending_anchor")], local


def _spends(request: ExecutionRequest) -> dict[str, str]:
    authority = publication_anchors.authority_of(request)
    if request.ledger is None or authority is None:
        return {}
    return witnessed_remediations(request.ledger, authority, request.inputs.settings.repository)


def _recover(request: ExecutionRequest, environment: Simulation, reader: Reader) -> RecoveryOutcome:
    """:func:`recover` under the workspace lock, from the first remote read to the last record."""
    if request.anchoring is not None:
        publication_anchors.scope_of(request)  # AR5d-2: an unidentified workspace is read-only
    _settle_pending(request)
    at = environment.clock()
    tid = request.inputs.transaction.transaction_id
    records = publication_attempts.records(request.workspace, tid)
    found = history(reader, request.inputs.transaction.content.publication.base_commit)
    if found.broken is not None:
        _halt(request, (f"remote_history_unverifiable:{found.broken}",), at)
        return RecoveryOutcome("halted_history_unverifiable", None, None, (found.broken,))
    drafts = _drafts(request, _unreceipted(request, found.commits), records, at)
    reconciled = _reconcile(request, drafts, at)
    if not reconciled:
        return _not_published(request, at)
    fresh = any(isinstance(item, dict) for item in reconciled)
    receipts = [
        item if isinstance(item, RecoveryReceipt) else _written(request, item)
        for item in reconciled
    ]
    return _attested(request, environment, _settle(request, receipts, fresh, at), at)


def _attested(
    request: ExecutionRequest, environment: Simulation, outcome: RecoveryOutcome, at: datetime
) -> RecoveryOutcome:
    attested = outcome._replace(attestation=_attestation(request, environment, outcome, at))
    return _sourced(request, attested, at)


def _sourced(request: ExecutionRequest, outcome: RecoveryOutcome, at: datetime) -> RecoveryOutcome:
    """AR7b-2: the published commit's sealed source binding, judged by the selected log now.

    Only the evidence whose digest the attempt's ``prepared_to_send`` record names
    is read; a missing or altered copy is ``unknown``. ``conflicting`` sets the latch.
    """
    receipt = outcome.receipt
    if receipt is None or not receipt.published:
        return outcome
    tid = request.inputs.transaction.transaction_id
    digests = {
        record.authorization_sha256
        for record in publication_attempts.records(request.workspace, tid)
        if record.attempt_id == receipt.attempt_id and record.state == "prepared_to_send"
    }
    digest = next(iter(digests)) if len(digests) == 1 else None
    found, reasons = source_authority(request.source_log, sealed_binding(request.workspace, digest))
    if found == "conflicting":
        _halt(request, (f"quarantine_source_conflicting:{receipt.commit}",), at)
    return outcome._replace(source_authority=found, source_reasons=reasons)


def _attestation(
    request: ExecutionRequest, environment: Simulation, outcome: RecoveryOutcome, at: datetime
) -> AttestationState | None:
    """AR6b: what the remote holds as the bot's attestation of the published commit.

    Read only: recovery never writes an attestation and never republishes to
    repair one. ``published_authorized`` is ``attested`` (the reader verifies
    it, and it rests on exactly the receipt on record), ``missing`` (attestable:
    :func:`~lovspor.forarbeider.publication_attestation.attest` may make it) or
    ``invalid``; any other publication is ``not_attestable``, and an attestation
    found for one is ``invalid``. ``invalid`` sets the stop latch.

    For any other publication only the presence of an attestation is asked. Its
    facts are not re-derived: the reader judges keys as of ``at``, so a key
    revoked since (an ``authorization_unknown`` publication, #1040) would read
    as an invalid proof although no attestation exists.
    """
    receipt = outcome.receipt
    if receipt is None or not receipt.published:
        return None
    expected = Expected(request.root, request.inputs.settings)
    source = public_source(environment, expected)
    if receipt.classification != "published_authorized":
        state: AttestationState = (
            "not_attestable" if source.attestations.read(receipt.commit, at) is None else "invalid"
        )
    else:
        state = _state(request, receipt, verify_publication(source, expected, receipt.commit, at))
    if state == "invalid":
        _halt(request, (f"attestation_invalid:{receipt.commit}",), at)
    return state


def _state(
    request: ExecutionRequest, receipt: RecoveryReceipt, proof: PublicationProof
) -> AttestationState:
    authorized = receipt.classification == "published_authorized"
    if proof.status == "unattested":
        return "missing" if authorized else "not_attestable"
    if proof.status != "attested" or proof.attestation is None or not authorized:
        return "invalid"
    held = {r.commit: raw for r, raw in publication_receipts.chain(request.workspace)}
    raw = held.get(receipt.commit)
    if raw is None or proof.attestation != attestation_of(receipt, raw, proof.attestation.remote):
        return "invalid"
    return "attested"
