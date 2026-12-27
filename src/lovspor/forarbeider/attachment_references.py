"""#1311 decision B (2026-12-14): an attachment is published as a reference, never as content.

A document with attachments is no longer refused as a whole. Each attachment
the FC7 v2 decision allows as a reference only (``attachment:reference``) is
listed after the main text with its number, its title and its link to
regjeringen.no; none of its bytes are read here, and none are rendered.

The references are read from the raw pages alone, so the same evidence gives
the same list: they are numbered in the order the document first references
them (the chapter pages in part order, then the landing page), and the title
is the text of that first reference, whitespace collapsed. A reference
without text has no title (``None``); the renderer then names it
``Vedlegg <number>``. A referenced URL no element links to is numbered last,
in URL order.
"""

import hashlib
from collections.abc import Iterator

from pydantic import BaseModel, ConfigDict, Field

from lovspor.forarbeider.attachment_discovery import canonical_url
from lovspor.forarbeider.document_extract import SourcePage
from lovspor.forarbeider.document_models import DocumentExtraction
from lovspor.forarbeider.page import page_document
from lovspor.forarbeider.policy_evaluation import REFERENCE_RULE, PolicyDecisionV2
from lovspor.forarbeider.version_manifest import Evidence


class AttachmentReference(BaseModel):
    """One attachment as published: its number, its source title (if any) and its URL."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    number: int = Field(ge=1)
    title: str | None
    url: str


def attachment_references(
    evidence: Evidence, extraction: DocumentExtraction, decision: PolicyDecisionV2
) -> tuple[AttachmentReference, ...]:
    """The attachments ``decision`` allows as references only, numbered and titled."""
    urls = {
        item.url
        for item in decision.attachments
        if item.decision == "allow" and item.rule == REFERENCE_RULE
    }
    titles = _first_titles(_ordered_pages(evidence, extraction), urls)
    ordered = [*titles, *sorted(urls - titles.keys())]
    return tuple(
        AttachmentReference(number=number, title=titles.get(url), url=url)
        for number, url in enumerate(ordered, start=1)
    )


def _ordered_pages(evidence: Evidence, extraction: DocumentExtraction) -> list[SourcePage]:
    by_sha = {hashlib.sha256(page.payload).hexdigest(): page for page in evidence.pages}
    chapters = [by_sha[part.source_sha256] for part in extraction.parts]
    return [*chapters, *([] if evidence.landing is None else [evidence.landing])]


def _first_titles(pages: list[SourcePage], urls: set[str]) -> dict[str, str | None]:
    found: dict[str, str | None] = {}
    for page in pages:
        for url, title in _links(page):
            if url in urls and url not in found:
                found[url] = title
    return found


def _links(page: SourcePage) -> Iterator[tuple[str, str | None]]:
    """Every ``href`` of the page in document order, with its element's collapsed text."""
    for element in page_document(page.payload).iter():
        href = element.get("href") if isinstance(element.tag, str) else None
        if href is not None:
            text = " ".join(element.text_content().split())
            yield canonical_url(page.url, href), text or None
