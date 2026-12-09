"""A term substitution across a list of whole acts (#1196 Stage A): read, then always refused.

``I følgende lover skal «a» erstattes med «b», «c» med «d» og «e» med «f»:`` followed by a
list of acts, none with a section, names no provision to change. ADR-0020 D7 wants a problem
in every listed act, never a silent clause, so each list item becomes one operation of the act
it cites, and the replay refuses that operation at act level. Nothing here locates an
occurrence or replaces a term.

The shape is read whole or not at all. Pairs the grammar cannot account for, or a list it
cannot read, give one operation of no act; an item that does not cite exactly one act the
member's own header proves gives an operation of no act for that item (#872). The replay
counts an operation of no act against every act the member may amend, so nothing is dropped.
"""

import re
from collections.abc import Callable

from lxml import etree

from lovspor.legaltime import attribution
from lovspor.legaltime.document import Document, Node, element_text
from lovspor.legaltime.text import ACT_CITATION, act_refid, collapse
from lovspor.parsing.xml_normalizer import safe_parser

KIND = "substitute_term_act"
REFUSAL = "term substitution across listed acts: occurrences not located (#1196)"
_LEAD = (
    r"^I\s+(?:følgende|følgjande)\s+lover\s+skal\s+"
    r"(?:(?:ordet|orda|ordene|omgrepet|uttrykket|uttrykka|uttrykkene)\s+)?"
)
HEAD = re.compile(_LEAD + "«")
_TERM = r"«[^«»]+»"
_PAIR = rf"{_TERM}\s+(?:med|til)\s+{_TERM}"
_GRAMMAR = re.compile(
    rf"{_LEAD}{_TERM}\s+(?:erstattes|erstattast|endres|endrast)\s+(?:med|til)\s+{_TERM}"
    rf"(?:,\s+{_PAIR})*(?:\s+og\s+{_PAIR})?:$"
)
_QUOTED = re.compile(r"«[^»]*»")


def read[T](
    document: Document, node: Node, where: tuple[tuple[str, str], int], build: Callable[..., T]
) -> list[T]:
    """One operation per listed act; one of no act when the shape is not proven whole.

    ``where`` is the reader's (part label, part tag) and node index; ``build`` makes the
    operation from its fields, so this module needs no import of the reader's model.
    """
    (label, part), index = where
    header = document.header
    tag = f"{header.refid}#{part}:{index}.0"
    listed = _listed(node)
    if listed is None or _GRAMMAR.match(listed[0]) is None:
        return [build(**_fields(tag, None, node.text, label))]
    intro, items = listed
    acts = [_act(item, header.changes_to_documents) for item in items]
    return [build(**_fields(f"{tag}-{k}", act, intro, label)) for k, act in enumerate(acts, 1)]


def _listed(node: Node) -> tuple[str, list[str]] | None:
    """The sentence before the node's one list, and each item's text; None for any other shape."""
    if node.ledd is None:
        return None
    try:
        root = etree.fromstring(f"<article>{node.ledd.xml}</article>", parser=safe_parser())
    except etree.XMLSyntaxError:
        return None
    if len(root) != 1 or root[0].tag != "ul" or collapse(root[0].tail or ""):
        return None
    items = [_item(li) for li in root[0]]
    if not items or any(item is None for item in items):
        return None
    return collapse(root.text or ""), [item for item in items if item is not None]


def _item(li: etree._Element) -> str | None:
    """The text of a list entry holding exactly one ``listArticle`` and nothing else."""
    if li.tag != "li" or len(li) != 1 or li[0].get("class") != "listArticle":
        return None
    if collapse(li.text or "") or collapse(li[0].tail or ""):
        return None
    return element_text(li[0])


def _act(item: str, changes: tuple[str, ...]) -> str | None:
    """The one act an item cites, proven by the member's header; None for any doubt (#872)."""
    bare = _QUOTED.sub("", item)
    if "§" in bare or len(ACT_CITATION.findall(bare)) != 1:
        return None
    cited = act_refid(bare)
    return cited if cited is not None and attribution.header_proves(cited, changes) else None


def _fields(op_id: str, act: str | None, instruction: str, part: str) -> dict[str, object]:
    return {
        "id": op_id, "kind": KIND, "act": act, "address": {},
        "instruction": instruction, "part": part,
    }  # fmt: skip
