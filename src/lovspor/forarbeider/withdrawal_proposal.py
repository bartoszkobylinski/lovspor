"""FC9 withdrawal v2: prepare one forward-only withdrawal over a base tree (#738; §3.6, §9.7).

:func:`prepare_withdrawal` takes an owner-signed instruction, any offered
revocations, the trust root and the check time, the publication tree at the
base commit, the private artifacts, and the publication path and base commit.
In order, the first failure refusing (``withdrawal_refused: <detail>``):

1. **The instruction** verifies as an owner record in
   ``lovspor-forarbeider-policy`` (owner role, signer, key valid at the check
   time, signed no later than it), is not expired, names this repository, and
   no offered revocation, which must itself verify, revokes it. A forged,
   foreign, expired or revoked instruction prepares nothing.
2. **The material.** The release manifest the instruction names is in the base
   tree under its own digest and published this version, from this FC6
   manifest, under this policy. The FC6 manifest is in the artifacts under its
   digest and is this version; the raw pages reproduce its extraction.
3. **The scopes.** Each names content the published version holds: a
   non-annex part with this page digest, a span with this text digest, a
   captured attachment with this digest. Nothing is widened or guessed.
4. **Idempotency.** The tombstones are computed from the instruction and the
   evidence only, so a withdrawal already in the register is reported
   ``already_withdrawn`` and proposes nothing; one partly there, or a scope
   another instruction already withdrew, is refused.
5. **The published bytes.** The catalogue lists this version with exactly the
   file the instruction names, the base holds that file, and it is exactly
   the rendering of this version with the tombstones already in the register.
6. **The proposal**: the tombstones, the register with them, the document
   re-rendered with markers (or removed, for a version), the catalogue and
   index, and the withdrawal manifest ``withdrawals/<sha256>.json`` carrying
   the instruction. Every other document's bytes are untouched.

The result is ``prepared``: exact bytes, not a publication. Writing them
through the AR4a journal, authorizing and sending them (path A or B), the
receipt, recovery and the independent read-back are the next slice
(architecture FC9 status). Nothing here writes, commits, pushes or publishes,
and nothing here can erase what was already distributed.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime
from hashlib import sha256
from typing import Literal, NamedTuple

from pydantic import BaseModel, ValidationError

from lovspor.forarbeider.corpus_models import _loaded
from lovspor.forarbeider.document_extract import SourcePage, extract_document
from lovspor.forarbeider.document_models import (
    DocumentExtraction,
    Part,
    Span,
    extraction_text,
    text_digest,
)
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_trust import POLICY_NAMESPACE, TrustRoot
from lovspor.forarbeider.publication_models import (
    CATALOGUE_FILE,
    INDEX_FILE,
    REGISTER_FILE,
    REPOSITORY,
    Catalogue,
    CatalogueEntry,
    ReleaseManifestFile,
    document_file,
    publication_for,
    role_of,
)
from lovspor.forarbeider.publication_proposal import HaltError, base_catalogue
from lovspor.forarbeider.publication_render import catalogue_bytes, render_index, render_version
from lovspor.forarbeider.release_signed import RecordSpec, verify_owner_record
from lovspor.forarbeider.version_manifest import parse_version_manifest
from lovspor.forarbeider.version_models import AttachmentState, VersionManifest, canonical_text
from lovspor.forarbeider.withdrawal_models import (
    AttachmentScope,
    PartScope,
    SpanScope,
    Tombstone,
    TombstoneContent,
    TombstoneRegister,
    VersionScope,
    WithdrawalFile,
    WithdrawalInstruction,
    WithdrawalManifestFile,
    WithdrawalRevocation,
    WithdrawalScope,
    removal_of,
    scope_key,
    tombstone_of,
)
from lovspor.forarbeider.withdrawal_register import read_register


class WithdrawalRequest(NamedTuple):
    """Everything a caller offers; none of it is trusted until verified."""

    root: TrustRoot
    instruction: SignedRecord
    revocations: tuple[SignedRecord, ...]
    checked_at: datetime
    base: Mapping[str, bytes]
    artifacts: Mapping[str, bytes]
    path: Literal["A", "B"]
    base_commit: str


class WithdrawalProposal(NamedTuple):
    """The outcome: ``prepared`` with exact bytes, or ``already_withdrawn`` with none."""

    status: Literal["prepared", "already_withdrawn"]
    instruction_sha256: str
    tombstones: tuple[Tombstone, ...]
    manifest: WithdrawalManifestFile | None
    payloads: dict[str, bytes]
    removed: tuple[str, ...]


class _Version(NamedTuple):
    """The published version, as its evidence reproduces it."""

    manifest: VersionManifest
    extraction: DocumentExtraction


class _Bound(NamedTuple):
    instruction: WithdrawalInstruction
    instruction_sha256: str
    version: _Version
    register: TombstoneRegister | None


def _refused(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.WITHDRAWAL_REFUSED, detail)


# --- 1. the instruction ----------------------------------------------------------------------


def _owner_record(
    request: WithdrawalRequest, offered: SignedRecord, model: type[BaseModel]
) -> tuple[BaseModel | None, str]:
    """The verified record and its bytes' digest, or ``None`` and every reason."""
    check = verify_owner_record(
        request.root, offered, RecordSpec(model, POLICY_NAMESPACE), request.checked_at
    )
    if check.status != "verified" or check.record is None or check.record_sha256 is None:
        return None, ",".join(check.reasons) or check.status
    return check.record, check.record_sha256


