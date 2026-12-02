"""ADR-0020 D7 for what a member that lists the act states and the engine does not read (#1097).

An amending member is read because its header lists the act as amended
(``changesToDocuments``). Whatever in it may reach the act and yields no operation is owed
to the act as an act-level problem, never dropped. Which node an operation came from is read
from its id (``<part>:<label>:<node>``). An operation of unknown act keeps its own D7 problem
(#859) and is not reported twice, but it never reads an intro: an intro whose block yields only
such operations is still owed, with its own reason.

- A global word replacement across a list of acts (``silence_listing``) whose list may name
  the act. It is not applied: that is new semantics awaiting an owner ruling.
- Every instruction-shaped node of the member that is no operation's source and not provably
  payload, whatever act it names: the engine does not know it is not this act's. A source
  that names the act but whose operations went to other acts is owed too. Provably
  payload means inside the payload range the reader gives an instruction ending ``lyde:``
  (``instructions._next_instruction``). An intro (``… gjøres følgende endringer:``) is read when
  an operation comes from a node after it before the next intro, one for the act when the
  intro names it. A sentence opening "Endringen i lov …" ("Endring… i|av lov(a|en|ene|ane)") is
  instruction-shaped too (#1110), with no wider family of openers; what it owes is added beside
  #1097's silent-member problem and #1106's chained problems, never in their place.
- An instruction stated after an inline ``lyde:`` payload in a node that is a source.
- A source of an operation attributed to a law that itself amends the act (#1106: its header
  lists the act, or the engine reads an operation of it for the act), when the source is
  worded as an amendment of an amendment citing no act but that law, or its address before
  any ``lyde:``/``lyda:`` payload names the act (citation, or short title outside «…» quotes,
  genitive too, not followed by another year: "straffeloven 1902" is not the 2005 act), or
  that law is a pure amending act whose title names the act ("Lov om endringer i
  utlendingsloven …"). The wording and naming are read on the source and on the source
  governed by the nearest intro before it in its part (``I lov … om endringer i … gjøres
  følgende endringer:`` / ``I del I skal ny § 9 a lyde:``).
  ``lov 2024-06-21-47`` V changes the § 9 a that ``lov 2022-04-29-26`` inserts. An ordinary
  act that once amended the act in passing is not the act: an amendment of its own text is
  not owed, nor an amendment of an amendment of another act it cites. The reason says
  "amendment of the act" only for the first shape. Owed until amendments of amendments are
  read; what the intermediate law applies is kept. #1097's debts and its silent-member
  problem are unchanged.
- A member that yields no operation for the act and none for no act, and owes nothing above.
- A law member that does not list the act but lists a law whose header lists it (#1109:
  ``lov 2004-01-09-1`` lists only ``lov 2002-12-20-88``): only its sources the rule above
  accepts for that law. It never listed the act, so none of the other debts is its.

Each names its member, refid and (per node) the digest of the text read, never a target or a
date. From the member's publication on (from the start when that is unknown) no section of
the act is proven.
"""

import re
from datetime import date
from hashlib import sha256

from lovspor.legaltime.attribution import is_intro
from lovspor.legaltime.commencement import Event
from lovspor.legaltime.document import Document, Frozen, Node
from lovspor.legaltime.instructions import _SUBSTITUTE, _next_instruction, interpret
from lovspor.legaltime.replay import ReplayState
from lovspor.legaltime.silence_listing import _QUOTED, global_names, is_global, mentions, names
from lovspor.legaltime.text import split_sentences

GLOBAL_REPLACEMENT = "global word replacement across a list of acts is not supported"
UNREAD = "an instruction in a member listing the act yields no operation"
AMENDMENT = "an instruction amending an amendment of the act is not read"
CHAINED = "an instruction amending a law that amends the act is not read"
SILENT = "lists the act as amended but states no operation the engine reads for it"

