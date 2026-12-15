"""One saved regjeringen.no chapter page, read into typed metadata.

A chapter page (``?ch=N``) is the only input: the landing page carries the
same identity but no chapter navigation (read on Prop. 54 LS and Prop. 112 L,
2026-10-31). Each identity fact must be stated by the markup this module knows
and must agree with every other statement of it, and ``N`` must be what the
page's paging links say it is. There are no fallbacks: an unfamiliar page is
refused, not approximated.

``published_at`` stays ``None``. ``DC.Date`` equals the date of the tilråding
in the samples, the page states no publication date, and a date is not
inferred from one that happens to be close.
"""

import hashlib
from collections.abc import Iterable
from datetime import datetime

from lxml import etree, html
from pydantic import BaseModel, ConfigDict, ValidationError

from lovspor.forarbeider.completeness import require_whole_page
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.identity import (
    SourceLocator,
    chapter_of,
    paging_target,
    parse_reference,
    parse_source_url,
)
from lovspor.forarbeider.models import Chapter, ForarbeidRecord

#: What every record states whatever the page says: never read from a source.
_FIXED_FIELDS: dict[str, object] = {
    "schema_version": 1,
    "source_document_type": "forarbeid",
    "normative": False,
    "published_at": None,
    "parser_version": 1,
    "source_provider": "regjeringen.no",
    "rights_basis": "åndsverkloven § 14",
    "source_license": None,
}

_PROPOSITION_TYPE = "Proposisjon"
_HEADER = "//main//div[contains(concat(' ', normalize-space(@class), ' '), ' content-header ')]"
_SUBHEADER = "./h2[contains(concat(' ', normalize-space(@class), ' '), ' subheader ')]"
_SCRIPT_TITLE_CONTROL = ".//*[@data-show-doctitle]"
"""The control regjeringen.no's script puts into a long subheader; the served page has none."""
_OWNERS = "//div[@data-nav='content-owner-link']//a"
_NAVIGATION = "//ul[@data-longdoc-table-of-content]"


class PropositionFacts(BaseModel):
    """What a chapter page proves, before the operator's inputs are added."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    locator: SourceLocator
    title: str
    ministry: str | None
    chapters: tuple[Chapter, ...]


def build_record(payload: bytes, source_url: str, retrieved_at: datetime) -> ForarbeidRecord:
    """The metadata record of ``payload``, depending on these inputs alone.

    Raises:
        ForarbeiderRefusedError: the input fails any check of this package.
    """
    facts = read_proposition(payload, source_url)
    fields = {
        **_FIXED_FIELDS,
        **identity_fields(facts.locator),
        "title": facts.title,
        "ministry": facts.ministry,
        "retrieved_at": retrieved_at,
        "source_sha256": hashlib.sha256(payload).hexdigest(),
        "chapters": facts.chapters,
    }
    try:
        return ForarbeidRecord.model_validate(fields)
    except ValidationError as error:
        raise ForarbeiderRefusedError(RefusalReason.SCHEMA_INVALID, source_url) from error


def identity_fields(locator: SourceLocator) -> dict[str, object]:
    return {
        "id": f"regjeringen-{locator.document_id}",
        "document_type": locator.reference.document_type,
        "session": locator.reference.session,
        "proposition_number": locator.reference.proposition_number,
        "source_document_id": locator.document_id,
        "source_url": locator.canonical_url,
        "source_page_url": locator.page_url,
    }


def read_proposition(payload: bytes, source_url: str) -> PropositionFacts:
    """Every fact the page at ``source_url`` proves about its proposition.

    Raises:
        ForarbeiderRefusedError: the page is refused, with a typed reason.
    """
    locator = parse_source_url(source_url)
    if locator.chapter is None:
        raise ForarbeiderRefusedError(RefusalReason.CHAPTER_PAGE_REQUIRED, source_url)
    text = _text(payload)
    root = _document(text)
    _require_proposition(root)
    require_whole_page(text)
    _require_footer(root)
    _require_identity(root, locator)
    chapters = _chapters(root, locator)
    _require_page_chapter(root, locator, locator.chapter, chapters[-1].chapter_number)
    return PropositionFacts(
        locator=locator,
        title=_title(root, locator),
        ministry=_ministry(root, locator),
        chapters=chapters,
    )


def page_document(payload: bytes) -> html.HtmlElement:
    """The parsed tree of a page :func:`read_proposition` already passed."""
    return _document(_text(payload))


def _text(payload: bytes) -> str:
    """Strict UTF-8."""
    try:
        return payload.decode()
    except UnicodeDecodeError as error:
        raise ForarbeiderRefusedError(RefusalReason.UNREADABLE_PAGE, "saved page") from error


def _document(text: str) -> html.HtmlElement:
    """lxml's default HTML parser already has ``no_network`` on."""
    try:
        return html.document_fromstring(text)
    except (ValueError, etree.ParserError) as error:
        raise ForarbeiderRefusedError(RefusalReason.UNREADABLE_PAGE, "saved page") from error


