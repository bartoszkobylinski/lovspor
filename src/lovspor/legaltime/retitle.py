"""#1134 rule A: which acts a pinned amender's title-touching sentence retitles.

Owner ruling on #1134 (comment 7404792800), attribution per instruction node:

1. an own-title instruction ("Lovens tittel skal lyde:", "Tittelen til lova", "Lovens navn
   endres til", "Overskrifta til lova", a bare "Ny tittel skal lyde:" whose new title is a law's)
   untitles exactly the act the reader attributes its node to;
2. a section, chapter or part heading change never untitles;
3. a change to another act's title, or to references to it, never untitles a bystander, and
   neither does payload or the amending law's own text;
4. fail closed: an own-title sentence the reader attributes to no single act, an unparsed
   instruction-shaped title sentence, or one no class explains, untitles every act the law
   changes.

The index flag (``titles.RETITLE``) stays broad. This only narrows what a flagged member
retitles and is read afresh on every replay, so the cached flag never depends on it.
"""

import re
from typing import NamedTuple

from lovspor.legaltime.document import Document, Node
from lovspor.legaltime.instructions import Operation, _Reader
from lovspor.legaltime.text import split_sentences
from lovspor.legaltime.titles import RETITLE

_TITLE_WORD = r"(?:tit+e?l\w*|lovtit+e?l\w*|overskrift\w*|n(?:av|am)n(?:et)?)"
_OWN = re.compile(
    r"\b(?:lovens|lovas|lovens?\s+sin|lova\s+sin|lova\s+sitt|loven\s+sin)\s+"
    r"(?:tit+e?l\w*|n(?:av|am)n\w*|overskrift\w*)"
    rf"|\b(?:ny\s+)?{_TITLE_WORD}\s+(?:på|til|for|i)\s+(?:den(?:ne)?\s+)?(?:lov(?:en|a)?)\b"
    r"|^(?:ny\s+)?lovtit+e?l\w*|\b(?:lovens|lovas)\s+korte\s+tit+e?l|\bkorttit+e?l\w*",
    re.I,
)
_UNIT = re.compile(
    r"§|\bkap\.|\bkap(?:it(?:te)?l)\w*|\bavsnitt\w*|\bdel(?:en|ens|a)?\b|\bartik(?:kel|l)\w*"
    r"|\bvedlegg\w*|\bparagraf\w*|\bpunkt\b|\bbokstav\b|(?<!\d{4} )\bnr\.|\bunderkapit\w*"
    r"|\bseksjon\w*|\bkapit+e?l\w*|\bdel\s+[IVX\d]",
    re.I,
)
_HEADING_WORD = re.compile(
    r"kapit+e?l+overskrift|paragrafoverskrift|deloverskrift|avsnittsoverskrift|sideoverskrift"
    r"|mellomoverskrift|kapitteltit+e?l|paragraftit+e?l|undertit+e?l",
    re.I,
)
_NUMBER_LED = re.compile(r"^\s*\d+(?:-\d+)?\s*[a-zæøå]?\.?\s+(?:overskrift|tit+e?l)", re.I)
_ROMAN = re.compile(r"\bromertal+\b|^(?:overskrift\w*)\s+(?:[IVXL]+)\b", re.I)
_NOTE = re.compile(r"\bnot(?:en|ane|ene)?\s+(?:under|til|ved)\s+tit+e?l", re.I)
_REFERENCE = re.compile(r"(?:tilvising\w*|henvisning\w*|vising\w*)\s+til\s+tit+e?l", re.I)
_SHAPED = re.compile(
    r"skal\s+lyde|skal\s+lyda|\blyde(?:\s+slik)?\s*:|\bendr(?:es|ast|a)\s+til"
    r"|\bf[åa]r\s+(?:tit+e?l|overskrift|n(?:av|am)n)|\bskal\s+hei?te|\bhei?ter\s+heretter"
    r"|\btilføy(?:es|ast)|\boppheves|\bopphevast|\bstrykes|\bendr(?:es|ast)\b|\bvert\s+endra"
    r"|\bblir\s+endra|\bf[åa]r\s+(?:ny\s+)?(?:§\s*\S+\s+)?(?:tit+e?l|overskrift|n(?:av|am)n)"
    r"|\bskal\s+ha\s+(?:slik\s+|ny\s+|følgende\s+)*(?:tit+e?l|overskrift)|\bheitande\b"
    r"|\bvert\s+oppheva|\bblir\s+opphevet|\butgår\b|\bfjern(?:es|ast)\b|\bsløyf(?:es|ast)\b"
    r"|\bsettes\s+inn|\binnsettes|\berstatt(?:es|ast)\b|\bsettes\b|\bflytt(?:es|ast)\b",
    re.I,
)
_HEAD = re.compile(
    r"^(?P<head>.*?(?:\blyde(?:\s+slik)?:|\blyda:|\bf[åa]r\s+tit+e?len:|\bendr(?:es|ast)\s+til:?))"
    r"(?P<tail>.*)$",
    re.S | re.I,
)
_UNIT_BLOCK = re.compile(
    r"^(?:\d+\.\s*)?(?:I\s+)?(?:§|kap\.|kapit+e?l|artik(?:kel|l)|vedlegg|(?:\w+\s+)?del\b|avsnitt)"
    r".*(?:endring\w*|endr(?:es|ast)|endra)\b.*:$",
    re.I,
)
_ACT_INTRO = re.compile(r"\blov(?:a|en)?\s+\d{1,2}\.\s+\w+\s+\d{4}", re.I)
_LAW_TITLE = re.compile(r"^(?:«\s*)?(?:lov|lova)\b", re.I)
_Read = dict[int, tuple[int, str | None]]


