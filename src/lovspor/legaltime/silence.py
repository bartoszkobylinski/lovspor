"""ADR-0020 D7 for what a member that lists the act states and the engine does not read (#1097).

An amending member is read because its header lists the act as amended
(``changesToDocuments``). Whatever in it may reach the act and yields no operation is owed
to the act as an act-level problem, never dropped. Which node an operation came from is read
from its id (``<part>:<label>:<node>``). An operation of unknown act keeps its own D7 problem
(#859) and is not reported twice, but it never reads an intro: an intro whose block yields only
such operations is still owed.

- Every instruction-shaped node of the member that is no operation's source and not provably
  payload, whatever act it names: the engine does not know it is not this act's. A source
  that names the act but whose operations went to other acts is owed too. Provably
  payload means inside the payload range the reader gives an instruction ending ``lyde:``
  (``instructions._next_instruction``). An intro (``… gjøres følgende endringer:``) is read when
  an operation comes from a node after it before the next intro, one for the act when the
  intro names it.
- An instruction stated after an inline ``lyde:`` payload in a node that is a source.
- A source of an operation of a law that itself amends the act, when it may change that law's
  amendment of the act (``silence_chain``, #1106). It is read alone and, when it cites no act, also
  governed by the nearest intro before it in its part. What the intermediate law applies is kept.
- A member that yields no operation for the act and none for no act, and owes nothing above
  but #1106's.

A term substitution across a list of acts is #1196's (``actwide``): it always yields operations,
so it is a source here. Each problem names its member, refid and (per node) the digest of the
text read, never a target or a date. At every date no section of the act is proven: the
member's publication is kept as ``known_from``, provenance only (#1403, Clarification 1).
"""

import re
from datetime import date
from hashlib import sha256

from lovspor.legaltime.attribution import is_intro
from lovspor.legaltime.commencement import Event
from lovspor.legaltime.document import Document, Frozen, Node
from lovspor.legaltime.instructions import _SUBSTITUTE, _next_instruction, interpret
from lovspor.legaltime.replay import ReplayState
from lovspor.legaltime.silence_chain import Chain, address, amends_amendment_of, chain
from lovspor.legaltime.silence_names import (
    AMENDS_AMENDMENT,
    addresses,
    instruction,
    mentions,
    shaped,
)

UNREAD = "an instruction in a member listing the act yields no operation"
AMENDMENT = "an instruction amending an amendment of the act is not read"
CHAINED = "an instruction amending a law that amends the act is not read"
SILENT = "lists the act as amended but states no operation the engine reads for it"

_INTRO = re.compile(
    r"(?:følgende|følgjande|desse)\s+endring\w*|\b(?:endres|endrast|endra)\s+slik\b[^:]*:\s*$",
    re.I,
)
_OPENS_PAYLOAD = re.compile(r"\blyde(?:\s+slik)?:\s*$")
_INLINE = re.compile(r"\blyde(?:\s+slik)?:(?P<tail>.+)$", re.S)
_POSITION = re.compile(r"^(\d+):.*:(\d+)(?=[.\-]|$)")

Position = tuple[int, int]  # (part index, node index) in the member
Sources = dict[int, set[str]]  # node index → the acts of the operations that came from it


class Silence(Frozen):
    """One act-level problem a member owes the act, and the day it was first known (provenance)."""

    problem: str
    known_from: date | None


def position(op_id: str) -> Position | None:
    """The (part, node) an operation id names: ``<refid>#<part>:<label>:<node>.<offset>``."""
    match = _POSITION.match(op_id.split("#", 1)[-1])
    return (int(match.group(1)), int(match.group(2))) if match else None


def _intro(text: str) -> bool:
    return is_intro(text) or bool(_INTRO.search(text)) or _SUBSTITUTE.match(text) is not None


def _hidden_after_payload(text: str) -> bool:
    """An instruction stated after an inline ``lyde:`` payload, inside the payload's node."""
    match = _INLINE.search(text)
    if match is None:
        return False
    return instruction(match.group("tail"))