def _require_footer(root: html.HtmlElement) -> None:
    """Catches a cut list given closing tags afterwards; only the tree tells text from a tag."""
    if root.xpath(_NAVIGATION) and not root.xpath(f"{_NAVIGATION}/following::footer"):
        raise ForarbeiderRefusedError(RefusalReason.INCOMPLETE_PAGE, "page footer")


def _clean(text: str) -> str:
    return " ".join(text.split())


def _one(values: Iterable[str], name: str) -> str | None:
    """The single value ``values`` states, ``None`` for none, refused when they differ."""
    distinct = {_clean(value) for value in values}
    if len(distinct) > 1:
        raise ForarbeiderRefusedError(RefusalReason.CONFLICTING_IDENTITY, name)
    return distinct.pop() if distinct else None


def _meta(root: html.HtmlElement, attribute: str, name: str) -> str | None:
    values = root.xpath(f"//meta[@{attribute}=$name]/@content", name=name)
    return _one(values, name)


def _required_meta(root: html.HtmlElement, tag: tuple[str, str], missing: RefusalReason) -> str:
    value = _meta(root, *tag)
    if not value:
        raise ForarbeiderRefusedError(missing, tag[1])
    return value


def _require_proposition(root: html.HtmlElement) -> None:
    stated = _required_meta(root, ("name", "DC.Type"), RefusalReason.DOM_CHANGED)
    if stated != _PROPOSITION_TYPE:
        raise ForarbeiderRefusedError(RefusalReason.UNSUPPORTED_DOCUMENT_TYPE, "DC.Type")


def _require_identity(root: html.HtmlElement, locator: SourceLocator) -> None:
    missing = RefusalReason.SOURCE_IDENTITY_MISSING
    if _required_meta(root, ("property", "og:url"), missing) != locator.canonical_url:
        raise ForarbeiderRefusedError(RefusalReason.CONFLICTING_IDENTITY, "og:url")
    canonical_path = locator.canonical_url.removeprefix("https://www.regjeringen.no")
    if _required_meta(root, ("name", "DC.Identifier.URL"), missing) != canonical_path:
        raise ForarbeiderRefusedError(RefusalReason.CONFLICTING_IDENTITY, "DC.Identifier.URL")


def _header(root: html.HtmlElement) -> html.HtmlElement:
    headers = root.xpath(_HEADER)
    if len(headers) != 1:
        raise ForarbeiderRefusedError(RefusalReason.DOM_CHANGED, "content-header")
    return headers[0]


def _require_same_reference(text: str, locator: SourceLocator, name: str) -> None:
    if parse_reference(text) != locator.reference:
        raise ForarbeiderRefusedError(RefusalReason.CONFLICTING_IDENTITY, name)


def _title(root: html.HtmlElement, locator: SourceLocator) -> str:
    header = _header(root)
    headings = header.xpath("./h1")
    if len(headings) != 1:
        raise ForarbeiderRefusedError(RefusalReason.DOM_CHANGED, "h1")
    _require_same_reference(_clean(headings[0].text_content()), locator, "h1")
    og_title = _required_meta(root, ("property", "og:title"), RefusalReason.DOM_CHANGED)
    _require_same_reference(og_title, locator, "og:title")
    stated = _required_meta(root, ("name", "DC.Title"), RefusalReason.TITLE_MISSING)
    reference, _, title = stated.partition(" - ")
    if not any(character.isalnum() for character in title):
        raise ForarbeiderRefusedError(RefusalReason.TITLE_MISSING, "DC.Title")
    _require_same_reference(reference, locator, "DC.Title")
    _require_same_subheader(header, title)
    return title


def _require_same_subheader(header: html.HtmlElement, title: str) -> None:
    for subheader in header.xpath(_SUBHEADER):
        if subheader.xpath(_SCRIPT_TITLE_CONTROL):
            raise ForarbeiderRefusedError(RefusalReason.BROWSER_RENDERED_PAGE, "subheader")
        if _clean(subheader.text_content()) != title:
            raise ForarbeiderRefusedError(RefusalReason.CONFLICTING_IDENTITY, "subheader")


