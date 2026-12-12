"""AR7a: the records of an independently pinned witness log (#738, #1037; §9.9 AR7).

- :class:`LogBootstrap` is the owner's approval of one witness log, signed in
  the namespace ``lovspor-forarbeider-log``. Its canonical bytes' digest is the
  **log id**: the log is identified by what the owner approved (repository,
  purpose, a nonce, the witness keys that may sign its checkpoints and the
  authority that pins it), never by a signing key, a namespace or a directory.
  The genesis checkpoint follows from the log id, so approving the bootstrap
  approves the genesis.
- :class:`LogBootstrapV2` (AR7b-3, #1056) adds what v1 left to the witness:
  for the purpose :data:`QUARANTINE_PURPOSE` it names, under the owner's
  signature, the one quarantine ledger the log speaks for. It is mandatory
  there and absent for any other purpose. A v2 bootstrap is another record
  with another version, so its bytes, and its log id, are never a v1 log's:
  nothing is reinterpreted or migrated. :func:`parse_bootstrap` reads any
  version by its ``bootstrap_version``, and only canonical bytes of that
  version are accepted.
- :class:`LogBootstrapV3` (M9-2) adds, for the purpose
  :data:`PROTECTION_PURPOSE` pinned on a GitHub ref, the owner's bounded
  **expected pin protection** (:class:`PinProtectionDeclaration`): the pin
  repository, its two rulesets, the integrity ruleset's empty bypass list, the
  witness App as the writer ruleset's sole bypass actor, and a validity of at
  most :data:`MAX_DECLARATION_DAYS` days. It breaks the observer's bootstrap
  circle once (M9 design §4); it never authorizes a publication.
- :class:`Checkpoint` is one state of the log: its sequence (the number of
  entries, the tree size), the chained root over every entry, the entry it
  added and the digest of its predecessor. The witness signs it in the
  namespace ``lovspor-forarbeider-checkpoint``.

A signature proves who made a checkpoint, never that it is the newest or the
only one. Freshness and uniqueness come from the authority's pin
(:mod:`~lovspor.forarbeider.witness_checkpoint`).
"""

from datetime import timedelta
from hashlib import sha256
from typing import Annotated, Final, Literal, Self

from pydantic import AwareDatetime, Field, StringConstraints, TypeAdapter, model_validator

from lovspor.forarbeider.version_models import Digest, Frozen, NonBlank, canonical_text

BOOTSTRAP_VERSION: Final = "witness-log-bootstrap/1"
BOOTSTRAP_V2_VERSION: Final = "witness-log-bootstrap/2"
BOOTSTRAP_V3_VERSION: Final = "witness-log-bootstrap/3"
BOOTSTRAP_V4_VERSION: Final = "witness-log-bootstrap/4"
#: The purpose of a GitHub protection observer's log (AR7c-2's ``ANCHOR_PURPOSE``).
PROTECTION_PURPOSE: Final = "github_protection"
#: The longest an expected-protection declaration stays valid after it is signed.
MAX_DECLARATION_DAYS: Final = 7
#: The purpose whose logs speak for one quarantine ledger (AR7b-2's source log).
QUARANTINE_PURPOSE: Final = "publication_quarantine"
#: The ``anchors`` log: every AR5 anchor of every family (M9 design §4).
ANCHORS_PURPOSE: Final = "control_plane_anchors"
CHECKPOINT_VERSION: Final = "witness-checkpoint/1"
#: The one file of an authority commit: the pinned signed checkpoint.
PIN_FILE: Final = "checkpoint.json"
_ROOT_DOMAIN: Final = b"lovspor-witness-log/1\n"

Fingerprint = Annotated[str, StringConstraints(pattern=r"^SHA256:[A-Za-z0-9+/]{43}$")]
AuthorityRef = Annotated[
    str, StringConstraints(pattern=r"^refs/heads/witness/[a-z0-9][a-z0-9-]{0,62}$")
]
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
#: ``<owner>/<repository>`` on GitHub: one owner, one repository, never a URL or a path.
GitHubRepository = Annotated[
    str,
    StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$"),
]

Status = Literal[
    "verified",
    "pending_advance",
    "bootstrap_invalid",
    "authority_not_independent",
    "authority_unavailable",
    "authority_unsupported",
    "authority_not_monotonic",
    "authority_bootstrapping",
    "bootstrap_expired",
    "pin_missing",
    "pin_invalid",
    "pin_behind_known",
    "store_unavailable",
    "store_invalid",
    "store_rolled_back",
    "diverged",
    "unpinned_tail",
]
Standing = Literal["current", "stale", "conflicting", "unpinned", "invalid"]


class AuthorityLocator(Frozen):
    """Where the log's latest-state pin lives: one ref of one local bare Git authority."""

    kind: Literal["git_ref"] = "git_ref"
    remote: NonBlank
    ref: AuthorityRef


