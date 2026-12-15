"""AR1b: deterministic budget accounting over the ledger chain (#738; §9.9 AR1, AR5).

Two pure functions over the exact bytes of the ledger entries:

- :func:`verify_ledger` replays the chain and reports one day's settled and
  reserved usage and the state of one release, or every reason the chain is
  invalid: a malformed or non-canonical entry, a gap, a broken link, another
  ledger's entry, time running backwards, a duplicated reservation or
  settlement, a settlement without or above its reservation, a reservation
  after a settlement or cancellation, a reconciliation that disagrees, or a
  reservation over the signed limits;
- :func:`plan_entry` answers what to record for one operation: the next entry
  to append, ``already_applied`` for an exact retry (nothing is appended, so a
  retry is never counted twice), or a refusal with reasons (a conflicting or
  over-budget operation, an invalid chain, unverified limits).

A release is accounted once: it is reserved under one batch, then settled,
cancelled or (schema v2, M14) consumed on the owner's instruction, and never
reserved again. A ``consume`` closes only an open reservation, at exactly its
amounts; its usage is reported as ``consumed``, apart from settled usage, and
counts against the day's caps like it. A retry under a new batch id, a second
settlement or a reservation after the release was spent is refused, so no
retry can reopen a budget.

**Succession (M14 slice 2).** A ``seal`` ends a chain: nothing follows it, a
sealed chain is never ``verified`` evidence and plans nothing
(``ledger_sealed``). Its limits digest must be the chain's own, and it is not
judged against the limits verified now. A ``genesis`` opens a successor chain:
its carried reservations, closed releases, per-day usage and unresolved
withheld releases become the replayed books before the first entry of its own,
so every cap still counts what the predecessor spent. Whether the genesis is
the one its predecessor names is the lineage's to prove
(:mod:`~lovspor.forarbeider.release_ledger_succession`).

**Remediation (FC9 withdrawal slice 2).** A ``remediation`` accounts one
withdrawal published on the owner's single-use authorization. Its usage is kept
apart (``remediated``), never in the settled, consumed or reserved usage, so
the ordinary caps ignore it and it is never refused by them. It opens and
closes no release and never touches the withheld halt. Each authorization is
accounted once: a second entry naming it makes the chain invalid
(``ledger_duplicate_remediation``); planning answers ``already_applied`` for an
exact retry and refuses another transaction under a spent authorization
(``remediation_authorization_spent``).

Nothing here writes. **A local hash chain proves neither append-only storage
nor concurrency safety**: whoever holds the file can truncate or rewrite it,
and two writers can fork it. The evidence is therefore ``unanchored`` and the
``constraints`` gate never passes it; AR5 must add the persistence and the
external anchor listed in :data:`LEDGER_REQUIREMENTS`.
"""

from dataclasses import dataclass, field
from datetime import date, datetime
from hashlib import sha256
from typing import Literal, NamedTuple

from pydantic import ValidationError

from lovspor.forarbeider.corpus_models import _loaded
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.release_contract_models import (
    BudgetUsage,
    LedgerEvidence,
    LimitsEvidence,
    ReleaseState,
    verified,
)
from lovspor.forarbeider.release_ledger_models import (
    AnyEntry,
    AnyOperation,
    ConsumeEntry,
    ConsumeOperation,
    GenesisEntry,
    LedgerEntry,
    LedgerOperation,
    LedgerPlan,
    RemediationEntry,
    RemediationOperation,
    SealEntry,
    entry_from_data,
)
from lovspor.forarbeider.release_limits_models import ReleaseConstraints
from lovspor.forarbeider.release_provenance import issue_provenance
from lovspor.forarbeider.version_models import canonical_text

_ZERO = BudgetUsage(documents=0, files=0, bytes=0, commits=0)
_RESOURCES = ("documents", "files", "bytes", "commits")
#: An ordinary accounting operation: one that reserves or closes a release.
_Accounted = LedgerOperation | ConsumeOperation
_DUPLICATE = {
    "reserve": "ledger_duplicate_reservation",
    "commit": "ledger_duplicate_settlement",
    "cancel": "ledger_duplicate_cancellation",
    "consume": "ledger_duplicate_consumption",
}