def verified_instruction(request: WithdrawalRequest) -> tuple[WithdrawalInstruction, str]:
    """The instruction and the digest of its bytes, if the owner's and in force now.

    Raises:
        ForarbeiderRefusedError: ``withdrawal_refused: instruction_invalid:<reasons>``,
            ``instruction_expired``, ``instruction_foreign``, ``revocation_invalid``
            or ``instruction_revoked``.
    """
    record, found = _owner_record(request, request.instruction, WithdrawalInstruction)
    if not isinstance(record, WithdrawalInstruction):
        raise _refused(f"instruction_invalid:{found}")
    if request.checked_at >= record.valid_until:
        raise _refused("instruction_expired")
    if record.repository != REPOSITORY:
        raise _refused("instruction_foreign")
    for offered in request.revocations:
        revocation, _ = _owner_record(request, offered, WithdrawalRevocation)
        if not isinstance(revocation, WithdrawalRevocation):
            raise _refused("revocation_invalid")
        if revocation.instruction_sha256 == found:
            raise _refused("instruction_revoked")
    return record, found


# --- 2. the material ------------------------------------------------------------------------


def _release(base: Mapping[str, bytes], instruction: WithdrawalInstruction) -> ReleaseManifestFile:
    raw = base.get(f"releases/{instruction.release_manifest_sha256}.json")
    if raw is None or sha256(raw).hexdigest() != instruction.release_manifest_sha256:
        raise _refused("material_mismatch:release")
    try:
        release = ReleaseManifestFile.model_validate(_loaded(raw))
    except (ValidationError, ForarbeiderRefusedError) as error:
        raise _refused("material_mismatch:release") from error
    if canonical_text(release).encode() != raw or release.policy != instruction.policy:
        raise _refused("material_mismatch:release")
    published = {
        (item.document_id, item.version_id, item.manifest_sha256) for item in release.documents
    }
    if (
        instruction.document_id,
        instruction.version_id,
        instruction.manifest_sha256,
    ) not in published:
        raise _refused("material_mismatch:release")
    return release


def _artifact(artifacts: Mapping[str, bytes], key: str) -> bytes:
    data = artifacts.get(key)
    if data is None or sha256(data).hexdigest() != key:
        raise _refused("material_mismatch:evidence")
    return data


def _version(
    instruction: WithdrawalInstruction, release: ReleaseManifestFile, artifacts: Mapping[str, bytes]
) -> _Version:
    try:
        manifest = parse_version_manifest(_artifact(artifacts, instruction.manifest_sha256))
        bound = set(release.source_sha256s)
        if manifest.version_id != instruction.version_id or any(
            page.raw_sha256 not in bound for page in manifest.provenance.pages
        ):
            raise _refused("material_mismatch:evidence")
        pages = [
            SourcePage(_artifact(artifacts, page.raw_sha256), page.url, page.retrieved_at)
            for page in manifest.provenance.pages
        ]
        extraction = extract_document(pages)
    except ForarbeiderRefusedError as error:
        if error.reason is RefusalReason.WITHDRAWAL_REFUSED:
            raise
        raise _refused("material_mismatch:evidence") from error
    reproduced = text_digest(extraction_text(extraction)) == manifest.provenance.extraction_sha256
    if not reproduced or extraction.document_id != instruction.document_id:
        raise _refused("material_mismatch:evidence")
    return _Version(manifest, extraction)


