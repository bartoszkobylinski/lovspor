"""FC9 slice 3c-2a: the owner's record that lifts one tombstone, and its check (#738).

Owner decision 2026-12-11 (option A): a tombstone is lifted by an
owner-signed :class:`TombstoneLift` in ``lovspor-forarbeider-policy``, never
by the runner. The register ``withdrawals.json`` never removes a tombstone: a
lifted one stays listed, and the lift names it. A lift only stops that
tombstone from blocking a later release; it never re-publishes anything by
itself, and it never claims the withdrawn material was wrong to withdraw.

In the publication tree a lift is ``withdrawals/lifts/<sha256>.json`` (its
exact canonical bytes, named by their digest) with the owner's signature in
``withdrawals/lifts/<sha256>.sig`` beside it.

:func:`verify_lift` holds a lift only when, at ``at``:

- it is a canonical lift the owner signed (owner role, its own principal,
  key valid at ``at``, signed no later than ``at``);
- it names this repository and has not expired (``valid_until``);
- the register holds the tombstone it names, for the same document and
  written by the same instruction.

This slice adds the record and its check only. The release gate
(``prepare:withdrawn_material``), the release transaction that carries a lift
and the auditor's treatment of lift files are slice 3c-2b; until then no lift
changes what any release may publish.
"""

import re
from datetime import timedelta
from typing import Final, Literal, NamedTuple, Self

from pydantic import Field, model_validator

from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_authorization_models import Instant
from lovspor.forarbeider.policy_trust import POLICY_NAMESPACE, TrustRoot
from lovspor.forarbeider.publication_models import REPOSITORY
from lovspor.forarbeider.release_signed import RecordSpec, verify_owner_record
from lovspor.forarbeider.version_models import Digest, Frozen
from lovspor.forarbeider.withdrawal_models import TombstoneRegister

#: The longest a lift may stay usable after it is signed, as for an instruction.
MAX_LIFT_VALIDITY: Final = timedelta(days=7)
LIFT_FILE: Final = re.compile(r"withdrawals/lifts/[0-9a-f]{64}\.json")
LiftReason = Literal["withdrawn_in_error", "basis_resolved"]


def lift_path(lift_sha256: str) -> str:
    """Where the lift with these exact bytes is published."""
    return f"withdrawals/lifts/{lift_sha256}.json"


def lift_signature_path(lift_sha256: str) -> str:
    """The published companion holding the owner's signature on the lift."""
    return f"withdrawals/lifts/{lift_sha256}.sig"


class TombstoneLift(Frozen):
    """The owner's decision that one tombstone no longer blocks a release."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_tombstone_lift"] = "forarbeider_tombstone_lift"
    domain: Literal["lovspor.forarbeider.tombstone-lift.v1"] = (
        "lovspor.forarbeider.tombstone-lift.v1"
    )
    repository: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    document_id: str = Field(pattern=r"^regjeringen-[1-9]\d{0,11}$")
    tombstone_id: Digest
    #: The instruction that wrote the tombstone, by the digest of its bytes.
    instruction_sha256: Digest
    reason: LiftReason
    signer_principal: str = Field(pattern=r"^[a-z0-9][a-z0-9._@-]{0,63}$")
    signed_at: Instant
    valid_until: Instant

    @model_validator(mode="after")
    def _bounded(self) -> Self:
        if self.valid_until <= self.signed_at:
            raise ValueError("a lift expires after it is signed")
        if self.valid_until - self.signed_at > MAX_LIFT_VALIDITY:
            raise ValueError("a lift holds for at most seven days")
        return self


class LiftCheck(NamedTuple):
    """The verified lift and its bytes' digest, or ``None`` and every reason."""

    lift: TombstoneLift | None
    lift_sha256: str | None
    reasons: tuple[str, ...]


def _names_a_tombstone(lift: TombstoneLift, register: TombstoneRegister | None) -> bool:
    held = register.tombstones if register else ()
    return any(
        item.tombstone_id == lift.tombstone_id
        and item.content.document_id == lift.document_id
        and item.content.instruction_sha256 == lift.instruction_sha256
        for item in held
    )


def verify_lift(
    root: TrustRoot, offered: SignedRecord, register: TombstoneRegister | None, at: Instant
) -> LiftCheck:
    """The lift ``offered``, if the owner's, in force at ``at`` and naming a listed tombstone."""
    check = verify_owner_record(root, offered, RecordSpec(TombstoneLift, POLICY_NAMESPACE), at)
    lift = check.record
    if check.status != "verified" or not isinstance(lift, TombstoneLift):
        return LiftCheck(None, None, (f"lift_invalid:{','.join(check.reasons) or check.status}",))
    failed = (
        ("lift_foreign", lift.repository != REPOSITORY),
        ("lift_expired", at >= lift.valid_until),
        ("lift_names_no_tombstone", not _names_a_tombstone(lift, register)),
    )
    reasons = tuple(reason for reason, bad in failed if bad)
    return LiftCheck(None, None, reasons) if reasons else LiftCheck(lift, check.record_sha256, ())
