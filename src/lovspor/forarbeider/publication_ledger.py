"""AR5c: the durable, anchored budget ledger and its exactly-once settlement (#738; §9.9 AR5).

**Storage.** One ledger is ``<root>/<ledger_id>/NNNNNN.json``: the AR1b
entries (:class:`~lovspor.forarbeider.release_ledger_models.LedgerEntry`), each
the exact canonical bytes its successor's digest covers, created once and
never replaced or removed. It lives outside every workspace, so transactions of
different workspaces share it. Its head is anchored by the independent witness
(AR5a) as the ``budget_ledger`` family, scope ``<ledger_id>``: the ledger's own
witness (:attr:`BudgetLedger.witness`) when several workspaces share it, each
of them keeping its own witness for its workspace families. The attempts of a
transaction the ledger reserves are the exception (AR5d-3): they are anchored
on the ledger's witness, so every begun send of the ledger is visible to every
workspace that shares it
(:func:`~lovspor.forarbeider.publication_anchors.attempts_witness`).

**Consistency model.** Only a ledger whose local chain reproduces exactly the
witnessed head (``verified``) is read or extended. Every write is:

1. under the ledger lock, the chain is read and verified against the witness;
2. :func:`~lovspor.forarbeider.release_ledger.plan_entry` judges the operation
   on that verified chain: the next entry, ``already_applied`` for an exact
   retry, or a refusal (a conflict, a budget or a daily cap exceeded, limits the
   owner no longer signs);
3. the entry is created (``O_EXCL``), read back, and anchored.

A crash between 3's write and its anchor leaves ``pending_anchor``: nothing may
read or extend the ledger until **the same operation** is retried; the retry
proves the pending bytes are exactly what it would append on the anchored
chain and completes the anchor. A pending entry anything else wrote is never
anchored and blocks the ledger (fail closed). A missing, unanchored, truncated,
rewritten, forked or unreadable ledger, or an unreachable witness, refuses.

**At most one open reservation.** A reservation is open until the ledger
settles (``commit``) or cancels it. It may have been sent, so its outcome is
unresolved for the whole ledger: while it is open no other release, from any
workspace, is reserved (``ledger_reservation_open``) or authorized
(``ledger_settlement_pending``). The rule reads the witnessed ledger alone,
under the ledger lock, so two workspaces cannot both pass it.

**A consumed withheld publication halts the ledger (M14).** A ``consume``
closes the reservation's budget but not the unknown or unauthorized
authorization behind it, which halts every subsequent release (architecture
§9.3a). The latch that records it is one workspace's, so the ledger carries the
halt for all of them: no release is reserved or authorized while it holds a
``consume`` (``ledger_withheld_unresolved``). Nothing lifts it yet.

**Remediation (FC9 withdrawal slice 2).** :func:`remediate` records one
withdrawal's ``remediation`` entry, on the owner's verified remediation
authorization, with the same lock, witness and append proof as
:func:`record`, which refuses it. The authorization is single-use: an exact
retry is ``already_applied``; another transaction under it is refused
(``remediation_authorization_spent``). A remediation neither needs nor touches
an ordinary budget, a reservation or the withheld halt: releases stay refused
exactly as before (``ledger_withheld_unresolved``, ``ledger_reservation_open``).

**Settlement.** :func:`settle` accounts one remote publication once. The
workspace's whole receipt chain is read once and verified against the witness;
what is settled is the chain's receipt with exactly the offered receipt's
canonical bytes, classified ``published_authorized`` by AR4b-2, naming this
transaction, its release manifest, path and base, a pipeline commit whose
parent is that base, and the transaction's only published receipt there. It
settles the transaction's single reservation under its batch, with the batch's
exact usage (never above the reservation); the ``commit`` entry names the
verified remote commit and the receipt's digest. A
second settlement naming another commit or receipt is refused. Any other
classification (``published_authorization_unknown``, an integrity failure) is
``withheld``: the reservation stays open, so it keeps counting against the day,
and the workspace's latch stops further publication.

**Locks.** ``<root>/<ledger_id>.lock`` serializes every operation on one
ledger, from whichever workspace. Order: the workspace lock, then the ledger
lock, then the witness lock (a leaf). Nothing holding the ledger lock takes a
workspace lock, and the AR4a clone lock is never taken under either, so no
cycle exists. A second holder is refused at once (``corpus_locked: ledger``).
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
from typing import TYPE_CHECKING, Literal, NamedTuple, cast

from lovspor.forarbeider import ledger_designation as designation
from lovspor.forarbeider import (
    publication_anchors,
    publication_attempts,
    publication_lineage,
    publication_receipts,
)
from lovspor.forarbeider import release_ledger_succession as succession
from lovspor.forarbeider.control_plane_anchor import (
    AnchorAuthority,
    AnchorQuery,
    AnchorVerdict,
    anchor_pending,
    initialize,
    verify,
    workspace_scope,
)
from lovspor.forarbeider.control_plane_chains import LocalChain
from lovspor.forarbeider.corpus_leaves import directory
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.publication_ledger_store import (
    BudgetLedger,
    entries,
    folder_of,
    ledger_authority,
    name_of,
    query,
)
from lovspor.forarbeider.release_contract_models import BudgetUsage, LimitsEvidence
from lovspor.forarbeider.release_ledger import LedgerRequest, entry_bytes, plan_entry, verify_ledger
from lovspor.forarbeider.release_ledger_models import (
    AnyEntry,
    AnyOperation,
    LedgerEntry,
    LedgerOperation,
    RemediationEntry,
    RemediationOperation,
    entry_from_json,
)
from lovspor.forarbeider.release_limits import LimitsRequest, verify_limits
from lovspor.forarbeider.remediation_ledger import earlier_remedy
from lovspor.forarbeider.version_models import canonical_text

if TYPE_CHECKING:
    from lovspor.forarbeider.publication_execute import ExecutionRequest
    from lovspor.forarbeider.publication_models import PublicationTransaction
    from lovspor.forarbeider.publication_recovery_models import RecoveryReceipt

__all__ = ["BudgetLedger", "entries", "ledger_authority", "query"]

_CREATE = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
_SAME = ("operation", "ledger_id", "day", "release_id", "batch_id", "amounts")


class LedgerOutcome(NamedTuple):
    status: Literal["appended", "completed", "already_applied"]
    entry: AnyEntry
    verdict: AnchorVerdict


class Settlement(NamedTuple):
    status: Literal["settled", "already_settled", "withheld", "refused"]
    reasons: tuple[str, ...]
    entry: LedgerEntry | None


def _refused(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.RELEASE_NOT_ELIGIBLE, detail)


def _tree(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.CORPUS_TREE_MISMATCH, detail)


# --- storage -----------------------------------------------------------------------------


def append_entry(ledger: BudgetLedger, raw: bytes) -> None:
    """Create the next entry file once; an existing name is a refusal, never overwritten."""
    folder = folder_of(ledger)
    if not os.path.lexists(folder):
        folder.mkdir(mode=0o700)
    name = name_of(len(entries(ledger)) + 1)
    with directory(folder, "ledger") as parent:
        try:
            descriptor = os.open(name, _CREATE, 0o600, dir_fd=parent)
        except FileExistsError as error:
            raise _tree("ledger") from error
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(parent)


@contextmanager
def ledger_lock(ledger: BudgetLedger) -> Iterator[None]:
    """The ledger, exclusively, across workspaces and processes; a second holder is refused.

    Raises:
        ForarbeiderRefusedError: ``corpus_locked: ledger``; ``checkout_unsafe: ledger_lock``.
    """
    if not os.path.lexists(ledger.root):
        ledger.root.mkdir(mode=0o700)
    with publication_attempts.exclusive(ledger.root, f"{ledger.ledger_id}.lock", "ledger"):
        yield


def initialize_ledger(
    ledger: BudgetLedger, authority: AnchorAuthority, repository: str
) -> AnchorVerdict:
    """Bootstrap: anchor one budget ledger's empty chain on its witness, explicitly, once.

    It never adopts or resets a history: an entry on disk, or a ledger the
    witness already anchored, refuses it.

    Raises:
        ForarbeiderRefusedError: ``corpus_locked: ledger``; ``release_not_eligible``
            with ``already_anchored`` or ``anchor:<status>``.
    """
    with ledger_lock(ledger):
        (ledger.root / ledger.ledger_id).mkdir(mode=0o700, exist_ok=True)
        return initialize(query(ledger, repository), ledger_authority(ledger, authority))


def _parsed(raw: bytes) -> AnyEntry | None:
    return succession.parsed(raw)


def _found(held: tuple[bytes, ...]) -> list[AnyEntry]:
    return [e for raw in held if (e := _parsed(raw)) is not None]


def checked(
    ledger: BudgetLedger, authority: AnchorAuthority, repository: str
) -> tuple[AnchorQuery, AnchorVerdict, str]:
    """The ledger against its witness and (M14 slice 2) its lineage: the status to act on.

    ``authority`` is the ledger's own (:func:`ledger_authority`). A successor's
    unproved lineage replaces a readable status with ``ledger_lineage_<why>``;
    a ledger that a sealed one names and that holds no genesis first, empty or
    not, is ``succession_incomplete:<id>``, so nothing but its genesis may
    become its first entry.
    """
    found = query(ledger, repository)
    verdict = verify(found, authority)
    if verdict.status not in ("verified", "pending_anchor"):
        return found, verdict, verdict.status
    why = publication_lineage.lineage(ledger, authority, repository) or designation.status(ledger)
    return found, verdict, why or verdict.status


def parsed(ledger: BudgetLedger) -> list[AnyEntry]:
    """The entries, parsed; an entry that does not parse is left out (the chain refuses it)."""
    return [entry for raw in entries(ledger) if (entry := _parsed(raw)) is not None]


# --- recording one operation -------------------------------------------------------------


def _same(entry: AnyEntry, operation: AnyOperation, names: tuple[str, ...] = _SAME) -> bool:
    return all(getattr(entry, name, None) == getattr(operation, name) for name in names)


def _pending_is(held: tuple[bytes, ...], operation: AnyOperation, limits: LimitsEvidence) -> bool:
    """Whether the one pending entry is exactly what ``operation`` appends on the anchored chain."""
    pending = _parsed(held[-1])
    if pending is None:
        return False
    timed = operation.model_copy(update={"recorded_at": pending.recorded_at})
    planned = plan_entry(held[:-1], timed, limits)
    return planned.entry is not None and entry_bytes(planned.entry) == held[-1]


def _settlement_conflict(held: tuple[bytes, ...], operation: AnyOperation) -> bool:
    if operation.operation != "commit":
        return False
    found = [e for raw in held if (e := _parsed(raw)) is not None and e.operation == "commit"]
    return any(
        e.release_id == operation.release_id
        and (e.commit, e.receipt_sha256) != (operation.commit, operation.receipt_sha256)
        for e in found
    )


def _existing(held: tuple[bytes, ...], operation: AnyOperation) -> AnyEntry:
    """The entry an exact retry finds; a reservation a genesis carries keeps its own ledger id."""
    chain = _found(held)
    if isinstance(operation, RemediationOperation):
        return _remedy_of(chain, operation.authorization_sha256)
    found: list[AnyEntry] = [e for e in chain if _same(e, operation)]
    genesis = succession.genesis_in(chain)
    if genesis is not None and operation.operation == "reserve":
        found += [e for e in genesis.reservations if _same(e, operation, _SAME[2:])]
    if operation.operation in ("commit", "consume"):
        found = [e for e in found if getattr(e, "commit", None) == operation.commit]
    if not found:
        raise _refused("ledger:entry_not_found")
    return found[-1]


def _may_reserve(held: tuple[bytes, ...], release_id: str | None) -> None:
    """Refuse a reservation while another is open or a withheld publication is unresolved."""
    if others := outstanding(held, release_id):
        raise _refused(f"ledger:ledger_reservation_open:{others[0]}")
    if halted := withheld_unresolved(held):
        raise _refused(f"ledger:ledger_withheld_unresolved:{halted[0]}")


def _record(
    ledger: BudgetLedger,
    operation: AnyOperation,
    limits: LimitsEvidence,
    anchoring: tuple[AnchorAuthority, str],
) -> LedgerOutcome:
    """:func:`record` under the ledger lock its caller holds."""
    authority, repository = anchoring
    found, verdict, status = checked(ledger, authority, repository)
    held = entries(ledger) if not found.local.reasons else ()
    if status == "pending_anchor" and _pending_is(held, operation, limits):
        if operation.operation == "reserve":
            _may_reserve(held[:-1], operation.release_id)
        entry = entry_from_json(held[-1])
        return LedgerOutcome("completed", entry, anchor_pending(found, authority))
    if status != "verified":
        raise _refused(f"anchor:budget_ledger:{status}")
    if operation.operation == "reserve":
        _may_reserve(held, operation.release_id)
    if _settlement_conflict(held, operation):
        raise _refused("ledger:ledger_conflicting_settlement")
    planned = designation.plan(ledger, held, operation, limits)
    if planned.outcome == "refused":
        raise _refused(f"ledger:{','.join(planned.reasons)}")
    if planned.entry is None:
        return LedgerOutcome("already_applied", _existing(held, operation), verdict)
    return _appended(ledger, planned.entry, len(held), anchoring)


def _appended(
    ledger: BudgetLedger, entry: AnyEntry, count: int, anchoring: tuple[AnchorAuthority, str]
) -> LedgerOutcome:
    """Write ``entry`` as the next file, prove it is the next record, then anchor it."""
    authority, repository = anchoring
    raw = entry_bytes(entry)
    append_entry(ledger, raw)
    after = query(ledger, repository)
    if after.local.last != raw or len(after.local.digests) != count + 1:
        raise _refused("record_not_appended")
    return LedgerOutcome("appended", entry, anchor_pending(after, authority))


def record(
    ledger: BudgetLedger,
    operation: AnyOperation,
    limits: LimitsEvidence,
    anchoring: tuple[AnchorAuthority, str],
) -> LedgerOutcome:
    """Append ``operation`` to the verified ledger and anchor it; idempotent for an exact retry.

    ``anchoring`` is the witness and the repository the ledger is anchored for.
    A ``cancel`` is never recorded here (AR5d-3): only
    :func:`~lovspor.forarbeider.publication_cancel.cancel_reservation` cancels,
    on the owner's instruction and proof that nothing was sent. Nor is a
    ``consume`` (M14): only
    :func:`~lovspor.forarbeider.publication_withheld.account_withheld` records
    one, on the owner's instruction and the anchored receipt it names.

    Raises:
        ForarbeiderRefusedError: ``corpus_locked: ledger``; ``release_not_eligible``
            with ``anchor:budget_ledger:<status>``, ``ledger:<reasons>`` (a conflict,
            a cap, unverified limits, ``ledger_conflicting_settlement``) or
            ``record_not_appended``; ``ledger:cancel_needs_owner_instruction``,
            ``ledger:consume_needs_owner_instruction``,
            ``ledger:remediation_needs_owner_authorization``; the witness's refusals.
    """
    if operation.operation in ("cancel", "consume"):
        raise _refused(f"ledger:{operation.operation}_needs_owner_instruction")
    if operation.operation == "remediation":
        raise _refused("ledger:remediation_needs_owner_authorization")
    authority = ledger_authority(ledger, anchoring[0])
    with ledger_lock(ledger):
        return _record(ledger, operation, limits, (authority, anchoring[1]))


# --- remediation (FC9 withdrawal slice 2) ------------------------------------------------


def remediate(
    ledger: BudgetLedger,
    operation: RemediationOperation,
    limits: LimitsEvidence,
    anchoring: tuple[AnchorAuthority, str],
) -> LedgerOutcome:
    """Append one withdrawal's ``remediation`` and anchor it; an exact retry is ``already_applied``.

    The caller has verified the authorization ``operation`` names
    (:func:`~lovspor.forarbeider.remediation_ledger.remediation_of`); the ledger
    proves it spent once across its verified lineage (review P2-1).

    Raises:
        ForarbeiderRefusedError: as :func:`record`, with
            ``ledger:remediation_authorization_spent`` for any other spend of it.
    """
    with ledger_lock(ledger):
        return remediate_held(ledger, operation, limits, anchoring)


def remediate_held(
    ledger: BudgetLedger,
    operation: RemediationOperation,
    limits: LimitsEvidence,
    anchoring: tuple[AnchorAuthority, str],
) -> LedgerOutcome:
    """:func:`remediate` under the lock its caller holds; a predecessor's exact spend is reused."""
    held = (ledger_authority(ledger, anchoring[0]), anchoring[1])
    if (earlier := earlier_remedy(ledger, operation, held)) is None:
        return _record(ledger, operation, limits, held)
    if (verdict := checked(ledger, *held))[2] != "verified":
        raise _refused(f"anchor:budget_ledger:{verdict[2]}")
    return LedgerOutcome("already_applied", earlier, verdict[1])


