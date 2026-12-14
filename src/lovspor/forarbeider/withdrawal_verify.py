"""FC9 slice 3: a withdrawal commit verified from the remote alone (#738).

The independent reader's check of a withdrawal commit, as
:func:`~lovspor.forarbeider.publication_attestation.derive_facts` is for a
release. It reads only the commit and the owner's trust root: never a
receipt, the runner's workspace, its attempt records or its ledger. So it
proves what was published and who signed it, never that the runner was
authorized to publish it (``authorization_at_publication`` stays runner-only,
AR8).

A withdrawal commit holds when:

- GitHub verified it for the App (path A), on one parent;
- it changes exactly one ``withdrawals/<sha256>.json``, named by its digest,
  canonical, whose tombstones are its instruction's
  (:func:`~lovspor.forarbeider.withdrawal_register.agrees`);
- the manifest is the configured publication's, on the commit's parent, and
  the headline names it;
- the commit changes exactly the manifest's files, the manifest and both
  signatures, with written bytes at their digests and removals deleted;
- the owner's signature verifies the instruction and the bot's the manifest,
  each judged at ``at`` (the audit time: fail-closed, as for releases);
- the register it writes is canonical and holds every tombstone of the
  manifest.

The register's history (each withdrawal adds exactly its own tombstones) is
the walk's to check, across commits: :func:`folded`.
"""

from datetime import datetime
from hashlib import sha256
from typing import NamedTuple

from pydantic import ValidationError

from lovspor.forarbeider.policy_trust import RELEASE_NAMESPACE, SignedBytes
from lovspor.forarbeider.publication_attestation import Expected, bot_signer
from lovspor.forarbeider.publication_models import (
    REGISTER_FILE,
    WITHDRAWAL_FILE,
    withdrawal_signature_path,
)
from lovspor.forarbeider.publication_remote import RemoteCommit
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.withdrawal_integrity import carries_exactly, owner_signed
from lovspor.forarbeider.withdrawal_manifest_signature import parsed_withdrawal_manifest
from lovspor.forarbeider.withdrawal_models import TombstoneRegister, WithdrawalManifestFile
from lovspor.forarbeider.withdrawal_register import agrees


class WithdrawalFacts(NamedTuple):
    """What a verified withdrawal commit states, each proved from the commit."""

    commit: str
    parent: str
    manifest_sha256: str
    instruction_sha256: str
    #: The manifest's own tombstones, by id, sorted.
    tombstone_ids: tuple[str, ...]
    #: Every tombstone the register after the commit holds, by id.
    register_ids: frozenset[str]
    register_sha256: str


def is_withdrawal(commit: RemoteCommit) -> bool:
    """Whether ``commit`` writes or removes any withdrawal manifest."""
    return any(WITHDRAWAL_FILE.fullmatch(path) for path in commit.files)


def _manifest_of(commit: RemoteCommit) -> tuple[str, bytes, WithdrawalManifestFile] | str:
    found = [path for path in commit.files if WITHDRAWAL_FILE.fullmatch(path)]
    raw = commit.files.get(found[0]) if len(found) == 1 else None
    if raw is None:
        return "manifest_not_the_one_withdrawal_file"
    sha = found[0][len("withdrawals/") : -len(".json")]
    if sha256(raw).hexdigest() != sha:
        return "manifest_digest_mismatch"
    manifest = parsed_withdrawal_manifest(raw)
    if isinstance(manifest, str):
        return manifest
    return (sha, raw, manifest) if agrees(manifest) else "manifest_self_contradictory"


def _register_of(commit: RemoteCommit) -> TombstoneRegister | None:
    raw = commit.files.get(REGISTER_FILE)
    if raw is None:
        return None
    try:
        register = TombstoneRegister.model_validate_json(raw)
    except ValidationError:
        return None
    return register if canonical_text(register).encode() == raw else None


def _shape_reasons(
    commit: RemoteCommit, manifest: WithdrawalManifestFile, sha: str, expected: Expected
) -> list[str]:
    settings = expected.settings
    publication = manifest.publication
    checks = (
        ("manifest_not_the_configured_publication", publication.path != settings.path),
        ("manifest_base_not_the_parent", (publication.base_commit,) != commit.parents),
        ("message_not_the_manifests", commit.headline != f"forarbeider withdrawal {sha}"),
        ("changed_files_not_the_manifests", not carries_exactly(commit, manifest, sha)),
    )
    return [reason for reason, failed in checks if failed]


def _signature_reasons(
    commit: RemoteCommit,
    found: tuple[str, bytes, WithdrawalManifestFile],
    expected: Expected,
    at: datetime,
) -> list[str]:
    sha, raw, manifest = found
    reasons = (
        []
        if owner_signed(commit, manifest, sha, (expected.root, at))
        else ["instruction_signature"]
    )
    signature = commit.files.get(withdrawal_signature_path(sha)) or b""
    if not signature:
        return [*reasons, "manifest_signature_not_published"]
    trust = (expected.root, expected.settings.bot_principal, at)
    signer, _ = bot_signer(SignedBytes(raw, signature), RELEASE_NAMESPACE, trust)
    return reasons + [f"manifest_signature:{reason}" for reason in signer]


def withdrawal_facts(
    commit: RemoteCommit, expected: Expected, at: datetime
) -> tuple[WithdrawalFacts | None, tuple[str, ...]]:
    """Every remote fact of the withdrawal ``commit``, from the commit alone, or why not."""
    reasons = [f"commit_signature:{r}" for r in commit.signature_reasons]
    found = _manifest_of(commit) if len(commit.parents) == 1 else "commit_not_one_parent"
    if isinstance(found, str):
        return None, (*reasons, found)
    sha, _, manifest = found
    reasons += _shape_reasons(commit, manifest, sha, expected)
    reasons += _signature_reasons(commit, found, expected, at)
    register = _register_of(commit)
    own = tuple(sorted(item.tombstone_id for item in manifest.tombstones))
    held = frozenset(item.tombstone_id for item in register.tombstones) if register else frozenset()
    if register is None or not held >= set(own):
        reasons.append("register_not_the_manifests")
    if reasons:
        return None, tuple(reasons)
    raw_register = commit.files[REGISTER_FILE] or b""
    facts = (commit.oid, commit.parents[0], sha, manifest.instruction_sha256, own, held)
    return WithdrawalFacts(*facts, sha256(raw_register).hexdigest()), ()


def folded(older: WithdrawalFacts, newer: WithdrawalFacts) -> bool:
    """Whether ``newer``'s register is ``older``'s plus exactly ``newer``'s own tombstones.

    ``older`` is the previous withdrawal of the walk, so no commit in between
    may have changed the register: releases never do (``release_touches_withdrawals``)
    and any other commit is an anomaly already.
    """
    own = set(newer.tombstone_ids)
    return not own & older.register_ids and newer.register_ids == older.register_ids | own
