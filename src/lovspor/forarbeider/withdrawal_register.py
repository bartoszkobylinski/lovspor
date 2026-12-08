"""FC9: read the tombstone register, and find withdrawn material in a candidate version (#738).

:func:`read_register` reads ``withdrawals.json`` from a base tree. It must be
exactly its canonical bytes; an absent register is ``None`` (no withdrawal was
ever published), never an empty one invented.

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

from pydantic import ValidationError

from lovspor.forarbeider.corpus_models import _loaded
from lovspor.forarbeider.document_models import DocumentExtraction, Span, text_digest
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.publication_models import REGISTER_FILE
from lovspor.forarbeider.version_models import AttachmentState, VersionManifest, canonical_text
from lovspor.forarbeider.withdrawal_models import Tombstone, TombstoneRegister, VersionScope


def read_register(base: Mapping[str, bytes]) -> TombstoneRegister | None:
    """The base tree's register, or ``None`` when it has none.

    Raises:
        ForarbeiderRefusedError: ``withdrawal_refused: register_invalid``.
    """
    raw = base.get(REGISTER_FILE)
    if raw is None:
        return None
    try:
        register = TombstoneRegister.model_validate(_loaded(raw))
    except (ValidationError, ForarbeiderRefusedError) as error:
        raise ForarbeiderRefusedError(
            RefusalReason.WITHDRAWAL_REFUSED, "register_invalid"
        ) from error
    if canonical_text(register).encode() != raw:
        raise ForarbeiderRefusedError(RefusalReason.WITHDRAWAL_REFUSED, "register_invalid")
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
