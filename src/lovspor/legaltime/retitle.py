"""#1134 rule A: which acts a pinned amender's title-touching words retitle (an allowlist).

Owner ruling on #1134 (comment 7404792800), attribution per instruction node. Every occurrence
of a title word (any ``titles.RETITLE`` match, compounds included, in every sentence of every
node, list items too) is classified on its own, and untitles nothing only when that is proven:

a. a unit's heading: a ``tittel`` a unit governs ("§ 5 tittelen", "tittelen på kapittel 9",
   "Avsnittets tittel"), a heading compound ("deloverskrift", "kapitteltittel"), a plural, an
   ``overskrift`` whose instruction lead names a unit, or a bare ``overskrift`` right after the
   intro of a unit block, none of them with a law title as its new text;
b. new text: after a parsed instruction's ``lyde:`` (inline, in its payload, or in the
   paragraphs right after it that instruct nothing), stating no instruction and no own title;
c. the law's own prose: a node the reader never read as an instruction or a list item, with no
   instruction verb and no own-title phrase;
d. a reference: updating references to another act's title ("Tilvisinga til tittelen på …"),
   or a note under a title, in a parsed instruction.

Proven retitlings untitle one act: an own-title instruction ("Lovens tittel skal lyde:",
"Tittelen til lova", "Loven får tittelen", a bare "Ny tittel skal lyde:" whose new text is a
law title) the reader attributes to a single act and that cites no act untitles that act; a
title whose possessor is exactly one cited act it resolves ("Tittelen på lov 25. mai 2012 nr.
27 …", "I lov … skal lovens tittel lyde:") untitles that act, never the bound bystander.

Everything else fails closed and untitles every act the law changes plus every act its clause
cites that resolves: several or unresolved citations, an unclear possessor, unattributed or
unparsed own titles, compounds such as "langtittel", plurals with a law title as new text,
substitution list items and locations no unit governs.

The index flag (``titles.RETITLE``) stays broad. This only narrows what a flagged member
retitles and is read afresh on every replay, so the cached flag never depends on it.
"""

import re
from typing import NamedTuple

from lovspor.legaltime import attribution
from lovspor.legaltime.document import Document, Node
from lovspor.legaltime.instructions import Operation, _Reader
from lovspor.legaltime.text import ACT_CITATION, act_refid
from lovspor.legaltime.titles import RETITLE

