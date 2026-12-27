"""AR6a: the bot's detached signature on a release manifest, and its one verifier (#738; §9.3).

**What is signed.** Exactly the bytes of ``releases/<sha256>.json`` as AR4a
renders them (canonical JSON of :class:`ReleaseManifestFile`), the bytes whose
SHA-256 names the file and is the transaction's ``release_manifest_sha256``.
Nothing is added, stripped or re-serialized before signing.

**Where the signature lives.** Detached, never inside the manifest and never in
the published tree: the manifest's digest, and so the transaction id, do not
depend on it, so there is no circularity and no digest changes meaning. Each
manifest has its own record, named by its digest, in the AR4a clone's ``.git``:
``.git/lovspor-release-manifest-signatures/<release_manifest_sha256>.sig``. A
clone is not one transaction's for good (it is chosen by batch and path, and a
rolled-back proposal makes room for another), so one shared file would let a
later signing replace an earlier publication's evidence; a record per digest
cannot. Records are **create-only**: :func:`sign_release_manifest` writes a
private ``.next`` file, syncs it and renames it into place under the clone's
lock, only when no record is there. Signing the same manifest again returns the
record when it holds exactly the new signature (an Ed25519 SSHSIG over the same
bytes with the same key is the same bytes); any other existing record is never
replaced (``manifest_signature_exists``). The manifest field ``signature`` keeps
its v1 constant: the manifest bytes embed no signature. Publishing the
signature with the commit, so that a reader or an auditor can verify it, is
AR6b's evidence contract; until then only the runner, which holds the clone,
can, and a clone that is gone takes its evidence with it (recovery then fails
closed).

**How it binds.** The manifest names the repository, the path and its base
commit, the plan, the batch and its sequence, the quarantine set, the policy,
every document and every other file. The signature covers all of that. The
transaction cannot be named inside the manifest (the transaction id is the digest
of content that names the manifest), so it is bound the other way: the verifier
requires the signed bytes to be the transaction's manifest by digest and every
field the two share to agree.

**The verifier** (:func:`verify_manifest_signature`) is the only one; the
authorization, the final check before the send and recovery all use its rules. It
requires, each refusal named: a signature at all; bytes that are the
transaction's manifest, canonical and readable; each binding equal to the
transaction's, the sealed plan's policy and the configured repository; and an
SSHSIG that ``ssh-keygen -Y verify`` accepts for a key the trust root lists as
the configured bot, in ``lovspor-forarbeider-release``, unrevoked and inside its
validity window at the time given (:func:`~lovspor.forarbeider.policy_trust.check_signature`).
Recovery alone asks about a publication that already happened, through
:func:`verify_published_manifest_signature`: a key revoked since is then judged
as unrevoked (:func:`~lovspor.forarbeider.policy_trust.check_historical_signature`),
because an untimed revocation is an authorization question, never an integrity
failure (#1040). The authorization and the final check before the send never use it.
No owner key is involved; nothing here invents cryptography.
"""

import json
import os
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

from pydantic import ValidationError

from lovspor.forarbeider import publication_stage
from lovspor.forarbeider.corpus_leaves import directory, read_leaf, write_leaf
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.policy_trust import (
    RELEASE_NAMESPACE,
    SignatureCheck,
    SignedBytes,
    TrustRoot,
    check_historical_signature,
    check_signature,
)
from lovspor.forarbeider.publication_models import PublicationTransaction, ReleaseManifestFile
from lovspor.forarbeider.publication_path_b import Signer
from lovspor.forarbeider.release_lock import recovered_lock
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.version_release_models import PolicyReference

SIGNATURES = ".git/lovspor-release-manifest-signatures"
_DIRECTORY = Path(SIGNATURES).name
_DIGEST = re.compile(r"[0-9a-f]{64}")


def signature_path(manifest_sha256: str) -> str:
    """The clone-relative record of the signature on the manifest with this digest."""
    return f"{SIGNATURES}/{manifest_sha256}.sig"


class ManifestClaim(NamedTuple):
    """What the manifest must be: this transaction's, under this policy, for this bot."""

    transaction: PublicationTransaction
    policy: PolicyReference | None
    repository: str
    principal: str


class ManifestSignature(NamedTuple):
    """The verifier's answer: why it fails, empty when it verifies."""

    reasons: tuple[str, ...]
    signature_sha256: str | None
    fingerprint: str | None

    @property
    def verified(self) -> bool:
        return not self.reasons