_HEADER_LIST = re.compile(r"^Endring\w*\s+i\s+(?:følgende|følgjande)\b", re.I)
_OPENERS = (
    r"I\s+(?:lov|§|kapit|del|følgende|følgjande)|§§?\s*\d|[Ll]ov\s+\d|Ny(?:tt|e)?\s|Nåværende"
    r"|Noverande|Tidligere|Tidlegare|Overskrift"
)
_SHAPED_1100 = re.compile(rf"^(?:\d{{1,3}}\s?[a-z]?[.)]\s*)?(?:{_OPENERS})")
_SHAPED = re.compile(
    rf"^(?:\d{{1,3}}\s?[a-z]?[.)]\s*)?(?:{_OPENERS}|Endring\w*\s+(?:i|av)\s+lov(?:a|en|ene|ane)?\b)"
)  # how an instruction sentence opens: #1100's openers and #1110's "Endringen i lov …"
_VERB = re.compile(
    r"\b(?:lyde|lyda|oppheves|opphevast|oppheva|endres|endrast|endra|erstattes|erstattast"
    r"|byttes|byttast|strykes|utgår|sletta|gjøres|gjerast|gjer|blir|vert|innsettes|innsetjast"
    r"|tilføyes|tilføyast)\b",
    re.I,
)
_INTRO = re.compile(
    r"(?:følgende|følgjande|desse)\s+endring\w*|\b(?:endres|endrast|endra)\s+slik\b[^:]*:\s*$",
    re.I,
)
_AMENDS_AMENDMENT = re.compile(
    r"\bendringen\s+(?:i|av)\s+lov\b|\boppheves\s+endringen\b|\bopphevast\s+endringa\b"
    r"|\bdel\s+\w+\s+om\s+endring\w*\s+i\s+lov\b|\bi\s+lov\s+[^:]*?\bom\s+endring\w*\s+i\b",
    re.I,
)
_PURE = re.compile(
    r"^(?:midlertidig\s+)?lov\s+om\s+(?:\w+\s+)?endring\w*\s+i\b|\bendringslov\b", re.I
)
_SHORT = re.compile(r"\(([^()\s]+)\)\s*\.?\s*$")
_OPENS_PAYLOAD = re.compile(r"\blyde(?:\s+slik)?:\s*$")
_OPENS_PAYLOAD_IN = re.compile(r"\blyde(?:\s+slik)?:")
_PAYLOAD_AT = re.compile(
    r"\bly(?:de|da)(?:\s+slik|\s+som\s+føl(?:ger|gjer|gende))?:"
)  # #1106's address ends at a payload in either written form (shapes seen in Lovtidend)
_INLINE = re.compile(r"\blyde(?:\s+slik)?:(?P<tail>.+)$", re.S)
_POSITION = re.compile(r"^(\d+):.*:(\d+)(?=[.\-]|$)")

Position = tuple[int, int]  # (part index, node index) in the member


class Silence(Frozen):
    """One act-level problem a member owes the act, and the day it was first known."""

    problem: str
    known_from: date | None


def position(op_id: str) -> Position | None:
    """The (part, node) an operation id names: ``<refid>#<part>:<label>:<node>.<offset>``."""
    match = _POSITION.match(op_id.split("#", 1)[-1])
    return (int(match.group(1)), int(match.group(2))) if match else None


Shape = re.Pattern[str]


def _instruction(sentence: str, shape: Shape = _SHAPED) -> bool:
    return bool(shape.match(sentence)) and _VERB.search(sentence) is not None


def _shaped(node: Node, shape: Shape) -> bool:
    """A node whose own text states an instruction (a header list of acts never does)."""
    text = node.text
    if is_global(text) or _HEADER_LIST.match(text):
        return False
    return any(_instruction(s, shape) for s in split_sentences(text))


def _intro(text: str) -> bool:
    return is_intro(text) or bool(_INTRO.search(text)) or _SUBSTITUTE.match(text) is not None


def _hidden_after_payload(text: str, shape: Shape) -> bool:
    """An instruction stated after an inline ``lyde:`` payload, inside the payload's node."""
    match = _INLINE.search(text)
    if match is None:
        return False
    return any(_instruction(s, shape) for s in split_sentences(match.group("tail")))


def _addresses(text: str, act: str, shape: Shape) -> bool:
    """A sentence of ``text`` instructs and names ``act``, outside quotes and before ``lyde:``."""
    for sentence in split_sentences(text):
        payload = _OPENS_PAYLOAD_IN.search(sentence)
        stated = sentence[: payload.end()] if payload else sentence
        if _instruction(stated, shape) and names(mentions(stated), act):
            return True
    return False


Sources = dict[int, set[str]]  # node index → the acts of the operations that came from it


class _Part:
    """One part: its nodes, the acts of the attributed operations per source, the unattributed,
    and the sentence openers read as instruction-shaped."""

    def __init__(
        self, nodes: list[Node], sources: Sources, unattributed: set[int], shape: Shape
    ) -> None:
        self.nodes, self.sources, self.unattributed = nodes, sources, unattributed
        self.shape = shape
        self.payload = {
            i
            for s in sources
            if _OPENS_PAYLOAD.search(nodes[s].text)
            for i in range(s + 1, _next_instruction(nodes, s + 1))
        }

    def _intro_read(self, index: int, act: str | None) -> bool:
        """An operation comes after the intro before the next one (for ``act`` when given)."""
        for later in range(index + 1, len(self.nodes)):
            if later in self.sources:
                if act is None or act in self.sources[later]:
                    return True
            elif _intro(self.nodes[later].text):
                return False
        return False

    def _source_unread(self, index: int, act: str) -> bool:
        """A source that names ``act`` but states nothing for it, or hides a second instruction."""
        text = self.nodes[index].text
        misread = act not in self.sources[index] and _addresses(text, act, self.shape)
        return misread or _hidden_after_payload(text, self.shape)

    def unread(self, act: str) -> list[int]:
        """Every instruction-shaped node no operation came from, read nowhere else either."""
        found = []
        for index, node in enumerate(self.nodes):
            if index in self.sources:
                found += [index] if self._source_unread(index, act) else []
            elif index not in self.payload | self.unattributed and _shaped(node, self.shape):
                named = act if _addresses(node.text, act, self.shape) else None
                found += [] if _intro(node.text) and self._intro_read(index, named) else [index]
        return found


