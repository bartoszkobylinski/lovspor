"""FC9 withdrawal v2, slice 2: what a withdrawal spends in the budget ledger (#738; D-D).

A published withdrawal is accounted by one ``remediation`` entry
(:class:`~lovspor.forarbeider.release_ledger_models.RemediationOperation`),
recorded by :func:`~lovspor.forarbeider.publication_ledger.remediate`:

- :func:`remediation_of` builds it from the prepared withdrawal transaction and
  the digest of the owner's verified remediation authorization, which must be
  the one the transaction binds. It spends no document, the transaction's files
  and bytes and one commit, apart from every ordinary budget;
- :func:`remediations` reads which authorizations a chain has spent, and on
  which transaction: each is single-use.

Nothing here writes or verifies a signature: the caller verifies the
authorization (:func:`~lovspor.forarbeider.withdrawal_remediation.verified_remediation`).
"""

from datetime import datetime

from lovspor.forarbeider import publication_lineage
from lovspor.forarbeider import release_ledger_succession as succession
from lovspor.forarbeider.control_plane_anchor import AnchorAuthority
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.publication_ledger_store import BudgetLedger, entries, ledger_authority
from lovspor.forarbeider.publication_models import WithdrawalTransaction
from lovspor.forarbeider.release_contract_models import BudgetUsage
from lovspor.forarbeider.release_ledger_models import (
    GenesisEntry,
    RemediationEntry,
    RemediationOperation,
)


def remediation_of(
    transaction: WithdrawalTransaction, authorization_sha256: str, ledger_id: str, at: datetime
) -> RemediationOperation:
    """The ``remediation`` a withdrawal spends on its verified authorization, at ``at``.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible`` with
            ``ledger:remediation_not_this_transaction`` when the transaction binds
            another authorization than ``authorization_sha256``.
    """
    content = transaction.content
    if content.remediation_sha256 != authorization_sha256:
        raise ForarbeiderRefusedError(
            RefusalReason.RELEASE_NOT_ELIGIBLE, "ledger:remediation_not_this_transaction"
        )
    counts = content.counts
    return RemediationOperation(
        ledger_id=ledger_id,
        day=at.date(),
        recorded_at=at,
        transaction_id=transaction.transaction_id,
        authorization_sha256=authorization_sha256,
        instruction_sha256=content.instruction_sha256,
        amounts=BudgetUsage(documents=0, files=counts.files, bytes=counts.bytes, commits=1),
    )


def remediations(held: tuple[bytes, ...]) -> dict[str, frozenset[str]]:
    """Each spent remediation authorization's digest, mapped to every transaction it was spent on.

    Every spend is kept: a chain spending one authorization twice (invalid on
    replay) shows both, so a caller never sees only the last. A successor's
    genesis carries none: its predecessors' spends are read from their own
    chains (:func:`earlier_remediations`).
    """
    found: dict[str, set[str]] = {}
    for raw in held:
        entry = succession.parsed(raw)
        if isinstance(entry, RemediationEntry):
            found.setdefault(entry.authorization_sha256, set()).add(entry.transaction_id)
    return {key: frozenset(value) for key, value in found.items()}


def earlier_remediations(
    ledger: BudgetLedger, anchoring: AnchorAuthority | None, repository: str
) -> dict[str, frozenset[str]]:
    """The remediation authorizations the ledger's verified predecessors spent, and on what.

    A successor's genesis carries none (M14 format unchanged), so they are read
    from the predecessors' own witnessed chains: an authorization spent before
    a succession stays spent after it. ``anchoring`` is the caller's witness;
    a ledger with a predecessor and no witness to verify it on is refused.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible`` with
            ``anchor_authority_missing``, ``ledger_lineage_predecessor:<status>``
            or ``ledger_lineage_cycle``.
    """
    held = entries(ledger)
    if not held or not isinstance(succession.parsed(held[0]), GenesisEntry):
        return {}
    if anchoring is None:
        raise ForarbeiderRefusedError(
            RefusalReason.RELEASE_NOT_ELIGIBLE, "anchor_authority_missing"
        )
    authority = ledger_authority(ledger, anchoring)
    return remediations(publication_lineage.predecessor_entries(ledger, authority, repository))


def unspent_before(
    ledger: BudgetLedger, operation: RemediationOperation, anchoring: tuple[AnchorAuthority, str]
) -> None:
    """Single use across succession: no predecessor spent the authorization on another transaction.

    ``anchoring`` holds the ledger's own authority (``ledger_authority``).

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible`` with
            ``ledger:remediation_authorization_spent``, or the lineage's refusals.
    """
    authority, repository = anchoring
    earlier = remediations(publication_lineage.predecessor_entries(ledger, authority, repository))
    if not earlier.get(operation.authorization_sha256, frozenset()) <= {operation.transaction_id}:
        raise ForarbeiderRefusedError(
            RefusalReason.RELEASE_NOT_ELIGIBLE, "ledger:remediation_authorization_spent"
        )