def _remedy_of(chain: list[AnyEntry], sha: str) -> RemediationEntry:
    for entry in chain:
        if isinstance(entry, RemediationEntry) and entry.authorization_sha256 == sha:
            return entry
    raise _refused("ledger:entry_not_found")


# --- reservation and settlement ----------------------------------------------------------


def usage_of(transaction: "PublicationTransaction") -> BudgetUsage:
    """What one batch spends: its documents, files and bytes, and one commit."""
    counts = transaction.content.counts
    return BudgetUsage(
        documents=counts.documents, files=counts.files, bytes=counts.bytes, commits=1
    )


def _held(request: "ExecutionRequest") -> tuple[BudgetLedger, AnchorAuthority]:
    ledger, authority = request.ledger, publication_anchors.authority_of(request)
    if ledger is None:
        raise _refused("ledger_store_missing")
    if authority is None:
        raise _refused("anchor_authority_missing")
    return ledger, ledger_authority(ledger, authority)


def _limits(request: "ExecutionRequest", at: datetime) -> LimitsEvidence:
    inputs = request.inputs
    return verify_limits(LimitsRequest(inputs.policy.policy, inputs.limits, at), request.root)


def reserve(request: "ExecutionRequest", at: datetime) -> LedgerOutcome:
    """Reserve the transaction's exact usage for ``at``'s day; a retry is ``already_applied``.

    Raises:
        ForarbeiderRefusedError: as :func:`record`; ``ledger_store_missing``,
            ``anchor_authority_missing``.
    """
    ledger, authority = _held(request)
    transaction = request.inputs.transaction
    operation = LedgerOperation(
        operation="reserve",
        ledger_id=ledger.ledger_id,
        day=at.date(),
        release_id=transaction.transaction_id,
        batch_id=transaction.content.batch_id,
        amounts=usage_of(transaction),
        recorded_at=at,
    )
    repository = request.inputs.settings.repository
    return record(ledger, operation, _limits(request, at), (authority, repository))


