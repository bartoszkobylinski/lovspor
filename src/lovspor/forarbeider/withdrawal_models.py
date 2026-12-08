"""FC9 withdrawal v2: the owner's instruction, its tombstones and the register (#738; §3.6, §9.7).

A **withdrawal instruction** (:class:`WithdrawalInstruction`) is an owner-signed
record in the namespace ``lovspor-forarbeider-policy`` (§9.1: the owner key
signs withdrawals). Its own record type and domain keep its signature from
verifying as any other owner record, and any other record from verifying as
it. It names exactly the published material it takes down:

- the repository, the document, the published version and the exact bytes of
  the document file as published now (``published_sha256``);
- the release manifest that published that version, the FC6 version manifest
  it rests on and the policy it was published under;
- one or more **scopes**: the whole ``version``, a ``part`` (one chapter
  page, by id and raw digest), a ``span`` (by part, id and text digest) or an
  ``attachment`` (by raw digest). There is no wildcard: a scope that does not
  name content the version holds is refused, never widened;
- a reason code (never free text, which could hold a name), the signer and a
  validity window of at most :data:`MAX_WITHDRAWAL_VALIDITY`.

A :class:`WithdrawalRevocation`, also owner-signed, revokes one instruction by
the SHA-256 of its exact bytes.

A **tombstone** (:class:`Tombstone`) is what one scope leaves behind. It is
deterministic (its ``tombstone_id`` is the digest of its content) and keeps the
provenance of what was withdrawn: the version, the release manifest, the FC6
manifest, the policy, the file digest before the withdrawal, and the digests
of every span text, part page and attachment the scope covers. No text is held.
Every tombstone states ``history_erased: false`` and
``prior_copies: retained_outside_control``: a withdrawal is a new commit, and
every clone, fork, mirror, cache and earlier commit keeps the bytes.

The **register** ``withdrawals.json`` (:class:`TombstoneRegister`) lists every
tombstone ever written, sorted, once each. It only grows: a release proposal
carries it unchanged, and a later release whose content matches a tombstone is
halted (``prepare:withdrawn_material``), so withdrawn material never comes back
silently through new ingestion or release preparation.

**Lifecycle** (:data:`WithdrawalStage`), kept apart and never inferred from one
another: ``requested`` (a verified instruction), ``prepared`` (the exact
proposal over a base tree), ``published`` (the pipeline's commit, receipted)
and ``independently_verified`` (a reader other than the runner re-verified the
published commit against the instruction). This slice reaches ``prepared``.
"""

from datetime import timedelta
from typing import Annotated, Final, Literal, Self

from pydantic import Field, model_validator

from lovspor.forarbeider.batch_records import WithdrawalReason
from lovspor.forarbeider.policy_authorization_models import Instant
from lovspor.forarbeider.publication_models import (
    REPOSITORY,
    FileRole,
    Publication,
    document_file,
    role_of,
)
from lovspor.forarbeider.version_models import Digest, Frozen, NonBlank
from lovspor.forarbeider.version_release_models import PolicyReference, digest_of

#: The longest an instruction may stay usable after it is signed.
MAX_WITHDRAWAL_VALIDITY: Final = timedelta(days=7)
WithdrawalStage = Literal["requested", "prepared", "published", "independently_verified"]
_Id = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,62}$")
_Principal = Field(pattern=r"^[a-z0-9][a-z0-9._@-]{0,63}$")
_Document = Field(pattern=r"^regjeringen-[1-9]\d{0,11}$")


class VersionScope(Frozen):
    """The whole published version: its file is removed."""

    kind: Literal["version"] = "version"


class PartScope(Frozen):
    """One published (non-annex) part, by id and raw page digest."""

    kind: Literal["part"] = "part"
    part_id: NonBlank
    source_sha256: Digest


class SpanScope(Frozen):
    """One published span, by its part, its id and the digest of its text."""

    kind: Literal["span"] = "span"
    part_id: NonBlank
    span_id: NonBlank
    text_sha256: Digest


class AttachmentScope(Frozen):
    """One captured attachment of the version, by raw digest."""

    kind: Literal["attachment"] = "attachment"
    attachment_sha256: Digest


WithdrawalScope = Annotated[
    VersionScope | PartScope | SpanScope | AttachmentScope, Field(discriminator="kind")
]


def scope_key(scope: VersionScope | PartScope | SpanScope | AttachmentScope) -> str:
    """One string per scope: two scopes with the same key withdraw the same thing."""
    if isinstance(scope, PartScope):
        return f"part:{scope.part_id}"
    if isinstance(scope, SpanScope):
        return f"span:{scope.part_id}:{scope.span_id}"
    if isinstance(scope, AttachmentScope):
        return f"attachment:{scope.attachment_sha256}"
    return "version"


def _require_scopes(scopes: tuple[WithdrawalScope, ...]) -> None:
    keys = [scope_key(item) for item in scopes]
    if keys != sorted(set(keys)):
        raise ValueError("scopes are sorted by key, once each")
    if "version" in keys and len(keys) > 1:
        raise ValueError("a version scope withdraws everything and stands alone")
    parts = {item.part_id for item in scopes if isinstance(item, PartScope)}
    if any(isinstance(item, SpanScope) and item.part_id in parts for item in scopes):
        raise ValueError("a span inside a withdrawn part is already withdrawn")


