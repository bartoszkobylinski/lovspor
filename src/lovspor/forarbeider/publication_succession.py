"""M14 slice 2: succession of a budget ledger under new owner-signed limits (#738; decision 4).

Every entry of one ledger binds the same limits, so new limits that the owner
signs continue in a new ledger. :func:`succeed` is the only writer of that
transition. Its authority is the new limits themselves, verified now
(``publication_limits``) and different from the chain's own; the seal and the
genesis spend nothing and carry every count, so no other instruction is needed.

**Order** (each step anchored before the next, all under the predecessor's
ledger lock, then the successor's, then the witness, a leaf):

1. **seal** the predecessor: its terminal v2 entry names the successor and the
   new limits' digest and binds the chain's own limits. The successor must be
   unused (no anchor, no entry) before the seal is written. From then on the
   predecessor plans nothing (``ledger_sealed``) and is never verified
   evidence, so it never authorizes spending again;
2. **initialize** the successor's ``budget_ledger`` scope on the same witness
   (the witness refuses a scope it already anchored, M9 §6.2);
3. **genesis**, the successor's first entry: exactly
   :func:`~lovspor.forarbeider.release_ledger_succession.genesis_of` the sealed
   predecessor. Open reservations keep their original entries and identities,
   every day keeps its committed and consumed usage, closed releases stay
   closed, unresolved withheld releases keep the successor halted.

**Crashes and retries.** Every interruption leaves a state the next call
names and completes, and only the same succession (same successor, same
limits digest) completes it: a pending seal whose bytes are exactly the planned
one is anchored; a sealed predecessor goes on to the successor; an anchored
empty successor gets its genesis; a pending genesis whose bytes are exactly the
recomputed one is anchored; a successor already opened by that genesis is
``already_succeeded``. Anything else is refused and nothing is written: a seal
for another successor or other limits, an unused successor that is no longer
unused, a pending entry that is not this seal, a successor whose first entry is
not this genesis. While the seal names the successor, it keeps any other first
entry out, pending or anchored
(:func:`~lovspor.forarbeider.publication_lineage.awaiting_genesis`).

**What it never does.** It never rewrites, re-encodes or drops an entry; it
never resets a budget, reopens a closed release or lifts a halt; it never
touches a receipt, a latch or the owner's control history (STOP), which the
successor reads on the predecessor's witness exactly as before.
"""

import re
from datetime import datetime
from typing import Literal, NamedTuple, cast

from lovspor.forarbeider import ledger_designation, publication_ledger
from lovspor.forarbeider import release_ledger_succession as succession
from lovspor.forarbeider.control_plane_anchor import (
    AnchorAuthority,
    AnchorQuery,
    anchor_pending,
    initialize,
    verify,
)
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.publication_execute import ExecutionRequest
from lovspor.forarbeider.publication_ledger_store import BudgetLedger, folder_of, query
from lovspor.forarbeider.release_contract_models import verified
from lovspor.forarbeider.release_ledger import entry_bytes
from lovspor.forarbeider.release_ledger_models import (
    AnyEntry,
    GenesisEntry,
    SealEntry,
    SealOperation,
)

_ID = re.compile(r"^[a-z0-9][a-z0-9-]{2,62}$")


class SuccessionOutcome(NamedTuple):
    status: Literal["succeeded", "already_succeeded"]
    seal: SealEntry
    genesis: GenesisEntry


class _Held(NamedTuple):
    predecessor: BudgetLedger
    successor: BudgetLedger
    #: The ledger's own authority (``publication_ledger.ledger_authority``), for both ledgers.
    authority: AnchorAuthority
    repository: str


def _refused(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.RELEASE_NOT_ELIGIBLE, f"succession:{detail}")


def succeed(request: ExecutionRequest, successor_id: str, at: datetime) -> SuccessionOutcome:
    """Seal ``request.ledger`` and open ``successor_id`` under the limits verified at ``at``.

    ``request.inputs.limits`` offers the new owner-signed limits, for the
    request's policy. Retrying the same succession completes it.

    Raises:
        ForarbeiderRefusedError: ``corpus_locked: ledger``; ``release_not_eligible``
            with ``succession:<why>`` (``limits_unverified``, ``successor_id_invalid``,
            ``anchor:budget_ledger:<status>``, ``ledger:<reasons>``,
            ``ledger_sealed_for_another_successor``, ``ledger_sealed_for_other_limits``,
            ``successor_not_fresh:<status>``, ``predecessor_pending``,
            ``successor_<status>``, ``successor_genesis_mismatch``; for a designated
            ledger ``succession_limits_not_next``, ``succession_ledger_not_designated``);
            ``ledger_store_missing``,
            ``anchor_authority_missing``; the witness's refusals.
    """
    ledger, authority = publication_ledger._held(request)
    if not _ID.fullmatch(successor_id) or successor_id == ledger.ledger_id:
        raise _refused("successor_id_invalid")
    limits = publication_ledger._limits(request, at)
    if not verified("publication_limits", limits) or limits.limits_sha256 is None:
        raise _refused(f"limits_unverified:{','.join(limits.reasons)}")
    designated = ledger_designation.succession_reasons(ledger, limits, successor_id)
    if designated:
        raise _refused(",".join(designated))
    successor = ledger._replace(ledger_id=successor_id)
    held = _Held(ledger, successor, authority, request.inputs.settings.repository)
    with publication_ledger.ledger_lock(ledger), publication_ledger.ledger_lock(successor):
        seal, sealed = _sealed(held, limits.limits_sha256, at)
        genesis, opened = _opened(held)
    status: Literal["succeeded", "already_succeeded"] = (
        "succeeded" if sealed or opened else "already_succeeded"
    )
    return SuccessionOutcome(status, seal, genesis)


