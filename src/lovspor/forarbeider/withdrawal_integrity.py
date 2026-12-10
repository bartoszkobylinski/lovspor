"""FC9 withdrawal v2, slice 2 (L5): the integrity and authorization of a withdrawal commit (#738).

**Integrity** (§9.3a 2a, the withdrawal commit class, decision D-E): a remote
commit is this withdrawal's publication, byte for byte, iff

- ``ancestry``: its one parent is the base;
- ``signature_class``: it is path A and GitHub verified it for the pinned App
  (``github_app``); a withdrawal is never published on path B;
- ``message``: its headline and body are exactly the transaction's
  (:func:`~lovspor.forarbeider.publication_path_a.withdrawal_headline`,
  :func:`~lovspor.forarbeider.publication_path_a.withdrawal_body`);
- ``files``: its changed paths are exactly the transaction's files plus
  ``withdrawals/<sha>.sig`` and ``withdrawals/<sha>.instruction.sig``; every
  written file hashes to its digest and every removal is a deletion (``None``);
- ``withdrawal_manifest``: one ``withdrawals/<sha>.json``, the transaction's,
  whose bytes hash to the digest its path names, parse as a canonical
  :class:`~lovspor.forarbeider.withdrawal_models.WithdrawalManifestFile` of
  this publication and instruction, and list exactly the transaction's other
  files;
- ``ar6_withdrawal_manifest_signature``: the bot's signature published beside
  the manifest verifies (the L3 verifier,
  :func:`~lovspor.forarbeider.withdrawal_manifest_signature.verify_withdrawal_manifest_signature`);
- ``instruction_signature``: the owner signature published beside it is the
  one the transaction binds and verifies, against the trust root, the
  instruction the manifest carries, which is the transaction's.

Both signatures are judged as of the attempt (else the remote event), with a
key revoked *since* judged as unrevoked, exactly as a release's recovery
integrity (#1040): the untimed revocation decides the authorization instead.
This is recovery only; every live gate refuses a revoked key. Everything is read
from the commit itself, never from the runner's clone.

**Authorization** (§9.3a 2b), from the attempt record as for a release
(:func:`~lovspor.forarbeider.publication_integrity.authorization`): the
withdrawal's own policy is the owner's instruction (with the revocations the
caller offers, those signed by then), its remediation authorization, and the
STOP chain (an owner STOP holds only when the authorization permits
``owner_stop``). A key revoked in the trust root carries no time
(``authorization_unknown``); a missing ``prepared_to_send`` record or remote
event is ``authorization_unknown``; an attempt a record refuses or
denies published nothing (``unauthorized``, ``attempt_failed``); otherwise the
remediation held at the attempt and at the event within the clock uncertainty,
or it did not.

A receipt of this class (:func:`withdrawal_receipt`) is what lets release
recovery tell a receipted withdrawal from a foreign commit.
"""

from datetime import datetime, timedelta
from functools import partial
from hashlib import sha256
from typing import Final, NamedTuple

from pydantic import ValidationError

from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_trust import (
    POLICY_NAMESPACE,
    RELEASE_NAMESPACE,
    SignedBytes,
    TrustRoot,
    check_historical_signature,
)
from lovspor.forarbeider.publication_execution_models import AttemptRecord
from lovspor.forarbeider.publication_integrity import (
    ManifestSignatureFinding,
    Verdict,
    _check,
    _known_by,
    _missing,
    _untimed_revocation,
)
from lovspor.forarbeider.publication_models import (
    WITHDRAWAL_FILE,
    WithdrawalTransaction,
    instruction_signature_path,
    withdrawal_signature_path,
)
from lovspor.forarbeider.publication_path_a import withdrawal_body, withdrawal_headline
from lovspor.forarbeider.publication_recovery_models import (
    CLOCK_UNCERTAINTY_SECONDS,
    IntegrityCheck,
    RecoveryReceipt,
)
from lovspor.forarbeider.publication_remote import RemoteCommit
from lovspor.forarbeider.release_control import ControlRequest, verify_control
from lovspor.forarbeider.release_control_models import ReleaseControl
from lovspor.forarbeider.release_signed import RecordSpec, owner_record_checked
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.withdrawal_authorize import WithdrawalAuthorizationInputs
from lovspor.forarbeider.withdrawal_manifest_signature import (
    WithdrawalManifestClaim,
    parsed_withdrawal_manifest,
    verify_published_withdrawal_manifest_signature,
)
from lovspor.forarbeider.withdrawal_models import (
    WithdrawalInstruction,
    WithdrawalManifestFile,
    WithdrawalRevocation,
)
from lovspor.forarbeider.withdrawal_proposal import verified_instruction
from lovspor.forarbeider.withdrawal_remediation import (
    RemediationAuthorization,
    verified_remediation,
)