_TITLE_WORD = r"(?:tit+e?l\w*|lovtit+e?l\w*|overskrift\w*|n(?:av|am)n(?:et)?)"
_OWN = re.compile(
    r"\b(?:lovens|lovas|lovens?\s+sin|lova\s+sin|lova\s+sitt|loven\s+sin)\s+"
    r"(?:tit+e?l\w*|n(?:av|am)n\w*|overskrift\w*)"
    rf"|\b(?:ny\s+)?{_TITLE_WORD}\s+(?:på|til|for|i)\s+(?:den(?:ne)?\s+)?(?:lov(?:en|a)?)\b"
    r"|\blovtit+e?l\w*|\b(?:lovens|lovas)\s+korte\s+tit+e?l|\bkorttit+e?l\w*"
    r"|\blov(?:en|a)\s+(?:skal\s+)?(?:få|får|fær|ha)\s+(?:ny\s+|slik\s+|følgende\s+)?"
    r"(?:tit+e?l|n(?:av|am)n)"
    r"|\b(?:og|eller)\s+(?:til|på|i|for)\s+(?:lova|loven|denne\s+lov(?:en|a)?)\b",
    re.I,
)
_UNIT = re.compile(
    r"§|\bkap\.|\bkap(?:it(?:te)?l)\w*|\bavsnitt\w*|\bdel(?:en|ens|a)?\b|\bartik(?:kel|l)\w*"
    r"|\bvedlegg\w*|\bparagraf\w*|\bpunkt\b|\bbokstav\b|(?<!\d{4} )\bnr\.|\bunderkapit\w*"
    r"|\bseksjon\w*|\bkapit+e?l\w*|\bdel\s+[IVX\d]",
    re.I,
)
_HEADING_TOKEN = re.compile(
    r"^(?!lov)\w+overskrift\w*$"
    r"|^(?:kapit+e?l+|paragraf|del|avsnitt|avsnitts|side|mellom|under|underkapit+e?l)tit+e?l\w*$",
    re.I,
)
_TITLE_TOKEN = re.compile(  # Norwegian title words only: never "entitled" or "title"
    r"^\w*?tit+e?l(?:en|er|ene|ane|ar|a|ens|s)?$|overskrift|n(?:av|am)n", re.I
)
_INSTRUCTS = re.compile(
    r"skal\s+lyd[ae]|\blyd[ae](?:\s+slik)?\s*:|\bendr(?:es|ast)\s+til|\boppheves|\bopphevast"
    r"|\btilføy(?:es|ast)|\bstrykes|\butgår\b|\bvert\s+oppheva|\bblir\s+opphevet",
    re.I,
)
_HEADING_LEAD = re.compile(
    r"^\s*\d+(?:-\d+)?\s*[a-zæøå]?\.?\s+(?:overskrift|tit+e?l)|\bromertal+\b"
    r"|^(?:overskrift\w*)\s+(?:[IVXL]+)\b",
    re.I,
)
_PLURAL = re.compile(r"^(?:lov)?tit+e?l(?:er|ene|ane|ar)$", re.I)
_TITTEL = re.compile(r"^(?:ny)?tit+e?l\w*$", re.I)
_OVERSKRIFT = re.compile(r"^(?:ny)?overskrift\w*$", re.I)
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
_NEW_TEXT = re.compile(
    r"(?:\blyde(?:\s+slik)?|\blyda|\bf[åa]r\s+(?:ny\s+)?(?:tit+e?l|overskrift)\w*"
    r"|\bendr(?:es|ast)\s+til|\bvære|\bvere)\s*:$",
    re.I,
)
_UNIT_BLOCK = re.compile(
    r"^(?:\d+\.\s*)?(?:I\s+)?(?:§|kap\.|kapit+e?l|artik(?:kel|l)|vedlegg|(?:\w+\s+)?del\b|avsnitt)"
    r".*(?:endring\w*|endr(?:es|ast)|endra)\b.*:$",
    re.I,
)
_LAW_TITLE = re.compile(
    r"^[«»\"\s]*(?:\w+\s+){0,2}?lov(?:a|en)?\s+(?:om|for|\d)|\(\w*lov(?:a|en)?\)", re.I
)
_CLAUSE_END = re.compile(r"(?<=[.;!?])\s+(?=[A-ZÆØÅ«§(])")
_LEADING_CITATION = re.compile(r"^\s*(?:\d+\.\s*)?(?:I\s+)?$", re.I)
_OTHER_NAMED = re.compile(
    r"^\s+(?:på|til|i|for)\s+(?:den\s+|gjeldande\s+|gjeldende\s+)?(?!lov(?:a|en)?\b)\w*lov(?:a|en)?\b",
    re.I,
)
_POSSESSED = re.compile(r"^\s+(?:på|til|i|for)\s+(?:den\s+)?$", re.I)
_LIST_HEAD = re.compile(r"(?:»|\bi)\s*:$", re.I)  # ``… endres til «b»:``, ``… til «b» i:``
_Read = dict[int, tuple[int, str | None, bool]]
_Role = tuple[str, str | None, str]  # (kind, act bound after, the instruction's head)


class _Traced(_Reader):
    """The instruction reader, noting per part each node it reads as an instruction (how many
    following nodes it consumed as payload, the act bound after it, whether a substitution list
    was open) and each loose node read while one was."""

    def __init__(self, document: Document) -> None:
        super().__init__(document)
        self.read: dict[str, _Read] = {}
        self.listed: set[tuple[str, int]] = set()

    def _paragraph(
        self, part: tuple[str, str], index: int, node: Node, payload: tuple[Node, ...]
    ) -> bool:
        listed = self.substitution is not None
        consumed = super()._paragraph(part, index, node, payload)
        span = len(payload) if consumed else 0
        self.read.setdefault(part[1], {})[index] = (span, self.act, listed)
        return consumed

    def _loose(self, node: Node, seen: bool, part: tuple[str, str], index: int) -> None:
        if self.substitution is not None:
            self.listed.add((part[1], index))
        super()._loose(node, seen, part, index)


class _Seen(NamedTuple):
    """One title-touching node as the reader left it."""

    text: str
    role: str | None  # "instruction", "payload", or None: a node the reader never parsed
    acts: frozenset[str | None]  # the acts of its operations, else the act bound after it
    anchored: bool  # an instruction whose operation addresses a section
    lead: str  # the new text: the instruction's inline tail or its first payload
    block: bool  # right after the intro of a unit block (``I § 10-3 gjøres … endringer:``)
    listed: bool  # an item of a substitution list
    governing: str  # the head of the instruction whose new text or locations this node holds
    changes: tuple[str, ...]  # the member's changesToDocuments, to resolve a cited act


class _Word(NamedTuple):
    """One title word in its node: the whole token, its clause and where it sits."""

    token: str
    clause: str  # the sentence holding it, cut at the instruction head when it is in one
    before: str  # the head (or node) text before it
    after: str
    in_tail: bool  # after the instruction's ``lyde:``/``endres til`` in the same node