def _refused(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.RELEASE_NOT_ELIGIBLE, detail)


# --- the detached signature, kept beside the journal ------------------------------------------


def manifest_bytes(clone: Path, transaction: PublicationTransaction) -> bytes:
    """The proposed manifest's bytes as the clone holds them; any other bytes refuse.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible: manifest_bytes``.
    """
    content = transaction.content
    try:
        data = publication_stage.read_file(clone, content.release_manifest_path)
    except (OSError, ForarbeiderRefusedError) as error:
        raise _refused("manifest_bytes") from error
    if sha256(data).hexdigest() != content.release_manifest_sha256:
        raise _refused("manifest_bytes")
    return data


def signature_name(manifest_sha256: str) -> str:
    """The record's name for the manifest with this digest.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible: manifest_signature_name``.
    """
    return _name(manifest_sha256)


def _name(manifest_sha256: str) -> str:
    if not _DIGEST.fullmatch(manifest_sha256):
        raise _refused("manifest_signature_name")
    return f"{manifest_sha256}.sig"


@contextmanager
def _records(clone: Path, create: bool) -> Iterator[int]:
    """The private directory of signature records, made on first use when ``create``."""
    with directory(clone / ".git", "manifest_signature") as git:
        if create:
            with suppress(FileExistsError):
                os.mkdir(_DIRECTORY, 0o700, dir_fd=git)
        with directory(Path(_DIRECTORY), "manifest_signature", git) as records:
            yield records


def renamed(records: int, name: str) -> None:
    """The step that makes a record visible: one rename (a test may stand in to crash)."""
    os.replace(f"{name}.next", name, src_dir_fd=records, dst_dir_fd=records)


def _created(records: int, name: str, signature: bytes) -> None:
    write_leaf(records, f"{name}.next", signature, "manifest_signature")
    descriptor = os.open(f"{name}.next", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=records)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    renamed(records, name)
    os.fsync(records)


def _existing(records: int, name: str) -> bytes | None:
    try:
        return read_leaf(records, name, "manifest_signature")
    except FileNotFoundError:
        return None


def sign_release_manifest(
    clone: Path, transaction: PublicationTransaction, signer: Signer
) -> bytes:
    """§9.3 step 4: sign the prepared manifest's exact bytes and record it, create-only.

    Only a ``prepared`` journal of exactly this transaction, whose read-back
    still proves every byte, is signed. The record is named by the manifest's
    digest and written under the clone's lock; a record already there is kept
    when it is exactly this signature and never replaced otherwise.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible: manifest_not_prepared``,
            ``manifest_bytes`` or ``manifest_signature_exists``; the read-back's own
            refusals; ``corpus_locked`` while another process holds the clone;
            ``unsafe_output_path``.
    """
    name = _name(transaction.content.release_manifest_sha256)
    with recovered_lock(clone):
        journal = publication_stage.pending_journal(clone)
        if journal is None or journal.state != "prepared" or journal.transaction != transaction:
            raise _refused("manifest_not_prepared")
        publication_stage.verify_proposal(clone, transaction)
        signature = signer.sign(manifest_bytes(clone, transaction), RELEASE_NAMESPACE)
        record_signature(clone, name, signature)
    return signature


def record_signature(clone: Path, name: str, signature: bytes) -> None:
    """Create the record ``name`` once; an existing one is kept only when it is ``signature``.

    The caller holds the clone's lock. Shared by the release and the withdrawal manifests
    (FC9 slice 2), whose digests, and so whose names, never coincide.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible: manifest_signature_exists``.
    """
    with _records(clone, create=True) as records:
        held = _existing(records, name)
        if held is None:
            _created(records, name, signature)
        elif held != signature:
            raise _refused("manifest_signature_exists")


def held_signature(clone: Path, manifest_sha256: str) -> bytes | None:
    """The recorded signature on the manifest with this digest, ``None`` when there is none.

    Raises:
        ForarbeiderRefusedError: ``unsafe_output_path`` for a link, a file others
            can write or one over the size bound; ``manifest_signature_name`` for a
            digest that is not one.
    """
    name = _name(manifest_sha256)
    try:
        with _records(clone, create=False) as records:
            return _existing(records, name)
    except FileNotFoundError:
        return None


# --- the one verifier ---------------------------------------------------------------------------


