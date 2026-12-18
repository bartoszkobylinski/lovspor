"""An Innst. L from the Storting's XML, extracted into a ``DocumentExtraction`` (#1373).

The source is the body of ``/eksport/publikasjon`` on data.stortinget.no for
one ``inns-YYYYZZ-NNNl`` id, in the format used from the 2016-2017 session
on. It is refused unless the root states ``Status="Komplett"`` and the id and
the document's own ``Navn`` and ``Aar`` name the same Innst. L.

Parts, in source order, each over the same API URL and raw digest:

* the front matter (``Startseksjon``), titled by its ``Doktit``, so the cover
  text (reference, source proposition, ``Til Stortinget``) is never dropped;
* one per ``Kapittel`` of ``Hovedseksjon``, titled by its ``Tittel``;
* the minority proposals (``ForslagFraMindretall``), titled by their ``Tittel``;
* the closing section (``Sluttseksjon``: the tilråding with the law text, then
  the signature), titled by the ``Tittel`` of ``KomTilrading``.

A top-level element without a title, or of a kind not listed here, is a
document gap carrying its text. The document's title is its ``Ingress``, the
line that names the subject: ``Doktit`` reads the same for every
recommendation of a committee. A ``Vedlegg`` is never extracted here: each is
one document gap (``attachment``) holding its text, and its ``detail`` says
whether the source states the attachment exists in the PDF only.

Nothing is fetched and nothing is written. The same bytes, id and time give
the same extraction.
"""

import hashlib
from collections.abc import Iterator
from datetime import datetime
from typing import Literal, NamedTuple

from lxml import etree

from lovspor.forarbeider.chapter_models import normalized
from lovspor.forarbeider.document_extract import entries_coverage
from lovspor.forarbeider.document_models import DocumentExtraction, Gap, GapCode, Part
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.models import Chapter
from lovspor.forarbeider.stortinget_identity import (
    document_id,
    publication_url,
    require_agreement,
)
from lovspor.forarbeider.stortinget_walker import (
    XmlEntryWalker,
    locator_below,
    source_line,
    source_text,
)
from lovspor.parsing.xml_normalizer import safe_parser

INNST_EXTRACTOR_VERSION: Literal["stortinget-innst/1"] = "stortinget-innst/1"
#: ``detail`` of a vedlegg gap whose text states the attachment is only in the PDF.
PDF_ONLY_DETAIL = "vedlegg:pdf-only"
#: ``detail`` of a vedlegg gap whose content the XML holds but this extractor does not read.
SOURCE_ONLY_DETAIL = "vedlegg:in-source"
_PDF_ONLY_MARKER = "finnes kun i PDF"
_COMPLETE = "Komplett"
_ROOT = "Innstilling"
#: Top-level element, and the child whose ``Tittel`` names its part (None: the element itself).
_TITLED_BY = {
    "Kapittel": None,
    "ForslagFraMindretall": None,
    "Sluttseksjon": "KomTilrading",
}


class _Candidate(NamedTuple):
    """One top-level element that may become a part, with the title it states."""

    element: etree._Element
    title: str | None


def extract_innstilling(
    payload: bytes, publication_id: str, retrieved_at: datetime
) -> DocumentExtraction:
    """The Innst. L in ``payload`` as ordered parts and explicit gaps.

    Raises:
        ForarbeiderRefusedError: unreadable XML or a DOCTYPE (``input_unreadable``),
            not an ``Innstilling`` (``unsupported_document_type``), not complete
            (``incomplete_page``), no reference or a reference naming another
            document, or no ``Ingress`` (``title_missing``).
    """
    root = _parsed(payload)
    front = root.find("Startseksjon")
    reference = require_agreement(publication_id, _stated_reference(front))
    url = publication_url(publication_id)
    source = _Source(document_id(publication_id), url, hashlib.sha256(payload).hexdigest())
    candidates, gaps = _candidates(root, front)
    parts = [_part(source, retrieved_at, number, item) for number, item in enumerate(candidates, 1)]
    return DocumentExtraction(
        **reference.model_dump(),
        extractor_version=INNST_EXTRACTOR_VERSION,
        document_id=source.document_id,
        source_document_id=None,
        source_url=url,
        title=_title(front),
        ministry=None,
        chapters_listed=_listed(parts, url),
        parts=tuple(parts),
        gaps=_numbered(source.document_id, gaps),
    )


def _listed(parts: list[Part], url: str) -> tuple[Chapter, ...]:
    """The document's own top-level divisions, as the navigation a chapter page states."""
    return tuple(Chapter(chapter_number=p.chapter_number, title=p.title, url=url) for p in parts)


def _numbered(ident: str, gaps: list[Gap]) -> tuple[Gap, ...]:
    return tuple(
        gap.model_copy(update={"id": f"{ident}/document/{index}"})
        for index, gap in enumerate(gaps, 1)
    )


def innstilling_root(payload: bytes) -> etree._Element:
    """The root of a complete ``Innstilling`` in ``payload``, read as the extractor reads it.

    Raises:
        ForarbeiderRefusedError: as :func:`extract_innstilling` for the same bytes.
    """
    return _parsed(payload)


