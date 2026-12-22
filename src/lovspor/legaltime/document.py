"""Lovtidend and consolidated documents as the replay sees them.

Both datasets share one HTML-in-XML dialect: a ``header`` key-info list and a
``main`` body of ``section``/``article`` elements. An act's body is read into
an ordered provision tree; an amending law's body into its parts (``I``, ``II``
…), each a flat sequence of nodes that :mod:`lovspor.legaltime.instructions`
interprets. Markup is carried verbatim; only text is normalised.
"""

import copy
import re
from datetime import datetime
from hashlib import sha256
from typing import Literal
from xml.sax.saxutils import escape

from lxml import etree
from pydantic import BaseModel, ConfigDict, Field

from lovspor.legaltime.errors import LegalTimeDocumentError
from lovspor.legaltime.text import collapse, split_sentences
from lovspor.parsing.xml_normalizer import safe_parser

_NOTE_CLASSES = frozenset({"changesToParent", "footnotereference", "footnoteLabel"})
_TRANSPARENT = frozenset({"document-change", "listArticle"})
_LIST_TAGS = frozenset({"ul", "ol", "li"})
_LEDD_CLASSES = frozenset({"legalP", "numberedLegalP"})
# Not text of the law: the heading block (compared on its own), change notes, footnotes.
_METADATA = frozenset(
    {
        "legalArticleHeader",
        "futureLegalArticleHeader",
        "changesToParent",
        "footnotes",
        "footnotereference",
    }
)
# The renderer's rule: whitespace between inline elements is text, so it is kept.
_PARSER = safe_parser(remove_blank_text=False)
_BLOCK_TAGS = frozenset({"article", "p", "ul", "ol", "li", "div", "section", "h2", "h3", "h4"})
NodeKind = Literal["paragraph", "provision", "ledd", "title", "other"]


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Header(Frozen):
    refid: str
    legacy_id: str
    dokid: str
    title: str
    date_in_force: str
    published_at: datetime | None
    changes_to_documents: tuple[str, ...]


class Ledd(Frozen):
    xml: str
    text: str


class Enclosure(Frozen):
    """One ``section`` or ``article`` element around a provision, exactly as the member prints it.

    Kept raw beside ``_enclosing``'s reading so a caller can tell a stamp the structure
    states from one it does not: a roman or unnamed section, a nested article, or the
    amending member's own chapter around an inserted provision (ADR-0023 Phase B4a).
    """

    tag: str
    css_class: str
    name: str | None  # the element's ``data-name``, case kept


class StatedPlacement(Frozen):
    """Where an inserted provision's stamps came from, when ``instructions._placed`` set them.

    ``chapter_from`` names the text the chapter stamp was read from; ``title`` is the last
    chapter title printed before the provision, read or not. A plain insertion has none, and
    no stamps either: the member's own sections around it are not the affected act's (#935).
    """

    sentence: str
    title: str | None = None
    chapter_from: Literal["sentence", "title"] | None = None
    rewrites_part: bool = False  # ``<ordinal> del skal lyde:``: the whole part is rewritten

    @classmethod
    def read(cls, sentence: str, chapter: str | None, rewrites: bool) -> "StatedPlacement":
        origin: Literal["sentence"] | None = "sentence" if chapter is not None else None
        return cls(sentence=sentence, chapter_from=origin, rewrites_part=rewrites)

    def titled(self, title: str, read: str | None) -> "StatedPlacement":
        """A title is recorded whether or not it is read; only a read title states the chapter."""
        origin = "title" if read is not None else self.chapter_from
        return self.model_copy(update={"title": title, "chapter_from": origin})


class Provision(Frozen):
    key: str
    label: str
    heading: str
    ledd: tuple[Ledd, ...]
    notes: tuple[str, ...] = ()
    unread: int = 0  # the article's material characters, whitespace aside, no ledd holds (#1207)
    chapter: str | None = None  # the own act's enclosing chapter data-name (``kap16``), or stated
    part: str | None = None  # the own act's enclosing part data-name (``del1``), or stated
    enclosures: tuple[Enclosure, ...] = ()  # every section/article ancestor, nearest first


