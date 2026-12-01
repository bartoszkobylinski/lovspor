"""ADR-0020 D7 for what a member that lists the act states and the engine does not read (#1097).

An amending member is read because its header lists the act as amended
(``changesToDocuments``). Whatever in it may reach the act and yields no operation is owed
to the act as an act-level problem, never dropped. Which node an operation came from is read
from its id (``<part>:<label>:<node>``). An operation of unknown act keeps its own D7 problem
(#859) and is not reported twice, but it never reads an intro: an intro whose block yields only
such operations is still owed, with its own reason.

- A global word replacement across a list of acts (``silence_listing``) whose list may name
  the act. When ``global_terms`` reads it as an operation for the act (owner ruling
  2026-12-01), the problem is cleared in a state where that operation applied, or is still in
  the future and its timing is known by the state's date (review 1 of #1105: a future date
  stated only later proves nothing yet); in every other state (refused, withheld, pending,
  unresolved) it stays.
- Every instruction-shaped node of the member that is no operation's source and not provably
  payload, whatever act it names: the engine does not know it is not this act's. A source
  that names the act but whose operations went to other acts is owed too. Provably
  payload means inside the payload range the reader gives an instruction ending ``lyde:``
  (``instructions._next_instruction``). An intro (``… gjøres følgende endringer:``) is read when
  an operation comes from a node after it before the next intro, one for the act when the
  intro names it.
- An instruction stated after an inline ``lyde:`` payload in a node that is a source.
- A member that yields no operation for the act and none for no act, and owes nothing above.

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
from lovspor.legaltime.global_terms import global_operations
from lovspor.legaltime.instructions import _SUBSTITUTE, _next_instruction, interpret
from lovspor.legaltime.replay import ReplayState
from lovspor.legaltime.silence_listing import global_names, is_global, mentions, names
from lovspor.legaltime.text import split_sentences

GLOBAL_REPLACEMENT = "global word replacement across a list of acts is not supported"
UNREAD = "an instruction in a member listing the act yields no operation"
AMENDMENT = "an instruction amending an amendment of the act is not read"
SILENT = "lists the act as amended but states no operation the engine reads for it"

_HEADER_LIST = re.compile(r"^Endring\w*\s+i\s+(?:følgende|følgjande)\b", re.I)
_SHAPED = re.compile(
    r"^(?:\d{1,3}\s?[a-z]?[.)]\s*)?(?:I\s+(?:lov|§|kapit|del|følgende|følgjande)|§§?\s*\d"
    r"|[Ll]ov\s+\d|Ny(?:tt|e)?\s|Nåværende|Noverande|Tidligere|Tidlegare|Overskrift)",
)  # how an instruction sentence opens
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
_OPENS_PAYLOAD = re.compile(r"\blyde(?:\s+slik)?:\s*$")
_OPENS_PAYLOAD_IN = re.compile(r"\blyde(?:\s+slik)?:")
_INLINE = re.compile(r"\blyde(?:\s+slik)?:(?P<tail>.+)$", re.S)
_POSITION = re.compile(r"^(\d+):.*:(\d+)(?=[.\-]|$)")

Position = tuple[int, int]  # (part index, node index) in the member


class Silence(Frozen):
    """One act-level problem a member owes the act, and the day it was first known."""

    problem: str
    known_from: date | None
    cleared_by: str | None = None  # the operation whose application settles the problem
    cleared_from: date | None = None  # when that operation's timing was first known


def position(op_id: str) -> Position | None:
    """The (part, node) an operation id names: ``<refid>#<part>:<label>:<node>.<offset>``."""
    match = _POSITION.match(op_id.split("#", 1)[-1])
    return (int(match.group(1)), int(match.group(2))) if match else None


def _instruction(sentence: str) -> bool:
    return bool(_SHAPED.match(sentence)) and _VERB.search(sentence) is not None


def _shaped(node: Node) -> bool:
    """A node whose own text states an instruction (a header list of acts never does)."""
    text = node.text
    if is_global(text) or _HEADER_LIST.match(text):
        return False
    return any(_instruction(s) for s in split_sentences(text))


def _intro(text: str) -> bool:
    return is_intro(text) or bool(_INTRO.search(text)) or _SUBSTITUTE.match(text) is not None


def _hidden_after_payload(text: str) -> bool:
    """An instruction stated after an inline ``lyde:`` payload, inside the payload's node."""
    match = _INLINE.search(text)
    if match is None:
        return False
    return any(_instruction(s) for s in split_sentences(match.group("tail")))