#: The integrity checks of a withdrawal receipt, in order; a release receipt never has these.
WITHDRAWAL_CHECKS: Final = (
    "ancestry",
    "signature_class",
    "message",
    "files",
    "withdrawal_manifest",
    "ar6_withdrawal_manifest_signature",
    "instruction_signature",
)
_UNCERTAINTY: Final = timedelta(seconds=CLOCK_UNCERTAINTY_SECONDS)


class WithdrawalIntegrity(NamedTuple):
    """Every integrity check, and the bot signature finding the receipt names."""

    checks: tuple[IntegrityCheck, ...]
    signature: ManifestSignatureFinding


# --- integrity ---------------------------------------------------------------------------------


def ours(commit: RemoteCommit, transaction: WithdrawalTransaction) -> bool:
    """Whether the commit names this withdrawal: its headline and body are the transaction's."""
    named = (withdrawal_headline(transaction), withdrawal_body(transaction))
    return (commit.headline, commit.body) == named


def _companions(transaction: WithdrawalTransaction) -> set[str]:
    manifest = transaction.content.withdrawal_manifest_sha256
    return {withdrawal_signature_path(manifest), instruction_signature_path(manifest)}


def _files(commit: RemoteCommit, transaction: WithdrawalTransaction) -> list[str]:
    """Exactly the transaction's files and both signatures; written bytes, removals deleted."""
    wanted = {item.path: item.sha256 for item in transaction.content.files}
    if set(commit.files) != set(wanted) | _companions(transaction):
        return ["files_not_the_proposal"]
    reasons = []
    for path, digest in wanted.items():
        data = commit.files[path]
        if digest is None and data is not None:
            reasons.append("removal_not_deleted")
        elif digest is not None and (data is None or sha256(data).hexdigest() != digest):
            reasons.append("file_bytes_not_the_proposal")
    return sorted(set(reasons))


def _manifest_file(
    commit: RemoteCommit, transaction: WithdrawalTransaction
) -> WithdrawalManifestFile | str:
    content = transaction.content
    manifests = [path for path in commit.files if WITHDRAWAL_FILE.fullmatch(path)]
    raw = commit.files.get(content.withdrawal_manifest_path)
    if manifests != [content.withdrawal_manifest_path] or raw is None:
        return "manifest_not_the_one_withdrawal_file"
    # The transaction's path names its digest (its own validator): bytes of that digest
    # sit at their digest path.
    if sha256(raw).hexdigest() != content.withdrawal_manifest_sha256:
        return "manifest_digest_mismatch"
    return parsed_withdrawal_manifest(raw)


def _manifest(commit: RemoteCommit, transaction: WithdrawalTransaction) -> list[str]:
    found = _manifest_file(commit, transaction)
    if isinstance(found, str):
        return [found]
    content = transaction.content
    others = tuple(item for item in content.files if item.role != "withdrawal_manifest")
    pairs = (
        ("manifest_publication_mismatch", found.publication, content.publication),
        ("manifest_instruction_mismatch", found.instruction_sha256, content.instruction_sha256),
        ("manifest_document_mismatch", found.instruction.document_id, content.document_id),
        ("manifest_files_not_the_transactions", found.files, others),
    )
    return [reason for reason, have, want in pairs if have != want]


def _signature_class(commit: RemoteCommit, transaction: WithdrawalTransaction) -> list[str]:
    reasons = list(commit.signature_reasons)
    if transaction.content.publication.path != "A":
        reasons.append("withdrawal_not_path_a")
    return reasons


