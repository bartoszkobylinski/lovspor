"""Both completeness axes of one version, computed from its content alone (#738, FC6; §2.3).

Nothing here takes a flag from a person: every reason is read off the parts,
gaps, coverage and attachment evidence a ``VersionContent`` records, so the
same content always gives the same verdict, and a stored verdict can be checked
by computing it again.

A reason either confirms an axis incomplete or leaves it unknown. Incomplete
wins over unknown; an axis with no reason is complete. A missing input (no
chapter navigation, an attachment discovery with a gap) is unknown and states
no count, never zero. Only the trusted reader's discovery, proved exhaustive
over every listed chapter page and the landing page, gives an attachment
count, and an empty one is then a real zero.

**Source**: every listed chapter is a part, every part's boundary and markup
are proved, its coverage is exact, no gap was recorded, attachment discovery
is exhaustive, and every discovered attachment was captured as bytes of a
supported format. A link found is never a file captured. An Innst. L vedlegg
(#1373) is a reference only: neither it nor the document gap at its place is a
source reason, whether its content is in the PDF only or inline.

**Fetched** (:func:`fetch_reasons`, owner decision 2026-12-15, C12): the source
axis read without its extraction gaps inside a part (a table, an unsupported or
malformed structure). The simple publication path omits those with a marker
and refuses on any other reason. It is a reading of the stored axis, not a
third axis, so no manifest byte changes.

**Publication**: never complete merely because the source is. It needs the
source complete, no release gap, and clearance evidence for every span and
attachment and for the publication constraints. FC3 labels are candidates, not
clearance, and no clearance evidence exists before FC5 and FC7: until then every
span lacks it, and the axis is ``unknown`` at best.
"""

from collections.abc import Iterator

from lovspor.forarbeider.document_classify import PrivacyCandidate, RightsCandidate
from lovspor.forarbeider.document_models import GapCode
from lovspor.forarbeider.version_models import (
    PUBLICATION_STATES,
    SOURCE_STATES,
    STORTING_READER,
    AttachmentState,
    Effect,
    PublicationCompleteness,
    Reason,
    SourceCompleteness,
    SourceState,
    VersionAttachments,
    VersionContent,
    VersionGap,
    VersionSpan,
    state_of,
)

#: Gaps that leave the evidence open rather than confirm something missing.
_OPEN_GAPS = frozenset(
    {
        GapCode.NAVIGATION_DISAGREES,
        GapCode.AMBIGUOUS_REGION,
        GapCode.MALFORMED_MARKUP,
        GapCode.BOUNDARY_UNCONFIRMED,
    }
)
_ATTACHMENT_REASONS = {
    AttachmentState.NOT_CAPTURED: ("attachment_not_captured", Effect.INCOMPLETE),
    AttachmentState.CONFLICTING: ("attachment_capture_conflicting", Effect.UNKNOWN),
    AttachmentState.UNSUPPORTED: ("attachment_unsupported", Effect.INCOMPLETE),
}
#: An Innst. L vedlegg (#1373) is published as a reference only and never blocks the
#: main text (owner decisions 2026-12-14 B, 2026-12-18): no source reason, and on the
#: publication axis the twin of a captured attachment's open clearance.
_REFERENCE_ONLY = frozenset(
    {AttachmentState.CONTENT_NOT_IN_CORPUS, AttachmentState.IN_SOURCE_NOT_PUBLISHED}
)
_RIGHTS_GAPS = {
    RightsCandidate.QUOTATION_REQUIRES_ASSESSMENT: "rights_unresolved",
    RightsCandidate.POSSIBLE_THIRD_PARTY: "third_party_work",
    RightsCandidate.UNRESOLVED: "rights_unresolved",
}
_SOURCE_GATE = {
    SourceState.SOURCE_INCOMPLETE: Effect.INCOMPLETE,
    SourceState.UNKNOWN: Effect.UNKNOWN,
}
#: Gaps inside a fetched part that only the extractor's reach explains: structure it cannot
#: shape (owner decision 2026-12-15, C12.2). On the simple path each is an omission with a
#: marker, never a reason to refuse. A gap about the page or its region (not fetched, refused,
#: conflicting, ambiguous or missing region, an unconfirmed boundary, a duplicate id, a
#: coverage mismatch) is not one: it questions which text the page holds, not its shape.
EXTRACTION_GAPS = frozenset(
    {
        GapCode.TABLE,
        GapCode.FOOTNOTE,
        GapCode.IMAGE,
        GapCode.FIGURE,
        GapCode.ATTACHMENT,
        GapCode.HIDDEN_CONTENT,
        GapCode.BARE_TEXT,
        GapCode.UNSUPPORTED_INLINE,
        GapCode.UNSUPPORTED_STRUCTURE,
        GapCode.MALFORMED_MARKUP,
    }
)
_EXTRACTION_CODES = frozenset(code.value for code in EXTRACTION_GAPS)


