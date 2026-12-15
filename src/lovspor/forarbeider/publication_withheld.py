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
4. the ledger verifies against its witness (``verified``, or ``pending_anchor``
   with the pending entry set apart), the witnessed chain's head and the
   reservation's bytes are the signed ones, and the reservation is open, for
   this batch.

**Writes.** One ``consume`` entry, through the ledger's own write path
(append, read back, anchor). An anchored ``consume`` of the same instruction is
``already_consumed``, verified as of its anchored time. A ``pending_anchor``
one is local bytes that prove nothing, its ``recorded_at`` included: it is
completed only after the whole proof above runs again now, against the
witnessed chain before it, and only if its bytes are exactly what that proof
would append, at a time within the instruction's validity. After the
instruction expires it stays pending, and the ledger stays halted (fail
closed). Another instruction for a consumed reservation is refused.

**What it never does.** The receipt and its classification are untouched, so
RESUME still refuses on it (``unresolved:<classification>``); no latch or STOP
is cleared; nothing is authorized. The ledger itself keeps every workspace
halted (``ledger_withheld_unresolved``): accounting does not let another
workspace of the ledger proceed.
"""

from datetime import datetime
from hashlib import sha256
from typing import Literal, NamedTuple, cast

from lovspor.forarbeider import publication_anchors, publication_attempts, publication_ledger
from lovspor.forarbeider import release_ledger_succession as succession
from lovspor.forarbeider.control_plane_anchor import AnchorAuthority
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_trust import CONTROL_NAMESPACE
from lovspor.forarbeider.publication_execute import ExecutionRequest
from lovspor.forarbeider.publication_ledger import BudgetLedger
from lovspor.forarbeider.publication_withheld_models import WithheldAccounting
from lovspor.forarbeider.release_ledger import entry_bytes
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


class _Ledger(NamedTuple):
    """The witnessed chain, the one unanchored entry past it, and this instruction's digest."""

    witnessed: tuple[bytes, ...]
    pending: bytes | None
    digest: str


def _account(held: _Held, offered: SignedRecord, now: datetime) -> AccountingOutcome:
    """:func:`account_withheld` under the workspace and ledger locks it holds."""
    found = publication_ledger.anchored_entries(
        held.ledger, held.budget, held.request.inputs.settings.repository
    )
    if isinstance(found, str):
        raise _refused(f"anchor:{found}")
    book = _Ledger(*found, sha256(offered.record).hexdigest())
    prior = _prior(held, book)
    if prior is not None:
        # Anchored: the witness holds these bytes, recorded_at included.
        _instruction(held.request, offered, prior.recorded_at)
        return AccountingOutcome("already_consumed", prior)
    order = _instruction(held.request, offered, now)
    _receipt(held.request, order)
    slot = _reservation_open(held, order, book.witnessed)
    at = _pending_time(held, book, order, now) or max(now, slot.recorded_at)
    done = _entered(held, _operation(held, order, book.digest, (slot, at)), now)
    status: Literal["consumed", "already_consumed"] = (
        "already_consumed" if done.status == "already_applied" else "consumed"
    )
    # A consume operation plans only a v2 entry.
    return AccountingOutcome(status, cast("ConsumeEntry", done.entry))


# --- the instruction ---------------------------------------------------------------------------


def _consumes(raw: bytes, tid: str) -> ConsumeEntry | None:
    try:
        entry = entry_from_json(raw)
    except ValueError:
        return None
    return entry if isinstance(entry, ConsumeEntry) and entry.release_id == tid else None


def _prior(held: _Held, book: _Ledger) -> ConsumeEntry | None:
    """The transaction's anchored ``consume`` of this instruction, if there is one.

    A ``consume`` of another instruction, anchored or pending, refuses. A
    pending one of this instruction is not returned: it proves nothing.
    """
    tid = held.request.inputs.transaction.transaction_id
    stored = book.witnessed + (() if book.pending is None else (book.pending,))
    found = [(index, entry) for index, raw in enumerate(stored) if (entry := _consumes(raw, tid))]
    if not found:
        return None
    index, entry = found[-1]
    if entry.instruction_sha256 != book.digest:
        raise _refused("already_consumed_by_another_instruction")
    return entry if index < len(book.witnessed) else None


def _pending_time(
    held: _Held, book: _Ledger, order: WithheldAccounting, now: datetime
) -> datetime | None:
    """The time of this instruction's pending ``consume``, once the instruction covers it.

    The pending bytes are completed only if they are exactly what the full
    proof made now would append (``publication_ledger._record``); their
    ``recorded_at`` is unauthenticated, so it must fall within the instruction's
    validity, after the reservation and not after now.
    """
    tid = held.request.inputs.transaction.transaction_id
    entry = None if book.pending is None else _consumes(book.pending, tid)
    if entry is None:
        return None
    slot = _reservation(book.witnessed, tid)
    earliest = order.signed_at if slot is None else max(order.signed_at, _time_of(slot))
    if not earliest <= entry.recorded_at <= now or entry.recorded_at >= order.valid_until:
        raise _refused("pending_consume_time_unproved")
    return entry.recorded_at


def _time_of(raw: bytes) -> datetime:
    return entry_from_json(raw).recorded_at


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


def _reservation_open(
    held: _Held, order: WithheldAccounting, witnessed: tuple[bytes, ...]
) -> LedgerEntry:
    """The signed head and reservation are the witnessed chain's, and the reservation is open.

    Read from the witnessed chain only: a pending entry past it is never the
    head an instruction can sign, and never closes or opens a reservation.
    """
    if not witnessed or sha256(witnessed[-1]).hexdigest() != order.ledger_head_sha256:
        raise _refused("instruction_stale:ledger_head")
    tid = held.request.inputs.transaction.transaction_id
    slot = _reservation(witnessed, tid)
    if slot is None or sha256(slot).hexdigest() != order.reservation_sha256:
        raise _refused("instruction_reservation_mismatch")
    if tid not in publication_ledger.outstanding(witnessed, None):
        raise _refused("reservation_not_open")
    return cast("LedgerEntry", entry_from_json(slot))


def _reservation(stored: tuple[bytes, ...], tid: str) -> bytes | None:
    """The single reservation's original bytes: in this chain, or carried by its genesis."""
    found = [entry for raw in stored if (entry := succession.parsed(raw)) is not None]
    slot = succession.reservation_entry(found, tid)
    return None if slot is None else entry_bytes(slot)


# --- the write ---------------------------------------------------------------------------------


def _operation(
    held: _Held, order: WithheldAccounting, digest: str, timed: tuple[LedgerEntry, datetime]
) -> ConsumeOperation:
    """The consume of the single reservation: its batch and day, the transaction's usage."""
    slot, at = timed
    transaction = held.request.inputs.transaction
    return ConsumeOperation(
        ledger_id=held.ledger.ledger_id,
        day=slot.day,
        release_id=transaction.transaction_id,
        batch_id=transaction.content.batch_id,
        amounts=publication_ledger.usage_of(transaction),
        recorded_at=at,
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