def manifest_signature_check(
    commit: RemoteCommit, inputs: WithdrawalAuthorizationInputs, trust: tuple[TrustRoot, datetime]
) -> ManifestSignatureFinding:
    """The published withdrawal manifest carries the bot's signature published beside it."""
    name: Final = "ar6_withdrawal_manifest_signature"
    content = inputs.transaction.content
    raw = commit.files.get(content.withdrawal_manifest_path)
    published = commit.files.get(withdrawal_signature_path(content.withdrawal_manifest_sha256))
    if raw is None or not published:
        missing = "manifest_not_published" if raw is None else "manifest_signature_not_published"
        return ManifestSignatureFinding(_check(name, [missing]), None)
    settings = inputs.settings
    claim = WithdrawalManifestClaim(inputs.transaction, settings.repository, settings.bot_principal)
    root, at = trust
    signed = SignedBytes(raw, published)
    found = verify_published_withdrawal_manifest_signature(claim, signed, root, at)
    return ManifestSignatureFinding(_check(name, list(found.reasons)), found)


def _instruction_reasons(
    commit: RemoteCommit, transaction: WithdrawalTransaction, trust: tuple[TrustRoot, datetime]
) -> list[str]:
    content = transaction.content
    published = commit.files.get(instruction_signature_path(content.withdrawal_manifest_sha256))
    if not published:
        return ["instruction_signature_not_published"]
    if sha256(published).hexdigest() != content.instruction_signature_sha256:
        return ["instruction_signature_not_the_transactions"]
    found = _manifest_file(commit, transaction)
    if isinstance(found, str):
        return ["instruction_not_readable_from_the_manifest"]
    record = canonical_text(found.instruction).encode()
    root, at = trust
    spec = RecordSpec(WithdrawalInstruction, POLICY_NAMESPACE)
    offered = SignedRecord(record, published)
    check = owner_record_checked(offered, spec, at, partial(check_historical_signature, root))
    if check.status != "verified":
        return [f"instruction_signature:{','.join(check.reasons) or check.status}"]
    if not check.record_sha256 == found.instruction_sha256 == content.instruction_sha256:
        return ["instruction_not_the_manifests"]
    return []


def integrity(
    commit: RemoteCommit, inputs: WithdrawalAuthorizationInputs, trust: tuple[TrustRoot, datetime]
) -> WithdrawalIntegrity:
    """Every check of the withdrawal commit class, each passed or failed, never unchecked."""
    transaction = inputs.transaction
    base = transaction.content.publication.base_commit
    message = [] if ours(commit, transaction) else ["message_not_the_transactions"]
    finding = manifest_signature_check(commit, inputs, trust)
    checks = (
        _check("ancestry", [] if commit.parents == (base,) else ["parent_not_the_base"]),
        _check("signature_class", _signature_class(commit, transaction)),
        _check("message", message),
        _check("files", _files(commit, transaction)),
        _check("withdrawal_manifest", _manifest(commit, transaction)),
        finding.check,
        _check("instruction_signature", _instruction_reasons(commit, transaction, trust)),
    )
    return WithdrawalIntegrity(checks, finding)


# --- authorization -----------------------------------------------------------------------------


def _signed_by(record: SignedRecord, at: datetime) -> bool:
    """Whether a revocation was signed by ``at``; one whose time cannot be read is kept."""
    try:
        return WithdrawalRevocation.model_validate_json(record.record).signed_at <= at
    except ValidationError:
        return True


def _instruction(
    inputs: WithdrawalAuthorizationInputs, root: TrustRoot, at: datetime
) -> WithdrawalInstruction | None:
    withdrawal = inputs.publication.withdrawal
    revocations = tuple(r for r in withdrawal.revocations if _signed_by(r, at))
    request = withdrawal._replace(root=root, checked_at=at, revocations=revocations)
    try:
        record, digest = verified_instruction(request)
    except ForarbeiderRefusedError:
        return None
    return record if digest == inputs.transaction.content.instruction_sha256 else None


def _remediation(
    inputs: WithdrawalAuthorizationInputs, root: TrustRoot, at: datetime
) -> RemediationAuthorization | None:
    content = inputs.transaction.content
    offered = inputs.publication.remediation
    try:
        record, digest = verified_remediation(root, offered, content.instruction_sha256, at)
    except ForarbeiderRefusedError:
        return None
    return record if digest == content.remediation_sha256 else None