def source_completeness(content: VersionContent) -> SourceCompleteness:
    """The source axis of ``content``, with every reason and the part it concerns."""
    reasons = (
        *_chapter_reasons(content),
        *_gap_reasons(content),
        *_coverage_reasons(content),
        *_attachment_reasons(content.attachments),
    )
    return SourceCompleteness(
        state=SOURCE_STATES[state_of(reasons)],
        parts_expected=len(content.chapters_listed) or None,
        parts_extracted=len(content.parts),
        attachments_expected=_count(content.attachments, None),
        attachments_captured=_count(content.attachments, AttachmentState.CAPTURED),
        extraction_gaps=sum(1 for _ in _all_gaps(content)),
        reasons=reasons,
    )


def fetch_reasons(source: SourceCompleteness) -> tuple[Reason, ...]:
    """The source reasons left once extraction gaps inside a part are set apart (C12.2).

    None left means every listed page was fetched as the one its chapter names,
    its region and coverage proved, and every attachment reference read: the
    source is complete but for structure the extractor could not shape. The
    manifest's own state is unchanged by this reading, so its bytes are too.
    """
    return tuple(reason for reason in source.reasons if not _extraction_gap(reason))


def _extraction_gap(reason: Reason) -> bool:
    inside = reason.part_id is not None and reason.entry_id is not None
    return inside and reason.code in _EXTRACTION_CODES


def publication_completeness(
    content: VersionContent, source: SourceCompleteness
) -> PublicationCompleteness:
    """The publication axis: it reads the source axis's verdict, never the reverse."""
    entries = tuple(_entry_reasons(content))
    reasons = (
        *_source_gate(source),
        Reason(code="publication_constraints_absent", effect=Effect.UNKNOWN),
        *entries,
        *_attachment_publication(content.attachments),
    )
    return PublicationCompleteness(
        state=PUBLICATION_STATES[state_of(reasons)],
        spans_total=sum(1 for _ in _spans(content)),
        spans_publishable=0,
        release_gaps=sum(1 for reason in entries if reason.effect is Effect.INCOMPLETE),
        attachments_publishable=None if content.attachments.discovery == "unverified" else 0,
        reasons=reasons,
    )


# --- source ------------------------------------------------------------------------


def _chapter_reasons(content: VersionContent) -> Iterator[Reason]:
    """Every listed chapter is a part, and every part is a listed chapter."""
    if not content.chapters_listed:
        yield Reason(code="chapter_inventory_missing", effect=Effect.UNKNOWN)
    listed = {chapter.chapter_number for chapter in content.chapters_listed}
    present = {part.chapter_number: part.id for part in content.parts}
    for number in sorted(listed - present.keys()):
        yield Reason(code="chapter_missing", effect=Effect.INCOMPLETE, detail=f"ch{number}")
    for number in sorted(present.keys() - listed):
        yield Reason(code="chapter_unlisted", effect=Effect.INCOMPLETE, part_id=present[number])


def _all_gaps(content: VersionContent) -> Iterator[tuple[str | None, VersionGap]]:
    yield from ((None, gap) for gap in content.document_gaps)
    for part in content.parts:
        yield from ((part.id, entry) for entry in part.entries if isinstance(entry, VersionGap))


