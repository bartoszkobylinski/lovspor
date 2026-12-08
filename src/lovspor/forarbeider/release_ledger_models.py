"""AR1b records: the budget ledger's accounting entries (#738; §9.9 AR1, AR5).

A ``LedgerEntry`` is one immutable, hash-linked accounting record:

- ``reserve``: plans a release's batch against its day's budgets before any
  publication call; the amounts count against the budget at once;
- ``commit``: settles that reservation after publication, with amounts never
  above the reservation; the release is then spent and can never be reserved
  again;
- ``cancel``: releases an open reservation; the release cannot be reserved
  again either, so a retry cannot reopen a budget it gave back;
- ``reconcile``: states a day's settled totals as observed independently (for
  AR5, from the published history); they must equal the ledger's own;
- ``consume`` (schema v2, M14): closes one open reservation of a publication
  whose authorization was not proved, on the owner's ``account_withheld``
  instruction, at exactly the reserved amounts. It names the receipt, the
  receipt's classification as recorded and the instruction, with the basis
  ``owner_exception``, so the ledger alone tells it apart from a settlement.

v1 entries keep ``schema_version: 1`` and exactly their four operations; a v2
entry fixes its own operation. Neither can carry the other's, and a v1 entry's
bytes are never rewritten (``docs/proposals/forarbeider-ledger-v2.md``).

Every entry binds its ledger id, its sequence, the SHA-256 of the exact bytes
of the entry before it, its day, the release id and batch id it accounts for
(none for ``reconcile``), its resource amounts, the SHA-256 of the signed
limits it was checked against and the time it was recorded.

A retry of an operation already in the ledger is idempotent: the planner
answers ``already_applied`` and appends nothing. A conflicting operation is
refused. **A local hash chain proves neither append-only storage nor
concurrency safety**: a writer can rewrite or truncate the whole chain, and two
writers can fork it. That is why ledger evidence stays ``unanchored`` and the
gates never pass it until AR5 provides :data:`AR5_LEDGER_REQUIREMENTS`.
"""

import json
from datetime import date
from typing import Literal, Self

from pydantic import Field, model_validator

from lovspor.forarbeider.policy_authorization_models import Instant
from lovspor.forarbeider.publication_models import CommitId
from lovspor.forarbeider.release_contract_models import (
    LEDGER_REQUIREMENTS as AR5_LEDGER_REQUIREMENTS,
)
from lovspor.forarbeider.release_contract_models import BudgetUsage
from lovspor.forarbeider.version_models import Digest, Frozen

__all__ = [
    "AR5_LEDGER_REQUIREMENTS",
    "AnyEntry",
    "AnyOperation",
    "ConsumeEntry",
    "ConsumeOperation",
    "LedgerEntry",
    "LedgerOperation",
    "LedgerPlan",
    "entry_from_data",
    "entry_from_json",
]

Operation = Literal["reserve", "commit", "cancel", "reconcile"]
_Id = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,62}$")


class LedgerOperation(Frozen):
    """One accounting operation a runner asks to record; not yet an entry."""

    operation: Operation
    ledger_id: str = _Id
    day: date
    release_id: Digest | None
    batch_id: str | None = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,62}$")
    amounts: BudgetUsage
    recorded_at: Instant
    #: AR5c: a settlement names the verified remote commit and the receipt it rests on.
    commit: CommitId | None = None
    receipt_sha256: Digest | None = None

    @model_validator(mode="after")
    def _bound(self) -> Self:
        unbound = self.release_id is None and self.batch_id is None
        bound = self.release_id is not None and self.batch_id is not None
        if self.operation == "reconcile" and not unbound:
            raise ValueError("a reconciliation covers a whole day, no release")
        if self.operation != "reconcile" and not bound:
            raise ValueError("an accounting operation names its release and batch")
        if self.recorded_at.date() < self.day:
            raise ValueError("an operation is not recorded before its day")
        if (self.commit is None) != (self.receipt_sha256 is None):
            raise ValueError("a settlement names both its commit and its receipt, or neither")
        if self.commit is not None and self.operation != "commit":
            raise ValueError("only a settlement names a commit and a receipt")
        return self


class LedgerEntry(LedgerOperation):
    """One immutable, hash-linked ledger record."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_budget_ledger_entry"] = "forarbeider_budget_ledger_entry"
    sequence: int = Field(ge=1)
    previous_sha256: Digest | None
    limits_sha256: Digest

    @model_validator(mode="after")
    def _linked(self) -> Self:
        if (self.sequence == 1) != (self.previous_sha256 is None):
            raise ValueError("only the first entry has no previous entry")
        return self


#: The classifications an owner exception may account: published, but not proved authorized.
WithheldClassification = Literal["published_authorization_unknown", "published_unauthorized"]


class ConsumeOperation(Frozen):
    """M14: the owner-instructed closing of one withheld reservation; not yet an entry."""

    operation: Literal["consume"] = "consume"
    ledger_id: str = _Id
    day: date
    release_id: Digest
    batch_id: str = _Id
    amounts: BudgetUsage
    recorded_at: Instant
    commit: CommitId
    receipt_sha256: Digest
    receipt_classification: WithheldClassification
    instruction_sha256: Digest
    basis: Literal["owner_exception"] = "owner_exception"

    @model_validator(mode="after")
    def _dated(self) -> Self:
        if self.recorded_at.date() < self.day:
            raise ValueError("an operation is not recorded before its day")
        return self


class ConsumeEntry(ConsumeOperation):
    """One immutable, hash-linked v2 ledger record of an owner exception."""

    schema_version: Literal[2] = 2
    record_type: Literal["forarbeider_budget_ledger_entry"] = "forarbeider_budget_ledger_entry"
    sequence: int = Field(ge=1)
    previous_sha256: Digest | None
    limits_sha256: Digest

    @model_validator(mode="after")
    def _linked(self) -> Self:
        if (self.sequence == 1) != (self.previous_sha256 is None):
            raise ValueError("only the first entry has no previous entry")
        return self


AnyOperation = LedgerOperation | ConsumeOperation
AnyEntry = LedgerEntry | ConsumeEntry


def entry_from_json(raw: bytes) -> AnyEntry:
    """The entry ``raw`` holds, parsed by its own ``schema_version``.

    Raises:
        ValueError: not JSON, or not a valid entry of the schema it names
            (``pydantic.ValidationError`` is one).
    """
    return entry_from_data(json.loads(raw))


def entry_from_data(data: object) -> AnyEntry:
    """:func:`entry_from_json` over already loaded JSON."""
    if isinstance(data, dict) and data.get("schema_version") == 2:  # noqa: PLR2004
        return ConsumeEntry.model_validate(data)
    return LedgerEntry.model_validate(data)


class LedgerPlan(Frozen):
    """The planner's answer: an entry to append, nothing (already applied) or a refusal."""

    outcome: Literal["append", "already_applied", "refused"]
    reasons: tuple[str, ...]
    entry: AnyEntry | None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (self.outcome == "append") != (self.entry is not None):
            raise ValueError("only an append carries an entry")
        if (self.outcome == "refused") != bool(self.reasons):
            raise ValueError("a refusal, and only a refusal, has reasons")
        return self