class Node(Frozen):
    kind: NodeKind
    css_class: str
    text: str
    provision: Provision | None = None
    ledd: Ledd | None = None
    change_part: tuple[str, ...] = ()
    host_section: str | None = None  # the act's own § this node sits in, for embedded amendments
    change: str | None = None  # the change article it sits in, by tree path (#1197)
    move_part: tuple[str, ...] = ()  # that article's ``data-move-part`` entries, as printed
    as_ledd: Ledd | None = None  # a defaultP read whole as a ledd; None if text would be lost
    note_type: str | None = None  # a gazettenote's data-gazette-note-type, as printed (#1402)


class Part(Frozen):
    label: str
    nodes: tuple[Node, ...]


class Document(Frozen):
    member: str
    sha256: str
    header: Header
    provisions: tuple[Provision, ...]
    parts: tuple[Part, ...]
    raw: bytes = Field(default=b"", repr=False, exclude=True)  # #1196 B: reconciled on its own


def _css(element: etree._Element) -> str:
    return element.get("class") or ""


def _is_note(element: etree._Element) -> bool:
    return _css(element) in _NOTE_CLASSES


def element_text(element: etree._Element) -> str:
    """Normalised text of an element, with editorial notes and footnotes left out."""
    pieces: list[str] = [element.text or ""]
    for child in element:
        gap = " " if child.tag in _BLOCK_TAGS else ""
        if not _is_note(child):
            pieces.extend((gap, element_text(child), gap))
        pieces.append(child.tail or "")
    return collapse("".join(pieces))


def inner_xml(element: etree._Element) -> str:
    children = "".join(etree.tostring(child, encoding=str) for child in element)
    return escape(element.text or "") + children


def _header_values(root: etree._Element, name: str) -> list[str]:
    cells = root.findall(f"./body/header/dl/dd[@class='{name}']")
    return [collapse("".join(str(t) for t in cell.itertext())) for cell in cells]


def _header_list(root: etree._Element, name: str) -> tuple[str, ...]:
    cells = root.findall(f"./body/header/dl/dd[@class='{name}']")
    return tuple(
        collapse("".join(str(t) for t in item.itertext()))
        for cell in cells
        for item in cell.iter("li")
    )


def _published(raw: list[str]) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.strptime(raw[0], "%Y-%m-%d %H:%M")
    except ValueError:
        try:
            return datetime.strptime(raw[0], "%Y-%m-%d")
        except ValueError:
            return None


def parse_header(root: etree._Element) -> Header:
    refid = _header_values(root, "refid")
    if len(refid) != 1 or not refid[0]:
        raise LegalTimeDocumentError("document header carries no single refid")
    return Header(
        refid=refid[0],
        legacy_id="".join(_header_values(root, "legacyID")),
        dokid="".join(_header_values(root, "dokid")),
        title="".join(_header_values(root, "title")),
        date_in_force="".join(_header_values(root, "dateInForce")),
        published_at=_published(_header_values(root, "dateOfPublication")),
        changes_to_documents=_header_list(root, "changesToDocuments"),
    )


def _ledd(element: etree._Element) -> Ledd:
    return Ledd(xml=inner_xml(element), text=element_text(element))


_CONTINUATION = frozenset({"defaultP", "leddfortsettelse"})
_ENDS_WITH_LIST = re.compile(r"</(?:ul|ol)>\s*$")


def _ledd_of(article: etree._Element) -> tuple[Ledd, ...]:
    """Direct ``legalP`` children; a following ``defaultP`` continues the ledd after a list.

    Lovtidend prints the sentence that follows an enumerated list as a sibling
    paragraph; the consolidation folds it into the ledd as ``leddfortsettelse``.
    Only a paragraph right after a list is a continuation: the instructions of a
    closing "Endringer i andre lover" section are siblings too, and stay apart.
    """
    ledd: list[Ledd] = []
    for child in article:
        if _css(child) in _LEDD_CLASSES:
            ledd.append(_ledd(child))
        elif _css(child) in _CONTINUATION and ledd and _ENDS_WITH_LIST.search(ledd[-1].xml):
            detached = copy.deepcopy(child)
            detached.tail = None
            tail = etree.tostring(detached, encoding=str)
            previous = ledd[-1]
            ledd[-1] = Ledd(
                xml=previous.xml + tail, text=collapse(f"{previous.text} {element_text(child)}")
            )
    return tuple(ledd)