class LedgerRequest(NamedTuple):
    entries: tuple[bytes, ...]
    limits: LimitsEvidence
    day: date
    release_id: str


class _Judgement(NamedTuple):
    outcome: Literal["new", "repeat", "refused"]
    reasons: tuple[str, ...] = ()


@dataclass
class _Slot:
    batch_id: str
    day: date
    amounts: BudgetUsage
    state: ReleaseState
    settled: BudgetUsage | None = None
    #: M14: the commit, receipt and instruction digests of the owner exception that closed it.
    consumption: tuple[str, str, str] | None = None


@dataclass
class _Books:
    """The replayed state of a chain: slots per release, settled usage per day."""

    limits: LimitsEvidence
    slots: dict[str, _Slot] = field(default_factory=dict)
    settled: dict[date, BudgetUsage] = field(default_factory=dict)
    consumed: dict[date, BudgetUsage] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)
    head: str | None = None
    count: int = 0
    ledger_id: str | None = None
    last_time: datetime | None = None
    #: M14 slice 2: the chain's own limits (its first entry's), its seal, the original
    #: reservation entries (carried ones included) and the unresolved withheld releases.
    chain_limits: str | None = None
    sealed: SealEntry | None = None
    originals: dict[str, LedgerEntry] = field(default_factory=dict)
    halted: set[str] = field(default_factory=set)
    #: FC9 slice 2: remediation usage per day, and each spent authorization's remediation.
    remediated: dict[date, BudgetUsage] = field(default_factory=dict)
    remedies: dict[str, tuple[str, str, BudgetUsage]] = field(default_factory=dict)


def entry_bytes(entry: AnyEntry) -> bytes:
    """An entry's exact canonical bytes, the ones its successor's digest covers."""
    return canonical_text(entry).encode()


def verify_ledger(request: LedgerRequest) -> LedgerEvidence:
    """One day's accounting from the chain; missing when empty, invalid on any defect."""
    if not request.entries:
        return LedgerEvidence(status="missing", source=None, reasons=("budget_ledger_empty",))
    books = _current(request.entries, request.limits)
    if books.reasons:
        return LedgerEvidence(status="invalid", source=None, reasons=_sorted(books.reasons))
    slot = books.slots.get(request.release_id)
    fields: dict[str, object] = {
        "status": "verified",
        "source": "runner_budget_ledger",
        "reasons": (),
        "day": request.day,
        "limits_sha256": request.limits.limits_sha256,
        "release_state": "none" if slot is None else slot.state,
        "release_reserved": slot.amounts if slot and slot.state == "reserved" else None,
        "entries": books.count,
        "head_sha256": books.head,
    }
    evidence = LedgerEvidence.model_validate(fields | _usage(books, request.day))
    return issue_provenance(evidence, "budget_ledger")


def _current(entries: tuple[bytes, ...], limits: LimitsEvidence) -> _Books:
    """The chain replayed as current evidence: a sealed chain never is (M14 slice 2)."""
    books = _replay(entries, limits)
    if books.sealed is not None:
        books.reasons.append("ledger_sealed")
    return books


def _usage(books: _Books, day: date) -> dict[str, BudgetUsage]:
    """The day's settled, consumed (M14, an owner exception) and reserved usage, kept apart."""
    return {
        "committed": books.settled.get(day, _ZERO),
        "consumed": books.consumed.get(day, _ZERO),
        "reserved": _reserved(books, day),
    }


def plan_entry(
    entries: tuple[bytes, ...], operation: AnyOperation, limits: LimitsEvidence
) -> LedgerPlan:
    """What to record for ``operation``: an entry, nothing (a retry) or a refusal; no write."""
    books = _replay(entries, limits)
    reasons = _refusals(books, operation, limits)
    limits_sha256 = limits.limits_sha256 or ""
    judged = _judge(books, operation) if not reasons else _Judgement("refused", ())
    if judged.outcome == "repeat":
        return LedgerPlan(outcome="already_applied", reasons=(), entry=None)
    reasons += judged.reasons
    if reasons:
        return LedgerPlan(outcome="refused", reasons=_sorted(reasons), entry=None)
    linked: dict[str, object] = {
        "sequence": books.count + 1,
        "previous_sha256": books.head,
        "limits_sha256": limits_sha256,
    }
    entry = _entry_model(operation).model_validate(operation.model_dump() | linked)
    return LedgerPlan(outcome="append", reasons=(), entry=entry)


