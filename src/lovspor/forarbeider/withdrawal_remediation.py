"""FC9 withdrawal v2, slice 2: the owner's bounded remediation authorization (#738; §9.3, §9.5).

A withdrawal instruction says *what* to take down. A **remediation
authorization** (:class:`RemediationAuthorization`) is the owner's separate,
bounded permission to *publish* that one withdrawal through the pipeline,
including under conditions that stop ordinary publication. It is an
owner-signed record in ``lovspor-forarbeider-policy`` (§9.1: the owner key
signs withdrawals), with its own record type and domain, so its signature never
verifies as any other owner record and no other record verifies as it. It
binds:

- the repository, the operation (``withdrawal`` only) and the exact
  instruction, by the SHA-256 of its signed bytes;
- the publication path: ``A`` only. Path B is never a remediation route;
- the bounds ``max_files`` (1 to 16) and ``max_bytes`` (1 byte to 4 MiB) the
  prepared withdrawal must stay within;
- ``permits_under``: the conditions it explicitly lets the remediation pass
  (``owner_stop``, ``withheld_halt``), sorted, once each, possibly none. It
  never clears a STOP, a latch or a ledger halt; it only lets this one
  withdrawal through them;
- the signer and a validity window of at most seven days.

**Revocation.** A remediation authorization has no revocation record of its
own: to revoke it, the owner revokes its instruction (a slice 1
:class:`~lovspor.forarbeider.withdrawal_models.WithdrawalRevocation`). An
authorization for a revoked instruction authorizes nothing, because the
instruction it is bound to no longer verifies.

Nothing here trusts a status a caller sends; :func:`verified_remediation`
recomputes it with :func:`~lovspor.forarbeider.release_signed.verify_owner_record`.
"""

from datetime import datetime, timedelta
from typing import Final, Literal, Self

from pydantic import Field, model_validator

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_authorization_models import Instant
from lovspor.forarbeider.policy_trust import POLICY_NAMESPACE, TrustRoot
from lovspor.forarbeider.publication_models import REPOSITORY
from lovspor.forarbeider.release_signed import RecordSpec, verify_owner_record
from lovspor.forarbeider.version_models import Digest, Frozen

#: The longest a remediation authorization may stay usable after it is signed.
MAX_REMEDIATION_VALIDITY: Final = timedelta(days=7)
MAX_REMEDIATION_FILES: Final = 16
MAX_REMEDIATION_BYTES: Final = 4 * 1024 * 1024
#: What an authorization may explicitly let a remediation pass.
PermittedCondition = Literal["owner_stop", "withheld_halt"]


class RemediationAuthorization(Frozen):
    """The owner's bounded permission to publish one withdrawal, path A only (``...-policy``)."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_remediation_authorization"] = (
        "forarbeider_remediation_authorization"
    )
    domain: Literal["lovspor.forarbeider.remediation.v1"] = "lovspor.forarbeider.remediation.v1"
    authorization_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,62}$")
    repository: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    operation: Literal["withdrawal"] = "withdrawal"
    instruction_sha256: Digest
    path: Literal["A"] = "A"
    max_files: int = Field(ge=1, le=MAX_REMEDIATION_FILES)
    max_bytes: int = Field(ge=1, le=MAX_REMEDIATION_BYTES)
    permits_under: tuple[PermittedCondition, ...] = ()
    signer_principal: str = Field(pattern=r"^[a-z0-9][a-z0-9._@-]{0,63}$")
    signed_at: Instant
    valid_until: Instant

    @model_validator(mode="after")
    def _bounded(self) -> Self:
        if list(self.permits_under) != sorted(set(self.permits_under)):
            raise ValueError("permitted conditions are sorted, once each")
        if self.valid_until <= self.signed_at:
            raise ValueError("an authorization expires after it is signed")
        if self.valid_until - self.signed_at > MAX_REMEDIATION_VALIDITY:
            raise ValueError("an authorization holds for at most seven days")
        return self


def _refused(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.WITHDRAWAL_REFUSED, detail)


def verified_remediation(
    root: TrustRoot, signed: SignedRecord, instruction_sha256: str, checked_at: datetime
) -> tuple[RemediationAuthorization, str]:
    """The authorization and the digest of its bytes, if the owner's, in force and this one's.

    Raises:
        ForarbeiderRefusedError: ``withdrawal_refused: remediation_invalid:<reasons>``,
            ``remediation_expired``, ``remediation_foreign`` or
            ``remediation_not_this_instruction``.
    """
    spec = RecordSpec(RemediationAuthorization, POLICY_NAMESPACE)
    check = verify_owner_record(root, signed, spec, checked_at)
    record = check.record
    if not isinstance(record, RemediationAuthorization) or check.record_sha256 is None:
        raise _refused(f"remediation_invalid:{','.join(check.reasons) or check.status}")
    if checked_at >= record.valid_until:
        raise _refused("remediation_expired")
    if record.repository != REPOSITORY:
        raise _refused("remediation_foreign")
    if record.instruction_sha256 != instruction_sha256:
        raise _refused("remediation_not_this_instruction")
    return record, check.record_sha256