class GitHubRefLocator(Frozen):
    """A log pinned on one ref of a GitHub repository (M9, new logs only).

    The locator is part of the owner-signed bootstrap, so the log id covers it.
    It is read and moved by the GitHub pin authority (M9-2) when the caller
    supplies GitHub access; without it the log is ``authority_unsupported``.
    """

    kind: Literal["github_ref"] = "github_ref"
    repository: GitHubRepository
    ref: AuthorityRef


#: Either locator, by its ``kind``; a locator without one is refused.
AnyLocator = Annotated[AuthorityLocator | GitHubRefLocator, Field(discriminator="kind")]


class LogBootstrap(Frozen):
    """The owner-approved identity of one witness log."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_witness_log_bootstrap"] = "forarbeider_witness_log_bootstrap"
    bootstrap_version: Literal["witness-log-bootstrap/1"] = BOOTSTRAP_VERSION
    repository: NonBlank
    purpose: Slug
    nonce: Digest
    witness_keys: tuple[Fingerprint, ...] = Field(min_length=1)
    authority: AnyLocator

    @model_validator(mode="after")
    def _distinct(self) -> Self:
        if len(set(self.witness_keys)) != len(self.witness_keys):
            raise ValueError("each witness key is listed once")
        return self


class LogBootstrapV2(Frozen):
    """The owner-approved identity of one witness log, and the ledger it speaks for (#1056).

    ``quarantine_ledger_id`` is the one quarantine chain a
    :data:`QUARANTINE_PURPOSE` log includes. The owner signs it; no witness
    entry, caller or signature chooses it.
    """

    schema_version: Literal[2] = 2
    record_type: Literal["forarbeider_witness_log_bootstrap"] = "forarbeider_witness_log_bootstrap"
    bootstrap_version: Literal["witness-log-bootstrap/2"] = BOOTSTRAP_V2_VERSION
    repository: NonBlank
    purpose: Slug
    quarantine_ledger_id: NonBlank | None
    nonce: Digest
    witness_keys: tuple[Fingerprint, ...] = Field(min_length=1)
    authority: AnyLocator

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if len(set(self.witness_keys)) != len(self.witness_keys):
            raise ValueError("each witness key is listed once")
        if (self.purpose == QUARANTINE_PURPOSE) != (self.quarantine_ledger_id is not None):
            raise ValueError("a quarantine source log, and only one, names its ledger")
        return self


class PinProtectionDeclaration(Frozen):
    """The owner's expected protection of the pin repository, valid for a bounded time.

    The integrity ruleset forbids deletion, non-fast-forward updates and
    non-linear history, with no bypass actor at all; the writer ruleset
    restricts creations and updates, with the witness App as its only bypass
    actor. ``integrity_bypass_actors`` is always empty: it is written out so
    the owner signs it.
    """

    repository: GitHubRepository
    repository_id: int = Field(ge=1)
    integrity_ruleset: NonBlank
    writer_ruleset: NonBlank
    integrity_bypass_actors: tuple[int, ...] = Field(default=(), max_length=0)
    witness_app_id: int = Field(ge=1)
    signed_at: AwareDatetime
    bootstrap_valid_until: AwareDatetime

    @model_validator(mode="after")
    def _bounded(self) -> Self:
        if self.integrity_ruleset == self.writer_ruleset:
            raise ValueError("the integrity and the writer ruleset are two rulesets")
        limit = self.signed_at + timedelta(days=MAX_DECLARATION_DAYS)
        if not self.signed_at < self.bootstrap_valid_until <= limit:
            raise ValueError("a declaration is valid for at most MAX_DECLARATION_DAYS days")
        return self


class LogBootstrapV3(Frozen):
    """A v2 bootstrap that may also carry the expected pin protection (M9-2).

    ``expected_protection`` is present exactly for a :data:`PROTECTION_PURPOSE`
    log pinned on a GitHub ref, and names that ref's repository.
    """

    schema_version: Literal[3] = 3
    record_type: Literal["forarbeider_witness_log_bootstrap"] = "forarbeider_witness_log_bootstrap"
    bootstrap_version: Literal["witness-log-bootstrap/3"] = BOOTSTRAP_V3_VERSION
    repository: NonBlank
    purpose: Slug
    quarantine_ledger_id: NonBlank | None
    expected_protection: PinProtectionDeclaration | None
    nonce: Digest
    witness_keys: tuple[Fingerprint, ...] = Field(min_length=1)
    authority: AnyLocator

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if len(set(self.witness_keys)) != len(self.witness_keys):
            raise ValueError("each witness key is listed once")
        if (self.purpose == QUARANTINE_PURPOSE) != (self.quarantine_ledger_id is not None):
            raise ValueError("a quarantine source log, and only one, names its ledger")
        declared, authority = self.expected_protection, self.authority
        on_github = isinstance(authority, GitHubRefLocator)
        if (self.purpose == PROTECTION_PURPOSE and on_github) != (declared is not None):
            raise ValueError("a GitHub-pinned protection log, and only one, declares protection")
        named = authority.repository if isinstance(authority, GitHubRefLocator) else None
        if declared is not None and declared.repository != named:
            raise ValueError("the declaration names the repository that pins the log")
        return self


class LedgerDesignation(Frozen):
    """The owner's designation of the root budget ledger and its limits (M9-4, design §8).

    ``root_limits_sha256`` is the digest of the exact root limits record, which
    names ``root_ledger_id`` and ``root_limits_sequence``. A first ``anchors`` log
    starts the succession at sequence 1. A replacement log continues the
    designated lineage of the log it replaces: its root ledger must open with a
    genesis from ``replaces_ledger_id`` (inheriting usage and halts), and its
    root limits are the next sequence.
    """

    root_ledger_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,62}$")
    root_limits_sha256: Digest
    root_limits_sequence: int = Field(ge=1)
    replaces_ledger_id: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{2,62}$")

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if (self.replaces_ledger_id is None) != (self.root_limits_sequence == 1):
            raise ValueError("only a replacement starts after sequence 1, and it names its source")
        if self.replaces_ledger_id == self.root_ledger_id:
            raise ValueError("a replacement root is another ledger")
        return self


class LogBootstrapV4(Frozen):
    """An ``anchors`` log's owner-approved identity, with the root ledger it designates (M9-4).

    Only a :data:`ANCHORS_PURPOSE` log has this version, and every such log of
    this version designates its root: nothing the runner presents replaces it.
    """

    schema_version: Literal[4] = 4
    record_type: Literal["forarbeider_witness_log_bootstrap"] = "forarbeider_witness_log_bootstrap"
    bootstrap_version: Literal["witness-log-bootstrap/4"] = BOOTSTRAP_V4_VERSION
    repository: NonBlank
    purpose: Literal["control_plane_anchors"] = ANCHORS_PURPOSE
    nonce: Digest
    witness_keys: tuple[Fingerprint, ...] = Field(min_length=1)
    authority: AnyLocator
    designation: LedgerDesignation

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if len(set(self.witness_keys)) != len(self.witness_keys):
            raise ValueError("each witness key is listed once")
        return self


#: Any version of an owner-approved bootstrap.
Bootstrap = LogBootstrap | LogBootstrapV2 | LogBootstrapV3 | LogBootstrapV4
AnyBootstrap = Annotated[Bootstrap, Field(discriminator="bootstrap_version")]
_BOOTSTRAPS: Final[TypeAdapter[Bootstrap]] = TypeAdapter(AnyBootstrap)


def parse_bootstrap(raw: bytes) -> Bootstrap:
    """The bootstrap in ``raw``, of the version it names.

    Raises:
        pydantic.ValidationError: not a bootstrap of any version.
    """
    return _BOOTSTRAPS.validate_json(raw)


class Checkpoint(Frozen):
    """One state of a witness log."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_witness_checkpoint"] = "forarbeider_witness_checkpoint"
    checkpoint_version: Literal["witness-checkpoint/1"] = CHECKPOINT_VERSION
    log_id: Digest
    sequence: int = Field(ge=0)
    root_sha256: Digest
    entry_sha256: Digest | None
    previous_sha256: Digest | None

    @model_validator(mode="after")
    def _shape(self) -> Self:
        genesis = self.sequence == 0
        if genesis != (self.entry_sha256 is None) or genesis != (self.previous_sha256 is None):
            raise ValueError("only the genesis checkpoint has no entry and no predecessor")
        return self