# --- 1. the seal -----------------------------------------------------------------------------


def _sealed(held: _Held, digest: str, at: datetime) -> tuple[SealEntry, bool]:
    """The predecessor's seal for this succession: found, completed after a crash, or written."""
    found, _, status = publication_ledger.checked(held.predecessor, held.authority, held.repository)
    stored = publication_ledger.entries(held.predecessor)
    if status == "pending_anchor":
        return _completed(held, found, stored, _seal(held, digest, at)), True
    if status != "verified":
        raise _refused(f"anchor:budget_ledger:{status}")
    last = succession.parsed(stored[-1]) if stored else None
    if isinstance(last, SealEntry):
        return _same(held, last, digest), False
    _fresh(held)
    when = at if last is None else max(at, last.recorded_at)
    planned = succession.plan_seal(stored, _seal(held, digest, when))
    if planned.entry is None:
        raise _refused(f"ledger:{','.join(planned.reasons)}")
    _append(held, held.predecessor, planned.entry)
    return cast("SealEntry", planned.entry), True


def _seal(held: _Held, digest: str, at: datetime) -> SealOperation:
    return SealOperation(
        ledger_id=held.predecessor.ledger_id,
        day=at.date(),
        recorded_at=at,
        successor_ledger_id=held.successor.ledger_id,
        successor_limits_sha256=digest,
    )


def _same(held: _Held, seal: SealEntry, digest: str) -> SealEntry:
    """A seal already on record must name exactly this succession."""
    if seal.successor_ledger_id != held.successor.ledger_id:
        raise _refused("ledger_sealed_for_another_successor")
    if seal.successor_limits_sha256 != digest:
        raise _refused("ledger_sealed_for_other_limits")
    return seal


def _completed(
    held: _Held, found: AnchorQuery, stored: tuple[bytes, ...], operation: SealOperation
) -> SealEntry:
    """Anchor the pending seal only if it is exactly the one this succession plans.

    Its ``recorded_at`` is unauthenticated: it must not lie after now, nor
    before the chain's last entry (``plan_seal``), and the successor must still
    be unused, as it was before the seal was written. The seal is replanned at
    its own time and day, as it was written, so a retry after midnight UTC
    completes it rather than finding other bytes.
    """
    pending = succession.parsed(stored[-1])
    if not isinstance(pending, SealEntry) or pending.recorded_at > operation.recorded_at:
        raise _refused("predecessor_pending")
    _same(held, pending, operation.successor_limits_sha256)
    _fresh(held)
    original = {"recorded_at": pending.recorded_at, "day": pending.recorded_at.date()}
    planned = succession.plan_seal(stored[:-1], operation.model_copy(update=original))
    if planned.entry is None or entry_bytes(planned.entry) != stored[-1]:
        raise _refused("predecessor_pending")
    anchor_pending(found, held.authority)
    return pending


def _fresh(held: _Held) -> None:
    """The successor is unused: no anchor, no entry. A seal never names a ledger in use."""
    found = query(held.successor, held.repository)
    status = verify(found, held.authority).status
    if status != "unanchored" or found.local.digests or found.local.reasons:
        raise _refused(f"successor_not_fresh:{status}")


def _append(held: _Held, ledger: BudgetLedger, entry: AnyEntry) -> None:
    """Write ``entry`` as the ledger's next file, prove it is the next record, anchor it."""
    raw = entry_bytes(entry)
    publication_ledger.append_entry(ledger, raw)
    after = query(ledger, held.repository)
    if after.local.last != raw:
        raise _refused("record_not_appended")
    anchor_pending(after, held.authority)


# --- 2. and 3. the successor and its genesis --------------------------------------------------


def _opened(held: _Held) -> tuple[GenesisEntry, bool]:
    """The successor opened by the genesis the sealed predecessor names; ``True`` if written now."""
    expected = succession.genesis_of(publication_ledger.entries(held.predecessor))
    if isinstance(expected, tuple):
        raise _refused(f"predecessor:{','.join(expected)}")
    raw = entry_bytes(expected)
    found = query(held.successor, held.repository)
    status = verify(found, held.authority).status
    count = len(found.local.digests)
    if found.local.reasons:
        raise _refused(f"successor_{status}")
    if status == "unanchored" and count == 0:
        folder_of(held.successor).mkdir(mode=0o700, exist_ok=True)
        initialize(found, held.authority)
        status = "verified"
    opened = _genesis(held, (found, status), expected, raw)
    _proved(held)
    return expected, opened


def _genesis(
    held: _Held, state: tuple[AnchorQuery, str], expected: GenesisEntry, raw: bytes
) -> bool:
    """Append, complete or find the genesis; ``True`` when this call wrote or anchored it."""
    found, status = state
    first = publication_ledger.entries(held.successor)[:1]
    if status == "verified" and not first:
        _append(held, held.successor, expected)
        return True
    if first != (raw,):
        raise _refused("successor_genesis_mismatch" if first else f"successor_{status}")
    if status == "pending_anchor" and len(found.local.digests) == 1:
        anchor_pending(found, held.authority)
        return True
    if status == "verified":
        return False
    raise _refused(f"successor_{status}")


def _proved(held: _Held) -> None:
    """The successor now reads as every reader will read it: anchored, with its lineage proved."""
    status = publication_ledger.checked(held.successor, held.authority, held.repository)[2]
    if status != "verified":
        raise _refused(f"successor_{status}")