def _entry_model(
    operation: AnyOperation,
) -> type[LedgerEntry | ConsumeEntry | RemediationEntry]:
    if isinstance(operation, RemediationOperation):
        return RemediationEntry
    return ConsumeEntry if isinstance(operation, ConsumeOperation) else LedgerEntry


def _refusals(books: _Books, operation: AnyOperation, limits: LimitsEvidence) -> list[str]:
    reasons = list(books.reasons) or _order(books, operation)
    if books.sealed is not None:
        reasons.append("ledger_sealed")
    if not verified("publication_limits", limits) or not limits.limits_sha256:
        reasons.append("limits_unverified")
    return reasons


def _sorted(reasons: list[str]) -> tuple[str, ...]:
    return tuple(sorted(set(reasons)))


# --- replay ------------------------------------------------------------------------------


def _replay(entries: tuple[bytes, ...], limits: LimitsEvidence) -> _Books:
    books = _Books(limits)
    for raw in entries:
        entry = _parsed(raw)
        if entry is None:
            books.reasons[:] = ["ledger_entry_malformed"]
            return books
        _take(books, entry, raw)
    return books


def _parsed(raw: bytes) -> AnyEntry | None:
    try:
        entry = entry_from_data(_loaded(raw))
    except (ValidationError, ForarbeiderRefusedError):
        return None
    return entry if entry_bytes(entry) == raw else None


def _take(books: _Books, entry: AnyEntry, raw: bytes) -> None:
    books.reasons += _linkage(books, entry)
    books.reasons += _order(books, entry)
    books.reasons += _limits_reasons(books, entry)
    if isinstance(entry, SealEntry | GenesisEntry):
        _succession(books, entry)
    elif isinstance(entry, RemediationEntry):
        _remediated(books, entry)
    else:
        _judged(books, entry)
    books.ledger_id = books.ledger_id or entry.ledger_id
    books.chain_limits = books.chain_limits or entry.limits_sha256
    books.last_time, books.head, books.count = (
        entry.recorded_at,
        sha256(raw).hexdigest(),
        books.count + 1,
    )


def _linkage(books: _Books, entry: AnyEntry) -> list[str]:
    reasons = []
    if entry.sequence != books.count + 1:
        reasons.append("ledger_sequence_gap")
    if entry.previous_sha256 != books.head:
        reasons.append("ledger_chain_broken")
    if books.sealed is not None:
        reasons.append("ledger_entry_after_seal")
    return reasons


def _judged(books: _Books, entry: LedgerEntry | ConsumeEntry) -> None:
    judged = _judge(books, entry)
    if judged.outcome == "repeat":
        books.reasons.append(_DUPLICATE.get(entry.operation, "ledger_duplicate_entry"))
    books.reasons += judged.reasons
    if judged.outcome == "new":
        _record(books, entry)


def _remediated(books: _Books, entry: RemediationEntry) -> None:
    """Account one remediation apart from every ordinary budget; its authorization once."""
    if entry.authorization_sha256 in books.remedies:
        books.reasons.append("ledger_duplicate_remediation")
        return
    books.remedies[entry.authorization_sha256] = _remedy(entry)
    books.remediated[entry.day] = _plus(books.remediated.get(entry.day, _ZERO), entry.amounts)


def _remedy(operation: RemediationOperation) -> tuple[str, str, BudgetUsage]:
    return (operation.transaction_id, operation.instruction_sha256, operation.amounts)


def _succession(books: _Books, entry: SealEntry | GenesisEntry) -> None:
    """A seal ends the chain; a genesis, only ever first, opens it with the carried books."""
    if isinstance(entry, SealEntry):
        books.sealed = entry
        return
    if books.count:
        books.reasons.append("ledger_genesis_not_first")
    for reserved in entry.reservations:
        release = reserved.release_id or ""
        books.slots[release] = _Slot(
            reserved.batch_id or "", reserved.day, reserved.amounts, "reserved"
        )
        books.originals[release] = reserved
    for closed in entry.closed:
        books.slots[closed.release_id] = _Slot("", entry.day, _ZERO, closed.state)
    for day in entry.usage:
        books.settled[day.day], books.consumed[day.day] = day.committed, day.consumed
    books.halted = set(entry.withheld_unresolved)