class _Part:
    """One part: its nodes, the acts of the attributed operations per source, the unattributed."""

    def __init__(self, nodes: list[Node], sources: Sources, unattributed: set[int]) -> None:
        self.nodes, self.sources, self.unattributed = nodes, sources, unattributed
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
        misread = act not in self.sources[index] and index not in self.unattributed
        return (misread and addresses(text, act)) or _hidden_after_payload(text)

    def _loose_unread(self, index: int, act: str) -> bool:
        """A node no operation came from that instructs and is no read intro."""
        node = self.nodes[index]
        if index in self.payload | self.unattributed or not shaped(node.text):
            return False
        named = act if addresses(node.text, act) else None
        return not (_intro(node.text) and self._intro_read(index, named))

    def unread(self, act: str) -> list[int]:
        """Every instruction-shaped node no operation came from, read nowhere else either."""
        return [
            index
            for index in range(len(self.nodes))
            if (self._source_unread if index in self.sources else self._loose_unread)(index, act)
        ]


def _readings(nodes: list[Node], index: int) -> list[str]:
    """A source's text and, when it cites no act, that text governed by the intro before it."""
    text = nodes[index].text
    if mentions(address(text)):
        return [text]
    intros = (n.text for n in reversed(nodes[:index]) if _intro(n.text))
    governing = next(intros, None)
    return [text] if governing is None else [text, f"{governing} {text}"]


class _Member:
    """One member's debts to the act."""

    def __init__(self, document: Document, ties: Chain) -> None:
        self.document, self.act, self.ties = document, ties.act, ties
        self.sources, self.unattributed = _sources(document)
        published = document.header.published_at
        self.known = published.date() if published else None

    def owed(self, at: Position, reason: str) -> Silence:
        label = self.document.parts[at[0]].label
        digest = sha256(self.document.parts[at[0]].nodes[at[1]].text.encode("utf-8")).hexdigest()
        refid, member = self.document.header.refid, self.document.member
        problem = f"{refid}#{label}:{at[1]}: {reason} ({member}; quote sha256 {digest})"
        return Silence(problem=problem, known_from=self.known)

    def debts(self) -> tuple[list[Silence], list[Silence]]:
        """What the reader left unread (#1097), and what it read for an amending law (#1106)."""
        found: list[Silence] = []
        chained: list[Silence] = []
        for part, section in enumerate(self.document.parts):
            nodes = list(section.nodes)
            read = {node: acts for (p, node), acts in self.sources.items() if p == part}
            unknown = {node for p, node in self.unattributed if p == part}
            unread = _Part(nodes, read, unknown).unread(self.act)
            for index in unread:
                amends = AMENDS_AMENDMENT.search(nodes[index].text)
                found.append(self.owed((part, index), AMENDMENT if amends else UNREAD))
            chained.extend(
                self.owed((part, index), reason)
                for index, reason in self._chained(nodes, read)
                if index not in unread
            )
        return found, chained

    def _chained(self, nodes: list[Node], read: Sources) -> list[tuple[int, str]]:
        """The sources that may change an amending law's amendment of the act, with the reason."""
        owed: list[tuple[int, str]] = []
        for index, acts in sorted(read.items()):
            readings = _readings(nodes, index)
            if any(self.ties.owes(text, acts) for text in readings):
                worded = any(amends_amendment_of(text, acts) for text in readings)
                owed.append((index, AMENDMENT if worded else CHAINED))
        return owed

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


def silences(
    act: str, amenders: tuple[Document, ...], read: list[Event], title: str = ""
) -> list[Silence]:
    """Every act-level problem owed by members that list ``act`` for what is not read for it.

    ``read`` is every event the engine took from the amenders: those aimed at ``act`` and
    those naming no act. ``title`` is the act's own, whose short title a later law may use.
    """
    ties = chain(act, title, amenders, read)
    speaking = {event.member for event in read}
    found: list[Silence] = []
    for document in amenders:
        member = _Member(document, ties)
        debts, chained = member.debts()
        if not debts and document.member not in speaking:
            debts = [member.silent()]
        found.extend([*debts, *chained])
    return found


def blanket(state: ReplayState, owed: list[Silence]) -> ReplayState:
    """The state with every owed problem added to its act-level problems, at every date.

    #1403 (ADR-0020 Clarification 1): what the member states and the engine does not read may
    have any effect, retroactive included; its publication is provenance, never a bound.
    """
    extra = tuple(s.problem for s in owed)
    if not extra:
        return state
    return state.model_copy(update={"act_level_problems": (*state.act_level_problems, *extra)})