class WithdrawalInstruction(Frozen):
    """One owner-signed withdrawal of exact published material (``...-policy``)."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_withdrawal_instruction"] = (
        "forarbeider_withdrawal_instruction"
    )
    domain: Literal["lovspor.forarbeider.withdrawal.v2"] = "lovspor.forarbeider.withdrawal.v2"
    instruction_id: str = _Id
    repository: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    document_id: str = _Document
    version_id: Digest
    published_sha256: Digest
    release_manifest_sha256: Digest
    manifest_sha256: Digest
    policy: PolicyReference
    scopes: tuple[WithdrawalScope, ...] = Field(min_length=1)
    reason: WithdrawalReason
    signer_principal: str = _Principal
    signed_at: Instant
    valid_until: Instant

    @model_validator(mode="after")
    def _bounded(self) -> Self:
        if self.valid_until <= self.signed_at:
            raise ValueError("an instruction expires after it is signed")
        if self.valid_until - self.signed_at > MAX_WITHDRAWAL_VALIDITY:
            raise ValueError("an instruction holds for at most seven days")
        _require_scopes(self.scopes)
        return self


class WithdrawalRevocation(Frozen):
    """The owner's revocation of one instruction, by the digest of its exact bytes."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_withdrawal_revocation"] = "forarbeider_withdrawal_revocation"
    domain: Literal["lovspor.forarbeider.withdrawal-revocation.v1"] = (
        "lovspor.forarbeider.withdrawal-revocation.v1"
    )
    instruction_sha256: Digest
    signer_principal: str = _Principal
    signed_at: Instant


class TombstoneContent(Frozen):
    """What one scope withdrew, and where it came from; hashed into ``tombstone_id``."""

    repository: Literal["bartoszkobylinski/lovverk-forarbeider"] = REPOSITORY
    document_id: str = _Document
    version_id: Digest
    scope: WithdrawalScope
    reason: WithdrawalReason
    instruction_sha256: Digest
    release_manifest_sha256: Digest
    manifest_sha256: Digest
    policy: PolicyReference
    previous_sha256: Digest
    text_sha256s: tuple[Digest, ...]
    source_sha256s: tuple[Digest, ...]
    attachment_sha256s: tuple[Digest, ...]
    history_erased: Literal[False] = False
    prior_copies: Literal["retained_outside_control"] = "retained_outside_control"

    @model_validator(mode="after")
    def _sorted(self) -> Self:
        for found in (self.text_sha256s, self.source_sha256s, self.attachment_sha256s):
            if list(found) != sorted(set(found)):
                raise ValueError("withdrawn digests are sorted, once each")
        return self


class Tombstone(Frozen):
    """One tombstone, named by the digest of its content."""

    tombstone_id: Digest
    content: TombstoneContent

    @model_validator(mode="after")
    def _named(self) -> Self:
        if self.tombstone_id != digest_of(self.content):
            raise ValueError("a tombstone is named by its content")
        return self


def tombstone_of(content: TombstoneContent) -> Tombstone:
    return Tombstone(tombstone_id=digest_of(content), content=content)


class TombstoneRegister(Frozen):
    """``withdrawals.json``: every tombstone written, by document then id, once each."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_tombstone_register"] = "forarbeider_tombstone_register"
    repository: Literal["bartoszkobylinski/lovverk-forarbeider"] = REPOSITORY
    history_erased: Literal[False] = False
    tombstones: tuple[Tombstone, ...] = ()

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        keys = [(item.content.document_id, item.tombstone_id) for item in self.tombstones]
        if keys != sorted(set(keys)):
            raise ValueError("tombstones are sorted by document and id, once each")
        scopes = [
            (item.content.document_id, item.content.version_id, scope_key(item.content.scope))
            for item in self.tombstones
        ]
        if len(scopes) != len(set(scopes)):
            raise ValueError("a scope of a version is withdrawn once")
        return self


class WithdrawalFile(Frozen):
    """One file a withdrawal writes or removes; ``sha256`` is ``None`` for a removal."""

    path: NonBlank
    role: FileRole
    sha256: Digest | None
    size_bytes: int | None = Field(ge=1)
    previous_sha256: Digest | None

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if role_of(self.path) != self.role or self.role == "release_manifest":
            raise ValueError("a withdrawal file is a publication file, never a release manifest")
        if (self.sha256 is None) != (self.size_bytes is None):
            raise ValueError("a written file has a digest and a size, a removal neither")
        if self.sha256 is None and (self.role != "document" or self.previous_sha256 is None):
            raise ValueError("only an existing document file is removed")
        return self


class WithdrawalManifestFile(Frozen):
    """``withdrawals/<sha256>.json``: one withdrawal, named by its own digest (§9.7).

    It carries the instruction's exact canonical record, so a reader holding
    the owner's trust root can verify what was asked against what was done.
    """

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_publication_withdrawal"] = (
        "forarbeider_publication_withdrawal"
    )
    repository: Literal["bartoszkobylinski/lovverk-forarbeider"] = REPOSITORY
    publication: Publication
    instruction: WithdrawalInstruction
    instruction_sha256: Digest
    tombstones: tuple[Tombstone, ...] = Field(min_length=1)
    files: tuple[WithdrawalFile, ...] = Field(min_length=1)
    history_erased: Literal[False] = False
    prior_copies: Literal["retained_outside_control"] = "retained_outside_control"
    signature: Literal["not_signed_ar6_pending"] = "not_signed_ar6_pending"
    published: Literal[False] = False

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        paths = [item.path for item in self.files]
        if paths != sorted(set(paths)):
            raise ValueError("files are sorted by path, once each")
        if any(item.role == "withdrawal_manifest" for item in self.files):
            raise ValueError("a withdrawal manifest never lists itself")
        if any(
            item.content.document_id != self.instruction.document_id for item in self.tombstones
        ):
            raise ValueError("every tombstone is the instruction's document")
        return self


def removal_of(document_id: str, previous_sha256: str) -> WithdrawalFile:
    return WithdrawalFile(
        path=document_file(document_id),
        role="document",
        sha256=None,
        size_bytes=None,
        previous_sha256=previous_sha256,
    )
