"""M14: account a withheld publication on the owner's instruction (#738; owner decision 4).

A publication whose receipt is ``published_authorization_unknown`` or
``published_unauthorized`` is never settled (AR5c): its reservation stays open
and keeps the ledger closed to every other release. :func:`account_withheld`
is the only way to close it, and it records exactly what happened: a schema v2
``consume`` entry (:class:`~lovspor.forarbeider.release_ledger_models.ConsumeEntry`)
naming the receipt, the receipt's classification as recorded, the owner's
instruction and the basis ``owner_exception``, at exactly the reserved amounts.
``verify_ledger`` reports it apart from settled usage, and it keeps counting
against its day.

**The proof**, re-read here under the workspace lock, then the ledger lock,
then the witness (a leaf), never taken from the caller:

1. the workspace's identity is the one the witness anchored (AR5d-1);
2. the instruction (:class:`~lovspor.forarbeider.publication_withheld_models.WithheldAccounting`)
   verifies (owner role, control namespace, signer, key valid, signed before
   now, not expired) and binds this repository, ledger, transaction, batch,
   path, base and identity scope;
3. the receipt is the anchored chain's receipt with the signed digest, the
   transaction's only published receipt, bound to its manifest, path, base,
   parent and pipeline commit (as :func:`~lovspor.forarbeider.publication_ledger.settle`
   binds it); its classification and commit are the signed ones, and it is
   not ``published_authorized`` (that one is settled, never consumed);
4. the ledger verifies against its witness, its head and the reservation's
   bytes are the signed ones, and the reservation is open, for this batch.

**Writes.** One ``consume`` entry, through the ledger's own write path
(append, read back, anchor). A crash leaves ``pending_anchor``; the same
instruction completes it, verified as of the pending entry's time, and finds
an anchored one ``already_consumed``. Another instruction for a consumed
reservation is refused.

**What it never does.** The receipt and its classification are untouched, so
RESUME still refuses on it (``unresolved:<classification>``); no latch or STOP
is cleared; nothing is authorized. Closing the reservation only lifts the
ledger's ``ledger_reservation_open``.
"""

from datetime import datetime
from hashlib import sha256
from typing import Literal, NamedTuple, cast

from lovspor.forarbeider import publication_anchors, publication_attempts, publication_ledger
from lovspor.forarbeider.control_plane_anchor import AnchorAuthority
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_trust import CONTROL_NAMESPACE
from lovspor.forarbeider.publication_execute import ExecutionRequest
from lovspor.forarbeider.publication_ledger import BudgetLedger
from lovspor.forarbeider.publication_withheld_models import WithheldAccounting
from lovspor.forarbeider.release_ledger_models import (
    ConsumeEntry,
    ConsumeOperation,
    LedgerEntry,
    entry_from_json,
)
from lovspor.forarbeider.release_limits import LimitsRequest, verify_limits
from lovspor.forarbeider.release_signed import RecordSpec, verify_owner_record

_BOUND = ("repository", "ledger_id", "transaction_id", "batch_id", "path", "base_commit")


class AccountingOutcome(NamedTuple):
    status: Literal["consumed", "already_consumed"]
    entry: ConsumeEntry


class _Held(NamedTuple):
    """What the accounting runs on: the request, its ledger and the ledger's authority."""

    request: ExecutionRequest
    ledger: BudgetLedger
    budget: AnchorAuthority


def _refused(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.RELEASE_NOT_ELIGIBLE, f"withheld:{detail}")


def account_withheld(
    request: ExecutionRequest, offered: SignedRecord, now: datetime
) -> AccountingOutcome:
    """Close the transaction's withheld reservation with a ``consume``, on the owner's word.

    Raises:
        ForarbeiderRefusedError: ``corpus_locked`` (``workspace`` or ``ledger``)
            while an execution, a recovery or a cancellation holds either;
            ``release_not_eligible`` with ``withheld:<why>`` for every unproved
            condition (nothing is written).
    """
    ledger, authority = request.ledger, publication_anchors.authority_of(request)
    if ledger is None:
        raise _refused("ledger_store_missing")
    if authority is None:
        raise _refused("anchor_authority_missing")
    held = _Held(request, ledger, publication_ledger.ledger_authority(ledger, authority))
    with (
        publication_attempts.workspace_lock(request.workspace),
        publication_ledger.ledger_lock(ledger),
    ):
        return _account(held, offered, now)


def _account(held: _Held, offered: SignedRecord, now: datetime) -> AccountingOutcome:
    """:func:`account_withheld` under the workspace and ledger locks it holds."""
    digest = sha256(offered.record).hexdigest()
    prior = _prior(held, digest)
    at = now if prior is None else prior.recorded_at
    order = _instruction(held.request, offered, at)
    if prior is None:
        _receipt(held.request, order)
        _reservation_open(held, order)
    done = _entered(held, _operation(held, order, digest, at), at)
    status: Literal["consumed", "already_consumed"] = (
        "already_consumed" if done.status == "already_applied" else "consumed"
    )
    # A consume operation plans only a v2 entry.
    return AccountingOutcome(status, cast("ConsumeEntry", done.entry))


# --- the instruction ---------------------------------------------------------------------------


