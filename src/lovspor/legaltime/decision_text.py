"""The nodes of a commencement decision that are its text (#1402, ADR-0031 C0).

Lovtidend prints editorial footnotes in ``<footer class="footnotes">`` and official corrections
in a section headed "Rettelser" (once "Rettelser:"), as ``article.gazettenote`` typed
``rettelse``; seven pinned members print such a note outside that section. Neither is the
decision: a footnote is the editorial office's remark, and a correction is read only under
ADR-0031 once it is accepted. Until then all of them are left out of the decision's sentences.
Only the decision reader uses this. Parsing is unchanged except that a gazette note keeps its
printed type (``Node.note_type``), which no law reader consults.

A gazette note of another type (an ``utgått`` notice of a withdrawn decision) is not this rule's:
leaving it out would date operations from a withdrawn decision's remaining text
(FOR-2016-06-17-705, measured). A decision that carries one is refused as a whole instead
(#1406, ADR-0031 C9): ``withdrawal_note`` finds the notice wherever the member prints it.
"""

import re
from collections.abc import Iterator

from lxml import etree

from lovspor.legaltime.document import Document, Node, element_text
from lovspor.parsing.xml_normalizer import safe_parser

_RETTELSER = re.compile(r"^\s*Rettels(?:e|er|ar)\s*:?\s*$", re.I)  # "Rettelser:" is printed once
_NOTES = frozenset({"footnotes", "footnote"})  # a gazettenote outside Rettelser is read as before
WITHDRAWN = "decision withdrawn (utgått notice)"
_UTGATT = "utgått"
_TYPED = b"data-gazette-note-type"  # the value may be printed as a character reference


def decision_nodes(decision: Document) -> Iterator[Node]:
    """Every node of the decision outside its footnotes and its Rettelser section."""
    for part in decision.parts:
        if _RETTELSER.match(part.label):
            continue
        yield from (node for node in part.nodes if not _note(node))


def _note(node: Node) -> bool:
    """A footnote, or a correction note wherever it is printed (seven members print one outside
    a Rettelser section); an utgått notice is not (#1406)."""
    return node.css_class in _NOTES or node.note_type == "rettelse"


def withdrawal_note(decision: Document) -> str | None:
    """The text of the decision's utgått notice, wherever it is printed; None when it has none.

    The parsed body holds the note as a node, except where an enclosing element is kept whole
    (a footer); the member as printed is searched then, so the place of the note never hides it.
    """
    for part in decision.parts:
        for node in part.nodes:
            if node.note_type == _UTGATT:
                return node.text
    return _printed_note(decision.raw) if _TYPED in decision.raw else None


def _printed_note(raw: bytes) -> str | None:
    for element in etree.fromstring(raw, parser=safe_parser(remove_blank_text=False)).iter():
        typed = element.get("data-gazette-note-type") == _UTGATT
        if typed and "gazettenote" in (element.get("class") or "").split():
            return element_text(element)
    return None
