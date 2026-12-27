"""Version manifest v3: one observed state of a whole proposition (#738, FC6; §2.2, §2.3).

Private ingestion only. A ``VersionManifest`` names the version it describes by
``version_id``, the SHA-256 of its canonical ``content``: the document identity,
the raw digest of every page and attachment, the extractor and classifier
versions, the ordered parts with each entry's digest and candidates, and the
gaps. Nothing inside ``content`` names a version id, a retrieval time or a
release, so the same raw bytes and versions give the same id whenever they are
read; where and when the bytes were read is ``provenance``, outside the hash.

No text is held here, only digests: the text stays in the private extraction.

Completeness has two axes, each ``complete``, ``incomplete`` or ``unknown`` and
each computed from ``content`` alone, never typed by a person
(:mod:`lovspor.forarbeider.version_completeness`). ``publication_complete``
requires ``source_complete``; the model refuses any other pairing. Nothing here
clears anything: ``cleared`` and ``automatic_release_eligible`` have the single
value ``False``.

The corpus manifests of versions 1 and 2 (:mod:`lovspor.forarbeider.corpus_models`)
stay as they are and are still read; :mod:`lovspor.forarbeider.version_reader`
lifts their members to summaries that are never complete.
"""

import json
from enum import StrEnum
from typing import Annotated, Final, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from lovspor.forarbeider.attachment_discovery import (
    AttachmentKind,
    DiscoveryGap,
    FoundAt,
    Rendition,
    RequiredPage,
    ScannedPage,
)
from lovspor.forarbeider.document_classify import (
    PrivacyCandidate,
    RightsCandidate,
)
from lovspor.forarbeider.document_models import (
    Coverage,
    ExtractorVersion,
    GapCode,
    GapScope,
    SpanKind,
)
from lovspor.forarbeider.identity import DocumentType
from lovspor.forarbeider.models import JSON_LAYOUT, Chapter

MANIFEST_SCHEMA_VERSION = 3

NonBlank = Annotated[str, Field(pattern=r"\S")]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# --- hashed content ----------------------------------------------------------------


class VersionDocument(Frozen):
    """The document's stable identity: the same across every version.

    ``source_document_id`` is None exactly for an Innst. L read from the
    Storting's XML, as in its extraction (#1373).
    """

    document_id: NonBlank
    document_type: DocumentType
    session: str = Field(pattern=r"^\d{4}-\d{4}$")
    proposition_number: int = Field(ge=1)
    source_document_id: Annotated[int, Field(ge=1)] | None
    source_url: NonBlank
    title: NonBlank
    ministry: NonBlank | None


class VersionSpan(Frozen):
    """A span by digest, with the candidates FC3 gave it (never a clearance)."""

    entry: Literal["span"] = "span"
    id: NonBlank
    kind: SpanKind
    text_sha256: Digest
    rights: RightsCandidate
    privacy: PrivacyCandidate


class VersionGap(Frozen):
    """A gap by code and place; its text, when it held any, by digest only."""

    entry: Literal["gap"] = "gap"
    id: NonBlank
    code: GapCode
    scope: GapScope
    locator: str | None
    text_sha256: Digest | None
    rights: RightsCandidate
    privacy: PrivacyCandidate


VersionEntry = Annotated[VersionSpan | VersionGap, Field(discriminator="entry")]


class VersionPart(Frozen):
    """One chapter page: its raw digest, its coverage and its entries in source order."""

    id: NonBlank
    chapter_number: int = Field(ge=1)
    annex: bool
    source_sha256: Digest
    coverage: Coverage
    entries: tuple[VersionEntry, ...]


class AttachmentState(StrEnum):
    """What the captured bytes show of one discovered attachment.

    The last two are the Storting's vedlegg (#1373), never a regjeringen
    attachment: one the XML states is in the PDF only, so its content is not
    in the corpus, and one the XML carries inline, listed but not published.
    """

    CAPTURED = "captured"
    NOT_CAPTURED = "not_captured"
    UNSUPPORTED = "unsupported"
    CONFLICTING = "conflicting"
    CONTENT_NOT_IN_CORPUS = "content_not_in_corpus"
    IN_SOURCE_NOT_PUBLISHED = "in_source_not_published"


GOVERNMENT_READER: Final = "regjeringen-attachments/1"
STORTING_READER: Final = "stortinget-vedlegg/1"
_STORTING_STATES = frozenset(
    {AttachmentState.CONTENT_NOT_IN_CORPUS, AttachmentState.IN_SOURCE_NOT_PUBLISHED}
)
#: Each reader's page roles and attachment states; neither reader carries the other's.
_READER_SHAPE = {
    GOVERNMENT_READER: (
        frozenset({"landing", "chapter"}),
        frozenset(AttachmentState) - _STORTING_STATES,
    ),
    STORTING_READER: (frozenset({"api_document"}), _STORTING_STATES),
}
#: The attachment reader each extractor's source is read by.
_READER_OF_EXTRACTOR = {
    "regjeringen-span/1": GOVERNMENT_READER,
    "stortinget-innst/1": STORTING_READER,
}


