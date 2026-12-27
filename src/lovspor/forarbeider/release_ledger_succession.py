"""M14 slice 2: ledger succession under new signed limits, as pure functions (#738).

Every entry of one ledger binds the same limits (AR1b), so new owner-signed
limits continue only in a new ledger. Succession never rewrites an entry and
never gives budget back:

- :func:`plan_seal` plans the predecessor's terminal ``seal``. It replays the
  chain as history (each entry was judged against the limits of its day and
  anchored then), so it needs no limits verified now; the seal binds the
  chain's own limits digest and names the one successor and the successor
  limits' digest, which must differ;
- :func:`genesis_of` is the only genesis a sealed chain admits: its books
  carried over exactly. Open reservations are carried as their original
  entries (so their digests, which owner instructions sign, stay the same),
  with every day's committed and consumed usage, every closed release and
  every withheld release still unresolved. Its time and day are the seal's, so
  a retry recomputes the very same bytes;
- :func:`lineage_reasons` proves a successor's first entry is exactly that
  genesis. The caller supplies the predecessor's entries verified against its
  witness (:mod:`~lovspor.forarbeider.publication_lineage`); no summary is
  trusted, it is recomputed;
- the helpers below read a chain whose first entry may be a genesis: its
  reservations (carried ones included), its closed releases and its
  unresolved withheld releases, which keep the successor halted exactly as
  they kept the predecessor (``ledger_withheld_unresolved``).

**Remediation (FC9 withdrawal slice 2).** A predecessor holding
``remediation`` entries seals like any other: they are history and spend no
ordinary budget. The genesis carries nothing for them, neither their usage nor
the authorizations they spent, so the successor's books are exactly what they
would be without them. Single use is read across the lineage instead: step 5
and the ledger write read the verified predecessors' own chains
(:func:`~lovspor.forarbeider.publication_lineage.predecessor_entries`), so an
authorization spent before a succession, published or not, stays spent. A
replay of a published withdrawal is also stopped before the ledger: the
register holds its tombstone, so its preparation answers ``already_withdrawn``.

Nothing here writes.
"""

from datetime import date

from pydantic import ValidationError

from lovspor.forarbeider.release_contract_models import BudgetUsage, LimitsEvidence
from lovspor.forarbeider.release_ledger import _Books, _replay, _sorted, entry_bytes
from lovspor.forarbeider.release_ledger_models import (
    AnyEntry,
    ClosedRelease,
    ConsumeEntry,
    DayUsage,
    GenesisEntry,
    LedgerEntry,
    LedgerPlan,
    SealEntry,
    SealOperation,
    entry_from_json,
)

_ZERO = BudgetUsage(documents=0, files=0, bytes=0, commits=0)
#: History is replayed without the limits verified now: each entry was judged when written.
_HISTORY = LimitsEvidence(
    status="missing", source=None, constraints=None, reasons=("replayed_as_history",)
)
_CLOSING = ("commit", "cancel", "consume")


def history(entries: tuple[bytes, ...]) -> _Books:
    """The chain's books replayed as history: links, order, accounting, one limits digest."""
    return _replay(entries, _HISTORY)


def plan_seal(entries: tuple[bytes, ...], operation: SealOperation) -> LedgerPlan:
    """The predecessor's terminal entry, or why it cannot be sealed now; no write."""
    books = history(entries)
    reasons = _seal_reasons(books, operation)
    if reasons:
        return LedgerPlan(outcome="refused", reasons=_sorted(reasons), entry=None)
    linked = {
        "sequence": books.count + 1,
        "previous_sha256": books.head,
        "limits_sha256": books.chain_limits,
    }
    entry = SealEntry.model_validate(operation.model_dump() | linked)
    return LedgerPlan(outcome="append", reasons=(), entry=entry)


def _seal_reasons(books: _Books, operation: SealOperation) -> list[str]:
    checks = (
        (books.chain_limits is None, "ledger_empty"),
        (books.sealed is not None, "ledger_sealed"),
        (books.ledger_id not in (None, operation.ledger_id), "ledger_id_mismatch"),
        (
            books.last_time is not None and operation.recorded_at < books.last_time,
            "ledger_time_reordered",
        ),
        (operation.successor_limits_sha256 == books.chain_limits, "succession_limits_unchanged"),
    )
    return list(books.reasons) + [code for failed, code in checks if failed]