def _order(books: _Books, operation: AnyOperation | AnyEntry) -> list[str]:
    reasons = []
    if books.ledger_id is not None and operation.ledger_id != books.ledger_id:
        reasons.append("ledger_id_mismatch")
    if books.last_time is not None and operation.recorded_at < books.last_time:
        reasons.append("ledger_time_reordered")
    return reasons


def _limits_reasons(books: _Books, entry: AnyEntry) -> list[str]:
    """Every entry binds the limits verified now; a seal, judged without them, the chain's own."""
    known = books.limits.limits_sha256
    current = verified("publication_limits", books.limits) and not isinstance(entry, SealEntry)
    if current and entry.limits_sha256 != known:
        return ["ledger_limits_mismatch"]
    if books.chain_limits not in (None, entry.limits_sha256):
        return ["ledger_limits_inconsistent"]
    return []


def _record(books: _Books, entry: _Accounted) -> None:
    if entry.operation == "reconcile" or entry.release_id is None or entry.batch_id is None:
        return
    if entry.operation == "reserve":
        books.slots[entry.release_id] = _Slot(entry.batch_id, entry.day, entry.amounts, "reserved")
        if isinstance(entry, LedgerEntry):
            books.originals[entry.release_id] = entry
        return
    slot = books.slots[entry.release_id]
    if isinstance(entry, ConsumeOperation):
        books.consumed[slot.day] = _plus(books.consumed.get(slot.day, _ZERO), entry.amounts)
        slot.state, slot.consumption = "consumed", _consumption(entry)
        books.halted.add(entry.release_id)
    elif entry.operation == "commit":
        books.settled[slot.day] = _plus(books.settled.get(slot.day, _ZERO), entry.amounts)
        slot.state, slot.settled = "settled", entry.amounts
    else:
        slot.state = "cancelled"


# --- judging one operation ---------------------------------------------------------------


def _judge(books: _Books, operation: AnyOperation) -> _Judgement:
    if isinstance(operation, RemediationOperation):
        return _remediate(books, operation)
    if isinstance(operation, ConsumeOperation):
        return _consume(books.slots.get(operation.release_id), operation)
    if operation.operation == "reconcile":
        settled = books.settled.get(operation.day, _ZERO)
        mismatch = ("ledger_reconciliation_mismatch",) if operation.amounts != settled else ()
        return _Judgement("refused" if mismatch else "new", mismatch)
    slot = books.slots.get(operation.release_id or "")
    if operation.operation == "reserve":
        return _reserve(books, slot, operation)
    if operation.operation == "commit":
        return _settle(slot, operation)
    return _cancel(slot, operation)


def _remediate(books: _Books, operation: RemediationOperation) -> _Judgement:
    """A remediation spends its authorization once; only an exact retry finds it again."""
    spent = books.remedies.get(operation.authorization_sha256)
    if spent is None:
        return _Judgement("new")
    if spent == _remedy(operation):
        return _Judgement("repeat")
    return _Judgement("refused", ("remediation_authorization_spent",))


def _same(slot: _Slot, operation: _Accounted) -> bool:
    return (slot.batch_id, slot.day, slot.amounts) == (
        operation.batch_id,
        operation.day,
        operation.amounts,
    )


def _reserve(books: _Books, slot: _Slot | None, operation: _Accounted) -> _Judgement:
    if slot is not None:
        spent = {
            "settled": "ledger_reservation_after_commit",
            "cancelled": "ledger_reservation_after_cancel",
            "consumed": "ledger_reservation_after_consumption",
        }
        if slot.state in spent:
            return _Judgement("refused", (spent[slot.state],))
        if _same(slot, operation):
            return _Judgement("repeat")
        return _Judgement("refused", ("ledger_conflicting_reservation",))
    over = _over_budget(books, operation)
    return _Judgement("refused", over) if over else _Judgement("new")


