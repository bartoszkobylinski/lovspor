"""M14 slice 2: a successor ledger's lineage, proved against the witness (#738).

A ledger whose first entry is a ``genesis`` is trusted only with its
lineage (:func:`lineage`):

1. its predecessor (the genesis names it; same root, same witness) must be
   ``verified`` against the witness, so a rolled-back, truncated, rewritten or
   substituted predecessor is refused (the witness holds its head);
2. that predecessor's own lineage must hold, back to a ledger without one;
3. the predecessor's chain must end in a seal naming exactly this ledger (a
   second successor is a fork) and the genesis must be byte for byte the one
   :func:`~lovspor.forarbeider.release_ledger_succession.genesis_of`
   recomputes from it. The genesis's summary is never taken on trust.

A successor is therefore read on its predecessor's witness: one configured on
another witness finds no anchored predecessor and is refused. The owner's
control history (STOP) is read on that same witness, so a succession never
leaves it behind.

:func:`awaiting_genesis` closes the one window a crash can leave between the
successor's empty anchor and its genesis: a sealed ledger that names a ledger
keeps anything but that genesis from being its first entry, whether the ledger
is still empty or already holds another entry, pending or anchored. Nothing
here writes.
"""

import re

from lovspor.forarbeider.control_plane_anchor import AnchorAuthority, verify
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.publication_ledger_store import BudgetLedger, entries, query
from lovspor.forarbeider.release_ledger_models import GenesisEntry, SealEntry
from lovspor.forarbeider.release_ledger_succession import lineage_reasons, parsed

_ID = re.compile(r"^[a-z0-9][a-z0-9-]{2,62}$")


def lineage(
    ledger: BudgetLedger,
    authority: AnchorAuthority,
    repository: str,
    seen: frozenset[str] = frozenset(),
) -> str | None:
    """Why the ledger's lineage does not hold; ``None`` for a ledger without one, or a proved one.

    ``authority`` is the ledger's own (``publication_ledger.ledger_authority``);
    the predecessor is verified on it. A ledger whose first entry is not a
    genesis, or that has none, has no lineage only while no seal names it
    (:func:`awaiting_genesis`): a seal makes the genesis mandatory, so an
    empty successor and one whose first entry, pending or anchored, is
    anything else are both refused.
    """
    try:
        held = entries(ledger)
    except (ForarbeiderRefusedError, OSError):
        return "ledger_lineage_unreadable"
    genesis = parsed(held[0]) if held else None
    if not isinstance(genesis, GenesisEntry):
        return awaiting_genesis(ledger)
    if ledger.ledger_id in seen:
        return "ledger_lineage_cycle"
    predecessor = BudgetLedger(ledger.root, genesis.predecessor_ledger_id, ledger.witness)
    status = verify(query(predecessor, repository), authority).status
    if status != "verified":
        return f"ledger_lineage_predecessor:{status}"
    deeper = lineage(predecessor, authority, repository, seen | {ledger.ledger_id})
    if deeper is not None:
        return deeper
    reasons = lineage_reasons(entries(predecessor), held[0], ledger.ledger_id)
    return reasons[0] if reasons else None


def awaiting_genesis(ledger: BudgetLedger) -> str | None:
    """``succession_incomplete:<predecessor>`` when a sealed ledger of the root names this one.

    Read from local storage, unanchored seals included: a seal anywhere that
    names the ledger is reason enough to keep any first entry but its genesis
    out (fail closed).
    """
    if not ledger.root.is_dir():
        return None
    for folder in sorted(ledger.root.iterdir()):
        name = folder.name
        if name == ledger.ledger_id or not _ID.fullmatch(name) or folder.is_symlink():
            continue
        if _seals_for(BudgetLedger(ledger.root, name, ledger.witness), ledger.ledger_id):
            return f"succession_incomplete:{name}"
    return None


def _seals_for(candidate: BudgetLedger, successor_id: str) -> bool:
    if not candidate.root.joinpath(candidate.ledger_id).is_dir():
        return False
    try:
        held = entries(candidate)
    except (ForarbeiderRefusedError, OSError):
        return False
    last = parsed(held[-1]) if held else None
    return isinstance(last, SealEntry) and last.successor_ledger_id == successor_id


def predecessor_entries(
    ledger: BudgetLedger,
    authority: AnchorAuthority,
    repository: str,
    seen: frozenset[str] = frozenset(),
) -> tuple[bytes, ...]:
    """Every entry of the ledger's predecessors, oldest ledger first; empty for a ledger without.

    Each predecessor is read only once the witness verifies it (``authority``
    is the ledger's own). The genesis itself is proved by :func:`lineage`, which
    every reader of the ledger already requires; this reads the history the
    genesis does not carry (FC9 slice 2: the remediation authorizations spent).

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible`` with
            ``ledger_lineage_predecessor:<status>`` or ``ledger_lineage_cycle``.
    """
    held = entries(ledger)
    genesis = parsed(held[0]) if held else None
    if not isinstance(genesis, GenesisEntry):
        return ()
    if ledger.ledger_id in seen:
        raise ForarbeiderRefusedError(RefusalReason.RELEASE_NOT_ELIGIBLE, "ledger_lineage_cycle")
    predecessor = BudgetLedger(ledger.root, genesis.predecessor_ledger_id, ledger.witness)
    status = verify(query(predecessor, repository), authority).status
    if status != "verified":
        raise ForarbeiderRefusedError(
            RefusalReason.RELEASE_NOT_ELIGIBLE, f"ledger_lineage_predecessor:{status}"
        )
    earlier = predecessor_entries(predecessor, authority, repository, seen | {ledger.ledger_id})
    return earlier + entries(predecessor)