def _address(text: str) -> str:
    """``text`` up to its first ``lyde:``/``lyda:`` payload."""
    payload = _PAYLOAD_AT.search(text)
    return text[: payload.start()] if payload else text


def _amends_amendment_of(text: str, acts: set[str]) -> bool:
    """Its address is worded as an amendment of an amendment of ``acts``, citing no other act."""
    address = _address(text)
    if _AMENDS_AMENDMENT.search(address) is None:
        return False
    return all(any(names({cited}, law) for law in acts) for cited in mentions(address))


def _names_short(text: str, short: str, act: str) -> bool:
    """``text`` names ``short`` (or its genitive), not followed by a year other than ``act``'s."""
    year = act.rsplit("/", maxsplit=1)[-1][:4]
    other_year = rf"(?!\s*\(?\s*(?!{re.escape(year)}\b)\d{{4}}\b)"
    return re.search(rf"\b{re.escape(short)}s?\b{other_year}", text, re.I) is not None


def _readings(nodes: list[Node], index: int) -> list[str]:
    """A source's text, and, when it cites no act itself, that text governed by the nearest
    intro before it in its part."""
    text = nodes[index].text
    if mentions(_address(text)):
        return [text]
    for earlier in range(index - 1, -1, -1):
        prior = nodes[earlier].text
        if _intro(prior):
            return [text, f"{prior} {text}"]
    return [text]


class Chain(Frozen):
    """What ties an operation of another law to the act (#1106).

    ``amending``: the laws that themselves amend the act; ``pure``: those of them whose title
    is an amending law's naming the act.
    """

    act: str
    short: str | None
    amending: frozenset[str]
    pure: frozenset[str]

    def names_act(self, text: str) -> bool:
        """``text`` cites the act or names it by short title, before any payload, outside quotes."""
        text = _QUOTED.sub("", _address(text))
        if names(mentions(text), self.act):
            return True
        return self.short is not None and _names_short(text, self.short, self.act)

    def owes(self, text: str, acts: set[str]) -> bool:
        """A source of operations of ``acts`` amends an amendment of the act."""
        if not any(names(acts, law) for law in self.amending):
            return False
        pure = any(names(acts, law) for law in self.pure)
        return pure or self.names_act(text) or _amends_amendment_of(text, acts)


def short_title(title: str) -> str | None:
    """The one-word short title closing an act's title: ``… (utlendingsloven)``."""
    match = _SHORT.search(title)
    return match.group(1) if match else None


