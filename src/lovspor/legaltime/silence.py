"""ADR-0020 D7 for what a member that lists the act states and the engine does not read (#1097).

An amending member is read because its header lists the act as amended
(``changesToDocuments``). Whatever in it may reach the act and yields no operation is owed
to the act as an act-level problem, never dropped:

- a global word replacement across a list of acts (``silence_listing``) whose list may name
  the act. It is not applied: that is new semantics awaiting an owner ruling;
- a block of the member that opens at an instruction sentence naming the act (outside quoted
  terms and before an inline ``lyde:`` payload) and runs through the uncited nodes after it:
  owed when nothing in it is read for the act (or for no act), and for every instruction-shaped
  paragraph in it from which nothing at all is read. Which node an operation came from is read
  from its id (``<part>:<label>:<node>``);
- a member that yields no operation for the act and none for no act, and owes nothing above.

Each names its member, refid and (per node) the digest of the text read, never a target or a
date. From the member's publication on (from the start when that is unknown) no section of
the act is proven.
"""

import re
from datetime import date
from hashlib import sha256

from lovspor.legaltime.commencement import Event
from lovspor.legaltime.document import Document, Frozen, Node
from lovspor.legaltime.instructions import interpret
from lovspor.legaltime.replay import ReplayState
from lovspor.legaltime.silence_listing import global_names, is_global, mentions, names
from lovspor.legaltime.text import split_sentences

GLOBAL_REPLACEMENT = "global word replacement across a list of acts is not supported"
UNREAD = "an instruction naming the act yields no operation for it"
SILENT = "lists the act as amended but states no operation the engine reads for it"

_HEADER_LIST = re.compile(r"^Endring\w*\s+i\s+(?:følgende|følgjande)\b", re.I)
_SHAPED = re.compile(
    r"^(?:\d{1,3}\s?[a-z]?[.)]\s*)?(?:I\s+(?:lov|§|kapit|del|følgende|følgjande)|§§?\s*\d"
    r"|[Ll]ov\s+\d|Ny(?:tt|e)?\s|Nåværende|Noverande|Tidligere|Tidlegare|Overskrift)",
)  # how an instruction sentence opens
_VERB = re.compile(
    r"\b(?:lyde|oppheves|opphevast|oppheva|endres|endrast|endra|erstattes|erstattast|byttes"
    r"|byttast|strykes|utgår|sletta|gjøres|gjerast|gjer|blir)\b",
    re.I,
)
_POSITION = re.compile(r"^(\d+):.*:(\d+)(?=[.\-]|$)")
_PAYLOAD = re.compile(r"\blyde(?:\s+slik)?:")

Position = tuple[int, int]  # (part index, node index) in the member


class Silence(Frozen):
    """One act-level problem a member owes the act, and the day it was first known."""

    problem: str
    known_from: date | None


def position(op_id: str) -> Position | None:
    """The (part, node) an operation id names: ``<refid>#<part>:<label>:<node>.<offset>``."""
    match = _POSITION.match(op_id.split("#", 1)[-1])
    return (int(match.group(1)), int(match.group(2))) if match else None


def _instruction(sentence: str) -> bool:
    return bool(_SHAPED.match(sentence)) and _VERB.search(sentence) is not None


def _addresses(text: str, act: str) -> bool:
    """A sentence of ``text`` instructs and names ``act`` before any inline payload."""
    for sentence in split_sentences(text):
        payload = _PAYLOAD.search(sentence)
        stated = sentence[: payload.end()] if payload else sentence
        if _instruction(stated) and names(mentions(stated), act):
            return True
    return False


def _blocks(nodes: list[Node], act: str) -> list[list[int]]:
    """Runs of node indices opening at an instruction naming ``act``, through uncited nodes."""
    blocks: list[list[int]] = []
    for index, node in enumerate(nodes):
        text, plain = node.text, not is_global(node.text)
        if plain and not _HEADER_LIST.match(text) and _addresses(text, act):
            blocks.append([index])
        elif blocks and blocks[-1][-1] == index - 1 and plain and not mentions(text):
            blocks[-1].append(index)
    return blocks


class _Read(Frozen):
    """Where a member's operations came from: those aimed at the act (or none), and all."""

    act: frozenset[Position]
    any: frozenset[Position]


def _unread(block: list[int], nodes: list[Node], part: int, read: _Read) -> list[int]:
    """The head when nothing in the block is read for the act; every unread instruction after it.

    A ledd after a read instruction may be that instruction's consumed payload, so only a
    paragraph, or a ledd before anything in the block is read, is held to its own operation.
    """
    first = min((i for i in block if (part, i) in read.any), default=len(nodes))
    rest = [
        i for i in block[1:]
        if (part, i) not in read.any and _instruction(nodes[i].text)
        and (nodes[i].kind == "paragraph" or i < first)
    ]  # fmt: skip
    return rest if any((part, i) in read.act for i in block) else [block[0], *rest]


class _Member:
    """One member's debts to the act."""

    def __init__(self, document: Document, act: str, read: _Read) -> None:
        self.document, self.act, self.read = document, act, read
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
            for block in _blocks(nodes, self.act):
                unread = _unread(block, nodes, part, self.read)
                found.extend(self.owed((part, i), UNREAD) for i in unread)
        return found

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


def _positions(op_ids: list[str]) -> frozenset[Position]:
    return frozenset(at for op_id in op_ids if (at := position(op_id)) is not None)


def _read_of(document: Document, events: list[Event]) -> _Read:
    aimed = [e.operation.id for e in events if e.member == document.member]
    every = [op.id for op in interpret(document).operations]
    return _Read(act=_positions(aimed), any=_positions(every))


def silences(act: str, amenders: tuple[Document, ...], read: list[Event]) -> list[Silence]:
    """Every act-level problem owed by members that list ``act`` for what is not read for it.

    ``read`` is every event the engine took from the amenders: those aimed at ``act`` and
    those naming no act.
    """
    speaking = {event.member for event in read}
    found: list[Silence] = []
    for document in amenders:
        member = _Member(document, act, _read_of(document, read))
        debts = member.debts()
        if not debts and document.member not in speaking:
            debts = [member.silent()]
        found.extend(debts)
    return found


def blanket(state: ReplayState, owed: list[Silence]) -> ReplayState:
    """The state with every problem known by its date added to its act-level problems."""
    extra = tuple(s.problem for s in owed if s.known_from is None or s.known_from <= state.at)
    if not extra:
        return state
    return state.model_copy(update={"act_level_problems": (*state.act_level_problems, *extra)})