def _referenced(content: VersionContent) -> frozenset[str]:
    """Places of the document's vedlegg the Storting reader lists as references (#1373).

    The extractor keeps each top-level ``Vedlegg`` as a document gap; the verified
    reader lists the same place as an attachment, so the gap is that reference,
    not text missing from the main document. A regjeringen gap is never one.
    """
    if content.attachments.reader != STORTING_READER:
        return frozenset()
    return frozenset(
        found.locator for item in content.attachments.attachments for found in item.found_at
    )


def _gap_reasons(content: VersionContent) -> Iterator[Reason]:
    referenced = _referenced(content)
    for part_id, gap in _all_gaps(content):
        if part_id is None and gap.code is GapCode.ATTACHMENT and gap.locator in referenced:
            continue
        effect = Effect.UNKNOWN if gap.code in _OPEN_GAPS else Effect.INCOMPLETE
        yield Reason(
            code=gap.code.value,
            effect=effect,
            part_id=part_id,
            entry_id=gap.id,
            detail=gap.locator,
        )


def _coverage_reasons(content: VersionContent) -> Iterator[Reason]:
    for part in content.parts:
        if not part.coverage.exact:
            yield Reason(code="coverage_not_exact", effect=Effect.INCOMPLETE, part_id=part.id)


def _count(attachments: VersionAttachments, state: AttachmentState | None) -> int | None:
    """How many discovered attachments are in ``state`` (all, for ``None``); unverified: none."""
    if attachments.discovery == "unverified":
        return None
    return sum(1 for item in attachments.attachments if state in (None, item.state))


def _attachment_reasons(attachments: VersionAttachments) -> Iterator[Reason]:
    """Each discovery gap leaves the inventory unknown; each found but missing file is a loss."""
    for gap in attachments.gaps:
        detail = " ".join(filter(None, (gap.locator, gap.detail))) or None
        yield Reason(code=f"discovery_{gap.code}", effect=Effect.UNKNOWN, detail=detail)
    for item in attachments.attachments:
        if item.state in _ATTACHMENT_REASONS:
            code, effect = _ATTACHMENT_REASONS[item.state]
            yield Reason(code=code, effect=effect, detail=item.url)


# --- publication -------------------------------------------------------------------


def _source_gate(source: SourceCompleteness) -> Iterator[Reason]:
    if source.state in _SOURCE_GATE:
        yield Reason(code="source_not_complete", effect=_SOURCE_GATE[source.state])


def _spans(content: VersionContent) -> Iterator[VersionSpan]:
    for part in content.parts:
        yield from (entry for entry in part.entries if isinstance(entry, VersionSpan))


def _entries(content: VersionContent) -> Iterator[tuple[str | None, VersionSpan | VersionGap]]:
    for part in content.parts:
        yield from ((part.id, entry) for entry in part.entries)
    yield from ((None, gap) for gap in content.document_gaps)


def _entry_reasons(content: VersionContent) -> Iterator[Reason]:
    """Each entry's release gaps; an entry with none still lacks clearance evidence."""
    for part_id, entry in _entries(content):
        codes = []
        if entry.rights in _RIGHTS_GAPS:
            codes.append(_RIGHTS_GAPS[entry.rights])
        if entry.privacy is not PrivacyCandidate.NO_DETECTOR_HIT:
            codes.append("privacy_unresolved")
        effect = Effect.INCOMPLETE if codes else Effect.UNKNOWN
        for code in codes or ["clearance_evidence_absent"]:
            yield Reason(code=code, effect=effect, part_id=part_id, entry_id=entry.id)


def _attachment_publication(attachments: VersionAttachments) -> Iterator[Reason]:
    if attachments.discovery == "unverified":
        yield Reason(code="attachment_discovery_unverified", effect=Effect.UNKNOWN)
    for item in attachments.attachments:
        if item.state in _REFERENCE_ONLY:
            yield Reason(code="attachment_reference_only", effect=Effect.UNKNOWN, detail=item.url)
            continue
        captured = item.state is AttachmentState.CAPTURED
        yield Reason(
            code="attachment_clearance_absent" if captured else "attachment_unpublishable",
            effect=Effect.UNKNOWN if captured else Effect.INCOMPLETE,
            detail=item.url,
        )