def held_at(inputs: WithdrawalAuthorizationInputs, root: TrustRoot, at: datetime) -> bool:
    """Whether the instruction, its remediation and the STOP chain let the withdrawal at ``at``."""
    instruction = _instruction(inputs, root, at)
    remediation = _remediation(inputs, root, at)
    if instruction is None or remediation is None:
        return False
    history = _known_by(inputs.control, ReleaseControl, at)
    control = ControlRequest(history, instruction.policy.policy_id, at)
    evidence = verify_control(control, root)
    passable = evidence.status == "verified" and "owner_stop" in remediation.permits_under
    return evidence.state == "not_stopped" or passable


def _attempt(
    records: list[AttemptRecord], transaction: WithdrawalTransaction
) -> AttemptRecord | None:
    """The last ``prepared_to_send`` naming the manifest the commit carries, on its base.

    The last, never the first: after a refused attempt and a re-send, the
    authorization is judged at the attempt that could have published.
    """
    content = transaction.content
    wanted = (content.withdrawal_manifest_sha256, content.publication.base_commit)
    found = None
    for record in records:
        same = (record.release_manifest_sha256, record.base_commit) == wanted
        if record.state == "prepared_to_send" and same:
            found = record
    return found


def _failed(records: list[AttemptRecord], attempt: AttemptRecord) -> bool:
    """Whether a record refuses or denies the attempt: it published nothing (review round 3).

    A refusal is GitHub's or the pre-mutation recheck's answer, or recovery's
    ``recovered_not_sent``/``recovered_not_published``; a commit seen after it
    is not that attempt's, whatever else holds.
    """
    return any(
        r.attempt_id == attempt.attempt_id and r.state in ("refused", "denied") for r in records
    )


def _refuted(
    inputs: WithdrawalAuthorizationInputs,
    root: TrustRoot,
    records: list[AttemptRecord],
    attempt: AttemptRecord,
) -> str | None:
    """Why the attempt shows the commit unauthorized: it failed, or the remediation lapsed."""
    if _failed(records, attempt):
        return "attempt_failed"
    if not held_at(inputs, root, attempt.recorded_at):
        return "remediation_not_valid_at_attempt"
    return None


def authorization(
    inputs: WithdrawalAuthorizationInputs,
    root: TrustRoot,
    records: list[AttemptRecord],
    event_at: datetime | None,
) -> Verdict:
    """§9.3a 2b for a withdrawal: authorized, unauthorized or unknown, with its reasons."""
    attempt = _attempt(records, inputs.transaction)
    if _untimed_revocation(root):
        return Verdict("authorization_unknown", ("untimed_key_revocation",), attempt)
    if attempt is not None and (refuted := _refuted(inputs, root, records, attempt)):
        return Verdict("unauthorized", (refuted,), attempt)
    missing = _missing(attempt, event_at)
    if missing or event_at is None:
        return Verdict("authorization_unknown", missing, attempt)
    samples = [held_at(inputs, root, event_at + k * _UNCERTAINTY) for k in (-1, 0, 1)]
    if all(samples):
        return Verdict("authorized", (), attempt)
    if not any(samples):
        return Verdict("unauthorized", ("remediation_not_valid_at_publication",), attempt)
    return Verdict("authorization_unknown", ("within_clock_uncertainty",), attempt)


# --- the receipt class -------------------------------------------------------------------------


def withdrawal_receipt(receipt: RecoveryReceipt) -> bool:
    """Whether ``receipt`` records a verified, authorized withdrawal commit.

    Only ``published_authorized``: a withdrawal its own recovery halted on
    (unknown or unauthorized) is never one release recovery may pass over.
    """
    names = tuple(check.name for check in receipt.integrity_checks)
    authorized = receipt.classification == "published_authorized"
    return receipt.published and authorized and names == WITHDRAWAL_CHECKS


