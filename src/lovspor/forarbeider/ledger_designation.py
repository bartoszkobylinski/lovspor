"""M9-4: the designated budget-ledger lineage and its limits (M9 design §8).

The owner's ``anchors`` log bootstrap (v4) designates the root budget ledger
and the digest of its exact limits record
(:class:`~lovspor.forarbeider.witness_checkpoint_models.LedgerDesignation`); a
:class:`~lovspor.forarbeider.publication_ledger_store.BudgetLedger` that
carries it is judged by these rules on top of M14, which proves every hop:

* the active ledger is reached from the root by genesis, or it is
  ``ledger_not_designated`` (a runner-chosen fresh ledger cannot spend);
* the root's first entry binds the designated limits
  (``ledger_root_limits_not_designated``); an empty root is valid, and its
  first entry must bind them. A replacement log's root must open with a
  genesis from the ledger it replaces, so usage and halts carry over
  (``ledger_replacement_not_inherited``);
* limits presented to the ledger are the active chain's, at the sequence its
  depth implies (``limits_not_current``); a record at the root's sequence that is not the
  designated one is ``root_limits_not_designated``, however valid its signature;
* a succession takes the next sequence and names the successor
  (``succession_limits_not_next``, ``succession_ledger_not_designated``). Each
  succession changes the limits by one sequence, so the active ledger's
  sequence is the root's plus its depth in the lineage.

Budget-ledger scopes in the pinned log that are not on the designated lineage
are reported by :func:`unrelated`, for an alert; they never fail a check.
A ledger without a designation is judged as before (M14 only); production
selects the designation through the trusted registry (M9-5).
"""

import re
from collections.abc import Iterable
from typing import NamedTuple

from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.publication_ledger_store import BudgetLedger, entries
from lovspor.forarbeider.release_contract_models import LimitsEvidence
from lovspor.forarbeider.release_ledger import plan_entry
from lovspor.forarbeider.release_ledger_models import (
    AnyEntry,
    AnyOperation,
    GenesisEntry,
    LedgerPlan,
)
from lovspor.forarbeider.release_ledger_succession import parsed
from lovspor.forarbeider.witness_checkpoint_models import LedgerDesignation

#: More hops than any real succession history: a crafted store cannot make a read unbounded.
MAX_LINEAGE = 1000
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{2,62}$")


class Designated(NamedTuple):
    """The active ledger on the designated lineage: the lineage, its limits and their sequence."""

    lineage: tuple[str, ...]
    chain_limits: str
    sequence: int


def _first(ledger: BudgetLedger) -> AnyEntry | None:
    held = entries(ledger)
    return parsed(held[0]) if held else None


def _lineage(ledger: BudgetLedger, root: str) -> tuple[str, ...] | None:
    """Ledger ids from the active one back to ``root``; ``None`` when ``root`` is not reached."""
    found = [ledger.ledger_id]
    while found[-1] != root and len(found) < MAX_LINEAGE:
        first = _first(ledger._replace(ledger_id=found[-1]))
        if not isinstance(first, GenesisEntry) or first.predecessor_ledger_id in found:
            return None
        if not _ID.fullmatch(first.predecessor_ledger_id):
            return None
        found.append(first.predecessor_ledger_id)
    return tuple(found) if found[-1] == root else None


def _root_reason(ledger: BudgetLedger, designation: LedgerDesignation) -> str | None:
    first = _first(ledger._replace(ledger_id=designation.root_ledger_id))
    replaces = designation.replaces_ledger_id
    if replaces is None and isinstance(first, GenesisEntry):
        return "ledger_not_designated"
    if replaces is not None:
        inherited = isinstance(first, GenesisEntry) and first.predecessor_ledger_id == replaces
        if not inherited:
            return "ledger_replacement_not_inherited"
    if first is not None and first.limits_sha256 != designation.root_limits_sha256:
        return "ledger_root_limits_not_designated"
    return None


def designated(ledger: BudgetLedger) -> Designated | str:
    """The ledger's place on its designated lineage, or why it has none.

    Raises:
        ValueError: the ledger carries no designation.
        ForarbeiderRefusedError, OSError: a ledger of the lineage cannot be read.
    """
    designation = ledger.designation
    if designation is None:
        raise ValueError("no designation")
    lineage = _lineage(ledger, designation.root_ledger_id)
    if lineage is None:
        return "ledger_not_designated"
    reason = _root_reason(ledger, designation)
    if reason is not None:
        return reason
    first = _first(ledger)
    chain = designation.root_limits_sha256 if first is None else first.limits_sha256
    return Designated(lineage, chain, designation.root_limits_sequence + len(lineage) - 1)


def status(ledger: BudgetLedger) -> str | None:
    """Why a designated ledger is off its lineage; ``None`` when on it or undesignated."""
    if ledger.designation is None:
        return None
    found = _read(ledger)
    return found if isinstance(found, str) else None


def _read(ledger: BudgetLedger) -> Designated | str:
    try:
        return designated(ledger)
    except (ForarbeiderRefusedError, OSError, ValueError):
        return "ledger_lineage_unreadable"


def limits_reasons(ledger: BudgetLedger, limits: LimitsEvidence) -> tuple[str, ...]:
    """Why presented limits are not the designated lineage's current ones; empty when they are."""
    designation = ledger.designation
    if designation is None:
        return ()
    is_root = limits.limits_sha256 == designation.root_limits_sha256
    at_root = limits.sequence == designation.root_limits_sequence
    names_root = limits.ledger_id == designation.root_ledger_id
    if is_root != at_root or (at_root and not names_root):
        return ("root_limits_not_designated",)
    found = _read(ledger)
    if isinstance(found, str):
        return (found,)
    current = (limits.limits_sha256, limits.sequence) == (found.chain_limits, found.sequence)
    return () if current else ("limits_not_current",)


def plan(
    ledger: BudgetLedger,
    held: tuple[bytes, ...],
    operation: AnyOperation,
    limits: LimitsEvidence,
) -> LedgerPlan:
    """:func:`~lovspor.forarbeider.release_ledger.plan_entry`, refused for undesignated limits."""
    reasons = limits_reasons(ledger, limits)
    if reasons:
        return LedgerPlan(outcome="refused", reasons=reasons, entry=None)
    return plan_entry(held, operation, limits)


def succession_reasons(
    ledger: BudgetLedger, limits: LimitsEvidence, successor_id: str
) -> tuple[str, ...]:
    """Why ``limits`` cannot open the designated successor ``successor_id``; empty when they can."""
    if ledger.designation is None:
        return ()
    found = _read(ledger)
    if isinstance(found, str):
        return (found,)
    reasons = []
    if limits.ledger_id != successor_id:
        reasons.append("succession_ledger_not_designated")
    if limits.sequence != found.sequence + 1:
        reasons.append("succession_limits_not_next")
    return tuple(reasons)


def unrelated(ledger: BudgetLedger, scopes: Iterable[str]) -> tuple[str, ...]:
    """Alerts for budget-ledger scopes off the designated lineage: ignored, never refused."""
    designation = ledger.designation
    found = _read(ledger) if designation is not None else None
    if isinstance(found, Designated):
        lineage = found.lineage
    else:
        lineage = (ledger.ledger_id,) if designation is None else (designation.root_ledger_id,)
    return tuple(f"ledger_scope_unrelated:{s}" for s in sorted(set(scopes) - set(lineage)))