def genesis_of(entries: tuple[bytes, ...]) -> GenesisEntry | tuple[str, ...]:
    """The one genesis the sealed chain ``entries`` names, or why it names none."""
    books = history(entries)
    seal = books.sealed
    if books.reasons:
        return _sorted(books.reasons)
    if seal is None or books.head is None:
        return ("ledger_not_sealed",)
    return GenesisEntry(
        ledger_id=seal.successor_ledger_id,
        day=seal.day,
        recorded_at=seal.recorded_at,
        limits_sha256=seal.successor_limits_sha256,
        predecessor_ledger_id=seal.ledger_id,
        predecessor_head_sha256=books.head,
        predecessor_limits_sha256=seal.limits_sha256,
        reservations=_open(books),
        usage=_usage(books),
        closed=_closed(books),
        withheld_unresolved=tuple(sorted(books.halted)),
    )


def _open(books: _Books) -> tuple[LedgerEntry, ...]:
    held = sorted(release for release, slot in books.slots.items() if slot.state == "reserved")
    return tuple(books.originals[release] for release in held)


def _closed(books: _Books) -> tuple[ClosedRelease, ...]:
    return tuple(
        ClosedRelease(release_id=release, state=slot.state)  # type: ignore[arg-type]
        for release, slot in sorted(books.slots.items())
        if slot.state != "reserved"
    )


def _usage(books: _Books) -> tuple[DayUsage, ...]:
    days: list[date] = sorted(set(books.settled) | set(books.consumed))
    return tuple(
        DayUsage(
            day=day,
            committed=books.settled.get(day, _ZERO),
            consumed=books.consumed.get(day, _ZERO),
        )
        for day in days
    )


def lineage_reasons(
    predecessor: tuple[bytes, ...], first: bytes, ledger_id: str
) -> tuple[str, ...]:
    """Why ``first`` is not the genesis that the verified ``predecessor`` names for ``ledger_id``.

    Both directions of the binding are checked: the seal names this ledger and
    these limits (a second successor is a fork), and the genesis names the
    seal's digest, the predecessor and its limits and carries exactly its books.
    """
    expected = genesis_of(predecessor)
    if isinstance(expected, tuple):
        return tuple(f"ledger_lineage_predecessor:{reason}" for reason in expected)
    if expected.ledger_id != ledger_id:
        return ("ledger_lineage_fork",)
    if entry_bytes(expected) != first:
        return ("ledger_lineage_genesis_mismatch",)
    return ()


# --- reading a chain that may open with a genesis ------------------------------------------------


def parsed(raw: bytes) -> AnyEntry | None:
    try:
        return entry_from_json(raw)
    except (ValidationError, ValueError):
        return None


def genesis_in(found: list[AnyEntry]) -> GenesisEntry | None:
    """The chain's genesis: its first entry, when it is one."""
    return found[0] if found and isinstance(found[0], GenesisEntry) else None


def reservations(found: list[AnyEntry]) -> list[LedgerEntry]:
    """Every reservation of the chain: its own ``reserve`` entries and those its genesis carries."""
    genesis = genesis_in(found)
    carried = list(genesis.reservations) if genesis is not None else []
    own = [e for e in found if isinstance(e, LedgerEntry) and e.operation == "reserve"]
    return carried + own


def reservation_entry(found: list[AnyEntry], release_id: str) -> LedgerEntry | None:
    """The release's single reservation, as originally recorded; ``None`` without exactly one."""
    held = [entry for entry in reservations(found) if entry.release_id == release_id]
    return held[0] if len(held) == 1 else None


def closed_releases(found: list[AnyEntry]) -> set[str]:
    """Releases the chain closed: settled, cancelled or consumed, its genesis's included."""
    genesis = genesis_in(found)
    carried = {item.release_id for item in genesis.closed} if genesis is not None else set()
    return carried | {
        e.release_id
        for e in found
        if isinstance(e, LedgerEntry | ConsumeEntry) and e.operation in _CLOSING and e.release_id
    }


def withheld_releases(found: list[AnyEntry]) -> tuple[str, ...]:
    """Withheld releases still unresolved: consumed here or carried by the genesis (M14)."""
    genesis = genesis_in(found)
    carried = set(genesis.withheld_unresolved) if genesis is not None else set()
    consumed = {e.release_id for e in found if isinstance(e, ConsumeEntry)}
    return tuple(sorted(carried | consumed))
