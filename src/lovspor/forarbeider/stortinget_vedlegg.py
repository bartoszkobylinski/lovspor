"""The vedlegg of an Innst. L, listed from its one stored API body (#1373, FC6).

Reader ``stortinget-vedlegg/1``. The extractor
(:mod:`lovspor.forarbeider.stortinget_extract`) turns each top-level
``Vedlegg`` into a document gap (``attachment``) whose ``detail`` says what
the XML states of it; this reader lists those gaps as the version's
attachments, fetching nothing:

- ``vedlegg:pdf-only``: the XML says the vedlegg is in the PDF only. It is a
  reference to the official PDF of the Innst., the link the API's
  ``publikasjoner`` listing gives, when the caller passes it; without it, the
  reference names the publication's API URL. Either way the state is
  ``content_not_in_corpus``: the vedlegg's content is not in the corpus.
- ``vedlegg:in-source``: the XML carries the vedlegg inline. It is listed,
  at the API URL and its place in the body, as ``in_source_not_published``:
  its text stays a gap and is omitted with a marker when rendered.

Why one body is a complete source for the vedlegg list, so the discovery is
``verified``: the Storting serves the whole Innst. in one ``/eksport/publikasjon``
response, with no paging or landing page to miss, and the extractor refuses a
body whose root does not state ``Status="Komplett"``. A vedlegg is an element
of that body: inline, it is there with its content; in the PDF only, the body
states so in its place. This reader parses the same bytes again and requires
every ``Vedlegg`` element, at any depth, to be one of the listed gaps; one that
is not (nested where the extractor does not list it) is a discovery gap, and
the discovery is then ``unverified``. "Verified" proves the list the XML
states; whether the PDF holds a vedlegg the XML never mentions is not
knowable from the XML, and no PDF is ever fetched.
"""

import hashlib
from urllib.parse import urlsplit

from lovspor.forarbeider.attachment_discovery import (
    DiscoveryGap,
    FoundAt,
    RequiredPage,
    ScannedPage,
)
from lovspor.forarbeider.document_models import DocumentExtraction, Gap, GapCode
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.stortinget_extract import (
    PDF_ONLY_DETAIL,
    SOURCE_ONLY_DETAIL,
    innstilling_root,
)
from lovspor.forarbeider.stortinget_walker import locator_below
from lovspor.forarbeider.version_models import (
    STORTING_READER,
    AttachmentState,
    VersionAttachment,
    VersionAttachments,
)

VEDLEGG_READER = STORTING_READER
_STATES = {
    PDF_ONLY_DETAIL: AttachmentState.CONTENT_NOT_IN_CORPUS,
    SOURCE_ONLY_DETAIL: AttachmentState.IN_SOURCE_NOT_PUBLISHED,
}
_PDF_HOST = "www.stortinget.no"
_BODY = RequiredPage(role="api_document")


def official_pdf(publication_id: str, pdf_url: str) -> str:
    """``pdf_url`` when it is this Innst.'s PDF on www.stortinget.no, as the listing gives it.

    Raises:
        ForarbeiderRefusedError: ``invalid_source_url`` for any other URL.
    """
    parts = urlsplit(pdf_url)
    if (
        parts.scheme != "https"
        or parts.netloc != _PDF_HOST
        or parts.query
        or parts.fragment
        or not parts.path.endswith(f"/{publication_id}.pdf")
    ):
        raise ForarbeiderRefusedError(RefusalReason.INVALID_SOURCE_URL, "vedlegg PDF")
    return pdf_url


def read_vedlegg(
    extraction: DocumentExtraction, payload: bytes, publication_id: str, pdf_url: str | None
) -> VersionAttachments:
    """The vedlegg ``extraction`` lists from ``payload``, with every vedlegg proved listed.

    Raises:
        ForarbeiderRefusedError: ``invalid_source_url`` for a PDF link of another document.
    """
    pdf = extraction.source_url if pdf_url is None else official_pdf(publication_id, pdf_url)
    digest = hashlib.sha256(payload).hexdigest()
    listed = [g for g in extraction.gaps if g.code is GapCode.ATTACHMENT and g.detail in _STATES]
    gaps = (*_unread(extraction, digest), *_unlisted(payload, listed, digest))
    return VersionAttachments(
        reader=STORTING_READER,
        discovery="unverified" if gaps else "verified",
        pages_required=(_BODY,),
        pages_scanned=(ScannedPage(role="api_document", raw_sha256=digest),),
        attachments=tuple(_attachment(gap, digest, pdf, extraction.source_url) for gap in listed),
        renditions=(),
        gaps=gaps,
    )


def _attachment(gap: Gap, digest: str, pdf: str, source_url: str) -> VersionAttachment:
    state = _STATES[str(gap.detail)]
    return VersionAttachment(
        url=pdf if state is AttachmentState.CONTENT_NOT_IN_CORPUS else source_url,
        kind="attachment",
        found_at=(FoundAt(page_sha256=digest, locator=str(gap.locator)),),
        raw_sha256=None,
        media_type=None,
        state=state,
    )


def _unread(extraction: DocumentExtraction, digest: str) -> tuple[DiscoveryGap, ...]:
    """An attachment gap whose detail this reader does not know: never guessed into a state."""
    return tuple(
        DiscoveryGap(
            code="unrecognized_reference", page_sha256=digest, locator=g.locator, detail=g.detail
        )
        for g in extraction.gaps
        if g.code is GapCode.ATTACHMENT and g.detail not in _STATES
    )


def _unlisted(payload: bytes, listed: list[Gap], digest: str) -> tuple[DiscoveryGap, ...]:
    """Every ``Vedlegg`` in the body that is not a listed gap, at any depth."""
    root = innstilling_root(payload)
    places = {gap.locator for gap in listed}
    found = (locator_below(element, root) for element in root.iter("Vedlegg"))
    return tuple(
        DiscoveryGap(code="unknown_container", page_sha256=digest, locator=place, detail="Vedlegg")
        for place in found
        if place not in places
    )