def _addresses(text: str, act: str) -> bool:
    """A sentence of ``text`` instructs and names ``act``, outside quotes and before ``lyde:``."""
    for sentence in split_sentences(text):
        payload = _OPENS_PAYLOAD_IN.search(sentence)
        stated = sentence[: payload.end()] if payload else sentence
        if _instruction(stated) and names(mentions(stated), act):
            return True
    return False


Sources = dict[int, set[str]]  # node index → the acts of the operations that came from it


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
        misread = act not in self.sources[index] and _addresses(text, act)
        return misread or _hidden_after_payload(text)

    def unread(self, act: str) -> list[int]:
        """Every instruction-shaped node no operation came from, read nowhere else either."""
        found = []
        for index, node in enumerate(self.nodes):
            if index in self.sources:
                found += [index] if self._source_unread(index, act) else []
            elif index not in self.payload | self.unattributed and _shaped(node):
                named = act if _addresses(node.text, act) else None
                found += [] if _intro(node.text) and self._intro_read(index, named) else [index]
        return found


class _Member:
    """One member's debts to the act."""

    def __init__(self, document: Document, act: str) -> None:
        self.document, self.act = document, act
        self.sources, self.unattributed = _sources(document)
        published = document.header.published_at
        self.known = published.date() if published else None

    def owed(self, at: Position, reason: str) -> Silence:
        label = self.document.parts[at[0]].label
        digest = sha256(self.document.parts[at[0]].nodes[at[1]].text.encode("utf-8")).hexdigest()
        refid, member = self.document.header.refid, self.document.member
        problem = f"{refid}#{label}:{at[1]}: {reason} ({member}; quote sha256 {digest})"
        return Silence(problem=problem, known_from=self.known)

    def debts(self) -> list[Silence]:
        found: list[Silence] = []
        for part, section in enumerate(self.document.parts):
            nodes = list(section.nodes)
            found.extend(self._global(part, nodes))
            read = {node: acts for (p, node), acts in self.sources.items() if p == part}
            unknown = {node for p, node in self.unattributed if p == part}
            for index in _Part(nodes, read, unknown).unread(self.act):
                amends = _AMENDS_AMENDMENT.search(nodes[index].text)
                found.append(self.owed((part, index), AMENDMENT if amends else UNREAD))
        return found

    def _global(self, part: int, nodes: list[Node]) -> list[Silence]:
        parts, act = self.document.parts, self.act
        read = {position(op.id): op.id for op in global_operations(self.document, act)}
        return [
            self.owed((part, i), GLOBAL_REPLACEMENT).model_copy(
                update={"cleared_by": read.get((part, i))}
            )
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


def silences(act: str, amenders: tuple[Document, ...], read: list[Event]) -> list[Silence]:
    """Every act-level problem owed by members that list ``act`` for what is not read for it.

    ``read`` is every event the engine took from the amenders: those aimed at ``act`` and
    those naming no act.
    """
    speaking = {event.member for event in read}
    timings = {event.operation.id: event.timing.known_from for event in read}
    found: list[Silence] = []
    for document in amenders:
        member = _Member(document, act)
        debts = member.debts()
        if not debts and document.member not in speaking:
            debts = [member.silent()]
        found.extend(_timed(debt, timings) for debt in debts)
    return found


def _timed(debt: Silence, timings: dict[str, date | None]) -> Silence:
    """The debt with its clearing operation's known-from day; uncleared if no event is read."""
    if debt.cleared_by is None:
        return debt
    if debt.cleared_by not in timings:
        return debt.model_copy(update={"cleared_by": None})
    return debt.model_copy(update={"cleared_from": timings[debt.cleared_by]})


def _settled(debt: Silence, state: ReplayState) -> bool:
    """Its operation applied at D, or is future at D with a timing known by D."""
    if debt.cleared_by is None:
        return False
    if debt.cleared_by in state.applied:
        return True
    known = debt.cleared_from is None or debt.cleared_from <= state.at
    return known and debt.cleared_by in state.future


def blanket(state: ReplayState, owed: list[Silence]) -> ReplayState:
    """The state with every problem known by its date added to its act-level problems."""
    extra = tuple(
        s.problem
        for s in owed
        if (s.known_from is None or s.known_from <= state.at) and not _settled(s, state)
    )
    if not extra:
        return state
    return state.model_copy(update={"act_level_problems": (*state.act_level_problems, *extra)})