class VersionAttachment(Frozen):
    """One discovered attachment, where it is referenced, and what its captured bytes are.

    Discovery says the attachment exists; only bytes given for its URL, hashed
    here, say it was captured.
    """

    url: NonBlank
    kind: AttachmentKind
    found_at: tuple[FoundAt, ...] = Field(min_length=1)
    raw_sha256: Digest | None
    media_type: str | None
    state: AttachmentState


class VersionAttachments(Frozen):
    """The attachment inventory the trusted reader discovered, with its proof and gaps.

    Built only by :func:`~lovspor.forarbeider.attachment_discovery.discover_attachments`
    from raw pages; no caller list, reader name or flag enters it. ``discovery``
    is ``verified`` exactly when there is no discovery gap and every required
    page (each listed chapter and the landing page) was scanned; only then is
    the list, even an empty one, a count.

    An Innst. L (#1373) is read by ``stortinget-vedlegg/1`` instead
    (:mod:`lovspor.forarbeider.stortinget_vedlegg`): its one required page is
    the stored API body, its states are the vedlegg's own, and it has no
    rendition. Neither reader's shape is accepted under the other's name.
    """

    reader: Literal["regjeringen-attachments/1", "stortinget-vedlegg/1"] = GOVERNMENT_READER
    discovery: Literal["verified", "unverified"]
    pages_required: tuple[RequiredPage, ...] = Field(min_length=1)
    pages_scanned: tuple[ScannedPage, ...]
    attachments: tuple[VersionAttachment, ...]
    renditions: tuple[Rendition, ...]
    gaps: tuple[DiscoveryGap, ...]

    @model_validator(mode="after")
    def _verified_only_when_proved(self) -> Self:
        scanned = {(page.role, page.chapter_number) for page in self.pages_scanned}
        required = {(page.role, page.chapter_number) for page in self.pages_required}
        if not scanned <= required:
            raise ValueError("a scanned page is not a required page")
        proved = not self.gaps and scanned == required
        if (self.discovery == "verified") != proved:
            raise ValueError("discovery is verified exactly when every page is scanned, no gap")
        return self

    @model_validator(mode="after")
    def _one_reader_shape(self) -> Self:
        roles, states = _READER_SHAPE[self.reader]
        used = {page.role for page in self.pages_required}
        if not used | {page.role for page in self.pages_scanned} <= roles:
            raise ValueError("a page role this reader does not read")
        if any(item.state not in states for item in self.attachments):
            raise ValueError("an attachment state this reader does not give")
        if self.reader == STORTING_READER and self.renditions:
            raise ValueError("the Storting's XML lists no rendition")
        return self


class VersionContent(Frozen):
    """Everything the version id covers, in a fixed order. No version id, time or release."""

    document: VersionDocument
    extractor_version: ExtractorVersion = "regjeringen-span/1"
    classifier_version: Literal["span-candidates/1"] = "span-candidates/1"
    chapters_listed: tuple[Chapter, ...]
    parts: tuple[VersionPart, ...]
    document_gaps: tuple[VersionGap, ...]
    attachments: VersionAttachments

    @model_validator(mode="after")
    def _reader_fits_the_extractor(self) -> Self:
        if _READER_OF_EXTRACTOR[self.extractor_version] != self.attachments.reader:
            raise ValueError("the attachment reader does not read this extractor's source")
        storting = self.attachments.reader == STORTING_READER
        if storting != (self.document.source_document_id is None):
            raise ValueError("the reader and the numeric source id disagree")
        return self

    @model_validator(mode="after")
    def _discovery_covers_these_pages(self) -> Self:
        if self.attachments.reader == STORTING_READER:
            _require_one_body(self)
            return self
        required = {page.chapter_number for page in self.attachments.pages_required}
        if required != {None, *(chapter.chapter_number for chapter in self.chapters_listed)}:
            raise ValueError("discovery does not require exactly the listed chapters and landing")
        parts: dict[int | None, str] = {
            part.chapter_number: part.source_sha256 for part in self.parts
        }
        for page in self.attachments.pages_scanned:
            if page.role == "chapter" and parts.get(page.chapter_number) != page.raw_sha256:
                raise ValueError("discovery scanned a page that is not the part's page")
        return self


def _require_one_body(content: VersionContent) -> None:
    """The Storting's vedlegg are read from the one body every part was extracted from."""
    if len(content.attachments.pages_required) != 1:
        raise ValueError("the Storting reader requires exactly the one API body")
    bodies = {part.source_sha256 for part in content.parts}
    scanned = {page.raw_sha256 for page in content.attachments.pages_scanned}
    if len(bodies) > 1 or not scanned <= bodies:
        raise ValueError("discovery scanned a body that is not the parts' body")


# --- outside the hash --------------------------------------------------------------


class PageProvenance(Frozen):
    """Where and when one part's page was read."""

    part_id: NonBlank
    url: NonBlank
    raw_sha256: Digest
    retrieved_at: AwareDatetime


class SupportingProvenance(Frozen):
    """Where and when the landing page or a captured attachment was read."""

    role: Literal["landing", "capture"]
    url: NonBlank
    raw_sha256: Digest
    retrieved_at: AwareDatetime


