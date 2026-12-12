"""FC9 slice 3b: the ``independently_verified`` record of one withdrawal commit (#738).

The fourth withdrawal stage (:data:`~lovspor.forarbeider.withdrawal_models.WithdrawalStage`):
a reader other than the runner re-derived the published commit from the
instruction, the trust root and the base. M14 cites this record, by digest,
as evidence; it resolves nothing by itself.

:func:`verify_independently` holds a withdrawal commit only when both hold:

1. **The remote facts** (:func:`~lovspor.forarbeider.withdrawal_verify.withdrawal_facts`):
   the commit, its manifest and both signatures, judged at ``at``.
2. **The re-derivation.** :func:`~lovspor.forarbeider.withdrawal_proposal.prepare_withdrawal`
   runs again on the instruction the manifest carries, over the base tree the
   reader holds at the commit's parent, with the reader's own artifacts. The
   instruction is checked as of its own ``signed_at``: it was in force then,
   and its owner's signature is judged at ``at`` by step 1 already. The
   proposal must be ``prepared``, its manifest the commit's, and the commit's
   changes exactly the proposal's bytes and removals plus both signatures.
   Nothing is taken from the commit that the re-derivation did not produce.

Any revocation offered that verifies at ``at`` and names the instruction
refuses (``instruction_revoked``): fail closed, though a revocation never
un-publishes anything.

The reader supplies the base tree and the artifacts, read from its own clone
and store; the record names the base commit it was told. Like the audit, the
record never claims ``authorization_at_publication`` (runner-only, AR8), nor
that withdrawn bytes are gone. Nothing here writes, sends or publishes.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Final, Literal, NamedTuple

from pydantic import Field

from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_authorization_models import Instant
from lovspor.forarbeider.policy_trust import POLICY_NAMESPACE
from lovspor.forarbeider.publication_attestation import Expected
from lovspor.forarbeider.publication_models import (
    REPOSITORY,
    instruction_signature_path,
    withdrawal_signature_path,
)
from lovspor.forarbeider.publication_remote import RemoteCommit
from lovspor.forarbeider.release_signed import RecordSpec, verify_owner_record
from lovspor.forarbeider.version_models import Digest, Frozen, canonical_text
from lovspor.forarbeider.version_release_models import digest_of
from lovspor.forarbeider.withdrawal_models import (
    WithdrawalInstruction,
    WithdrawalManifestFile,
    WithdrawalRevocation,
)
from lovspor.forarbeider.withdrawal_proposal import WithdrawalRequest, prepare_withdrawal
from lovspor.forarbeider.withdrawal_verify import WithdrawalFacts, withdrawal_facts

VERIFIER: Final = "withdrawal-independent/1"
_Commit = Field(pattern=r"^[0-9a-f]{40}$")


class WithdrawalVerification(Frozen):
    """One withdrawal commit, independently verified: what M14 would cite by digest."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_withdrawal_verification"] = (
        "forarbeider_withdrawal_verification"
    )
    stage: Literal["independently_verified"] = "independently_verified"
    repository: Literal["bartoszkobylinski/lovverk-forarbeider"] = REPOSITORY
    verifier: Literal["withdrawal-independent/1"] = VERIFIER
    commit: str = _Commit
    base_commit: str = _Commit
    withdrawal_manifest_sha256: Digest
    instruction_sha256: Digest
    #: The commit's own tombstones, by id, sorted.
    tombstone_ids: tuple[str, ...] = Field(min_length=1)
    #: The register the commit writes, by the digest of its bytes.
    register_sha256: Digest
    #: The instruction was re-derived as of this time: its own ``signed_at``.
    rederived_at: Instant
    verified_at: Instant
    authorization_at_publication: Literal["not_verified"] = "not_verified"
    withdrawn_bytes_erased: Literal[False] = False


class Evidence(NamedTuple):
    """What the independent reader holds itself; none of it is trusted until it re-derives."""

    expected: Expected
    #: The publication tree at the commit's parent, read from the reader's own clone.
    base: Mapping[str, bytes]
    #: The reader's own private artifacts (FC6 manifests and raw pages).
    artifacts: Mapping[str, bytes]
    revocations: tuple[SignedRecord, ...] = ()


