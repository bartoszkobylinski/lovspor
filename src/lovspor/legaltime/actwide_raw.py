"""The raw XML reconciled with the parsed model, occurrence for occurrence (Addendum 1, rule 3.4).

The raw bytes are walked again here, apart from the parser being checked. Text is the element
text with every block boundary a space and whitespace collapsed, editorial notes included: a
note the model drops is a raw occurrence it does not hold. Each piece of text gets a place:

- a provision (the outermost ``legalArticle``'s ``data-name``), split into its own text and the
  text of a nested amendment of another act it carries (rule 5a);
- the title (``h1``, rule 6), a chapter or part heading (``h2``/``h3``), or other text outside
  every provision: none of these is in the replayed state;
- the Lovtidend front list, which is editorial: a paragraph before the first chapter or
  provision, holding one list whose every item cites an act the member's header lists.

Only the header and the front list may hold occurrences the model does not.
"""

from collections import defaultdict

from lxml import etree
from pydantic import Field

from lovspor.legaltime.actwide_scan import Hits, Pairs, scan
from lovspor.legaltime.document import Document, Frozen
from lovspor.legaltime.text import act_refid, collapse
from lovspor.parsing.xml_normalizer import safe_parser

__all__ = ["Hits", "Reconciled", "reconcile_act", "reconcile_member"]

_BLOCK = frozenset({"article", "p", "ul", "ol", "li", "div", "section", "h1", "h2", "h3", "h4"})
_ARTICLES = frozenset({"legalArticle", "futureLegalArticle"})
_NESTED = frozenset({"defaultP", "change", "document-change", *_ARTICLES})
_HEADINGS = frozenset({"h2", "h3", "h4"})
TITLE, FRONT, HEADING, OUTSIDE = "<title>", "<front list>", "<heading>", "<outside>"
NESTED = "<nested, outside every provision>"
_SPECIAL = frozenset({TITLE, FRONT, HEADING, OUTSIDE, NESTED})
Place = tuple[str, bool]  # (location, inside a nested amendment)


class Reconciled(Frozen):
    """The reconciliation of an act's own member, and what it proves about each place."""

    complete: bool  # every raw occurrence and stem hit has a place
    act_grounds: tuple[str, ...] = ()
    provision_grounds: dict[str, str] = Field(default_factory=dict)
    located: dict[str, tuple[int, ...]] = Field(
        default_factory=dict
    )  # provision → the model's count per pair


def _css(element: etree._Element) -> str:
    return element.get("class") or ""


class _Walk:
    def __init__(self) -> None:
        self.texts: dict[Place, list[str]] = defaultdict(list)

    def take(self, element: etree._Element, place: Place) -> None:
        here = self._place(element, place)
        gap = " " if element.tag in _BLOCK else ""
        self.texts[here].extend((gap, element.text or ""))
        for child in element:
            self.take(child, here)
            self.texts[here].append(child.tail or "")
        self.texts[here].append(gap)

    @staticmethod
    def _place(element: etree._Element, place: Place) -> Place:
        location = place[0]
        if location == OUTSIDE and _css(element) == "legalArticle":
            return (element.get("data-name") or OUTSIDE, False)
        if location == OUTSIDE and _css(element) in _NESTED - {"defaultP", "legalArticle"}:
            return (NESTED, True)  # an amending act's instruction or text for another act
        if location == OUTSIDE and element.tag in _HEADINGS:
            return (HEADING, False)
        if location not in _SPECIAL and _css(element) in _NESTED:
            return (location, True)
        return place


def _front(element: etree._Element, changes: tuple[str, ...]) -> bool:
    """A paragraph holding one list whose every item cites an act the header lists."""
    lists = [child for child in element if child.tag in {"ul", "ol"}]
    if _css(element) != "defaultP" or len(lists) != 1 or len(lists[0]) == 0:
        return False
    items = ["".join(str(t) for t in item.itertext()) for item in lists[0]]
    return all((act_refid(collapse(text)) or "") in changes for text in items)


def _places(document: Document) -> dict[Place, str] | None:
    try:
        root = etree.fromstring(document.raw, parser=safe_parser())
    except (etree.XMLSyntaxError, ValueError):
        return None
    main = root.find("./body/main")
    if main is None:
        return None
    walk, leading = _Walk(), True
    for element in main:
        leading = leading and element.tag not in {"section"} and _css(element) not in _ARTICLES
        front = leading and _front(element, document.header.changes_to_documents)
        start = TITLE if element.tag == "h1" else FRONT if front else OUTSIDE
        walk.take(element, (start, False))
    return {place: collapse("".join(texts)) for place, texts in walk.texts.items()}