def anchored_receipts(request: "ExecutionRequest") -> list[tuple["RecoveryReceipt", bytes]] | str:
    """The workspace's whole receipt chain, as read once, proved to be the witnessed one."""
    authority = publication_anchors.authority_of(request)
    if authority is None:
        return "anchor_authority_missing"
    try:
        chain = publication_receipts.chain(request.workspace)
    except ForarbeiderRefusedError as error:
        return f"recovery_receipts_invalid:{error.detail}"
    repository = request.inputs.settings.repository
    try:
        scope = workspace_scope(request.workspace, repository, authority)
    except ForarbeiderRefusedError as error:
        return error.detail
    raws = [raw for _, raw in chain]
    local = LocalChain(tuple(sha256(r).hexdigest() for r in raws), raws[-1] if raws else None, ())
    found = AnchorQuery("recovery_receipts", repository, scope, local)
    status = verify(found, authority).status
    return chain if status == "verified" else f"anchor:recovery_receipts:{status}"


def _binding(request: "ExecutionRequest", receipt: "RecoveryReceipt") -> tuple[str, ...]:
    """Why ``receipt`` is not this transaction's publication on its own base."""
    content = request.inputs.transaction.content
    base = content.publication.base_commit
    checks = (
        (receipt.transaction_id == request.inputs.transaction.transaction_id, "transaction"),
        (receipt.release_manifest_sha256 == content.release_manifest_sha256, "manifest"),
        (receipt.path == content.publication.path, "path"),
        (receipt.base_commit == base, "base"),
        (receipt.parent == base, "parent"),
        (receipt.ours, "pipeline_commit"),
    )
    return tuple(f"receipt_{name}_mismatch" for held, name in checks if not held)