class Verified(NamedTuple):
    """The record and its digest, or ``None`` and every reason it does not hold."""

    record: WithdrawalVerification | None
    record_sha256: str | None
    reasons: tuple[str, ...]


def _revoked(evidence: Evidence, instruction_sha256: str, at: datetime) -> bool:
    spec = RecordSpec(WithdrawalRevocation, POLICY_NAMESPACE)
    for offered in evidence.revocations:
        check = verify_owner_record(evidence.expected.root, offered, spec, at)
        record = check.record
        if isinstance(record, WithdrawalRevocation) and (
            record.instruction_sha256 == instruction_sha256
        ):
            return True
    return False


def _instruction(commit: RemoteCommit, sha: str) -> tuple[WithdrawalInstruction, SignedRecord]:
    """The instruction the manifest carries and its owner signature; facts parsed both already."""
    raw = commit.files[f"withdrawals/{sha}.json"] or b""
    instruction = WithdrawalManifestFile.model_validate_json(raw).instruction
    record = canonical_text(instruction).encode()
    signature = commit.files[instruction_signature_path(sha)] or b""
    return instruction, SignedRecord(record, signature)


def _differing(commit: RemoteCommit, sha: str, proposed: Mapping[str, bytes | None]) -> list[str]:
    """Every path the commit changes otherwise than the proposal, both signatures aside."""
    signatures = {withdrawal_signature_path(sha), instruction_signature_path(sha)}
    changed = {path: data for path, data in commit.files.items() if path not in signatures}
    paths = changed.keys() | proposed.keys()
    return sorted(
        p for p in paths if p not in changed or p not in proposed or changed[p] != proposed[p]
    )


def _request(commit: RemoteCommit, facts: WithdrawalFacts, evidence: Evidence) -> WithdrawalRequest:
    """Slice 1's request: the carried instruction, checked as of its own ``signed_at``."""
    instruction, offered = _instruction(commit, facts.manifest_sha256)
    expected = evidence.expected
    return WithdrawalRequest(
        expected.root,
        offered,
        (),
        instruction.signed_at,
        evidence.base,
        evidence.artifacts,
        expected.settings.path,
        facts.parent,
    )


def _rederived(
    commit: RemoteCommit, facts: WithdrawalFacts, evidence: Evidence
) -> tuple[datetime | None, tuple[str, ...]]:
    request = _request(commit, facts, evidence)
    try:
        proposal = prepare_withdrawal(request)
    except ForarbeiderRefusedError as error:
        return None, (f"rederivation_refused:{error.detail}",)
    if proposal.status != "prepared":
        return None, ("rederivation_already_withdrawn",)
    proposed: dict[str, bytes | None] = {**proposal.payloads}
    proposed |= dict.fromkeys(proposal.removed)
    differing = _differing(commit, facts.manifest_sha256, proposed)
    if differing:
        return None, tuple(f"rederivation_differs:{path}" for path in differing)
    return request.checked_at, ()


def verify_independently(commit: RemoteCommit, evidence: Evidence, at: datetime) -> Verified:
    """The ``independently_verified`` record of the withdrawal ``commit``, or why not."""
    facts, reasons = withdrawal_facts(commit, evidence.expected, at)
    if facts is None:
        return Verified(None, None, reasons)
    if _revoked(evidence, facts.instruction_sha256, at):
        return Verified(None, None, ("instruction_revoked",))
    rederived_at, reasons = _rederived(commit, facts, evidence)
    if rederived_at is None:
        return Verified(None, None, reasons)
    record = WithdrawalVerification(
        commit=facts.commit,
        base_commit=facts.parent,
        withdrawal_manifest_sha256=facts.manifest_sha256,
        instruction_sha256=facts.instruction_sha256,
        tombstone_ids=facts.tombstone_ids,
        register_sha256=facts.register_sha256,
        rederived_at=rederived_at,
        verified_at=at,
    )
    return Verified(record, digest_of(record), ())
