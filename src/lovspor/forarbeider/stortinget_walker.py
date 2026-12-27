"""The entries of one Innst. L part read from the Storting's XML (#1373).

The XML twin of :mod:`lovspor.forarbeider.document_spans`: each element is
read on its own, a ``Tittel`` or ``A`` becomes a span, a ``Sitat`` or
``Liste`` opens a numbered group, and anything else (a table, an element not
seen in the sampled documents, text lying loose in a section) becomes one gap
at that place carrying its text, and the walk goes on after it.

Two Storting conventions are kept as stated, never interpreted. A committee
remark names its speaker only by spaced-out words (``Uth Type="Sperret"``)
opening the paragraph; those words stay in the span text and are also given
as ``speaker``, never resolved to a party or a person. ``speaker`` comes
only from that markup at the very start of an ``A``: some remarks name their
speaker in plain text ("fremmer dette medlem", "Videre viser flertallet"),
and those spans have no ``speaker``, because nothing here infers one from
wording. An absent ``speaker`` therefore never means "no speaker". A minority proposal
names its proposers in the ``Fra`` attribute of ``Fraksjon``; that value is a
span of its own, located at ``@Fra``, so it is part of the text and counted
by the coverage like any other text.
"""

from dataclasses import dataclass, replace

from lxml import etree

from lovspor.forarbeider.chapter_models import normalized
from lovspor.forarbeider.document_models import Gap, GapCode, Span, SpanKind, text_digest

_HEADINGS = frozenset({"Tittel", "Tit-LovvedtakStorBokstav"})
_PARAGRAPHS = frozenset(
    {"A", "Stikktittel", "Dato", "Navn", "Aar", "Doktit", "Kildedok", "Ingress", "TilStortinget"}
)
#: Section and wrapper elements read in the sampled documents; any other element is a gap.
_CONTAINERS = frozenset(
    {
        "Subsek2",
        "Subsek3",
        "Seksjon2",
        "Seksjon3",
        "Seksjon4",
        "Altsek1",
        "ForslagFraMindretall",
        "Fraksjon",
        "Forslag",
        "KomTilrading",
        "Komiteen",
        "ForslagTilVedtak",
        "VedtakL",
        "VedtakS",
        "VedtakTilLov",
        "BokstavSeksjon",
        "RomertallSeksjon",
        "OmLoven",
        "Paragraf",
        "Lovkap",
        "Sign",
        "Signtab",
    }
)
_INLINE = frozenset({"Uth", "Endring"})
_GAP_TAGS = {"Tbl": GapCode.TABLE, "table": GapCode.TABLE, "Vedlegg": GapCode.ATTACHMENT}
_DEEPEST_HEADING = 6
PROPOSERS = "Fra"
_SECTION = "region"


def source_text(element: etree._Element) -> str:
    """Every text of ``element`` in document order, a ``Fraksjon``'s proposers included.

    This is what the coverage of a part counts, and what a gap carries, so a
    gap never holds less than the source states.
    """
    pieces = [element.get(PROPOSERS, "") if element.tag == "Fraksjon" else ""]
    pieces.append(element.text or "")
    for child in element:
        if isinstance(child.tag, str):
            pieces.append(source_text(child))
        pieces.append(child.tail or "")
    return "".join(pieces)


def source_line(element: etree._Element) -> int | None:
    """The line the element starts on, when the parser knows it."""
    line = element.sourceline
    return line if isinstance(line, int) else None


def _text_of(element: etree._Element) -> str | None:
    return normalized(source_text(element)) or None


def _speaker(element: etree._Element) -> str | None:
    """The spaced-out words that open a paragraph, when nothing comes before them."""
    if element.tag != "A" or normalized(element.text or "") or len(element) == 0:
        return None
    first = element[0]
    if first.tag != "Uth" or first.get("Type") != "Sperret":
        return None
    return _text_of(first)


@dataclass(frozen=True)
class _Style:
    """What the spans inside an element are: kind, level and the groups around them."""

    kind: SpanKind = "paragraph"
    level: int = 0
    quote_group: int | None = None
    quote_depth: int = 0
    list_group: int | None = None
    list_item: int | None = None


_Segment = str | etree._Element


def _merged(segments: list[_Segment]) -> list[_Segment]:
    """Neighbouring text segments joined, gap elements kept in place."""
    merged: list[_Segment] = []
    for segment in segments:
        if isinstance(segment, str) and merged and isinstance(merged[-1], str):
            merged[-1] += segment
        else:
            merged.append(segment)
    return merged


def _titled(element: etree._Element) -> bool:
    return any(child.tag == "Tittel" for child in element)