def _settle(slot: _Slot | None, operation: _Accounted) -> _Judgement:
    if slot is None or slot.state == "cancelled":
        return _Judgement("refused", ("ledger_commit_without_reservation",))
    if slot.state == "consumed":
        return _Judgement("refused", ("ledger_settlement_after_consumption",))
    if slot.state == "settled" and _same_settlement(slot, operation):
        return _Judgement("repeat")
    checks = (
        (slot.batch_id != operation.batch_id, "ledger_conflicting_reservation"),
        (slot.day != operation.day, "ledger_day_mismatch"),
        (slot.state == "settled", "ledger_duplicate_settlement"),
        (not _within(operation.amounts, slot.amounts), "ledger_settlement_exceeds_reservation"),
    )
    reasons = tuple(code for failed, code in checks if failed)
    return _Judgement("refused", reasons) if reasons else _Judgement("new")


def _same_settlement(slot: _Slot, operation: _Accounted) -> bool:
    return (slot.batch_id, slot.day, slot.settled) == (
        operation.batch_id,
        operation.day,
        operation.amounts,
    )


def _consumption(operation: ConsumeOperation) -> tuple[str, str, str]:
    return (operation.commit, operation.receipt_sha256, operation.instruction_sha256)


def _consume(slot: _Slot | None, operation: ConsumeOperation) -> _Judgement:
    """An owner exception closes one open reservation, exactly, once."""
    closed = {
        "cancelled": "ledger_consume_without_reservation",
        "settled": "ledger_consume_after_settlement",
    }
    if slot is None or slot.state in closed:
        return _Judgement("refused", (closed[slot.state] if slot else closed["cancelled"],))
    if slot.state == "consumed":
        repeat = _same(slot, operation) and slot.consumption == _consumption(operation)
        return (
            _Judgement("repeat")
            if repeat
            else _Judgement("refused", ("ledger_duplicate_consumption",))
        )
    checks = (
        (slot.batch_id != operation.batch_id, "ledger_conflicting_reservation"),
        (slot.day != operation.day, "ledger_day_mismatch"),
        (slot.amounts != operation.amounts, "ledger_consumption_not_the_reservation"),
    )
    reasons = tuple(code for failed, code in checks if failed)
    return _Judgement("refused", reasons) if reasons else _Judgement("new")


def _cancel(slot: _Slot | None, operation: _Accounted) -> _Judgement:
    if slot is not None and slot.state == "cancelled" and _same(slot, operation):
        return _Judgement("repeat")
    if slot is None or slot.state != "reserved":
        return _Judgement("refused", ("ledger_cancel_without_reservation",))
    if not _same(slot, operation):
        return _Judgement("refused", ("ledger_conflicting_reservation",))
    return _Judgement("new")


# --- budgets -----------------------------------------------------------------------------


def _plus(left: BudgetUsage, right: BudgetUsage) -> BudgetUsage:
    return BudgetUsage(**{name: getattr(left, name) + getattr(right, name) for name in _RESOURCES})


def _within(amounts: BudgetUsage, cap: BudgetUsage) -> bool:
    return all(getattr(amounts, name) <= getattr(cap, name) for name in _RESOURCES)


def _reserved(books: _Books, day: date) -> BudgetUsage:
    total = _ZERO
    for slot in books.slots.values():
        if slot.state == "reserved" and slot.day == day:
            total = _plus(total, slot.amounts)
    return total


def _over_budget(books: _Books, operation: _Accounted) -> tuple[str, ...]:
    constraints = books.limits.constraints
    if constraints is None or not verified("publication_limits", books.limits):
        return ()
    day = operation.day
    spent = _plus(books.settled.get(day, _ZERO), books.consumed.get(day, _ZERO))
    planned = _plus(_plus(spent, _reserved(books, day)), operation.amounts)
    return _budget_codes(planned, constraints) + _batch_codes(operation.amounts, constraints)


def _budget_codes(planned: BudgetUsage, limits: ReleaseConstraints) -> tuple[str, ...]:
    return tuple(
        f"budget_{name}_exceeded"
        for name in _RESOURCES
        if getattr(planned, name) > getattr(limits, f"max_{name}_per_day")
    )


def _batch_codes(amounts: BudgetUsage, limits: ReleaseConstraints) -> tuple[str, ...]:
    return tuple(
        f"batch_{name}_exceeded"
        for name in ("documents", "files", "bytes")
        if getattr(amounts, name) > getattr(limits, f"max_{name}_per_batch")
    )