def retitled_acts(document: Document) -> set[str]:
    """Every act a title-touching word of the member retitles under rule A."""
    reader = _Traced(document)
    operations = reader.run().operations
    changes = document.header.changes_to_documents
    every = set(changes) | {o.act for o in operations if o.act}
    by_node = _by_node(operations)
    found: set[str] = set()
    for number, part in enumerate(document.parts):
        tag, nodes = f"{number}:{part.label}", list(part.nodes)
        roles = _roles(reader.read.get(tag, {}), nodes)
        for index, node in enumerate(nodes):
            if RETITLE.search(node.text):
                seen = _seen(nodes, index, roles.get(index), by_node.get((tag, index), []))
                listed = seen.listed or (tag, index) in reader.listed
                found |= _untitled(seen._replace(listed=listed, changes=changes), every)
    return found


def _by_node(operations: tuple[Operation, ...]) -> dict[tuple[str, int], list[Operation]]:
    """(part tag, node index) → the operations read from that node (``Operation.id``)."""
    found: dict[tuple[str, int], list[Operation]] = {}
    for op in operations:
        tag, rest = op.id.split("#", 1)[1].rsplit(":", 1)
        node = int(rest.split(".", 1)[0].split("-", 1)[0])
        found.setdefault((tag, node), []).append(op)
    return found


def _roles(read: _Read, nodes: list[Node]) -> dict[int, tuple[_Role, bool]]:
    roles: dict[int, tuple[_Role, bool]] = {}
    for index, (span, act, substituting) in sorted(read.items()):
        listed = substituting or _lists(roles.get(index - 1))
        own = (("instruction", act, _head(nodes[index].text)[0]), listed)
        roles[index] = _new_text_of(roles.get(index - 1), nodes[index].text) or own
        head = roles[index][0][2]  # new text read as an instruction passes its head on
        for payload in range(index + 1, index + 1 + span):
            roles.setdefault(payload, (("payload", act, head), False))
    return roles


def _lists(previous: tuple[_Role, bool] | None) -> bool:
    """Right after a substitution head ending in a colon (``I følgende bestemmelser endres «a»
    til «b»:``): a location list item."""
    if previous is None or previous[0][0] != "instruction":
        return False
    return _LIST_HEAD.search(previous[0][2].rstrip()) is not None


def _new_text_of(previous: tuple[_Role, bool] | None, text: str) -> tuple[_Role, bool] | None:
    """A paragraph that instructs nothing, right after an instruction announcing new text
    (``§ 5 overskriften skal lyde:``), is that new text: the reader ends a payload at any
    paragraph, so it read the new heading as an instruction of its own."""
    if previous is None:
        return None
    _, act, head = previous[0]
    if (
        _NEW_TEXT.search(head.rstrip()) is None
        or _SHAPED.search(text)
        or text.rstrip().endswith(":")
    ):
        return None
    return ("payload", act, head), False


