"""FC9: read the tombstone register, and find withdrawn material in a candidate version (#738).

:func:`read_register` reads ``withdrawals.json`` from a base tree. It must be
exactly its canonical bytes, and it must agree with the withdrawal manifests
``withdrawals/<sha256>.json`` in the same tree:

- every manifest is exactly its canonical bytes, at the path its own digest
  names; it carries the instruction whose canonical digest it states, and each
  of its tombstones is that instruction's (same digest, document, version,
  release manifest, FC6 manifest, policy and reason);
- no tombstone is in two manifests;
- the register holds exactly the tombstones of every manifest, no fewer and no
  more. A register with no manifest, or manifests with no register, is refused.

An absent register in a tree with no withdrawal manifest is ``None`` (no
withdrawal was ever published), never an empty one invented. This is the
consistency of one base tree, not historical authentication: a tree from which
the register and every manifest were removed together reads as never
withdrawn. Detecting that needs the commit history, verified in slice 3.

:func:`withdrawn_in` answers, for one document version a release would
publish, which tombstones its content matches. A tombstone of the same
document matches when:

- it withdrew this very version (``version`` scope); or
- the candidate holds a published span whose text digest, a published part
  whose raw page digest, or a captured attachment whose raw digest the
  tombstone withdrew.

So a re-ingested identical version, and a new version that carries withdrawn
text, a withdrawn page or a withdrawn attachment again, are both found. The
match is on digests the tombstone recorded, never on ids alone: a new version
renumbering its spans still matches. A tombstone lifts only by a later owner
decision that this slice does not implement; until then the material stays
withdrawn.
"""

from collections.abc import Mapping
from hashlib import sha256
from operator import attrgetter

from pydantic import ValidationError

from lovspor.forarbeider.corpus_models import _loaded
from lovspor.forarbeider.document_models import DocumentExtraction, Span, text_digest
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.publication_models import REGISTER_FILE, WITHDRAWAL_FILE
from lovspor.forarbeider.version_models import AttachmentState, VersionManifest, canonical_text
from lovspor.forarbeider.withdrawal_models import (
    Tombstone,
    TombstoneRegister,
    VersionScope,
    WithdrawalManifestFile,
)


def _invalid(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.WITHDRAWAL_REFUSED, detail)


def _canonical[T: (TombstoneRegister, WithdrawalManifestFile)](
    model: type[T], raw: bytes, detail: str
) -> T:
    try:
        record = model.model_validate(_loaded(raw))
    except (ValidationError, ForarbeiderRefusedError) as error:
        raise _invalid(detail) from error
    if canonical_text(record).encode() != raw:
        raise _invalid(detail)
    return record


#: What every tombstone of a manifest shares with the manifest's instruction.
_BOUND = attrgetter("version_id", "release_manifest_sha256", "manifest_sha256", "policy", "reason")


def _agrees(manifest: WithdrawalManifestFile) -> bool:
    """Whether the manifest's instruction is the one it names, and its tombstones that one's."""
    instruction = manifest.instruction
    if sha256(canonical_text(instruction).encode()).hexdigest() != manifest.instruction_sha256:
        return False
    expected = (manifest.instruction_sha256, _BOUND(instruction))
    return all(
        (item.content.instruction_sha256, _BOUND(item.content)) == expected
        for item in manifest.tombstones
    )


def _manifest_tombstones(path: str, raw: bytes) -> tuple[Tombstone, ...]:
    """The tombstones of one withdrawal manifest, if it is what its path and contents state."""
    if path != f"withdrawals/{sha256(raw).hexdigest()}.json":
        raise _invalid("manifest_invalid")
    manifest = _canonical(WithdrawalManifestFile, raw, "manifest_invalid")
    if not _agrees(manifest):
        raise _invalid("manifest_invalid")
    return manifest.tombstones


def _manifested(base: Mapping[str, bytes]) -> dict[str, Tombstone]:
    """Every tombstone the base tree's withdrawal manifests hold, by id, once each."""
    found: dict[str, Tombstone] = {}
    for path in sorted(name for name in base if WITHDRAWAL_FILE.fullmatch(name)):
        for item in _manifest_tombstones(path, base[path]):
            if item.tombstone_id in found:
                raise _invalid("register_inconsistent")
            found[item.tombstone_id] = item
    return found


def read_register(base: Mapping[str, bytes]) -> TombstoneRegister | None:
    """The base tree's register, or ``None`` when it has none and no withdrawal manifest.

    Raises:
        ForarbeiderRefusedError: ``withdrawal_refused: register_invalid`` (not canonical),
            ``manifest_invalid`` (a manifest not canonical, misnamed or self-contradictory)
            or ``register_inconsistent`` (the register and the manifests disagree).
    """
    manifested = _manifested(base)
    raw = base.get(REGISTER_FILE)
    if raw is None:
        if manifested:
            raise _invalid("register_inconsistent")
        return None
    register = _canonical(TombstoneRegister, raw, "register_invalid")
    held = {item.tombstone_id: item for item in register.tombstones}
    if not manifested or held != manifested:
        raise _invalid("register_inconsistent")
    return register


def candidate_digests(
    extraction: DocumentExtraction, manifest: VersionManifest
) -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    """The published span texts, published part pages and captured attachments, by digest."""
    published = [part for part in extraction.parts if not part.annex]
    texts = frozenset(
        text_digest(entry.text)
        for part in published
        for entry in part.entries
        if isinstance(entry, Span)
    )
    pages = frozenset(part.source_sha256 for part in published)
    attachments = frozenset(
        item.raw_sha256
        for item in manifest.content.attachments.attachments
        if item.state is AttachmentState.CAPTURED and item.raw_sha256 is not None
    )
    return texts, pages, attachments


def withdrawn_in(
    register: TombstoneRegister | None,
    extraction: DocumentExtraction,
    manifest: VersionManifest,
) -> tuple[Tombstone, ...]:
    """Every tombstone of this document the candidate version's content matches."""
    if register is None:
        return ()
    texts, pages, attachments = candidate_digests(extraction, manifest)
    found = []
    for item in register.tombstones:
        content = item.content
        if content.document_id != extraction.document_id:
            continue
        same = isinstance(content.scope, VersionScope) and content.version_id == manifest.version_id
        if (
            same
            or texts & set(content.text_sha256s)
            or pages & set(content.source_sha256s)
            or attachments & set(content.attachment_sha256s)
        ):
            found.append(item)
    return tuple(found)
