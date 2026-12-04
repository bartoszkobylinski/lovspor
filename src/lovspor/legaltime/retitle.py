"""#1134 rule A: which acts a pinned amender's title-touching sentence retitles.

Owner ruling on #1134 (comment 7404792800), attribution per instruction node:

1. an own-title instruction ("Lovens tittel skal lyde:", "Tittelen til lova", "Lovens navn
   endres til", "Overskrifta til lova", "Loven får tittelen", a bare "Ny tittel skal lyde:" whose
   new title is a law's) untitles exactly the act the reader attributes its node to, or the act
   the instruction itself cites when it names another (class 3: the bound act is a bystander);
2. a section, chapter or part heading change never untitles. A "tittel" is a heading only when
   a unit governs it ("§ 5 tittelen", "tittelen på kapittel 9", "Avsnittets tittel"); an
   "overskrift" is one when the instruction's lead names a unit, or, bare, right after the
   intro of a unit block ("I § 10-3 gjøres følgende endringer:");
3. a change to references to another act's title never untitles, and neither does payload or
   the amending law's own text;
4. fail closed: an own-title sentence the reader attributes to no single act, one citing an act
   it cannot resolve, an unparsed instruction-shaped title sentence, a title word in a
   substitution's locations no unit governs, or one no class explains, untitles every act the
   law changes (and the act it cites).

The index flag (``titles.RETITLE``) stays broad. This only narrows what a flagged member
retitles and is read afresh on every replay, so the cached flag never depends on it.
"""

import re
from typing import NamedTuple

from lovspor.legaltime import attribution
from lovspor.legaltime.document import Document, Node
from lovspor.legaltime.instructions import Operation, _Reader
from lovspor.legaltime.text import act_refid, split_sentences
from lovspor.legaltime.titles import RETITLE

_TITLE_WORD = r"(?:tit+e?l\w*|lovtit+e?l\w*|overskrift\w*|n(?:av|am)n(?:et)?)"
_OWN = re.compile(
    r"\b(?:lovens|lovas|lovens?\s+sin|lova\s+sin|lova\s+sitt|loven\s+sin)\s+"
    r"(?:tit+e?l\w*|n(?:av|am)n\w*|overskrift\w*)"
    rf"|\b(?:ny\s+)?{_TITLE_WORD}\s+(?:på|til|for|i)\s+(?:den(?:ne)?\s+)?(?:lov(?:en|a)?)\b"
    r"|^(?:ny\s+)?lovtit+e?l\w*|\b(?:lovens|lovas)\s+korte\s+tit+e?l|\bkorttit+e?l\w*"
    r"|\blov(?:en|a)\s+(?:skal\s+)?(?:få|får|fær|ha)\s+(?:ny\s+|slik\s+|følgende\s+)?"
    r"(?:tit+e?l|n(?:av|am)n)",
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
    r"|mellomoverskrift|kapitteltit+e?l|paragraftit+e?l|undertit+e?l"
    r"|^\s*\d+(?:-\d+)?\s*[a-zæøå]?\.?\s+(?:overskrift|tit+e?l)"
    r"|\bromertal+\b|^(?:overskrift\w*)\s+(?:[IVXL]+)\b",
    re.I,
)
_TITTEL = re.compile(r"(?<![\wæøå])tit+e?l(?!er|ene|ane|ar\b)\w*", re.I)  # plurals name headings
_ANY_TITTEL = re.compile(r"tit+e?l", re.I)
_OVERSKRIFT = re.compile(r"overskrift", re.I)
_UNIT_REF = (
    r"(?:§§?\s*\d+[\w-]*(?:\s+[a-zæøå])?|kap(?:\.|it+e?l\w*)\s*[\w-]+(?:\s+[a-zæøå])?"
    r"|\bdel(?:en|a)?(?:\s+[IVXLC\d]+\w*)?|avsnitt\w*\s+[\w-]+|artik(?:kel|l)\w*\s+[\w-]+"
    r"|vedlegg\w*\s+[\w-]+|nr\.\s*\d+\w*)"
)
_GOVERNED_BEFORE = re.compile(
    rf"(?:{_UNIT_REF}\s*\.?\s*(?:(?:som\s+)?(?:skal\s+)?(?:ha\s+|få\s+|f[åa]r\s+)?"
    r"(?:slik\s+|nye?\s+|følgende\s+)*)"
    r"|(?:avsnittets|kapitlets|kapittelets|paragrafens|delens|artikkelens)\s+)$",
    re.I,
)
_GOVERNED_AFTER = re.compile(
    r"^\s+(?:(?:til|på|i|for|over)\s+(?:\S+\s+){0,3}?)?"
    r"(?:§|kap\b|kap\.|kapit+e?l|del\b|delen|avsnitt|artik|vedlegg|underkap|seksjon|nr\.)",
    re.I,
)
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
_PAYLOAD_HEAD = re.compile(r"(?:\blyde(?:\s+slik)?|\blyda):$", re.I)
_UNIT_BLOCK = re.compile(
    r"^(?:\d+\.\s*)?(?:I\s+)?(?:§|kap\.|kapit+e?l|artik(?:kel|l)|vedlegg|(?:\w+\s+)?del\b|avsnitt)"
    r".*(?:endring\w*|endr(?:es|ast)|endra)\b.*:$",
    re.I,
)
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
    anchored: bool  # an instruction whose operation addresses a section
    lead: str  # the new text: the instruction's inline tail or its first payload
    block: bool  # right after the intro of a unit block (``I § 10-3 gjøres … endringer:``)
    changes: tuple[str, ...]  # the member's changesToDocuments, to resolve a cited act