def _material(element: etree._Element) -> str:
    """Every text node under the element, metadata subtrees left out, whitespace dropped.

    A plain walk over the raw subtree that takes everything, so it does not share the ledd
    reader's choice of classes and can tell when that choice lost text (#1207).
    """
    pieces = [element.text or ""]
    for child in element:
        if _css(child) not in _METADATA:
            pieces.append(_material(child))
        pieces.append(child.tail or "")
    return "".join("".join(pieces).split())


def _unread(article: etree._Element, ledd: tuple[Ledd, ...]) -> int:
    """Material characters the ledd do not hold; any mismatch is at least one (fail-closed)."""
    material = _material(article)
    read = "".join("".join(item.text.split()) for item in ledd)
    return 0 if read == material else max(1, len(material) - len(read))


_CHAPTER_NAME = re.compile(r"kap\d+[a-z]?")
_PART_NAME = re.compile(r"del\d+")


def _enclosing(article: etree._Element) -> tuple[str | None, str | None]:
    """(chapter, part) data-names of the nearest enclosing sections so named."""
    chapter = part = None
    for ancestor in article.iterancestors("section"):
        raw = ancestor.get("data-name")
        if raw is None:
            continue
        name = raw.lower()
        if chapter is None and _CHAPTER_NAME.fullmatch(name):
            chapter = name
        elif part is None and _PART_NAME.fullmatch(name):
            part = name
    return chapter, part


def _enclosures(article: etree._Element) -> tuple[Enclosure, ...]:
    return tuple(
        Enclosure(tag=str(a.tag), css_class=_css(a), name=a.get("data-name"))
        for a in article.iterancestors("section", "article")
    )


def _notes(article: etree._Element) -> tuple[str, ...]:
    return tuple(
        collapse("".join(str(t) for t in c.itertext()))
        for c in article
        if _css(c) == "changesToParent"
    )


def _provision(article: etree._Element, own: bool = True) -> Provision:
    """``own``: the article belongs to the member's act, so its enclosing sections are that act's.

    A ``futureLegalArticle`` is text for another act (#935): the member's ``kapN``/``delN``
    around it are the amending member's own structure, kept raw in ``enclosures`` only.
    """
    key = article.get("data-name") or ""
    chapter, part = _enclosing(article) if own else (None, None)
    values = [e for e in article.iter("span") if _css(e) == "legalArticleValue"]
    titles = [e for e in article.iter("span") if _css(e) == "legalArticleTitle"]
    ledd = _ledd_of(article)
    return Provision(
        key=key,
        label=element_text(values[0]) if values else key,
        heading=element_text(titles[0]) if titles else "",
        ledd=ledd,
        notes=_notes(article),
        unread=_unread(article, ledd),
        chapter=chapter,
        part=part,
        enclosures=_enclosures(article),
    )


def _provisions(main: etree._Element) -> tuple[Provision, ...]:
    return tuple(_provision(a) for a in main.iter("article") if _css(a) == "legalArticle")


def _as_ledd(element: etree._Element) -> Ledd | None:
    """The paragraph as the ledd reader would read it, only when that holds all of it (#1197).

    A paragraph with block markup, or with material text the ledd would not hold (#1207), is
    never read as one.
    """
    ledd = _ledd(element)
    if any(child.tag in _BLOCK_TAGS for child in element) or _unread(element, (ledd,)):
        return None
    return ledd


def _in_change(nodes: list[Node], change: etree._Element) -> list[Node]:
    """Stamp each node with the change article it sits in; a nested one keeps its own."""
    stamp = {
        "change": change.getroottree().getpath(change),
        "move_part": tuple((change.get("data-move-part") or "").split()),
    }
    return [n if n.change else n.model_copy(update=stamp) for n in nodes]