def _proved(request: "ExecutionRequest", receipt: "RecoveryReceipt") -> "RecoveryReceipt | str":
    """The receipt of the anchored chain with exactly ``receipt``'s bytes, bound to the transaction.

    The chain's receipt, never the caller's object, is what is settled; it must
    be the transaction's only published receipt.
    """
    return proved_receipt(request, sha256(canonical_text(receipt).encode()).hexdigest())


def proved_receipt(request: "ExecutionRequest", receipt_sha256: str) -> "RecoveryReceipt | str":
    """The anchored chain's receipt whose bytes have this digest, bound to the transaction.

    It must be the transaction's only published receipt, on its manifest, path,
    base, parent and pipeline commit; otherwise the reasons, comma-joined.
    """
    chain = anchored_receipts(request)
    if isinstance(chain, str):
        return chain
    found = [held for held, raw in chain if sha256(raw).hexdigest() == receipt_sha256]
    if len(found) != 1:
        return "receipt_not_in_anchored_chain"
    proved = found[0]
    unbound = _binding(request, proved)
    if unbound:
        return ",".join(unbound)
    tid = request.inputs.transaction.transaction_id
    published = [held for held, _ in chain if held.transaction_id == tid and held.published]
    return proved if published == [proved] else "receipt_ambiguous"