def _carries_exactly(commit: RemoteCommit, manifest: WithdrawalManifestFile, sha: str) -> bool:
    """The commit changes exactly the manifest's files, itself and both signatures, bytewise."""
    wanted: dict[str, str | None] = {item.path: item.sha256 for item in manifest.files}
    wanted[f"withdrawals/{sha}.json"] = sha
    companions = {withdrawal_signature_path(sha), instruction_signature_path(sha)}
    if set(commit.files) != set(wanted) | companions:
        return False
    for path, digest in wanted.items():
        data = commit.files[path]
        if (data is None) != (digest is None):
            return False
        if data is not None and sha256(data).hexdigest() != digest:
            return False
    return True


def _owner_signed(
    commit: RemoteCommit,
    manifest: WithdrawalManifestFile,
    sha: str,
    trust: tuple[TrustRoot, datetime],
) -> bool:
    """The owner's signature published beside the manifest verifies its instruction, as of then."""
    published = commit.files.get(instruction_signature_path(sha))
    if not published:
        return False
    root, at = trust
    record = canonical_text(manifest.instruction).encode()
    spec = RecordSpec(WithdrawalInstruction, POLICY_NAMESPACE)
    offered = SignedRecord(record, published)
    check = owner_record_checked(offered, spec, at, partial(check_historical_signature, root))
    return check.status == "verified" and check.record_sha256 == manifest.instruction_sha256


def _shaped(commit: RemoteCommit, receipt: RecoveryReceipt, sha: str) -> bool:
    """Path A, verified by GitHub for the App, on the receipt's parent, with its headline."""
    return (
        receipt.commit == commit.oid
        and not commit.signature_reasons
        and commit.parents == (receipt.parent,)
        and commit.headline == f"forarbeider withdrawal {sha}"
    )


def withdrawal_commit_holds(
    commit: RemoteCommit, receipt: RecoveryReceipt, root: TrustRoot, principal: str
) -> bool:
    """Whether the remote ``commit`` itself is the withdrawal ``receipt`` names, re-derived.

    Never the receipt alone; from the commit itself: path A, verified by GitHub
    for the App, its parent and headline; the manifest at its digest
    (canonical), of path A on that parent; exactly the manifest's files, the
    manifest and both signatures changed, written bytes at their digests and
    removals deleted; the bot's signature on the manifest and the owner's on its
    instruction, each judged as of the attempt as for any recovery (#1040).
    """
    sha = receipt.release_manifest_sha256
    raw = commit.files.get(f"withdrawals/{sha}.json")
    signature = commit.files.get(withdrawal_signature_path(sha))
    at = receipt.attempt_at or receipt.remote_event_at
    if raw is None or not signature or at is None or not _shaped(commit, receipt, sha):
        return False
    manifest = parsed_withdrawal_manifest(raw)
    if sha256(raw).hexdigest() != sha or isinstance(manifest, str):
        return False
    publication = manifest.publication
    if publication.path != "A" or (publication.base_commit,) != commit.parents:
        return False
    if not _carries_exactly(commit, manifest, sha):
        return False
    if not _owner_signed(commit, manifest, sha, (root, at)):
        return False
    check = check_historical_signature(root, SignedBytes(raw, signature), RELEASE_NAMESPACE, at)
    entry = check.entry
    return check.verified and entry is not None and entry.principal == principal


def spent_on(commit: RemoteCommit, receipt: RecoveryReceipt, spends: dict[str, str]) -> bool:
    """Whether a witnessed remediation spend accounts the receipt's transaction for this commit.

    Review P2-2: anchoring proves a receipt's chain, never its classification.
    The ledger's witnessed spend is the pipeline's own evidence that the
    owner's remediation authorization was verified for this transaction, and
    it must name the instruction the commit's manifest carries.
    """
    raw = commit.files.get(f"withdrawals/{receipt.release_manifest_sha256}.json")
    manifest = parsed_withdrawal_manifest(raw) if raw is not None else "manifest_missing"
    if isinstance(manifest, str):
        return False
    return spends.get(receipt.transaction_id) == manifest.instruction_sha256


def receipted_withdrawals(receipts: list[RecoveryReceipt]) -> frozenset[str]:
    """The commits a verified withdrawal receipt on record already accounts for."""
    return frozenset(r.commit for r in receipts if withdrawal_receipt(r))
