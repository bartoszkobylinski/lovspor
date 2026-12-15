"""FC9 withdrawal v2, slice 2 (AR6): the bot's detached signature on a withdrawal manifest (#738).

**What is signed.** Exactly the bytes of ``withdrawals/<sha256>.json`` as the
preparation wrote them (canonical JSON of
:class:`~lovspor.forarbeider.withdrawal_models.WithdrawalManifestFile`), the
bytes whose SHA-256 is the transaction's ``withdrawal_manifest_sha256``.

**Namespace and domain (decision D-E).** The bot signs in the existing release
namespace (``lovspor-forarbeider-release``), so no trust pin changes. The claim
is separated from a release's by the manifest's own ``record_type``
(``forarbeider_publication_withdrawal``): the release verifier parses only a
release manifest and this one only a withdrawal manifest, so a signature on one
never verifies as the other.

**Where it lives.** Beside the release ones, in the clone's private
``.git/lovspor-release-manifest-signatures/<manifest sha256>.sig``, create-only,
through the same record writer
(:func:`~lovspor.forarbeider.publication_manifest_signature.record_signature`).
It is published with the commit as ``withdrawals/<manifest sha256>.sig``
(:func:`~lovspor.forarbeider.publication_models.withdrawal_signature_path`).

**How it binds.** The manifest names the repository, the path and its base,
the instruction (with its digest and document) and every other file it
changes. The verifier requires the bytes to be the transaction's manifest by
digest and each of those to equal the transaction's; then an SSHSIG that
``ssh-keygen -Y verify`` accepts for the configured bot key, unrevoked and in
its window (:func:`~lovspor.forarbeider.policy_trust.check_signature`).
"""

import json
from datetime import datetime
from functools import partial
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

from pydantic import ValidationError

from lovspor.forarbeider import publication_stage
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.policy_trust import (
    RELEASE_NAMESPACE,
    SignedBytes,
    TrustRoot,
    check_historical_signature,
    check_signature,
)
from lovspor.forarbeider.publication_manifest_signature import (
    ManifestSignature,
    held_signature,
    record_signature,
    signature_name,
    signed_by_bot,
)
from lovspor.forarbeider.publication_models import WithdrawalTransaction
from lovspor.forarbeider.publication_path_b import Signer
from lovspor.forarbeider.release_lock import recovered_lock
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.withdrawal_models import WithdrawalManifestFile


class WithdrawalManifestClaim(NamedTuple):
    """What the manifest must be: this withdrawal transaction's, for this repository and bot."""

    transaction: WithdrawalTransaction
    repository: str
    principal: str


def _refused(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.WITHDRAWAL_REFUSED, detail)


def withdrawal_manifest_bytes(clone: Path, transaction: WithdrawalTransaction) -> bytes:
    """The proposed withdrawal manifest's bytes as the clone holds them; any other bytes refuse.

    Raises:
        ForarbeiderRefusedError: ``withdrawal_refused: manifest_bytes``.
    """
    content = transaction.content
    try:
        data = publication_stage.read_file(clone, content.withdrawal_manifest_path)
    except (OSError, ForarbeiderRefusedError) as error:
        raise _refused("manifest_bytes") from error
    if sha256(data).hexdigest() != content.withdrawal_manifest_sha256:
        raise _refused("manifest_bytes")
    return data


def sign_withdrawal_manifest(
    clone: Path, transaction: WithdrawalTransaction, signer: Signer
) -> bytes:
    """Sign the prepared withdrawal manifest's exact bytes and record it, create-only.

    Only a ``prepared`` journal of exactly this transaction, whose read-back
    still proves every byte, is signed, under the clone's lock.

    Raises:
        ForarbeiderRefusedError: ``withdrawal_refused: manifest_not_prepared`` or
            ``manifest_bytes``; ``release_not_eligible: manifest_signature_exists``;
            the read-back's own refusals; ``corpus_locked``; ``unsafe_output_path``.
    """
    name = signature_name(transaction.content.withdrawal_manifest_sha256)
    with recovered_lock(clone):
        journal = publication_stage.pending_journal(clone)
        if journal is None or journal.state != "prepared" or journal.transaction != transaction:
            raise _refused("manifest_not_prepared")
        publication_stage.verify_proposal(clone, transaction)
        data = withdrawal_manifest_bytes(clone, transaction)
        signature = signer.sign(data, RELEASE_NAMESPACE)
        record_signature(clone, name, signature)
    return signature