def _prior(held: _Held, digest: str) -> ConsumeEntry | None:
    """The transaction's ``consume`` already on disk (anchored or pending), if this one's."""
    tid = held.request.inputs.transaction.transaction_id
    found = [
        entry
        for entry in publication_ledger.parsed(held.ledger)
        if isinstance(entry, ConsumeEntry) and entry.release_id == tid
    ]
    if not found:
        return None
    if found[-1].instruction_sha256 != digest:
        raise _refused("already_consumed_by_another_instruction")
    return found[-1]


def _instruction(
    request: ExecutionRequest, offered: SignedRecord, at: datetime
) -> WithheldAccounting:
    """The owner's verified instruction as of ``at``, bound to this request."""
    try:
        scope = publication_anchors.scope_of(request)
    except ForarbeiderRefusedError as error:
        raise _refused(error.detail) from error
    check = verify_owner_record(
        request.root, offered, RecordSpec(WithheldAccounting, CONTROL_NAMESPACE), at
    )
    order = check.record
    if check.status != "verified" or not isinstance(order, WithheldAccounting):
        raise _refused(f"instruction:{','.join(check.reasons) or check.status}")
    if at >= order.valid_until:
        raise _refused("instruction:expired")
    wrong = [name for name in _BOUND if getattr(order, name) != _wanted(request)[name]]
    if order.workspace_scope != scope:
        wrong.append("workspace_scope")
    if wrong:
        raise _refused(f"instruction_{','.join(wrong)}_mismatch")
    return order


def _wanted(request: ExecutionRequest) -> dict[str, str | None]:
    content = request.inputs.transaction.content
    return {
        "repository": request.inputs.settings.repository,
        "ledger_id": request.ledger.ledger_id if request.ledger else None,
        "transaction_id": request.inputs.transaction.transaction_id,
        "batch_id": content.batch_id,
        "path": content.publication.path,
        "base_commit": content.publication.base_commit,
    }


# --- the proof ---------------------------------------------------------------------------------


def _receipt(request: ExecutionRequest, order: WithheldAccounting) -> None:
    """The signed receipt is the anchored, bound, withheld publication of this transaction."""
    proved = publication_ledger.proved_receipt(request, order.receipt_sha256)
    if isinstance(proved, str):
        raise _refused(proved)
    if proved.classification == "published_authorized":
        raise _refused("receipt_authorized_settle_instead")
    if proved.classification != order.receipt_classification:
        raise _refused("instruction_classification_mismatch")
    if proved.commit != order.commit:
        raise _refused("instruction_commit_mismatch")


def _reservation_open(held: _Held, order: WithheldAccounting) -> None:
    request, ledger = held.request, held.ledger
    repository = request.inputs.settings.repository
    authority = publication_anchors.authority_of(request)
    unverified = publication_ledger.anchor_reasons(ledger, authority, repository)
    if unverified:
        raise _refused(f"anchor:{unverified[0]}")
    stored = publication_ledger.entries(ledger)
    if not stored or sha256(stored[-1]).hexdigest() != order.ledger_head_sha256:
        raise _refused("instruction_stale:ledger_head")
    tid = request.inputs.transaction.transaction_id
    slot = _reservation(stored, tid)
    if slot is None or sha256(slot).hexdigest() != order.reservation_sha256:
        raise _refused("instruction_reservation_mismatch")
    if tid not in publication_ledger.outstanding(stored, None):
        raise _refused("reservation_not_open")


def _reservation(stored: tuple[bytes, ...], tid: str) -> bytes | None:
    found = [raw for raw in stored if _is_reservation(raw, tid)]
    return found[0] if len(found) == 1 else None


def _is_reservation(raw: bytes, tid: str) -> bool:
    try:
        entry = entry_from_json(raw)
    except ValueError:
        return False
    return isinstance(entry, LedgerEntry) and (entry.operation, entry.release_id) == (
        "reserve",
        tid,
    )


# --- the write ---------------------------------------------------------------------------------


def _operation(
    held: _Held, order: WithheldAccounting, digest: str, at: datetime
) -> ConsumeOperation:
    """The consume of the single reservation: its batch and day, the transaction's usage."""
    tid = held.request.inputs.transaction.transaction_id
    raw = _reservation(publication_ledger.entries(held.ledger), tid)
    if raw is None:
        raise _refused("reservation_missing")
    slot = entry_from_json(raw)
    return ConsumeOperation(
        ledger_id=slot.ledger_id,
        day=slot.day,
        release_id=tid,
        batch_id=held.request.inputs.transaction.content.batch_id,
        amounts=publication_ledger.usage_of(held.request.inputs.transaction),
        recorded_at=max(at, slot.recorded_at),
        commit=order.commit,
        receipt_sha256=order.receipt_sha256,
        receipt_classification=order.receipt_classification,
        instruction_sha256=digest,
    )


def _entered(
    held: _Held, operation: ConsumeOperation, at: datetime
) -> publication_ledger.LedgerOutcome:
    request = held.request
    limits = verify_limits(
        LimitsRequest(request.inputs.policy.policy, request.inputs.limits, at), request.root
    )
    anchoring = (held.budget, request.inputs.settings.repository)
    try:
        return publication_ledger._record(held.ledger, operation, limits, anchoring)
    except ForarbeiderRefusedError as error:
        raise _refused(error.detail) from error