def _reservation(held: tuple[bytes, ...], release_id: str) -> LedgerEntry | None:
    """The release's single reservation, in this chain or carried by its genesis.

    A carried one is returned under this chain's ledger id: it is closed here.
    """
    found = _found(held)
    slot = succession.reservation_entry(found, release_id)
    return slot if slot is None else slot.model_copy(update={"ledger_id": found[0].ledger_id})


def _commit(
    receipt: "RecoveryReceipt", slot: LedgerEntry, usage: BudgetUsage, at: datetime
) -> LedgerOperation:
    """The settlement: the batch's exact usage (never above the reservation, AR1b refuses that)."""
    return LedgerOperation(
        operation="commit",
        ledger_id=slot.ledger_id,
        day=slot.day,
        release_id=slot.release_id,
        batch_id=slot.batch_id,
        amounts=usage,
        recorded_at=max(at, slot.recorded_at),
        commit=receipt.commit,
        receipt_sha256=sha256(canonical_text(receipt).encode()).hexdigest(),
    )


def _settle(request: "ExecutionRequest", receipt: "RecoveryReceipt", at: datetime) -> Settlement:
    ledger, authority = _held(request)
    held = entries(ledger)
    transaction = request.inputs.transaction
    slot = _reservation(held, transaction.transaction_id)
    if slot is None:
        return Settlement("refused", ("ledger_reservation_missing",), None)
    if slot.batch_id != transaction.content.batch_id:
        return Settlement("refused", ("ledger_settlement_batch_mismatch",), None)
    operation = _commit(receipt, slot, usage_of(transaction), at)
    repository = request.inputs.settings.repository
    try:
        done = _record(
            ledger, operation, _limits(request, operation.recorded_at), (authority, repository)
        )
    except ForarbeiderRefusedError as error:
        return Settlement("refused", (error.detail,), None)
    status: Literal["settled", "already_settled"] = (
        "already_settled" if done.status == "already_applied" else "settled"
    )
    # A commit operation plans only a v1 entry.
    return Settlement(status, (), cast("LedgerEntry", done.entry))