# --- the verifier ------------------------------------------------------------------------------


def parsed_withdrawal_manifest(manifest: bytes) -> WithdrawalManifestFile | str:
    """The withdrawal manifest in its canonical bytes, or why these bytes are not one."""
    try:
        found = WithdrawalManifestFile.model_validate_json(manifest)
    except ValidationError:
        return "manifest_unreadable"
    if canonical_text(found).encode() != manifest:
        return "manifest_not_canonical"
    return found


def _repository(manifest: bytes) -> object:
    try:
        raw = json.loads(manifest)
    except ValueError:
        return None
    return raw.get("repository") if isinstance(raw, dict) else None


def _binding_reasons(found: WithdrawalManifestFile, claim: WithdrawalManifestClaim) -> list[str]:
    content = claim.transaction.content
    others = tuple(item for item in content.files if item.role != "withdrawal_manifest")
    pairs = (
        ("manifest_repository_mismatch", found.repository, claim.repository),
        ("manifest_publication_mismatch", found.publication, content.publication),
        ("manifest_instruction_mismatch", found.instruction_sha256, content.instruction_sha256),
        ("manifest_document_mismatch", found.instruction.document_id, content.document_id),
        ("manifest_files_mismatch", found.files, others),
    )
    return [reason for reason, have, want in pairs if have != want]


def _content_reasons(manifest: bytes, claim: WithdrawalManifestClaim) -> list[str]:
    reasons = []
    if sha256(manifest).hexdigest() != claim.transaction.content.withdrawal_manifest_sha256:
        reasons.append("manifest_digest_not_the_transactions")
    if _repository(manifest) not in (claim.repository, None):
        return [*reasons, "manifest_repository_mismatch"]
    found = parsed_withdrawal_manifest(manifest)
    if isinstance(found, str):
        return [*reasons, found]
    return reasons + _binding_reasons(found, claim)


def verify_withdrawal_manifest_signature(
    claim: WithdrawalManifestClaim, signed: SignedBytes, root: TrustRoot, at: datetime
) -> ManifestSignature:
    """Whether ``signed`` is the bot's genuine signature on the transaction's manifest at ``at``."""
    if not signed.signature:
        return ManifestSignature(("manifest_signature_missing",), None, None)
    reasons = _content_reasons(signed.message, claim)
    verify = partial(check_signature, root, signed, RELEASE_NAMESPACE, at)
    return signed_by_bot(reasons, claim.principal, signed, verify)


def verify_published_withdrawal_manifest_signature(
    claim: WithdrawalManifestClaim, signed: SignedBytes, root: TrustRoot, at: datetime
) -> ManifestSignature:
    """:func:`verify_withdrawal_manifest_signature` for a withdrawal already published (#1040).

    Recovery only: a key revoked since is judged as unrevoked
    (:func:`~lovspor.forarbeider.policy_trust.check_historical_signature`); the
    revocation then decides the authorization (``untimed_key_revocation``).
    """
    if not signed.signature:
        return ManifestSignature(("manifest_signature_missing",), None, None)
    reasons = _content_reasons(signed.message, claim)
    verify = partial(check_historical_signature, root, signed, RELEASE_NAMESPACE, at)
    return signed_by_bot(reasons, claim.principal, signed, verify)


def verify_proposed_withdrawal(
    clone: Path, claim: WithdrawalManifestClaim, root: TrustRoot, at: datetime
) -> ManifestSignature:
    """The verifier on the proposed bytes: the clone's manifest and its own signature record."""
    digest = claim.transaction.content.withdrawal_manifest_sha256
    try:
        held = held_signature(clone, digest)
    except ForarbeiderRefusedError:
        return ManifestSignature(("manifest_signature_unreadable",), None, None)
    try:
        manifest = withdrawal_manifest_bytes(clone, claim.transaction)
    except ForarbeiderRefusedError:
        return ManifestSignature(("manifest_bytes_not_the_proposal",), None, None)
    signed = SignedBytes(manifest, held or b"")
    return verify_withdrawal_manifest_signature(claim, signed, root, at)
