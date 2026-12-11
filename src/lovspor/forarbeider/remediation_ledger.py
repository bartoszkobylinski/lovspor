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
from lovspor.forarbeider.control_plane_anchor import AnchorAuthority, verify
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.publication_ledger_store import (
    BudgetLedger,
    entries,
    ledger_authority,
    query,
)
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


def earlier_remedy(
    ledger: BudgetLedger, operation: RemediationOperation, anchoring: tuple[AnchorAuthority, str]
) -> RemediationEntry | None:
    """Single use across succession: the verified predecessors' entry an exact retry finds, if any.

    An authorization a predecessor spent is spent once for the whole lineage:
    the same transaction, instruction and amounts find that entry (the caller
    answers ``already_applied`` and writes nothing); anything else under it is
    refused. ``anchoring`` holds the ledger's own authority (``ledger_authority``).

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible`` with
            ``ledger:remediation_authorization_spent``, or the lineage's refusals.
    """
    authority, repository = anchoring
    earlier = publication_lineage.predecessor_entries(ledger, authority, repository)
    spent = [
        entry
        for entry in map(succession.parsed, earlier)
        if isinstance(entry, RemediationEntry)
        and entry.authorization_sha256 == operation.authorization_sha256
    ]
    if not spent:
        return None
    if [_remedy(entry) for entry in spent] != [_remedy(operation)]:
        raise ForarbeiderRefusedError(
            RefusalReason.RELEASE_NOT_ELIGIBLE, "ledger:remediation_authorization_spent"
        )
    return spent[0]


def _remedy(spend: RemediationEntry | RemediationOperation) -> tuple[str, str, BudgetUsage]:
    return (spend.transaction_id, spend.instruction_sha256, spend.amounts)


def witnessed_remediations(
    ledger: BudgetLedger, anchoring: AnchorAuthority, repository: str
) -> dict[str, str]:
    """Each remediation spend the witness proves, transaction to instruction, over the lineage.

    Review P2-2: what release recovery requires, beyond a withdrawal receipt,
    before passing its commit over. Only anchored entries count: a pending last
    entry is not yet proof, and a ledger the witness does not verify, or whose
    lineage does not hold, proves no spend at all.
    """
    authority = ledger_authority(ledger, anchoring)
    found = query(ledger, repository)
    status = verify(found, authority).status
    if status not in ("verified", "pending_anchor"):
        return {}
    if publication_lineage.lineage(ledger, authority, repository) is not None:
        return {}
    held = entries(ledger)[: len(found.local.digests) - (status == "pending_anchor")]
    try:
        earlier = publication_lineage.predecessor_entries(ledger, authority, repository)
    except ForarbeiderRefusedError:
        return {}
    spends = [e for e in map(succession.parsed, earlier + held) if isinstance(e, RemediationEntry)]
    return {entry.transaction_id: entry.instruction_sha256 for entry in spends}