def _seen(
    nodes: list[Node], index: int, role: tuple[_Role, bool] | None, ops: list[Operation]
) -> _Seen:
    (kind, bound, governing), listed = role or ((None, None, ""), False)
    if kind == "instruction" and not ops and bound is None:
        kind = None  # a paragraph the reader skipped: prose outside any act's block
    before = next((n.text.strip() for n in reversed(nodes[:index]) if n.text.strip()), "")
    return _Seen(
        text=nodes[index].text, role=kind, acts=frozenset({op.act for op in ops} or {bound}),
        anchored=kind == "instruction" and any(op.address.section for op in ops),
        lead=_lead(nodes, index), block=_UNIT_BLOCK.match(before) is not None, listed=listed,
        governing=governing, changes=(),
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
    found: set[str] = set()
    for word in _words(seen):
        found |= _word_untitles(seen, word, every)
    return found


def _words(seen: _Seen) -> list[_Word]:
    """Every title word of the node, each once, as the whole token holding the match."""
    text = seen.text
    head = _head(text)[0] if seen.role == "instruction" else text
    words, last = [], -1
    for match in RETITLE.finditer(text):
        start, end = _token(text, match.start(), match.end())
        if start <= last:
            continue
        if not _TITLE_TOKEN.search(text[start:end]):
            continue
        last, in_tail = end, start >= len(head)
        scope, floor = (text, len(head)) if in_tail else (head, 0)
        words.append(_Word(
            token=text[start:end], clause=_clause(scope, start, end, floor),
            before=scope[:start], after=scope[end:], in_tail=in_tail,
        ))  # fmt: skip
    return words


def _token(text: str, start: int, end: int) -> tuple[int, int]:
    while start > 0 and text[start - 1].isalnum():
        start -= 1
    while end < len(text) and text[end].isalnum():
        end += 1
    return start, end


def _clause(scope: str, start: int, end: int, floor: int) -> str:
    """The sentence of ``scope`` around [start, end), never reaching back before ``floor``."""
    ends = (m.end() for m in _CLAUSE_END.finditer(scope, floor))
    unquoted = (b for b in ends if scope.count("«", 0, b) <= scope.count("»", 0, b))
    bounds = [floor, *unquoted, len(scope)]
    first = max(b for b in bounds if b <= start)
    last = min((b for b in bounds if b >= end), default=len(scope))
    return scope[first:last]


def _word_untitles(seen: _Seen, word: _Word, every: set[str]) -> set[str]:
    """The acts one title word untitles: none when proven (a)-(d), one when a retitling is
    proven, otherwise every act the law changes and the acts its clause cites (fail closed)."""
    if _proven_none(seen, word):
        return set()
    proven = _proven_act(seen, word)
    if proven is not None:
        return {proven}
    return every | _cited(word.clause, seen.changes)


def _proven_none(seen: _Seen, word: _Word) -> bool:
    if seen.role != "payload" and _REFERENCE.search(_head(seen.text)[0]):
        return True  # (d) the whole instruction updates references to another act's title
    if seen.role is None and not seen.listed:  # (c) unparsed: prose only if nothing instructs
        return _SHAPED.search(seen.text) is None and not _own(word)
    if _HEADING_TOKEN.match(word.token) or _HEADING_LEAD.search(word.clause):
        return True
    if seen.role == "payload" or word.in_tail:
        return _new_text(seen, word)
    note = seen.role == "instruction" and not seen.listed and _NOTE.search(word.clause)
    return bool(note) or _heading(seen, word)


def _new_text(seen: _Seen, word: _Word) -> bool:
    """(b) new text, not a location list, stating no instruction and no own title."""
    head = seen.governing if seen.role == "payload" else _head(seen.text)[0]
    if _NEW_TEXT.search(head.rstrip()) is None:
        return _heading(seen, word) and not _own(word)
    return _INSTRUCTS.search(word.clause) is None and not _own(word)


def _own(word: _Word) -> bool:
    return _OWN.search(word.clause) is not None or word.token.lower().startswith("lovtit")


def _heading(seen: _Seen, word: _Word) -> bool:
    """(a) a unit's heading, never the act's title, unless its new text is a law title."""
    if _own(word):
        return False
    law = _LAW_TITLE.search(seen.lead) is not None
    if _PLURAL.match(word.token):
        return not law
    if _TITTEL.match(word.token):
        return _governed(word)
    if _OVERSKRIFT.match(word.token) is None:
        return False
    if _governed(word):
        return True
    unit = seen.anchored or _UNIT.search(word.before[-120:] + word.clause) is not None
    return not law and (unit or (seen.block and _bare_overskrift(word)))


def _governed(word: _Word) -> bool:
    before, after = word.before[-60:], word.after[:60]
    return bool(_GOVERNED_BEFORE.search(before) or _GOVERNED_AFTER.match(after))


def _bare_overskrift(word: _Word) -> bool:
    return re.match(r"^\s*(?:ny\s+)?overskrift\w*\s+skal\s+lyde", word.clause, re.I) is not None


def _proven_act(seen: _Seen, word: _Word) -> str | None:
    """The one act a proven retitling names: its sole resolved cited possessor, or the single act
    an own-title instruction citing nothing is attributed to."""
    citations = list(ACT_CITATION.finditer(word.clause))
    acts = seen.acts
    if seen.role != "instruction" or word.in_tail or seen.listed:
        return None
    if len(acts) != 1 or None in acts or _OTHER_NAMED.match(word.after):
        return None  # unattributed, or a possessor named but unresolved: never narrowed
    if citations:
        return _possessor(word, citations, seen.changes)
    owned = _own(word) or (_TITTEL.match(word.token) and _LAW_TITLE.search(seen.lead))
    return next(iter(acts)) if owned and not _PLURAL.match(word.token) else None


def _possessor(word: _Word, citations: list[re.Match[str]], changes: tuple[str, ...]) -> str | None:
    if len(citations) != 1:
        return None
    citation, at = citations[0], word.clause.find(word.token)
    act = attribution.identified(act_refid(citation.group(0)), changes)
    possessed = _POSSESSED.match(word.clause[at + len(word.token) : citation.start()])
    leading = citation.end() <= at and _LEADING_CITATION.match(word.clause[: citation.start()])
    return act if act is not None and (possessed or leading) else None


def _cited(clause: str, changes: tuple[str, ...]) -> set[str]:
    acts = (
        attribution.identified(act_refid(m.group(0)), changes)
        for m in ACT_CITATION.finditer(clause)
    )
    return {act for act in acts if act is not None}
