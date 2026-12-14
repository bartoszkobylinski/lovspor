"""FC9 withdrawal v2, slice 2 (L5): recovery of one withdrawal from the remote history (#738).

:func:`recover_withdrawal` decides what happened to a withdrawal from the
**remote** ``main``, as release recovery
(:func:`~lovspor.forarbeider.publication_remote_recovery.recover`) does for a
release, and with its machinery: it never sends, never clears a latch and
runs under the workspace lock an execution holds.

1. The adapter is the sandboxed path A endpoint (a withdrawal is path A only).
   The history after the transaction's base is read; one that does not
   descend from the base, holds a merge or cannot be read halts
   (``halted_history_unverifiable``, latch set).
2. Nothing after the base: ``not_published``. A dangling ``prepared_to_send``
   or an ``outcome_unknown`` attempt is closed as ``refused``
   (``recovered_not_published``): provably nothing was published.
3. The first commit after the base is classified by the withdrawal commit
   class (:mod:`~lovspor.forarbeider.withdrawal_integrity`): integrity, and
   separately the authorization from the attempt record
   (:func:`~lovspor.forarbeider.publication_recovery_models.classification_of`).
   A verified one is receipted (``recovered_from_remote`` when no execution
   recorded it published, i.e. the answer was lost), and a ``published``
   attempt is recorded if none is. Integrity failed is
   ``halted_integrity_failed`` when the commit names this withdrawal,
   ``halted_foreign_commit`` otherwise; any classification but
   ``published_authorized`` sets the latch, exactly as release recovery does.
4. Any commit after a published one is not this withdrawal's: receipted as
   foreign, latch set.

Receipts are the release ones
(:class:`~lovspor.forarbeider.publication_recovery_models.RecoveryReceipt`,
appended to the same hash-linked store): ``release_manifest_sha256`` holds the
**withdrawal** manifest's digest, the manifest the commit carries, as in the
attempt record. A receipt already on record is re-derived and must match;
one the remote contradicts is ``receipt_conflict`` (latch set). Earlier
receipts are never rewritten or relabelled; a second recovery writes nothing
and answers ``already_receipted``.

Nothing is accounted here: the ledger's ``remediation`` entry was recorded once
before the send (L4) and recovery never touches the ledger.
"""

import os
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Any, Final, NamedTuple

from lovspor.forarbeider import publication_anchors, publication_attempts
from lovspor.forarbeider.control_plane_anchor import verify
from lovspor.forarbeider.corpus_leaves import directory
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.publication_execute import Simulation, attempt_id_of
from lovspor.forarbeider.publication_execution_models import AttemptRecord, AttemptState
from lovspor.forarbeider.publication_integrity import Verdict
from lovspor.forarbeider.publication_recovery_models import (
    RecoveryReceipt,
    classification_of,
    integrity_of,
)
from lovspor.forarbeider.publication_remote import Reader, RemoteCommit, github_reader, history
from lovspor.forarbeider.publication_remote_recovery import (
    OutcomeClass,
    _authorization_fields,
    _halt,
    _reconcile,
    _recovered,
    _settle_pending,
    _signer_fields,
    _written,
)
from lovspor.forarbeider.withdrawal_execute import (
    PATH_B_REFUSED,
    Environment,
    WithdrawalExecutionRequest,
    _record,
    _Step,
)
from lovspor.forarbeider.withdrawal_integrity import authorization, integrity, ours

#: Beside the attempt chains: the digests of the ``prepared_to_send`` records recovery found
#: unanchored, so never sent (review round 4).
UNSENT_FOLDER: Final = "withdrawal_unsent"
_CREATE: Final = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW


class WithdrawalRecoveryOutcome(NamedTuple):
    """The classification, the receipt it rests on (none when nothing was published) and why."""

    classification: OutcomeClass
    receipt: RecoveryReceipt | None
    reasons: tuple[str, ...]


def _refused(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.WITHDRAWAL_REFUSED, detail)


def _reader(request: WithdrawalExecutionRequest, environment: Environment) -> Reader:
    if request.inputs.transaction.content.publication.path != "A":
        raise _refused(PATH_B_REFUSED)
    if not isinstance(environment, Simulation):
        raise _refused("recovery_needs_a_sandboxed_adapter")
    if environment.transport is None:
        raise _refused("adapter")
    return github_reader(environment.transport, request.inputs.settings)


# --- deriving receipts from the remote -------------------------------------------------------


def _verdict(
    request: WithdrawalExecutionRequest, commit: RemoteCommit, records: list[AttemptRecord]
) -> Verdict:
    if not ours(commit, request.inputs.transaction):
        return Verdict("authorization_unknown", ("not_a_pipeline_commit",), None)
    return authorization(request.inputs, request.root, records, commit.event_at)


