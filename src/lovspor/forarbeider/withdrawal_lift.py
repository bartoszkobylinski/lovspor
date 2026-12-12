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

from collections.abc import Mapping
from datetime import datetime, timedelta
from hashlib import sha256
from typing import Final, Literal, NamedTuple, Self

from pydantic import Field, ValidationError, model_validator

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_authorization_models import Instant
from lovspor.forarbeider.policy_trust import POLICY_NAMESPACE, TrustRoot
from lovspor.forarbeider.publication_models import LIFT_FILE, LIFT_SIGNATURE_FILE, REPOSITORY
from lovspor.forarbeider.release_signed import RecordSpec, verify_owner_record
from lovspor.forarbeider.version_models import Digest, Frozen, canonical_text
from lovspor.forarbeider.withdrawal_models import TombstoneRegister

#: Re-exported: the lift's paths are publication files (``publication_models``).
__all__ = ["LIFT_FILE", "LIFT_SIGNATURE_FILE"]
#: The longest a lift may stay usable after it is signed, as for an instruction.
MAX_LIFT_VALIDITY: Final = timedelta(days=7)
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


def _refused(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.WITHDRAWAL_REFUSED, detail)


def published_lift_reason(root: TrustRoot, offered: SignedRecord, at: datetime) -> str | None:
    """Why a published lift is not the owner's at ``at``; ``None`` if it is.

    Judged live, as every release gate and the release attestation are: a key
    revoked or expired since stops the lift (fail-closed), never the historical
    check recovery alone may use. Only ``valid_until`` is not checked again,
    since the lift was published.
    """
    check = verify_owner_record(root, offered, RecordSpec(TombstoneLift, POLICY_NAMESPACE), at)
    lift = check.record
    if check.status != "verified" or not isinstance(lift, TombstoneLift):
        return "lift_signature"
    return "lift_foreign" if lift.repository != REPOSITORY else None


def _published_reason(
    root: TrustRoot, offered: SignedRecord, register: TombstoneRegister | None, at: datetime
) -> str | None:
    """Why a published lift does not hold at ``at`` over ``register``; ``None`` if it does."""
    reason = published_lift_reason(root, offered, at)
    if reason is not None:
        return reason
    lift = TombstoneLift.model_validate_json(offered.record)
    return None if _names_a_tombstone(lift, register) else "lift_names_no_tombstone"


def read_lifts(
    base: Mapping[str, bytes], register: TombstoneRegister | None, root: TrustRoot, at: datetime
) -> dict[str, str]:
    """Every tombstone a published lift in ``base`` lifts, mapped to that lift's digest.

    Each lift is judged at ``at`` as :func:`verify_lift` judges an offered one, except
    that its ``valid_until`` is not checked again, since it was already published. A
    key revoked or expired since makes the lift fail, and with it the base: fail-closed.

    Raises:
        ForarbeiderRefusedError: ``withdrawal_refused: lift_invalid:<path>:<reason>`` for a
            lift not named by its digest, not canonical, without its signature, not the
            owner's, foreign, or naming no tombstone of the register; ``lift_orphan_signature``
            for a signature without its lift; ``lift_repeated`` for two lifts of one tombstone.
    """
    lifted: dict[str, str] = {}
    for path in sorted(p for p in base if LIFT_FILE.fullmatch(p)):
        sha = path.removeprefix("withdrawals/lifts/").removesuffix(".json")
        reason = _lift_reason(base, sha, register, (root, at))
        if reason is not None:
            raise _refused(f"lift_invalid:{path}:{reason}")
        tombstone = TombstoneLift.model_validate_json(base[path]).tombstone_id
        if tombstone in lifted:
            raise _refused("lift_repeated")
        lifted[tombstone] = sha
    _require_no_orphan(base)
    return lifted


def _lift_reason(
    base: Mapping[str, bytes],
    sha: str,
    register: TombstoneRegister | None,
    trust: tuple[TrustRoot, datetime],
) -> str | None:
    raw = base[lift_path(sha)]
    signature = base.get(lift_signature_path(sha))
    if sha256(raw).hexdigest() != sha:
        return "lift_digest_mismatch"
    if not signature:
        return "lift_signature_missing"
    reason = _published_reason(trust[0], SignedRecord(raw, signature), register, trust[1])
    if reason is None and canonical_text(TombstoneLift.model_validate_json(raw)).encode() != raw:
        return "lift_not_canonical"
    return reason


def _require_no_orphan(base: Mapping[str, bytes]) -> None:
    for path in base:
        if LIFT_SIGNATURE_FILE.fullmatch(path) and path.removesuffix(".sig") + ".json" not in base:
            raise _refused("lift_orphan_signature")


def carried_tombstones(files: Mapping[str, bytes | None]) -> tuple[str, ...]:
    """The tombstones the lifts among ``files`` name, sorted; a lift that does not parse names none.

    Only for a release ``derive_facts`` already accepted, whose lifts each verified.
    """
    found = set()
    for path, raw in files.items():
        if LIFT_FILE.fullmatch(path) and raw is not None:
            try:
                found.add(TombstoneLift.model_validate_json(raw).tombstone_id)
            except ValidationError:
                continue
    return tuple(sorted(found))