def settle(request: "ExecutionRequest", receipt: "RecoveryReceipt", at: datetime) -> Settlement:
    """Account one verified remote publication exactly once, from its anchored receipt.

    Called by AR4b-2 recovery under the workspace lock; takes the ledger lock.
    Anything but ``published_authorized`` is ``withheld``.

    Raises:
        ForarbeiderRefusedError: ``corpus_locked: ledger``; ``ledger_store_missing``.
    """
    if receipt.classification != "published_authorized":
        return Settlement("withheld", (receipt.classification,), None)
    proved = _proved(request, receipt)
    if isinstance(proved, str):
        return Settlement("refused", tuple(proved.split(",")), None)
    if proved.classification != "published_authorized":
        return Settlement("withheld", (proved.classification,), None)
    ledger, _ = _held(request)
    with ledger_lock(ledger):
        return _settle(request, proved, at)


# --- what authorization reads ------------------------------------------------------------


def anchored_entries(
    ledger: BudgetLedger, authority: AnchorAuthority, repository: str
) -> tuple[tuple[bytes, ...], bytes | None] | str:
    """The witnessed chain and the one entry past it (``pending_anchor``), or why neither.

    ``authority`` is the ledger's own (:func:`ledger_authority`). A pending entry
    is local bytes only: whoever can write the ledger folder can put one there,
    so it is returned apart and proves nothing about what ran before it.
    """
    status = verify(query(ledger, repository), authority).status
    if status not in ("verified", "pending_anchor"):
        return f"budget_ledger:{status}"
    held = entries(ledger)
    return (held, None) if status == "verified" else (held[:-1], held[-1])