def _node(element: etree._Element) -> Node:
    css = _css(element)
    if css == "futureLegalArticle":
        return Node(
            kind="provision", css_class=css, text="", provision=_provision(element, own=False)
        )
    if css in _LEDD_CLASSES:
        return Node(kind="ledd", css_class=css, text=element_text(element), ledd=_ledd(element))
    if css == "futuretitle":
        return Node(kind="title", css_class=css, text=element_text(element))
    if css == "defaultP":
        read = _as_ledd(element)
        return Node(kind="paragraph", css_class=css, text=element_text(element), as_ledd=read)
    note = element.get("data-gazette-note-type") if css == "gazettenote" else None
    return Node(
        kind="other", css_class=css or element.tag, text=element_text(element), note_type=note
    )


def _nodes(
    elements: list[etree._Element], change_part: tuple[str, ...] = (), host: str | None = None
) -> list[Node]:
    nodes: list[Node] = []
    for element in elements:
        if _css(element) == "change":
            parts = tuple((element.get("data-change-part") or "").split())
            nodes.extend(_in_change(_nodes(list(element), parts, host), element))
        elif _css(element) == "legalArticle":
            nodes.extend(_nodes(list(element), change_part, element.get("data-name") or host))
        elif _css(element) in _TRANSPARENT or element.tag in _LIST_TAGS:
            nodes.extend(_nodes(list(element), change_part, host))
        elif element.tag == "section":
            nodes.extend(_part(element).nodes)
        else:
            stamped = {"change_part": change_part, "host_section": host}
            nodes.append(_node(element).model_copy(update=stamped))
    return nodes


def _part(section: etree._Element) -> Part:
    headings = [e for e in section if e.tag in {"h2", "h3"}]
    label = element_text(headings[0]) if headings else ""
    body = [e for e in section if e.tag not in {"h2", "h3"}]
    return Part(label=label, nodes=tuple(_nodes(body)))


def _parts(main: etree._Element) -> tuple[Part, ...]:
    """The body's parts: a label-less lead part for anything outside a section."""
    lead = _nodes([e for e in main if e.tag not in {"section", "h1"}])
    sections = [_part(s) for s in main if s.tag == "section"]
    return tuple(([Part(label="", nodes=tuple(lead))] if lead else []) + sections)


_LIST_MARKUP = re.compile(r"<(?:ul|ol)\b")
_LEAD_IN = re.compile(r"^(?:Følgende|Følgjande)\b.*\bi\s+kraft\b", re.I)


def list_statements(ledd: Ledd) -> list[str] | None:
    """The sentences before a list, then one statement per list item; None without a list.

    Commencement decisions print ``Følgende trer i kraft straks:`` followed by one list
    item per part commenced. A last lead sentence that ends with a colon introduces the
    items and is read with each of them, joined by one space, so the statement is
    checkable against the member; every other lead sentence, and an item under a lead
    that does not end with a colon, stands on its own.
    """
    if not _LIST_MARKUP.search(ledd.xml):
        return None
    try:
        root = etree.fromstring(f"<article>{ledd.xml}</article>", parser=_PARSER)
    except etree.XMLSyntaxError:
        return None
    lists = [child for child in root if child.tag in {"ul", "ol"}]
    if len(lists) != 1:
        return None
    lead = split_sentences(root.text or "")
    introduces = bool(lead) and (lead[-1].endswith(":") or _LEAD_IN.match(lead[-1]) is not None)
    intro = lead.pop() if introduces else ""
    items = [element_text(item) for item in lists[0] if item.tag == "li"]
    return [*lead, *(collapse(f"{intro} {item}") for item in items)]


def parse_document(body: bytes, member: str) -> Document:
    """Parse one member. Raises ``LegalTimeDocumentError`` on a foreign shape."""
    try:
        root = etree.fromstring(body, parser=_PARSER)
    except etree.XMLSyntaxError as exc:
        raise LegalTimeDocumentError(f"invalid XML in {member}") from exc
    main = root.find("./body/main")
    if main is None:
        raise LegalTimeDocumentError(f"no document body in {member}")
    return Document(
        member=member,
        sha256=sha256(body).hexdigest(),
        header=parse_header(root),
        provisions=_provisions(main),
        parts=_parts(main),
        raw=body,
    )
