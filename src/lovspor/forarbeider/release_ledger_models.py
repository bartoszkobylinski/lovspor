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
  ``owner_exception``, so the ledger alone tells it apart from a settlement;
- ``seal`` (schema v2, M14 slice 2): the terminal entry of a ledger whose
  limits are replaced. It names the one successor ledger and the digest of the
  successor's limits, binds the chain's own limits and spends nothing; after
  it the ledger records nothing more;
- ``remediation`` (schema v2, FC9 withdrawal slice 2): one published
  withdrawal, path A, on the owner's single-use remediation authorization. It
  names the withdrawal transaction, the authorization's and the instruction's
  digests and what the withdrawal writes (no document, its files and bytes,
  one commit). It opens no reservation, closes none and is never counted
  against the ordinary budgets: a remediation repairs, it does not publish;
- ``genesis`` (schema v2, M14 slice 2): the first entry of that successor. It
  names the predecessor, its head (the seal) and its limits, and carries over
  exactly what the predecessor's books hold: the open reservations as their
  original entries, every day's committed and consumed usage, every closed
  release and every withheld release still unresolved. It carries nothing of
  a ``remediation``: remediation usage and spent authorizations stay in the
  predecessor (a replay in the successor is stopped earlier, by the register's
  ``already_withdrawn``).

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
from typing import Any, Literal, Self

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
    "ClosedRelease",
    "ConsumeEntry",
    "ConsumeOperation",
    "DayUsage",
    "GenesisEntry",
    "LedgerEntry",
    "LedgerOperation",
    "LedgerPlan",
    "RemediationEntry",
    "RemediationOperation",
    "SealEntry",
    "SealOperation",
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


class RemediationOperation(Frozen):
    """FC9 slice 2: one withdrawal published on a remediation authorization; not yet an entry.

    ``amounts`` is what the withdrawal commit writes: no document, its files and
    bytes, one commit. The authorization is single-use: a ledger accounts it once.
    """

    operation: Literal["remediation"] = "remediation"
    ledger_id: str = _Id
    day: date
    recorded_at: Instant
    transaction_id: Digest
    authorization_sha256: Digest
    instruction_sha256: Digest
    amounts: BudgetUsage

    @model_validator(mode="after")
    def _shaped(self) -> Self:
        if self.recorded_at.date() < self.day:
            raise ValueError("an operation is not recorded before its day")
        if (self.amounts.documents, self.amounts.commits) != (0, 1):
            raise ValueError("a remediation publishes no document, in one commit")
        return self


class RemediationEntry(RemediationOperation):
    """One immutable, hash-linked v2 ledger record of a remediation."""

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


class SealOperation(Frozen):
    """M14 slice 2: close a ledger for good, naming its one successor; not yet an entry."""

    operation: Literal["seal"] = "seal"
    ledger_id: str = _Id
    day: date
    recorded_at: Instant
    successor_ledger_id: str = _Id
    successor_limits_sha256: Digest

    @model_validator(mode="after")
    def _named(self) -> Self:
        if self.recorded_at.date() < self.day:
            raise ValueError("an operation is not recorded before its day")
        if self.successor_ledger_id == self.ledger_id:
            raise ValueError("a ledger is not its own successor")
        return self


class SealEntry(SealOperation):
    """The terminal v2 entry of a ledger; it never opens one, so it always has a predecessor."""

    schema_version: Literal[2] = 2
    record_type: Literal["forarbeider_budget_ledger_entry"] = "forarbeider_budget_ledger_entry"
    sequence: int = Field(ge=2)
    previous_sha256: Digest
    limits_sha256: Digest

    @model_validator(mode="after")
    def _replaced(self) -> Self:
        if self.successor_limits_sha256 == self.limits_sha256:
            raise ValueError("a seal replaces the limits: the successor's differ")
        return self


ClosedState = Literal["settled", "cancelled", "consumed"]


class ClosedRelease(Frozen):
    """A release the predecessor closed: it can never be reserved again."""

    release_id: Digest
    state: ClosedState


class DayUsage(Frozen):
    """One day's settled and consumed usage, as the predecessor's books hold it."""

    day: date
    committed: BudgetUsage
    consumed: BudgetUsage


class GenesisEntry(Frozen):
    """The first v2 entry of a successor ledger: its predecessor's books, carried over exactly."""

    schema_version: Literal[2] = 2
    record_type: Literal["forarbeider_budget_ledger_entry"] = "forarbeider_budget_ledger_entry"
    operation: Literal["genesis"] = "genesis"
    ledger_id: str = _Id
    day: date
    recorded_at: Instant
    sequence: Literal[1] = 1
    previous_sha256: None = None
    limits_sha256: Digest
    predecessor_ledger_id: str = _Id
    predecessor_head_sha256: Digest
    predecessor_limits_sha256: Digest
    reservations: tuple[LedgerEntry, ...]
    usage: tuple[DayUsage, ...]
    closed: tuple[ClosedRelease, ...]
    withheld_unresolved: tuple[Digest, ...]

    @model_validator(mode="after")
    def _carried(self) -> Self:
        if self.recorded_at.date() < self.day:
            raise ValueError("an operation is not recorded before its day")
        if self.predecessor_ledger_id == self.ledger_id:
            raise ValueError("a ledger is not its own predecessor")
        if self.predecessor_limits_sha256 == self.limits_sha256:
            raise ValueError("a successor binds other limits than its predecessor")
        reserved = [entry.release_id for entry in self.reservations]
        if any(entry.operation != "reserve" for entry in self.reservations):
            raise ValueError("only reservations are carried open")
        closed = [item.release_id for item in self.closed]
        consumed = {item.release_id for item in self.closed if item.state == "consumed"}
        _ordered(reserved, "reservations")
        _ordered(closed, "closed releases")
        _ordered([item.day for item in self.usage], "usage days")
        _ordered(list(self.withheld_unresolved), "withheld releases")
        if set(reserved) & set(closed):
            raise ValueError("a release is carried either open or closed")
        if not set(self.withheld_unresolved) <= consumed:
            raise ValueError("an unresolved withheld release is a consumed one")
        return self


def _ordered(items: list[Any], what: str) -> None:
    if items != sorted(set(items)):
        raise ValueError(f"{what} are carried sorted and once each")


AnyOperation = LedgerOperation | ConsumeOperation | RemediationOperation
AnyEntry = LedgerEntry | ConsumeEntry | SealEntry | GenesisEntry | RemediationEntry
_V2: dict[str, type[ConsumeEntry | SealEntry | GenesisEntry | RemediationEntry]] = {
    "consume": ConsumeEntry,
    "remediation": RemediationEntry,
    "seal": SealEntry,
    "genesis": GenesisEntry,
}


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
        model = _V2.get(str(data.get("operation")), ConsumeEntry)
        return model.model_validate(data)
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