def withheld_unresolved(held: tuple[bytes, ...]) -> tuple[str, ...]:
    """Releases the ledger consumed as withheld (M14): each halts the whole ledger.

    A ``consume`` closes a reservation's budget, never the question it stands
    for: a publication whose authorization is unknown or unauthorized, which
    halts every subsequent release until a separate owner decision resolves it
    (architecture §9.3a). The latch that records the halt lives in one
    workspace, the ledger is shared, so the halt is read from the witnessed
    ledger as :func:`outstanding` is. No record lifts it yet; a successor's
    genesis carries every unresolved one over, unchanged (M14 slice 2).
    """
    return succession.withheld_releases(_found(held))


def anchor_reasons(
    ledger: BudgetLedger | None, authority: AnchorAuthority | None, repository: str
) -> tuple[str, ...]:
    """Why the ledger is not verified against its witness; empty when it is."""
    if ledger is None:
        return ("ledger_store_missing",)
    if authority is None:
        return ("anchor_authority_missing",)
    status = checked(ledger, ledger_authority(ledger, authority), repository)[2]
    return () if status == "verified" else (f"budget_ledger:{status}",)


def _covers(reserved: BudgetUsage | None, wanted: BudgetUsage) -> bool:
    names = ("documents", "files", "bytes", "commits")
    return reserved is not None and all(getattr(reserved, n) >= getattr(wanted, n) for n in names)


def reservation_reasons(request: "ExecutionRequest", now: datetime) -> tuple[str, ...]:
    """Why this transaction's exact, open reservation is not in the ledger now; empty if it is.

    Read from the durable ledger under the ledger lock the caller holds (an
    execution holds it from authorization to its last record, so nothing
    cancels, settles or reserves in between), against the owner's limits
    verified at ``now``: the reservation is still ``reserved`` (not cancelled,
    not settled), under this batch, covering its usage, within the caps, and
    no other release holds an open reservation.
    """
    ledger, transaction = request.ledger, request.inputs.transaction
    if ledger is None:
        return ("ledger_store_missing",)
    try:
        held = entries(ledger)
    except (ForarbeiderRefusedError, OSError):
        return ("ledger_unreadable",)
    release = transaction.transaction_id
    found = verify_ledger(LedgerRequest(held, _limits(request, now), now.date(), release))
    reasons = list(found.reasons)
    if found.status != "verified" or found.release_state != "reserved":
        reasons.append(f"reservation_{found.release_state}")
    elif not _covers(found.release_reserved, usage_of(transaction)):
        reasons.append("reservation_smaller_than_the_batch")
    if reservation_batch(held, release) != transaction.content.batch_id:
        reasons.append("reservation_not_this_batch")
    reasons += [f"reservation_open:{other}" for other in outstanding(held, release)]
    reasons += [f"ledger_withheld_unresolved:{halt}" for halt in withheld_unresolved(held)]
    return tuple(reasons)


def reservation_batch(held: tuple[bytes, ...], release_id: str) -> str | None:
    """The batch the release's single reservation names; ``None`` without exactly one."""
    slot = _reservation(held, release_id)
    return None if slot is None else slot.batch_id


def outstanding(held: tuple[bytes, ...], current: str | None) -> tuple[str, ...]:
    """Releases with an open reservation in this ledger, other than ``current``.

    A reservation is open until the ledger settles (``commit``), cancels it or
    (M14) consumes it on the owner's instruction.
    Whichever workspace made it, it may have been sent, so its outcome is
    unresolved for the whole ledger: nothing else reserves or spends until it
    is closed. The answer rests on the witnessed ledger alone, never on a
    workspace's own records. A reservation a successor's genesis carries is
    open there exactly as it was in the predecessor (M14 slice 2).
    """
    found = _found(held)
    closed = succession.closed_releases(found) | {current}
    reserved = {e.release_id for e in succession.reservations(found) if e.release_id}
    return tuple(sorted(reserved - closed))