class _Traced(_Reader):
    """The instruction reader, noting per part each node it reads as an instruction: how many
    following nodes it consumed as payload and the act bound after it."""

    def __init__(self, document: Document) -> None:
        super().__init__(document)
        self.read: dict[str, _Read] = {}

    def _paragraph(
        self, part: tuple[str, str], index: int, node: Node, payload: tuple[Node, ...]
    ) -> bool:
        consumed = super()._paragraph(part, index, node, payload)
        self.read.setdefault(part[1], {})[index] = (len(payload) if consumed else 0, self.act)
        return consumed


class _Seen(NamedTuple):
    """One title-touching node as the reader left it."""

    text: str
    role: str | None  # "instruction", "payload", or None: a node the reader never parsed
    acts: frozenset[str | None]  # the acts of its operations, else the act bound after it
    anchored: bool  # an instruction addressing a unit
    lead: str  # the new text: the instruction's inline tail or its first payload
    block: bool  # inside a block a unit-led intro opened


def retitled_acts(document: Document) -> set[str]:
    """Every act a title-touching sentence of the member retitles under rule A."""
    reader = _Traced(document)
    operations = reader.run().operations
    every = set(document.header.changes_to_documents) | {o.act for o in operations if o.act}
    by_node = _by_node(operations)
    found: set[str] = set()
    for number, part in enumerate(document.parts):
        tag, nodes = f"{number}:{part.label}", list(part.nodes)
        roles = _roles(reader.read.get(tag, {}))
        for index, node in enumerate(nodes):
            if RETITLE.search(node.text):
                seen = _seen(nodes, index, roles.get(index), by_node.get((tag, index), []))
                found |= _untitled(seen, every)
    return found


def _by_node(operations: tuple[Operation, ...]) -> dict[tuple[str, int], list[Operation]]:
    """(part tag, node index) → the operations read from that node (``Operation.id``)."""
    found: dict[tuple[str, int], list[Operation]] = {}
    for op in operations:
        tag, rest = op.id.split("#", 1)[1].rsplit(":", 1)
        node = int(rest.split(".", 1)[0].split("-", 1)[0])
        found.setdefault((tag, node), []).append(op)
    return found