def stated_ministries(payload: bytes) -> tuple[str | None, str | None]:
    """The ministry the content-owner link and ``DC.Creator`` each state, as found.

    Raises:
        ForarbeiderRefusedError: an unreadable page, or one source stating two values.
    """
    root = page_document(payload)
    owner = _one((link.text_content() for link in root.xpath(_OWNERS)), "content-owner")
    return owner or None, _meta(root, "name", "DC.Creator") or None


def _ministry(root: html.HtmlElement, locator: SourceLocator) -> str | None:
    """The one ministry the page states; on an Ot.prp. two of them state none (#1311).

    Ot.prp. nr. 28 (2002-2003) states ``DC.Creator`` "Kommunal- og
    regionaldepartementet" and the content owner "Arbeids- og
    inkluderingsdepartementet": an old document's owner can be a later
    ministry, so neither is taken for the issuer. A Prop. L or LS stating two
    is refused.
    """
    owner = _one((link.text_content() for link in root.xpath(_OWNERS)), "content-owner")
    creator = _meta(root, "name", "DC.Creator")
    if owner and creator and owner != creator:
        if locator.reference.document_type == "otprp":
            return None
        raise ForarbeiderRefusedError(RefusalReason.CONFLICTING_IDENTITY, "ministry")
    return owner or creator or None


def _chapters(root: html.HtmlElement, parent: SourceLocator) -> tuple[Chapter, ...]:
    lists = root.xpath(_NAVIGATION)
    if len(lists) > 1:
        raise ForarbeiderRefusedError(RefusalReason.DOM_CHANGED, "chapter list")
    links = lists[0].xpath("./li/a") if lists else []
    if not links:
        raise ForarbeiderRefusedError(RefusalReason.CHAPTER_NAVIGATION_MISSING, "chapter list")
    chapters = _source_order(tuple(_chapter(link, parent) for link in links), parent)
    _require_sequence(chapters)
    return chapters


def _source_order(chapters: tuple[Chapter, ...], parent: SourceLocator) -> tuple[Chapter, ...]:
    """An Ot.prp. list's order is not its reading order; its chapter numbers are (#1311).

    Ot.prp. nr. 28 (2002-2003) lists ``?ch=21``, the bill, before ``?ch=20``,
    the tilråding, while the paging links of ch. 20 and 21 run 20 to 21. A
    Prop. L or LS list is still read in the order the source gives it.
    """
    if parent.reference.document_type != "otprp":
        return chapters
    return tuple(sorted(chapters, key=lambda chapter: chapter.chapter_number))


def _chapter(link: html.HtmlElement, parent: SourceLocator) -> Chapter:
    href = link.get("href")
    if href is None:
        raise ForarbeiderRefusedError(RefusalReason.CHAPTER_NAVIGATION_MISSING, "chapter link")
    title = _clean(link.text_content())
    if not title:
        raise ForarbeiderRefusedError(RefusalReason.CHAPTER_NAVIGATION_MISSING, "chapter title")
    number, url = chapter_of(href, parent)
    return Chapter(chapter_number=number, title=title, url=url)


def _require_page_chapter(
    root: html.HtmlElement, locator: SourceLocator, chapter: int, last: int
) -> None:
    """``chapter`` is the page's own: its paging links sit either side of it.

    The identity tags and the navigation are the same on every chapter of a
    document, and the URL is the operator's claim, so only these links can
    tell two chapters apart. Chapter 1 links back to the landing page.
    """
    following = None if chapter == last else chapter + 1
    stated = (_paging(root, "prev", locator), _paging(root, "next", locator))
    if chapter > last or stated != (chapter - 1, following):
        raise ForarbeiderRefusedError(RefusalReason.PAGE_CHAPTER_UNPROVED, locator.page_url)


def _paging(root: html.HtmlElement, kind: str, locator: SourceLocator) -> int | None:
    hrefs = root.xpath(f"//a[@data-longdoc-{kind}]/@href")
    targets = {paging_target(href, locator) for href in hrefs}
    if len(targets) > 1:
        raise ForarbeiderRefusedError(RefusalReason.PAGE_CHAPTER_UNPROVED, locator.page_url)
    return targets.pop() if targets else None


def _require_sequence(chapters: tuple[Chapter, ...]) -> None:
    seen: set[int] = set()
    for chapter in chapters:
        if chapter.chapter_number in seen:
            detail = str(chapter.chapter_number)
            raise ForarbeiderRefusedError(RefusalReason.CHAPTER_DUPLICATE, detail)
        seen.add(chapter.chapter_number)
    for position, chapter in enumerate(chapters, start=1):
        if chapter.chapter_number != position:
            detail = str(chapter.chapter_number)
            raise ForarbeiderRefusedError(RefusalReason.CHAPTER_SEQUENCE, detail)