class XmlEntryWalker:
    """Walks one part's root element in source order and collects its entries."""

    def __init__(self, part_id: str, root: etree._Element) -> None:
        self.entries: list[Span | Gap] = []
        self._part_id = part_id
        self._root = root
        self._count = 0
        self._quotes = 0
        self._lists = 0
        self._items: dict[int, int] = {}

    def walk(self) -> list[Span | Gap]:
        self._flow(self._root, _Style(), 1 if _titled(self._root) else 0)
        return self.entries

    def _flow(self, container: etree._Element, style: _Style, depth: int) -> None:
        """Every child of ``container`` in order, and any text lying loose between them."""
        self._loose(container.text, container)
        for child in container:
            if isinstance(child.tag, str):
                self._block(child, style, depth)
            self._loose(child.tail, container)

    def _loose(self, text: str | None, container: etree._Element) -> None:
        if text and normalized(text):
            self._gap(GapCode.BARE_TEXT, container, normalized(text))

    def _block(self, element: etree._Element, style: _Style, depth: int) -> None:
        tag = element.tag
        if tag in _HEADINGS:
            self._emit(element, replace(style, kind="heading", level=max(depth, 1)))
        elif tag in _PARAGRAPHS:
            self._emit(element, style)
        elif tag in _CONTAINERS:
            self._container(element, style, depth)
        elif tag == "Sitat":
            self._quote(element, style, depth)
        elif tag == "Liste":
            self._list(element, style, depth)
        else:
            code = _GAP_TAGS.get(str(tag), GapCode.UNSUPPORTED_STRUCTURE)
            self._gap(code, element, _text_of(element))

    def _container(self, element: etree._Element, style: _Style, depth: int) -> None:
        if element.tag == "Fraksjon" and (proposers := normalized(element.get(PROPOSERS, ""))):
            self._span(element, style, proposers, locator=f"{self._locator(element)}/@Fra")
        deeper = min(depth + 1, _DEEPEST_HEADING) if _titled(element) else depth
        self._flow(element, style, deeper)

    def _quote(self, element: etree._Element, style: _Style, depth: int) -> None:
        if style.quote_group is None:
            self._quotes += 1
        group = self._quotes if style.quote_group is None else style.quote_group
        inner = replace(style, quote_group=group, quote_depth=style.quote_depth + 1)
        self._flow(element, inner, depth)

    def _list(self, element: etree._Element, style: _Style, depth: int) -> None:
        nested = style.kind == "list_item"
        if not nested:
            self._lists += 1
        group = self._lists if style.list_group is None or not nested else style.list_group
        inner = replace(style, kind="list_item", level=style.level + 1 if nested else 1)
        inner = replace(inner, list_group=group)
        self._loose(element.text, element)
        for item in element:
            if item.tag == "Pkt":
                self._items[group] = self._items.get(group, 0) + 1
                self._flow(item, replace(inner, list_item=self._items[group]), depth)
            elif isinstance(item.tag, str):
                self._gap(GapCode.UNSUPPORTED_STRUCTURE, item, _text_of(item))
            self._loose(item.tail, element)

    def _emit(self, element: etree._Element, style: _Style) -> None:
        """Text of ``element`` as spans, cut around every inline element that is a gap."""
        pieces = _merged(self._segments(element))
        cut = any(not isinstance(piece, str) for piece in pieces)
        speaker = _speaker(element)
        segment = 0
        for piece in pieces:
            if not isinstance(piece, str):
                self._gap(GapCode.UNSUPPORTED_INLINE, piece, _text_of(piece))
            elif text := normalized(piece):
                segment += 1
                opens = speaker if segment == 1 and speaker and text.startswith(speaker) else None
                self._span(element, style, text, segment=segment if cut else None, speaker=opens)

    def _segments(self, element: etree._Element) -> list[_Segment]:
        segments: list[_Segment] = [element.text or ""]
        for child in element:
            if isinstance(child.tag, str):
                segments += self._segments(child) if child.tag in _INLINE else [child]
            segments.append(child.tail or "")
        return segments

    def _span(
        self, element: etree._Element, style: _Style, text: str, **extra: str | int | None
    ) -> None:
        locator = extra.pop("locator", None) or self._locator(element)
        self.entries.append(
            Span.model_validate(
                {
                    "id": self._next_id(),
                    "text": text,
                    "text_sha256": text_digest(text),
                    "section_id": _SECTION,
                    "locator": locator,
                    "source_line": source_line(element),
                    **vars(style),
                    **extra,
                }
            )
        )

    def _gap(self, code: GapCode, element: etree._Element, text: str | None) -> None:
        self.entries.append(
            Gap(
                id=self._next_id(),
                code=code,
                scope="span",
                locator=self._locator(element),
                source_line=source_line(element),
                text=text,
                detail=str(element.tag),
            )
        )

    def _next_id(self) -> str:
        self._count += 1
        return f"{self._part_id}/{_SECTION}/{self._count}"

    def _locator(self, element: etree._Element) -> str:
        return locator_below(element, self._root)


def locator_below(element: etree._Element, root: etree._Element) -> str:
    """The element's path below ``root``, each step by its position among same-named siblings."""
    steps: list[str] = []
    node = element
    while node is not root and (parent := node.getparent()) is not None:
        same = [sibling for sibling in parent if sibling.tag == node.tag]
        steps.append(f"{node.tag}[{same.index(node) + 1}]")
        node = parent
    return "/".join(reversed(steps)) or "."