def _bind(request: WithdrawalRequest) -> _Bound:
    instruction, found = verified_instruction(request)
    try:
        register = read_register(request.base)
    except ForarbeiderRefusedError as error:
        raise _refused("base_tree_inconsistent") from error
    release = _release(request.base, instruction)
    return _Bound(instruction, found, _version(instruction, release, request.artifacts), register)


# --- 3. the scopes and their tombstones ------------------------------------------------------


def _published_parts(extraction: DocumentExtraction) -> dict[str, Part]:
    return {part.id: part for part in extraction.parts if not part.annex}


def _texts(part: Part) -> list[str]:
    return [text_digest(entry.text) for entry in part.entries if isinstance(entry, Span)]


def _captured(manifest: VersionManifest) -> list[str]:
    return [
        item.raw_sha256
        for item in manifest.content.attachments.attachments
        if item.state is AttachmentState.CAPTURED and item.raw_sha256 is not None
    ]


def _withdrawn(scope: WithdrawalScope, version: _Version) -> tuple[list[str], list[str], list[str]]:
    """The span texts, part pages and attachments ``scope`` covers, by digest; or a refusal."""
    parts = _published_parts(version.extraction)
    if isinstance(scope, VersionScope):
        texts = [digest for part in parts.values() for digest in _texts(part)]
        return texts, [part.source_sha256 for part in parts.values()], _captured(version.manifest)
    if isinstance(scope, AttachmentScope):
        if scope.attachment_sha256 not in _captured(version.manifest):
            raise _refused(f"scope_invalid:{scope_key(scope)}")
        return [], [], [scope.attachment_sha256]
    part = parts.get(scope.part_id)
    if isinstance(scope, PartScope):
        if part is None or part.source_sha256 != scope.source_sha256:
            raise _refused(f"scope_invalid:{scope_key(scope)}")
        return _texts(part), [part.source_sha256], []
    return [_span_text(part, scope)], [], []


def _span_text(part: Part | None, scope: SpanScope) -> str:
    entries = () if part is None else part.entries
    span = next((e for e in entries if isinstance(e, Span) and e.id == scope.span_id), None)
    if span is None or text_digest(span.text) != scope.text_sha256:
        raise _refused(f"scope_invalid:{scope_key(scope)}")
    return scope.text_sha256


def _tombstone(bound: _Bound, scope: WithdrawalScope) -> Tombstone:
    texts, pages, attachments = _withdrawn(scope, bound.version)
    instruction = bound.instruction
    return tombstone_of(
        TombstoneContent(
            document_id=instruction.document_id,
            version_id=instruction.version_id,
            scope=scope,
            reason=instruction.reason,
            instruction_sha256=bound.instruction_sha256,
            release_manifest_sha256=instruction.release_manifest_sha256,
            manifest_sha256=instruction.manifest_sha256,
            policy=instruction.policy,
            previous_sha256=instruction.published_sha256,
            text_sha256s=tuple(sorted(set(texts))),
            source_sha256s=tuple(sorted(set(pages))),
            attachment_sha256s=tuple(sorted(set(attachments))),
        )
    )


def _prior(bound: _Bound) -> tuple[Tombstone, ...]:
    """The register's tombstones of this document version."""
    tombstones = () if bound.register is None else bound.register.tombstones
    instruction = bound.instruction
    return tuple(
        item
        for item in tombstones
        if (item.content.document_id, item.content.version_id)
        == (instruction.document_id, instruction.version_id)
    )


def _require_new(new: Sequence[Tombstone], prior: Sequence[Tombstone]) -> bool:
    """Whether every new tombstone is still to write; ``False`` when all are written.

    Raises:
        ForarbeiderRefusedError: ``partially_applied``, or ``scope_already_withdrawn``
            for a scope (or a span in a part) that another instruction withdrew.
    """
    held = {item.tombstone_id for item in prior}
    present = [item.tombstone_id in held for item in new]
    if all(present):
        return False
    if any(present):
        raise _refused("partially_applied")
    taken = {scope_key(item.content.scope) for item in prior}
    for item in new:
        scope = item.content.scope
        inside = isinstance(scope, SpanScope) and f"part:{scope.part_id}" in taken
        if scope_key(scope) in taken or inside or "version" in taken:
            raise _refused("scope_already_withdrawn")
    return True


# --- 5. the published bytes, and 6. the proposal ---------------------------------------------