def _commit_fields(request: WithdrawalExecutionRequest, commit: RemoteCommit) -> dict[str, Any]:
    transaction = request.inputs.transaction
    content = transaction.content
    return {
        "transaction_id": transaction.transaction_id,
        "release_manifest_sha256": content.withdrawal_manifest_sha256,
        "path": content.publication.path,
        "base_commit": content.publication.base_commit,
        "commit": commit.oid,
        "parent": commit.parents[0] if len(commit.parents) == 1 else None,
        "remote_event_at": commit.event_at,
    }


def _draft(
    request: WithdrawalExecutionRequest,
    commit: RemoteCommit,
    records: list[AttemptRecord],
    at: datetime,
) -> dict[str, Any]:
    """Every receipt field but its place in the chain, from verified facts only."""
    verdict = _verdict(request, commit, records)
    attempt = verdict.attempt
    when = attempt.recorded_at if attempt else (commit.event_at or at)
    found = integrity(commit, request.inputs, (request.root, when))
    verdict_of, waived = integrity_of(found.checks)
    mine = ours(commit, request.inputs.transaction)
    return (
        _authorization_fields(verdict)
        | _signer_fields(found.signature)
        | _commit_fields(request, commit)
        | {
            "integrity": verdict_of,
            "integrity_checks": found.checks,
            "waived": waived,
            "ours": mine,
            "classification": classification_of(verdict_of, verdict.authorization, mine),
            "recovered_from_remote": _recovered(records, commit.oid),
        }
    )