def _roles(read: _Read) -> dict[int, tuple[str, str | None]]:
    roles: dict[int, tuple[str, str | None]] = {}
    for index, (span, act) in sorted(read.items()):
        roles[index] = ("instruction", act)
        for payload in range(index + 1, index + 1 + span):
            roles.setdefault(payload, ("payload", act))
    return roles


def _seen(
    nodes: list[Node], index: int, role: tuple[str, str | None] | None, ops: list[Operation]
) -> _Seen:
    kind, bound = role or (None, None)
    if kind == "instruction" and not ops and bound is None:
        kind = None  # a paragraph the reader skipped: prose outside any act's block
    text = nodes[index].text
    units = any(op.address.section for op in ops)
    units = units or (_UNIT.search(text) is not None and _OWN.search(text) is None)
    return _Seen(
        text=text, role=kind, acts=frozenset({op.act for op in ops} or {bound}),
        anchored=kind == "instruction" and units, lead=_lead(nodes, index),
        block=_in_unit_block(nodes, index),
    )  # fmt: skip


def _head(text: str) -> tuple[str, str]:
    """An instruction's head (up to ``lyde:``/``endres til``) and its inline tail."""
    match = _HEAD.match(text)
    return (match.group("head"), match.group("tail")) if match else (text, "")


def _lead(nodes: list[Node], index: int) -> str:
    tail = _head(nodes[index].text)[1].strip()
    following = (n.text.strip() for n in nodes[index + 1 : index + 4])
    return tail or next((text for text in following if text), "")


def _in_unit_block(nodes: list[Node], index: int) -> bool:
    for node in reversed(nodes[:index]):
        text = node.text.strip()
        if _UNIT_BLOCK.match(text):
            return True
        if _ACT_INTRO.search(text) and text.endswith(":"):
            return False
    return False


def _untitled(seen: _Seen, every: set[str]) -> set[str]:
    in_head = seen.role == "instruction" and RETITLE.search(_head(seen.text)[0]) is not None
    scope = _head(seen.text)[0] if in_head else seen.text
    sentences = [s for s in split_sentences(scope) if RETITLE.search(s)] or [scope]
    marks = set().union(*(_marks(seen, s) for s in sentences))
    owned = "own" in marks or ("bare" in marks and _LAW_TITLE.match(seen.lead) is not None)
    if seen.role != "payload" and owned:
        act = next(iter(seen.acts)) if len(seen.acts) == 1 else None
        return {act} if in_head and act is not None else every  # class 1, else class 4
    if seen.role == "instruction" and not in_head:
        return set()  # the title word is in the new text or a location list
    if seen.role == "payload":
        return every if "own" in marks else set()
    return every if _unexplained(seen, marks) else set()


def _marks(seen: _Seen, sentence: str) -> set[str]:
    """What one title-touching sentence is: own title, unit-anchored, instruction-shaped, a note
    under a title, a reference to another act's title; ``bare`` is shaped and none of those."""
    before = seen.text[: max(0, seen.text.find(sentence))]
    unit = seen.anchored or any(
        p.search(sentence) for p in (_UNIT, _HEADING_WORD, _NUMBER_LED, _ROMAN)
    )
    shaped = _SHAPED.search(sentence) is not None
    shaped = shaped or (seen.role == "instruction" and sentence.rstrip().endswith(":"))
    marks = {
        name
        for name, pattern in (("own", _OWN), ("note", _NOTE), ("reference", _REFERENCE))
        if pattern.search(sentence)
    }
    marks |= {"unit"} if unit or _UNIT.search(before) else set()
    if shaped and not marks:
        marks.add("bare")
    return marks | ({"shaped"} if shaped else set())


def _unexplained(seen: _Seen, marks: set[str]) -> bool:
    """Class 4 for a sentence that is neither own title nor attributed: a bare title instruction
    outside a unit block, an unparsed note or unit-anchored instruction."""
    bare = "bare" in marks
    if "note" in marks and not bare:
        return seen.role is None
    if "reference" in marks:
        return False
    if bare:
        return not (seen.block and seen.role)
    return "unit" in marks and seen.role is None and "shaped" in marks
