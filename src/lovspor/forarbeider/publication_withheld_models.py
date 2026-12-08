"""M14: the owner's instruction to account one withheld publication (#738; owner decision 4).

A ``WithheldAccounting`` is an owner-signed, single-use instruction in the
namespace ``lovspor-forarbeider-control``, which only an owner-role key may
hold. It names exactly one publication whose authorization was not proved, and
the evidence the owner looked at:

- the repository, the ledger, the transaction, its batch, its path and base;
- the SHA-256 of the reservation entry's exact bytes and of the ledger head;
- the SHA-256 of the receipt's exact bytes in the anchored receipt chain, the
  receipt's classification as recorded, and its commit;
- the workspace identity scope whose receipt chain holds the receipt;
- a reason, the signer and a validity window of at most
  :data:`MAX_ACCOUNTING_VALIDITY`.

There is no wildcard. Its own record type and domain keep its signature from
verifying as any other owner record, and any other record from verifying as
it. It closes a reservation's budget only: it relabels no authorization,
clears no latch or STOP and permits no publication
(:mod:`~lovspor.forarbeider.publication_withheld`).
"""

from datetime import timedelta
from typing import Final, Literal, Self

from pydantic import Field, model_validator

from lovspor.forarbeider.policy_authorization_models import Instant
from lovspor.forarbeider.publication_models import CommitId
from lovspor.forarbeider.release_ledger_models import WithheldClassification
from lovspor.forarbeider.version_models import Digest, Frozen

#: The longest an instruction may stay usable after it is signed.
MAX_ACCOUNTING_VALIDITY: Final = timedelta(hours=24)
_Id = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,62}$")
_Principal = Field(pattern=r"^[a-z0-9][a-z0-9._@-]{0,63}$")


class WithheldAccounting(Frozen):
    """One owner-signed ``account_withheld`` of one withheld reservation (``...-control``)."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_withheld_accounting"] = "forarbeider_withheld_accounting"
    domain: Literal["lovspor.forarbeider.withheld-accounting.v1"] = (
        "lovspor.forarbeider.withheld-accounting.v1"
    )
    operation: Literal["account_withheld"] = "account_withheld"
    instruction_id: str = _Id
    repository: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    ledger_id: str = _Id
    transaction_id: Digest
    batch_id: str = Field(pattern=r"^batch-[0-9a-f]{56}$")
    path: Literal["A", "B"]
    base_commit: CommitId
    reservation_sha256: Digest
    ledger_head_sha256: Digest
    receipt_sha256: Digest
    receipt_classification: WithheldClassification
    commit: CommitId
    workspace_scope: str = Field(pattern=r"^workspace:[0-9a-f]{64}$")
    reason: str = Field(pattern=r"\S", max_length=500)
    signer_principal: str = _Principal
    signed_at: Instant
    valid_until: Instant

    @model_validator(mode="after")
    def _bounded(self) -> Self:
        if self.valid_until <= self.signed_at:
            raise ValueError("an instruction expires after it is signed")
        if self.valid_until - self.signed_at > MAX_ACCOUNTING_VALIDITY:
            raise ValueError("an instruction holds for at most a day")
        return self
