"""AR5c: where a budget ledger lives and how its witness sees it (#738; §9.9 AR5).

The storage half of :mod:`~lovspor.forarbeider.publication_ledger`, kept apart
so that the lineage of a successor ledger (M14 slice 2,
:mod:`~lovspor.forarbeider.publication_lineage`) reads its predecessor without
the write path: one ledger is ``<root>/<ledger_id>/NNNNNN.json``, its entries
are read exactly as stored, and :func:`query` is the chain the witness compares
with its anchors (family ``budget_ledger``, scope ``<ledger_id>``).
"""

import os
from pathlib import Path
from typing import NamedTuple

from lovspor.forarbeider.control_plane_anchor import AnchorAuthority, AnchorQuery
from lovspor.forarbeider.control_plane_chains import LocalChain, ledger_chain
from lovspor.forarbeider.control_plane_witness import AnchorWitness
from lovspor.forarbeider.corpus_leaves import directory, read_leaf
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.witness_checkpoint_models import LedgerDesignation


class BudgetLedger(NamedTuple):
    """One ledger: ``<root>/<ledger_id>/NNNNNN.json``, its lock ``<root>/<ledger_id>.lock``.

    ``witness`` anchors the ledger for every workspace that shares it; ``None``
    is the witness of the request at hand (a ledger only one workspace uses).
    ``designation`` is the owner's root designation from the selected
    ``anchors`` log (M9-4, :mod:`lovspor.forarbeider.ledger_designation`);
    ``None`` judges the ledger by M14 alone.
    """

    root: Path
    ledger_id: str
    witness: AnchorWitness | None = None
    designation: LedgerDesignation | None = None


def _tree(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.CORPUS_TREE_MISMATCH, detail)


def folder_of(ledger: BudgetLedger) -> Path:
    return ledger.root / ledger.ledger_id


def name_of(sequence: int) -> str:
    return f"{sequence:06d}.json"


def entries(ledger: BudgetLedger) -> tuple[bytes, ...]:
    """The ledger's entries as stored, oldest first; no folder is no entry.

    Raises:
        ForarbeiderRefusedError: ``corpus_tree_mismatch: ledger`` for a gap, a
            stray name or a folder that is not one; ``unsafe_output_path``.
    """
    folder = folder_of(ledger)
    if not os.path.lexists(folder):
        return ()
    if folder.is_symlink() or not folder.is_dir():
        raise _tree("ledger")
    names = sorted(item.name for item in folder.iterdir())
    if names != [name_of(n) for n in range(1, len(names) + 1)]:
        raise _tree("ledger")
    with directory(folder, "ledger") as parent:
        return tuple(read_leaf(parent, name, "ledger") for name in names)


def ledger_authority(ledger: BudgetLedger, authority: AnchorAuthority) -> AnchorAuthority:
    """The authority that verifies the ledger: its own witness when it names one."""
    witness = authority.witness if ledger.witness is None else ledger.witness
    return authority._replace(witness=witness, workspace=ledger.root)


def query(ledger: BudgetLedger, repository: str) -> AnchorQuery:
    """The ledger as the witness anchors it; an unreadable folder is an invalid chain."""
    try:
        chain = ledger_chain(entries(ledger), ledger.ledger_id)
    except (ForarbeiderRefusedError, OSError) as error:
        detail = getattr(error, "detail", type(error).__name__)
        chain = LocalChain((), None, (f"ledger_unreadable:{detail}",))
    return AnchorQuery("budget_ledger", repository, ledger.ledger_id, chain)
