"""What a regjeringen.no URL and an official reference prove about a document.

The numeric ``idNNN`` of the URL is the upstream identity. The typed reference
is read from the slug and again from the page, and :mod:`lovspor.forarbeider.page`
requires the two to agree; nothing here derives an identity from a title.
"""

import re
from typing import Literal
from urllib.parse import urljoin, urlsplit

from pydantic import BaseModel, ConfigDict

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason

ALLOWED_HOST = "www.regjeringen.no"
DocumentType = Literal["prop-l", "prop-ls", "otprp", "innst-l"]
#: Who publishes a family's source: the Government's site or the Storting's API (#1373).
SourceProvider = Literal["regjeringen.no", "data.stortinget.no"]

# Bounded here, before ``int()``: past 4,300 digits that raises an untyped ValueError.
_DOCUMENT_PATH = re.compile(r"/no/dokumenter/(?P<slug>[^/]+)/id(?P<id>[1-9]\d{0,11})/")
_SLUG = re.compile(
    r"prop\.-(?P<number>[1-9]\d{0,4})-(?P<letter>ls|l)-(?P<first>\d{4})(?P<second>\d{4})"
)
#: Ot.prp., the pre-2009 Prop. L (#1311): ``otprp-nr-28-2002-2003-``, read on id171771.
_OTPRP_SLUG = re.compile(r"otprp-nr-(?P<number>[1-9]\d{0,4})-(?P<first>\d{4})-(?P<second>\d{4})-")
_REFERENCE = re.compile(
    r"Prop\. (?P<number>[1-9]\d{0,4}) (?P<letter>[A-Z]+) "
    r"\((?P<first>\d{4})\u2013(?P<second>\d{4})\)"
)
#: The source states an Ot.prp. session with a hyphen, not Prop.'s en dash (id171771).
_OTPRP_REFERENCE = re.compile(
    r"Ot\.prp\. nr\. (?P<number>[1-9]\d{0,4}) \((?P<first>\d{4})-(?P<second>\d{4})\)"
)
_CHAPTER_QUERY = re.compile(r"ch=(?P<chapter>[1-9]\d{0,4})")
_DOCUMENT_TYPES: dict[str, DocumentType] = {"l": "prop-l", "ls": "prop-ls"}
_PROP_LABELS = {"prop-l": "L", "prop-ls": "LS"}
_EN_DASH = "\u2013"


class OfficialReference(BaseModel):
    """A reference such as Prop. 54 LS, as ``(document_type, session, proposition_number)``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    document_type: DocumentType
    session: str
    proposition_number: int


class SourceLocator(BaseModel):
    """One allowlisted page of one proposition; ``chapter`` is ``None`` on the landing page."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    slug: str
    document_id: int
    reference: OfficialReference
    chapter: int | None

    @property
    def canonical_url(self) -> str:
        return f"https://{ALLOWED_HOST}/no/dokumenter/{self.slug}/id{self.document_id}/"

    @property
    def page_url(self) -> str:
        suffix = "" if self.chapter is None else f"?ch={self.chapter}"
        return self.canonical_url + suffix


def parse_source_url(url: str) -> SourceLocator:
    """The locator ``url`` proves, refusing anything but an exact document URL.

    The closing comparison catches what ``urlsplit`` quietly strips, such as
    a trailing newline.

    Raises:
        ForarbeiderRefusedError: wrong host, scheme, path, query or type.
    """
    path, query = _allowlisted_parts(url)
    document = _DOCUMENT_PATH.fullmatch(path)
    if document is None:
        raise ForarbeiderRefusedError(RefusalReason.INVALID_SOURCE_URL, url)
    locator = SourceLocator(
        slug=document["slug"],
        document_id=int(document["id"]),
        reference=_reference_from_slug(document["slug"], url),
        chapter=_chapter_from_query(query),
    )
    if locator.page_url != url:
        raise ForarbeiderRefusedError(RefusalReason.INVALID_SOURCE_URL, url)
    return locator