def parsed_manifest(manifest: bytes) -> ReleaseManifestFile | str:
    """The manifest in its canonical bytes, or why these bytes are not one."""
    try:
        found = ReleaseManifestFile.model_validate_json(manifest)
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


def _binding_reasons(found: ReleaseManifestFile, claim: ManifestClaim) -> list[str]:
    content = claim.transaction.content
    others = tuple(item for item in content.files if item.role != "release_manifest")
    pairs = (
        ("manifest_repository_mismatch", found.repository, claim.repository),
        ("manifest_publication_mismatch", found.publication, content.publication),
        ("manifest_plan_mismatch", found.plan_id, content.plan_id),
        (
            "manifest_batch_mismatch",
            (found.batch_id, found.batch_sequence),
            (content.batch_id, content.batch_sequence),
        ),
        ("manifest_quarantine_mismatch", found.quarantine_sha256, content.quarantine_sha256),
        ("manifest_documents_mismatch", found.documents, content.documents),
        ("manifest_files_mismatch", found.files, others),
    )
    reasons = [reason for reason, have, want in pairs if have != want]
    if claim.policy is None or found.policy != claim.policy:
        reasons.append("manifest_policy_mismatch")
    return reasons


def _content_reasons(manifest: bytes, claim: ManifestClaim) -> list[str]:
    content = claim.transaction.content
    reasons = []
    if sha256(manifest).hexdigest() != content.release_manifest_sha256:
        reasons.append("manifest_digest_not_the_transactions")
    if _repository(manifest) not in (claim.repository, None):
        return [*reasons, "manifest_repository_mismatch"]
    found = parsed_manifest(manifest)
    if isinstance(found, str):
        return [*reasons, found]
    return reasons + _binding_reasons(found, claim)


def verify_manifest_signature(
    claim: ManifestClaim,
    signed: SignedBytes,
    root: TrustRoot,
    at: datetime,
) -> ManifestSignature:
    """Whether ``signed`` is the bot's genuine signature on the transaction's manifest at ``at``."""
    return _judged(claim, signed, lambda: check_signature(root, signed, RELEASE_NAMESPACE, at))


def verify_published_manifest_signature(
    claim: ManifestClaim,
    signed: SignedBytes,
    root: TrustRoot,
    at: datetime,
) -> ManifestSignature:
    """:func:`verify_manifest_signature` for a publication that already happened (#1040).

    Recovery only: a key revoked since is judged as unrevoked
    (:func:`~lovspor.forarbeider.policy_trust.check_historical_signature`).
    """
    return _judged(
        claim, signed, lambda: check_historical_signature(root, signed, RELEASE_NAMESPACE, at)
    )


def _judged(
    claim: ManifestClaim, signed: SignedBytes, verify: Callable[[], SignatureCheck]
) -> ManifestSignature:
    if not signed.signature:
        return ManifestSignature(("manifest_signature_missing",), None, None)
    return signed_by_bot(_content_reasons(signed.message, claim), claim.principal, signed, verify)


def signed_by_bot(
    reasons: list[str],
    principal: str,
    signed: SignedBytes,
    verify: Callable[[], SignatureCheck],
) -> ManifestSignature:
    """``reasons`` plus the key's: ``verify`` must accept the bot ``principal``'s signature."""
    digest = sha256(signed.signature).hexdigest()
    check = verify()
    entry = check.entry
    if not check.verified:
        reasons.append(f"manifest_signature:{check.reason}")
    elif entry is None or entry.role != "bot_execution" or entry.principal != principal:
        reasons.append("manifest_signature:not_the_bot")
    fingerprint = entry.fingerprint if check.verified and entry is not None else None
    return ManifestSignature(tuple(sorted(set(reasons))), digest, fingerprint)


def verify_proposed(
    clone: Path, claim: ManifestClaim, root: TrustRoot, at: datetime
) -> ManifestSignature:
    """The verifier on the proposed bytes: the clone's manifest and its own signature record."""
    try:
        held = held_signature(clone, claim.transaction.content.release_manifest_sha256)
    except ForarbeiderRefusedError:
        return ManifestSignature(("manifest_signature_unreadable",), None, None)
    try:
        manifest = manifest_bytes(clone, claim.transaction)
    except ForarbeiderRefusedError:
        return ManifestSignature(("manifest_bytes_not_the_proposal",), None, None)
    return verify_manifest_signature(claim, SignedBytes(manifest, held or b""), root, at)