def _parsed(payload: bytes) -> etree._Element:
    """The root of a complete ``Innstilling``; a DOCTYPE is refused before parsing."""
    if b"<!DOCTYPE" in payload.upper():
        raise ForarbeiderRefusedError(RefusalReason.INPUT_UNREADABLE, "DOCTYPE in the XML")
    try:
        root = etree.fromstring(payload, safe_parser(remove_blank_text=False))
    except etree.XMLSyntaxError as error:
        raise ForarbeiderRefusedError(RefusalReason.INPUT_UNREADABLE, "malformed XML") from error
    # A DOCTYPE in another encoding passes the byte check; the parsed tree states it.
    if root.getroottree().docinfo.internalDTD is not None:
        raise ForarbeiderRefusedError(RefusalReason.INPUT_UNREADABLE, "DOCTYPE in the XML")
    if root.tag != _ROOT:
        raise ForarbeiderRefusedError(RefusalReason.UNSUPPORTED_DOCUMENT_TYPE, str(root.tag))
    if root.get("Status") != _COMPLETE:
        raise ForarbeiderRefusedError(RefusalReason.INCOMPLETE_PAGE, str(root.get("Status")))
    return root


def _child_text(parent: etree._Element | None, tag: str) -> str:
    found = parent.find(tag) if parent is not None else None
    return normalized(source_text(found)) if found is not None else ""


def _stated_reference(front: etree._Element | None) -> str:
    return f"{_child_text(front, 'Navn')} {_child_text(front, 'Aar')}"


def _title(front: etree._Element | None) -> str:
    title = _child_text(front, "Ingress")
    if not title:
        raise ForarbeiderRefusedError(RefusalReason.TITLE_MISSING, "Ingress")
    return title


def _candidates(
    root: etree._Element, front: etree._Element | None
) -> tuple[list[_Candidate], list[Gap]]:
    """Top-level elements that become parts, in order; every other one a document gap.

    Gaps come in source order, after any text lying loose between those elements.
    """
    candidates: list[_Candidate] = []
    gaps = [_loose_gap(text) for text in _loose(root)]
    if front is not None:
        candidates.append(_Candidate(front, _child_text(front, "Doktit") or None))
    for element in _top_level(root):
        if element.tag in _TITLED_BY and (title := _stated_title(element)):
            candidates.append(_Candidate(element, title))
        elif element.tag in _TITLED_BY:
            gaps.append(_document_gap(GapCode.BOUNDARY_UNCONFIRMED, element, None))
        elif element.tag == "Vedlegg":
            gaps.append(_attachment_gap(element))
        elif element is not front:
            gaps.append(_document_gap(GapCode.UNSUPPORTED_STRUCTURE, element, None))
    if candidates and candidates[0].title is None:
        gaps.insert(0, _document_gap(GapCode.BOUNDARY_UNCONFIRMED, candidates.pop(0).element, None))
    return candidates, gaps


def _top_level(root: etree._Element) -> Iterator[etree._Element]:
    """Children of the root, with those of ``Hovedseksjon`` in its place."""
    for child in root:
        if child.tag == "Hovedseksjon":
            yield from (item for item in child if isinstance(item.tag, str))
        elif isinstance(child.tag, str):
            yield child


def _loose(root: etree._Element) -> list[str]:
    """Text lying between the top-level elements, outside every part."""
    holders = [root, *root.findall("Hovedseksjon")]
    texts = [holder.text for holder in holders] + [c.tail for h in holders for c in h]
    return [normalized(text) for text in texts if text and normalized(text)]


def _stated_title(element: etree._Element) -> str | None:
    holder_tag = _TITLED_BY[str(element.tag)]
    holder = element.find(holder_tag) if holder_tag else element
    return _child_text(holder, "Tittel") or None


def _loose_gap(text: str) -> Gap:
    return Gap(id="pending", code=GapCode.BARE_TEXT, scope="document", locator=".", text=text)


def _attachment_gap(element: etree._Element) -> Gap:
    text = normalized(source_text(element))
    detail = PDF_ONLY_DETAIL if _PDF_ONLY_MARKER in text else SOURCE_ONLY_DETAIL
    return _document_gap(GapCode.ATTACHMENT, element, detail)


def _document_gap(code: GapCode, element: etree._Element, detail: str | None) -> Gap:
    root = element.getroottree().getroot()
    return Gap(
        id="pending",
        code=code,
        scope="document",
        locator=locator_below(element, root),
        source_line=source_line(element),
        text=normalized(source_text(element)) or None,
        detail=detail if detail is not None else str(element.tag),
    )


class _Source(NamedTuple):
    document_id: str
    url: str
    sha256: str


def _part(source: _Source, retrieved_at: datetime, number: int, candidate: _Candidate) -> Part:
    part_id = f"{source.document_id}-ch{number}"
    entries = XmlEntryWalker(part_id, candidate.element).walk()
    coverage = entries_coverage(source_text(candidate.element), entries)
    if not coverage.exact:
        entries.append(Gap(id=f"{part_id}/part/1", code=GapCode.COVERAGE_MISMATCH, scope="part"))
    return Part(
        id=part_id,
        chapter_number=number,
        title=str(candidate.title),
        annex=False,
        source_page_url=source.url,
        source_sha256=source.sha256,
        retrieved_at=retrieved_at,
        entries=tuple(entries),
        coverage=coverage,
    )