def _total(hits: list[Hits]) -> tuple[tuple[int, ...], tuple[str, ...]]:
    listed = tuple(sum(column) for column in zip(*(h.listed for h in hits), strict=True))
    return listed, tuple(sorted(form for h in hits for form in h.unlisted))


def _any(total: tuple[tuple[int, ...], tuple[str, ...]]) -> bool:
    return bool(sum(total[0]) or total[1])


def _model(document: Document, listed: Pairs, stems: tuple[str, ...]) -> dict[str, list[Hits]]:
    model: dict[str, list[Hits]] = defaultdict(list)
    for provision in document.provisions:
        for text in (provision.heading, *(ledd.text for ledd in provision.ledd)):
            model[provision.key].append(scan(text, listed, stems))
    return model


def _act_grounds(raw: dict[Place, list[Hits]]) -> list[str]:
    named = {TITLE: "the act's title (rule 6)", HEADING: "a chapter or part heading"}
    named[OUTSIDE] = "text outside every provision, not the front list"
    named[NESTED] = "an amendment of another act outside every provision"
    grounds = []
    for location, what in named.items():
        hits = raw.get((location, False), []) + raw.get((location, True), [])
        if hits and _any(_total(hits)):
            grounds.append(f"an occurrence in {what}")
    return grounds


def _provision_grounds(
    raw: dict[Place, list[Hits]], model: dict[str, list[Hits]], empty: tuple[int, ...]
) -> dict[str, str]:
    grounds: dict[str, str] = {}
    special = _SPECIAL
    keys = {loc for loc, _ in raw if loc not in special} | set(model)
    for key in sorted(keys):
        own, nested = raw.get((key, False), []), raw.get((key, True), [])
        if nested and _any(_total(nested)):
            grounds[key] = "a nested amendment of another act holds an occurrence (rule 5a)"
        raw_total = _total([*own, *nested]) if own or nested else (empty, ())
        model_total = _total(model[key]) if model.get(key) else (empty, ())
        if raw_total != model_total:
            held = f"raw XML holds {raw_total}, the model {model_total}"
            grounds[key] = f"{grounds[key]}; {held}" if key in grounds else held
    return grounds


def _hits(document: Document, listed: Pairs, stems: tuple[str, ...]) -> dict[Place, list[Hits]]:
    places = _places(document) or {}
    return {place: [scan(text, listed, stems)] for place, text in places.items()}


def _all_nested(raw: dict[Place, list[Hits]]) -> bool:
    special = _SPECIAL
    own = [h for (loc, n), hits in raw.items() if loc not in special and not n for h in hits]
    nested = [h for (_, n), hits in raw.items() if n for h in hits]
    return bool(nested) and _any(_total(nested)) and not (own and _any(_total(own)))


def reconcile_act(document: Document, listed: Pairs, stems: tuple[str, ...]) -> Reconciled:
    """Rule 3.4 for the act's own member, with the places of rules 5a, 6 and 8."""
    if _places(document) is None:
        return Reconciled(complete=False, act_grounds=(f"no raw XML of {document.member}",))
    raw, model = _hits(document, listed, stems), _model(document, listed, stems)
    grounds = _act_grounds(raw)
    if _all_nested(raw):
        grounds.append("every occurrence is in a nested amendment of another act (rule 8)")
    outside = raw.get((OUTSIDE, False))
    complete = not (outside and _any(_total(outside)))
    located = {k: _total(h)[0] for k, h in model.items() if sum(_total(h)[0])}
    empty = (0,) * len(listed)
    return Reconciled(
        complete=complete, act_grounds=tuple(grounds), located=located,
        provision_grounds=_provision_grounds(raw, model, empty),
    )  # fmt: skip


def _member_model(document: Document, listed: Pairs, stems: tuple[str, ...]) -> list[Hits]:
    hits = []
    for part in document.parts:
        hits.append(scan(part.label, listed, stems))
        for node in part.nodes:
            texts = [node.text]
            if node.provision is not None:
                texts = [node.provision.heading, *(ledd.text for ledd in node.provision.ledd)]
            hits.extend(scan(text, listed, stems) for text in texts)
    return hits


def reconcile_member(document: Document, listed: Pairs, stems: tuple[str, ...]) -> str | None:
    """Rule 3.4 for an amending member, as a whole: None when the totals agree, else why not."""
    if _places(document) is None:
        return f"no raw XML of {document.member}"
    raw = _hits(document, listed, stems)
    held = [h for (location, _), hits in raw.items() if location != TITLE for h in hits]
    empty: list[Hits] = [Hits(listed=(0,) * len(listed), unlisted=(), quoted=0)]
    raw_total = _total(held or empty)
    model_total = _total(_member_model(document, listed, stems) or empty)
    if raw_total == model_total:
        return None
    return f"raw XML of {document.member} holds {raw_total}, the model {model_total}"