class SignedCheckpoint(Frozen):
    """A checkpoint and the witness's detached SSH signature over its canonical bytes."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_signed_witness_checkpoint"] = (
        "forarbeider_signed_witness_checkpoint"
    )
    checkpoint: Checkpoint
    signature: NonBlank


def bootstrap_bytes(bootstrap: Bootstrap) -> bytes:
    return canonical_text(bootstrap).encode()


def log_id_of(bootstrap: Bootstrap) -> str:
    return sha256(bootstrap_bytes(bootstrap)).hexdigest()


def checkpoint_bytes(checkpoint: Checkpoint) -> bytes:
    """The exact bytes the witness signs and the successor's digest covers."""
    return canonical_text(checkpoint).encode()


def checkpoint_digest(checkpoint: Checkpoint) -> str:
    return sha256(checkpoint_bytes(checkpoint)).hexdigest()


def genesis_root(log_id: str) -> str:
    return sha256(_ROOT_DOMAIN + bytes.fromhex(log_id)).hexdigest()


def chained_root(previous_root: str, entry_sha256: str) -> str:
    return sha256(bytes.fromhex(previous_root) + bytes.fromhex(entry_sha256)).hexdigest()


def genesis(log_id: str) -> Checkpoint:
    """The log's first checkpoint, determined by its id alone."""
    return Checkpoint(
        log_id=log_id,
        sequence=0,
        root_sha256=genesis_root(log_id),
        entry_sha256=None,
        previous_sha256=None,
    )


def successor(previous: Checkpoint, entry_sha256: str) -> Checkpoint:
    """The checkpoint that adds ``entry_sha256`` after ``previous``."""
    return Checkpoint(
        log_id=previous.log_id,
        sequence=previous.sequence + 1,
        root_sha256=chained_root(previous.root_sha256, entry_sha256),
        entry_sha256=entry_sha256,
        previous_sha256=checkpoint_digest(previous),
    )