def parse_reference(text: str) -> OfficialReference:
    """The reference a heading or a metadata tag states, whole or not at all.

    Raises:
        ForarbeiderRefusedError: not a reference, or not a Prop. L / LS or an Ot.prp.
    """
    old = _OTPRP_REFERENCE.fullmatch(text)
    if old is not None:
        return _reference("otprp", old["first"], old["second"], old["number"])
    match = _REFERENCE.fullmatch(text)
    if match is None:
        raise ForarbeiderRefusedError(RefusalReason.REFERENCE_MISSING, "official reference")
    document_type = _DOCUMENT_TYPES.get(match["letter"].lower())
    if document_type is None:
        raise ForarbeiderRefusedError(RefusalReason.UNSUPPORTED_DOCUMENT_TYPE, match["letter"])
    return _reference(document_type, match["first"], match["second"], match["number"])


def citation(document_type: str, session: str, number: int) -> str:
    """The reference as the source writes it, e.g. ``Ot.prp. nr. 28 (2002-2003)`` (#1311).

    A Prop. or Innst. L session takes an en dash instead, as in ``Prop. 9 L``
    and ``Innst. 78 L (2024\u20132025)`` (#1373); any other
    type is named as it is stored after ``Prop.``.
    """
    if document_type == "otprp":
        return f"Ot.prp. nr. {number} ({session})"
    if document_type == "innst-l":
        return f"Innst. {number} L ({session.replace('-', _EN_DASH)})"
    label = _PROP_LABELS.get(document_type, document_type)
    return f"Prop. {number} {label} ({session.replace('-', _EN_DASH)})"


def _reference(
    document_type: DocumentType, first: str, second: str, number: str
) -> OfficialReference:
    return OfficialReference(
        document_type=document_type,
        session=_session(first, second),
        proposition_number=int(number),
    )


def chapter_of(href: str, parent: SourceLocator) -> tuple[int, str]:
    """The number and exact URL of a chapter link, which must be a chapter of ``parent``.

    Raises:
        ForarbeiderRefusedError: the link is anything else, ``chapter_foreign``.
    """
    locator = _page_of(href, parent)
    if locator.chapter is None:
        raise ForarbeiderRefusedError(RefusalReason.CHAPTER_FOREIGN, href)
    return locator.chapter, locator.page_url


def paging_target(href: str, parent: SourceLocator) -> int:
    """The chapter a paging link of ``parent`` leads to, 0 for the landing page.

    Raises:
        ForarbeiderRefusedError: the link leaves the document, ``chapter_foreign``.
    """
    return _page_of(href, parent).chapter or 0


def _page_of(href: str, parent: SourceLocator) -> SourceLocator:
    foreign = ForarbeiderRefusedError(RefusalReason.CHAPTER_FOREIGN, href)
    try:
        locator = parse_source_url(urljoin(parent.canonical_url, href))
    except ForarbeiderRefusedError as error:
        raise foreign from error
    if locator.canonical_url != parent.canonical_url:
        raise foreign
    return locator


def _allowlisted_parts(url: str) -> tuple[str, str]:
    try:
        parts = urlsplit(url)
    except ValueError as error:
        raise ForarbeiderRefusedError(RefusalReason.INVALID_SOURCE_URL, url) from error
    if parts.netloc != ALLOWED_HOST:
        raise ForarbeiderRefusedError(RefusalReason.HOST_NOT_ALLOWED, parts.netloc)
    if parts.scheme != "https" or parts.fragment:
        raise ForarbeiderRefusedError(RefusalReason.INVALID_SOURCE_URL, url)
    return parts.path, parts.query


def _reference_from_slug(slug: str, url: str) -> OfficialReference:
    match = _SLUG.fullmatch(slug)
    old = _OTPRP_SLUG.fullmatch(slug)
    if match is not None:
        document_type = _DOCUMENT_TYPES[match["letter"]]
    elif old is not None:
        match, document_type = old, "otprp"
    else:
        raise ForarbeiderRefusedError(RefusalReason.UNSUPPORTED_DOCUMENT_TYPE, slug)
    try:
        return _reference(document_type, match["first"], match["second"], match["number"])
    except ForarbeiderRefusedError as error:
        raise ForarbeiderRefusedError(RefusalReason.INVALID_SOURCE_URL, url) from error


def _chapter_from_query(query: str) -> int | None:
    if not query:
        return None
    match = _CHAPTER_QUERY.fullmatch(query)
    if match is None:
        raise ForarbeiderRefusedError(RefusalReason.UNEXPECTED_QUERY, query)
    return int(match["chapter"])


def _session(first: str, second: str) -> str:
    if int(second) != int(first) + 1:
        raise ForarbeiderRefusedError(RefusalReason.CONFLICTING_IDENTITY, f"{first}-{second}")
    return f"{first}-{second}"