def _published(bound: _Bound, base: Mapping[str, bytes], catalogue: Catalogue) -> CatalogueEntry:
    instruction = bound.instruction
    entry = next((e for e in catalogue.documents if e.document_id == instruction.document_id), None)
    path = document_file(instruction.document_id)
    raw = base.get(path)
    listed = entry is not None and (entry.version_id, entry.sha256) == (
        instruction.version_id,
        instruction.published_sha256,
    )
    if not listed or raw is None or sha256(raw).hexdigest() != instruction.published_sha256:
        raise _refused("material_mismatch:published")
    expected = render_version(
        bound.version.extraction, instruction.version_id, instruction.policy, _prior(bound)
    )
    if expected != raw or entry is None:
        raise _refused("material_mismatch:rendering")
    return entry


def _register(bound: _Bound, new: Sequence[Tombstone]) -> TombstoneRegister:
    held = () if bound.register is None else bound.register.tombstones
    every = sorted([*held, *new], key=lambda item: (item.content.document_id, item.tombstone_id))
    return TombstoneRegister(tombstones=tuple(every))


def _catalogue(catalogue: Catalogue, entry: CatalogueEntry, document: bytes | None) -> Catalogue:
    kept = [item for item in catalogue.documents if item.document_id != entry.document_id]
    if document is not None:
        changed = {"sha256": sha256(document).hexdigest(), "size_bytes": len(document)}
        kept.append(entry.model_copy(update=changed))
    return Catalogue(documents=tuple(sorted(kept, key=lambda item: item.document_id)))


def _document(bound: _Bound, new: Sequence[Tombstone]) -> bytes | None:
    if any(isinstance(item.content.scope, VersionScope) for item in new):
        return None
    instruction = bound.instruction
    every = [*_prior(bound), *new]
    return render_version(
        bound.version.extraction, instruction.version_id, instruction.policy, every
    )


def _file(path: str, data: bytes, base: Mapping[str, bytes]) -> WithdrawalFile:
    previous = base.get(path)
    return WithdrawalFile(
        path=path,
        role=role_of(path) or "document",
        sha256=sha256(data).hexdigest(),
        size_bytes=len(data),
        previous_sha256=None if previous is None else sha256(previous).hexdigest(),
    )


def _payloads(
    bound: _Bound, new: Sequence[Tombstone], base: Mapping[str, bytes], entry: CatalogueEntry
) -> tuple[dict[str, bytes], tuple[WithdrawalFile, ...]]:
    document = _document(bound, new)
    register = _register(bound, new)
    catalogue = _catalogue(base_catalogue(base), entry, document)
    payloads = {
        CATALOGUE_FILE: catalogue_bytes(catalogue),
        INDEX_FILE: render_index(catalogue, register),
        REGISTER_FILE: canonical_text(register).encode(),
    }
    path = document_file(bound.instruction.document_id)
    files = [_file(name, data, base) for name, data in payloads.items()]
    if document is None:
        files.append(removal_of(bound.instruction.document_id, entry.sha256))
    else:
        payloads[path] = document
        files.append(_file(path, document, base))
    return payloads, tuple(sorted(files, key=lambda item: item.path))


def _proposed(
    request: WithdrawalRequest, bound: _Bound, new: tuple[Tombstone, ...]
) -> WithdrawalProposal:
    try:
        entry = _published(bound, request.base, base_catalogue(request.base))
        payloads, files = _payloads(bound, new, request.base, entry)
    except HaltError as error:
        raise _refused("base_tree_inconsistent") from error
    manifest = WithdrawalManifestFile(
        publication=publication_for(request.path, request.base_commit),
        instruction=bound.instruction,
        instruction_sha256=bound.instruction_sha256,
        tombstones=new,
        files=files,
    )
    data = canonical_text(manifest).encode()
    payloads[f"withdrawals/{sha256(data).hexdigest()}.json"] = data
    removed = tuple(item.path for item in files if item.sha256 is None)
    return WithdrawalProposal(
        "prepared", bound.instruction_sha256, new, manifest, payloads, removed
    )


def prepare_withdrawal(request: WithdrawalRequest) -> WithdrawalProposal:
    """The exact forward-only withdrawal the instruction asks for, over ``request.base``.

    Raises:
        ForarbeiderRefusedError: ``withdrawal_refused: <detail>``, the first that holds.
    """
    bound = _bind(request)
    new = tuple(_tombstone(bound, scope) for scope in bound.instruction.scopes)
    if not _require_new(new, _prior(bound)):
        return WithdrawalProposal("already_withdrawn", bound.instruction_sha256, new, None, {}, ())
    return _proposed(request, bound, new)