class _Member:
    """One member's debts to the act."""

    def __init__(self, document: Document, act: str, chain: Chain) -> None:
        self.document, self.act, self.chain = document, act, chain
        self.sources, self.unattributed = _sources(document)
        published = document.header.published_at
        self.known = published.date() if published else None

    def owed(self, at: Position, reason: str) -> Silence:
        label = self.document.parts[at[0]].label
        digest = sha256(self.document.parts[at[0]].nodes[at[1]].text.encode("utf-8")).hexdigest()
        refid, member = self.document.header.refid, self.document.member
        problem = f"{refid}#{label}:{at[1]}: {reason} ({member}; quote sha256 {digest})"
        return Silence(problem=problem, known_from=self.known)

    def _unread(self, part: int, nodes: list[Node], shape: Shape) -> list[int]:
        read = {node: acts for (p, node), acts in self.sources.items() if p == part}
        unknown = {node for p, node in self.unattributed if p == part}
        return _Part(nodes, read, unknown, shape).unread(self.act)

    def debts(self) -> tuple[list[Silence], list[Silence]]:
        """(#1097's debts, the sources of operations of a law amending the act, #1106).

        A source #1110's opener makes unread keeps its #1106 problem beside the new one; the
        same problem is stated once."""
        found: list[Silence] = []
        chained: list[Silence] = []
        for part, section in enumerate(self.document.parts):
            nodes = list(section.nodes)
            found.extend(self._global(part, nodes))
            for index in self._unread(part, nodes, _SHAPED):
                amends = _AMENDS_AMENDMENT.search(nodes[index].text)
                found.append(self.owed((part, index), AMENDMENT if amends else UNREAD))
            chained += self.chained(part, nodes, set(self._unread(part, nodes, _SHAPED_1100)))
        return found, [debt for debt in chained if debt not in found]

    def chained(self, part: int, nodes: list[Node], skip: set[int]) -> list[Silence]:
        """The debts of the sources in ``part`` (but ``skip``) of a law amending the act."""
        owed = []
        for index in sorted(self._chained(part, nodes) - skip):
            acts = self.sources[(part, index)]
            worded = any(_amends_amendment_of(t, acts) for t in _readings(nodes, index))
            owed.append(self.owed((part, index), AMENDMENT if worded else CHAINED))
        return owed

    def quiet(self) -> bool:
        """It owes nothing by #1100's openers: #1110's opener owes beside SILENT, not instead."""
        for part, section in enumerate(self.document.parts):
            nodes = list(section.nodes)
            if self._global(part, nodes) or self._unread(part, nodes, _SHAPED_1100):
                return False
        return True

    def _chained(self, part: int, nodes: list[Node]) -> set[int]:
        """The sources in ``part`` owed as amending an amendment of the act."""
        return {
            node
            for (p, node), acts in self.sources.items()
            if p == part and any(self.chain.owes(t, acts) for t in _readings(nodes, node))
        }

    def _global(self, part: int, nodes: list[Node]) -> list[Silence]:
        parts, act = self.document.parts, self.act
        return [
            self.owed((part, i), GLOBAL_REPLACEMENT)
            for i, node in enumerate(nodes)
            if is_global(node.text) and global_names(parts, (part, i), act)
        ]

    def silent(self) -> Silence:
        problem = f"{self.document.header.refid}: {SILENT} ({self.document.member})"
        return Silence(problem=problem, known_from=self.known)


def _sources(document: Document) -> tuple[dict[Position, set[str]], frozenset[Position]]:
    """Per source node, the acts its operations name; and the nodes of operations naming none."""
    named: dict[Position, set[str]] = {}
    unknown: set[Position] = set()
    for op in interpret(document).operations:
        at = position(op.id)
        if at is not None and op.act is not None:
            named.setdefault(at, set()).add(op.act)
        elif at is not None:
            unknown.add(at)
    return named, frozenset(unknown)


def amending_laws(act: str, amenders: tuple[Document, ...], read: list[Event]) -> frozenset[str]:
    """The laws that themselves amend ``act``: a header listing it, or an operation read for it."""
    listed = {d.header.refid for d in amenders if act in d.header.changes_to_documents}
    return frozenset(listed | {e.law for e in read if e.operation.act == act})


def chain(act: str, title: str, amenders: tuple[Document, ...], read: list[Event]) -> Chain:
    """The laws amending ``act`` (titled ``title``), and the pure amending acts naming it."""
    short, amending = short_title(title), amending_laws(act, amenders, read)
    partial = Chain(act=act, short=short, amending=amending, pure=frozenset())
    pure = {
        d.header.refid
        for d in amenders
        if d.header.refid in amending
        and _PURE.search(d.header.title)
        and partial.names_act(d.header.title)
    }
    return partial.model_copy(update={"pure": frozenset(pure)})


def silences(amenders: tuple[Document, ...], read: list[Event], ties: Chain) -> list[Silence]:
    """Every act-level problem owed by members that list ``ties.act`` for what is not read for it.

    ``read`` is every event the engine took from the amenders: those aimed at the act and
    those naming no act.
    """
    speaking = {event.member for event in read}
    found: list[Silence] = []
    for document in amenders:
        member = _Member(document, ties.act, ties)
        debts, chained = member.debts()
        if document.member not in speaking and member.quiet():
            debts = [member.silent(), *debts]
        found.extend([*debts, *chained])
    return found


def chained_silences(members: tuple[Document, ...], ties: Chain) -> list[Silence]:
    """#1109: what members listing only a law that lists ``ties.act`` owe it."""
    found: list[Silence] = []
    for document in members:
        member = _Member(document, ties.act, ties)
        for part, section in enumerate(document.parts):
            found += member.chained(part, list(section.nodes), set())
    return found


def blanket(state: ReplayState, owed: list[Silence]) -> ReplayState:
    """The state with every problem known by its date added to its act-level problems."""
    extra = tuple(s.problem for s in owed if s.known_from is None or s.known_from <= state.at)
    if not extra:
        return state
    return state.model_copy(update={"act_level_problems": (*state.act_level_problems, *extra)})