def _drafts(
    request: WithdrawalExecutionRequest,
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


# --- consequences ------------------------------------------------------------------------------


def _attempt(
    request: WithdrawalExecutionRequest, state: AttemptState, extra: dict[str, object], at: datetime
) -> None:
    """One more attempt record, continuing the last attempt (its id and authorization)."""
    tid = request.inputs.transaction.transaction_id
    sequence, previous = publication_attempts.head(request.workspace, tid)
    found = publication_attempts.records(request.workspace, tid)
    last = found[-1] if found else None
    step = _Step(sequence, previous, last.attempt_id if last else attempt_id_of(tid, sequence))
    fields: dict[str, object] = {
        "authorization_sha256": last.authorization_sha256 if last else None,
        "recorded_at": at,
    }
    _record(request, step, state, fields | extra)


def _not_published(request: WithdrawalExecutionRequest, at: datetime) -> WithdrawalRecoveryOutcome:
    tid = request.inputs.transaction.transaction_id
    found = publication_attempts.records(request.workspace, tid)
    if found and found[-1].state in ("prepared_to_send", "outcome_unknown"):
        _attempt(request, "refused", {"reasons": ("recovered_not_published",)}, at)
    return WithdrawalRecoveryOutcome("not_published", None, ())


def _record_published(
    request: WithdrawalExecutionRequest, receipt: RecoveryReceipt, at: datetime
) -> None:
    tid = request.inputs.transaction.transaction_id
    found = publication_attempts.records(request.workspace, tid)
    if any(r.state == "published" and r.commit == receipt.commit for r in found):
        return
    extra: dict[str, object] = {"commit": receipt.commit, "reasons": ("recovered_from_remote",)}
    _attempt(request, "published", extra, at)


def _pending_prepared(request: WithdrawalExecutionRequest) -> bool:
    """Whether the last attempt record is a ``prepared_to_send`` the witness does not hold yet."""
    authority = publication_anchors.attempts_authority_of(request)
    if authority is None:
        return False
    tid = request.inputs.transaction.transaction_id
    found = publication_anchors.workspace_query(
        request.inputs, request.workspace, "publication_attempts", tid
    )
    if verify(found, authority).status != "pending_anchor":
        return False
    held = publication_attempts.records(request.workspace, tid)
    return bool(held) and held[-1].state == "prepared_to_send"


def _unsent_mark(request: WithdrawalExecutionRequest) -> Path:
    """Where the last attempt record's unsent disposition is kept, by its digest."""
    tid = request.inputs.transaction.transaction_id
    last = publication_attempts.head(request.workspace, tid)[1]
    return request.workspace / UNSENT_FOLDER / f"{last}.json"


def _mark_unsent(request: WithdrawalExecutionRequest) -> None:
    """Keep the mark durably before settling: both directory entries are synced on every run,
    so one an earlier interrupted run created but never synced is synced now."""
    name = _unsent_mark(request).name
    with directory(request.workspace, "attempts") as workspace:
        with suppress(FileExistsError):
            os.mkdir(UNSENT_FOLDER, 0o700, dir_fd=workspace)
        os.fsync(workspace)
        with directory(Path(UNSENT_FOLDER), "attempts", workspace) as folder:
            with suppress(FileExistsError):
                _write_mark(folder, name)
            os.fsync(folder)


def _write_mark(folder: int, name: str) -> None:
    descriptor = os.open(name, _CREATE, 0o600, dir_fd=folder)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(b"recovered_not_sent\n")
        stream.flush()
        os.fsync(stream.fileno())


def _marked_unsent(request: WithdrawalExecutionRequest) -> bool:
    tid = request.inputs.transaction.transaction_id
    held = publication_attempts.records(request.workspace, tid)
    if not held or held[-1].state != "prepared_to_send":
        return False
    mark = _unsent_mark(request)
    return mark.is_file() and not mark.is_symlink()


def _settled(request: WithdrawalExecutionRequest, environment: Simulation) -> datetime:
    """AR5b settlement, then a ``prepared_to_send`` the witness never held is closed as unsent.

    The send runs only once the witness holds ``prepared_to_send``
    (:mod:`~lovspor.forarbeider.withdrawal_execute`, step 5), so a pending one
    was never sent. Settling anchors it; the ``refused`` record that follows
    (``recovered_not_sent``) keeps that late anchoring from ever reading as a
    send (review round 3). The witness holds one pending record at a time, so
    the disposition is first kept durably beside the chain, by the record's
    digest, before settling: a recovery interrupted anywhere in between closes
    it on its next run (review round 4). The mark can only refuse, never admit.
    """
    if _pending_prepared(request):
        _mark_unsent(request)
    _settle_pending(request)
    at = environment.clock()
    if _marked_unsent(request):
        _attempt(request, "refused", {"reasons": ("recovered_not_sent",)}, at)
    return at


def _settle(
    request: WithdrawalExecutionRequest, receipts: list[RecoveryReceipt], fresh: bool, at: datetime
) -> WithdrawalRecoveryOutcome:
    published = next((r for r in receipts if r.published), None)
    halts = [r for r in receipts if r.classification != "published_authorized"]
    if published is not None:
        _record_published(request, published, at)
    if halts:
        _halt(request, tuple(f"{r.classification}:{r.commit}" for r in halts), at)
    primary = published or receipts[0]
    chosen = halts[-1].classification if halts else primary.classification
    classification: OutcomeClass = chosen if fresh else "already_receipted"
    return WithdrawalRecoveryOutcome(classification, primary, ())


# --- recovery ----------------------------------------------------------------------------------


def recover_withdrawal(
    request: WithdrawalExecutionRequest, environment: Environment
) -> WithdrawalRecoveryOutcome:
    """Classify the withdrawal from the remote history; never send, never clear the latch.

    Raises:
        ForarbeiderRefusedError: ``withdrawal_refused`` with
            ``withdrawal_path_b_not_a_remediation_route``,
            ``recovery_needs_a_sandboxed_adapter`` or ``adapter``; ``corpus_locked:
            workspace`` while an execution or a recovery holds it; forged or
            truncated attempt records or receipts (``corpus_tree_mismatch``); a
            receipt the remote contradicts (``release_not_eligible:
            receipt_conflict``, latch set); with a witness, a workspace without
            its anchored identity (``release_not_eligible: workspace_identity:<why>``).
    """
    reader = _reader(request, environment)
    assert isinstance(environment, Simulation)  # noqa: S101 - _reader proved it
    with publication_attempts.workspace_lock(request.workspace):
        return _recover(request, environment, reader)


def _recover(
    request: WithdrawalExecutionRequest, environment: Simulation, reader: Reader
) -> WithdrawalRecoveryOutcome:
    """:func:`recover_withdrawal` under the workspace lock."""
    if request.anchoring is not None:
        publication_anchors.scope_of(request)  # an unidentified workspace is read-only
    at = _settled(request, environment)
    tid = request.inputs.transaction.transaction_id
    records = publication_attempts.records(request.workspace, tid)
    found = history(reader, request.inputs.transaction.content.publication.base_commit)
    if found.broken is not None:
        _halt(request, (f"remote_history_unverifiable:{found.broken}",), at)
        return WithdrawalRecoveryOutcome("halted_history_unverifiable", None, (found.broken,))
    reconciled = _reconcile(request, _drafts(request, found.commits, records, at), at)
    if not reconciled:
        return _not_published(request, at)
    fresh = any(isinstance(item, dict) for item in reconciled)
    receipts = [
        item if isinstance(item, RecoveryReceipt) else _written(request, item)
        for item in reconciled
    ]
    return _settle(request, receipts, fresh, at)