def retitled_acts(document: Document) -> set[str]:
    """Every act a title-touching sentence of the member retitles under rule A."""
    reader = _Traced(document)
    operations = reader.run().operations
    changes = document.header.changes_to_documents
    every = set(changes) | {o.act for o in operations if o.act}
    by_node = _by_node(operations)
    found: set[str] = set()
    for number, part in enumerate(document.parts):
        tag, nodes = f"{number}:{part.label}", list(part.nodes)
        roles = _roles(reader.read.get(tag, {}))
        for index, node in enumerate(nodes):
            if RETITLE.search(node.text):
                seen = _seen(nodes, index, roles.get(index), by_node.get((tag, index), []))
                found |= _untitled(seen._replace(changes=changes), every)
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
    before = next((n.text.strip() for n in reversed(nodes[:index]) if n.text.strip()), "")
    return _Seen(
        text=nodes[index].text, role=kind, acts=frozenset({op.act for op in ops} or {bound}),
        anchored=kind == "instruction" and any(op.address.section for op in ops),
        lead=_lead(nodes, index), block=_UNIT_BLOCK.match(before) is not None, changes=(),
    )  # fmt: skip


def _head(text: str) -> tuple[str, str]:
    """An instruction's head (up to ``lyde:``/``endres til``) and its inline tail."""
    match = _HEAD.match(text)
    return (match.group("head"), match.group("tail")) if match else (text, "")


def _lead(nodes: list[Node], index: int) -> str:
    tail = _head(nodes[index].text)[1].strip()
    following = (n.text.strip() for n in nodes[index + 1 : index + 4])
    return tail or next((text for text in following if text), "")


def _untitled(seen: _Seen, every: set[str]) -> set[str]:
    head = _head(seen.text)[0]
    in_head = seen.role == "instruction" and RETITLE.search(head) is not None
    scope = head if in_head else seen.text
    sentences = [s for s in split_sentences(scope) if RETITLE.search(s)] or [scope]
    marks = set().union(*(_marks(seen, s, scope) for s in sentences))
    owned = "own" in marks or ("bare" in marks and _LAW_TITLE.match(seen.lead) is not None)
    if seen.role != "payload" and owned:
        return _owner(seen, " ".join(sentences) if in_head else scope, every)
    if seen.role == "instruction" and not in_head:
        return every if _ungoverned_location(head, seen.text) else set()
    if seen.role == "payload":
        return every if "own" in marks else set()
    return every if _unexplained(seen, marks) else set()


def _owner(seen: _Seen, cited_in: str, every: set[str]) -> set[str]:
    """Class 1, or class 3 when the instruction cites another act than its own; class 4 when it
    is attributed to no single act (the cited act included) or cites an act it cannot resolve."""
    cited = act_refid(cited_in)
    named = attribution.identified(cited, seen.changes)
    if cited is not None and named is None:
        return every
    act = next(iter(seen.acts)) if len(seen.acts) == 1 else None
    in_head = seen.role == "instruction" and RETITLE.search(_head(seen.text)[0]) is not None
    if in_head and act is not None:
        return {named or act}
    return every | ({named} if named else set())


def _ungoverned_location(head: str, text: str) -> bool:
    """A substitution (``endres til «…» i tittelen og § 3``) whose locations hold a title no unit
    governs; the text after ``lyde:`` is the new text, never a location."""
    if _PAYLOAD_HEAD.search(head.rstrip()):
        return False
    tail = text[len(head) :]
    return any(not _governed(tail, m) for m in _TITTEL.finditer(tail))


def _governed(sentence: str, title: re.Match[str]) -> bool:
    before = sentence[max(0, title.start() - 60) : title.start()]
    after = sentence[title.end() : title.end() + 60]
    return bool(_GOVERNED_BEFORE.search(before) or _GOVERNED_AFTER.match(after))


def _heading(seen: _Seen, sentence: str, scope: str) -> bool:
    """A unit's heading, never the act's title: every ``tittel`` governed by a unit, or an
    ``overskrift`` whose instruction lead names a unit."""
    if _HEADING_WORD.search(sentence):
        return True
    titles = list(_TITTEL.finditer(sentence))
    if titles:
        return all(_governed(sentence, m) for m in titles)
    if _OVERSKRIFT.search(sentence) is None:
        return _ANY_TITTEL.search(sentence) is not None  # only plural titles: headings
    lead = scope[: scope.find(sentence) + len(sentence)] if sentence in scope else sentence
    return seen.anchored or _UNIT.search(lead) is not None


def _marks(seen: _Seen, sentence: str, scope: str) -> set[str]:
    """What one title-touching sentence is: own title, a unit's heading, instruction-shaped, a note
    under a title, a reference to another act's title; ``bare`` is shaped and none of those."""
    shaped = _SHAPED.search(sentence) is not None
    shaped = shaped or (seen.role == "instruction" and sentence.rstrip().endswith(":"))
    marks = {
        name
        for name, pattern in (("own", _OWN), ("note", _NOTE), ("reference", _REFERENCE))
        if pattern.search(sentence)
    }
    marks |= {"heading"} if _heading(seen, sentence, scope) else set()
    if shaped and not marks:
        marks.add("bare")
    return marks | ({"shaped"} if shaped else set())


def _unexplained(seen: _Seen, marks: set[str]) -> bool:
    """Class 4 for a sentence that is neither own title nor attributed: a bare title instruction
    unless it is the heading of the unit block it opens, an unparsed note or heading
    instruction."""
    bare = "bare" in marks
    if "note" in marks and not bare:
        return seen.role is None
    if "reference" in marks:
        return False
    if bare:
        return not (seen.block and seen.role and _TITTEL.search(seen.text) is None)
    return "heading" in marks and seen.role is None and "shaped" in marks