class Provenance(Frozen):
    """The private records this version was built from, by digest."""

    extraction_sha256: Digest
    classification_sha256: Digest
    pages: tuple[PageProvenance, ...]
    supporting: tuple[SupportingProvenance, ...]


class Effect(StrEnum):
    """What a reason does to its axis: confirm it incomplete, or leave it unknown."""

    INCOMPLETE = "incomplete"
    UNKNOWN = "unknown"


class Reason(Frozen):
    """Why an axis is not complete, and where: the part and entry, when it has one."""

    code: NonBlank
    effect: Effect
    part_id: str | None = None
    entry_id: str | None = None
    detail: str | None = None


class SourceState(StrEnum):
    SOURCE_COMPLETE = "source_complete"
    SOURCE_INCOMPLETE = "source_incomplete"
    UNKNOWN = "unknown"


class PublicationState(StrEnum):
    PUBLICATION_COMPLETE = "publication_complete"
    PUBLICATION_INCOMPLETE = "publication_incomplete"
    UNKNOWN = "unknown"


def state_of(reasons: tuple[Reason, ...]) -> Effect | None:
    """Incomplete when any reason confirms it; unknown when any is open; else none."""
    effects = {reason.effect for reason in reasons}
    if Effect.INCOMPLETE in effects:
        return Effect.INCOMPLETE
    return Effect.UNKNOWN if effects else None


SOURCE_STATES = {
    None: SourceState.SOURCE_COMPLETE,
    Effect.INCOMPLETE: SourceState.SOURCE_INCOMPLETE,
    Effect.UNKNOWN: SourceState.UNKNOWN,
}
PUBLICATION_STATES = {
    None: PublicationState.PUBLICATION_COMPLETE,
    Effect.INCOMPLETE: PublicationState.PUBLICATION_INCOMPLETE,
    Effect.UNKNOWN: PublicationState.UNKNOWN,
}


class SourceCompleteness(Frozen):
    """Did we capture and faithfully extract everything the source publishes?

    A count is ``None`` when its input is missing: unknown, never zero.
    """

    state: SourceState
    parts_expected: int | None = Field(ge=0)
    parts_extracted: int = Field(ge=0)
    attachments_expected: int | None = Field(ge=0)
    attachments_captured: int | None = Field(ge=0)
    extraction_gaps: int = Field(ge=0)
    reasons: tuple[Reason, ...]

    @model_validator(mode="after")
    def _state_follows_reasons(self) -> Self:
        if self.state is not SOURCE_STATES[state_of(self.reasons)]:
            raise ValueError("source state does not follow from its reasons")
        return self


class PublicationCompleteness(Frozen):
    """Of what was extracted, how much may be published? Computed apart from the source axis."""

    state: PublicationState
    spans_total: int = Field(ge=0)
    spans_publishable: int = Field(ge=0)
    release_gaps: int = Field(ge=0)
    attachments_publishable: int | None = Field(ge=0)
    reasons: tuple[Reason, ...]

    @model_validator(mode="after")
    def _state_follows_reasons(self) -> Self:
        if self.state is not PUBLICATION_STATES[state_of(self.reasons)]:
            raise ValueError("publication state does not follow from its reasons")
        return self


class VersionManifest(Frozen):
    """One version of one proposition, its two completeness axes, and nothing cleared."""

    schema_version: Literal[3] = 3
    record_type: Literal["forarbeider_version_manifest"] = "forarbeider_version_manifest"
    release_state: Literal["private_ingestion"] = "private_ingestion"
    version_id: Digest
    content: VersionContent
    provenance: Provenance
    source: SourceCompleteness
    publication: PublicationCompleteness
    cleared: Literal[False] = False
    automatic_release_eligible: Literal[False] = False

    @model_validator(mode="after")
    def _publication_needs_source(self) -> Self:
        published = self.publication.state is PublicationState.PUBLICATION_COMPLETE
        if published and self.source.state is not SourceState.SOURCE_COMPLETE:
            raise ValueError("publication_complete requires source_complete")
        if published and self.publication.release_gaps:
            raise ValueError("publication_complete requires zero release gaps")
        _require_counts_follow_discovery(self.content.attachments, self.source)
        return self


def _require_counts_follow_discovery(
    attachments: VersionAttachments, source: SourceCompleteness
) -> None:
    """Counts only from verified discovery, and they are its counts; else no source_complete."""
    counts = (source.attachments_expected, source.attachments_captured)
    if attachments.discovery == "unverified":
        if counts != (None, None) or source.state is SourceState.SOURCE_COMPLETE:
            raise ValueError("attachment discovery is unverified: no count, no source_complete")
        return
    captured = sum(item.state is AttachmentState.CAPTURED for item in attachments.attachments)
    if counts != (len(attachments.attachments), captured):
        raise ValueError("attachment counts are not those of the verified discovery")


def canonical_text(model: BaseModel) -> str:
    """Sorted keys, two-space indent, UTF-8, one final newline."""
    return json.dumps(model.model_dump(mode="json"), **JSON_LAYOUT) + "\n"
