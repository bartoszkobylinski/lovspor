"""ADR-0020 D7 for a member that lists the act and states nothing the engine reads for it (#1097).

An amending member is read because its header lists the act as amended
(``changesToDocuments``). Two shapes reach the act and leave no operation for it:

- a global word replacement across a list of acts, ``I følgende lover skal «X» erstattes med
  «Y» …: <acts>``, whose list cites the act. The engine does not apply a replacement that names
  no location; doing so is new semantics awaiting an owner ruling, so the instruction is reported
  instead, with its member, its refid and the digest of the sentence read;
- any other member that yields no operation for the act and none without an act.

Neither names a target or a date. From the member's publication on (from the start when that
is unknown) the act carries an act-level problem, so no section of it is proven.
"""

import re
from collections.abc import Iterator
from datetime import date
from hashlib import sha256

from lovspor.legaltime.attribution import citations
from lovspor.legaltime.commencement import Event
from lovspor.legaltime.document import Document, Frozen, Node
from lovspor.legaltime.instructions import _SUBSTITUTE
from lovspor.legaltime.replay import ReplayState

GLOBAL_REPLACEMENT = "global word replacement across a list of acts is not supported"
SILENT = "lists the act as amended but states no operation the engine reads for it"

_GLOBAL = re.compile(
    r"^I\s+(?:følgende|følgjande)\s+(?:lover|lovar|lovene|lovane)\s+(?:skal|vert|blir)\s+"
    r"(?:(?:ordet|ordene|orda|uttrykket|uttrykka)\s+)?«[^»]+»\s+"
    r"(?:erstattes|erstattast|endres|endrast|endra|byttes\s+ut|byttast\s+ut|bytast\s+ut)"
    r"\s+(?:med|til)\s+«",
    re.I,
)  # the replaced term and its replacement, with no section named for either
_QUOTED = re.compile(r"«[^»]*»")


class Silence(Frozen):
    """One act-level problem a member owes the act, and the day it was first known."""

    problem: str
    known_from: date | None


def _cites(nodes: list[Node], act: str) -> bool:
    """The list that follows the instruction names ``act`` (a date-only act by its date).

    A citation inside a quoted term (``«lov 4. juli 2003 nr. 84 om …»``) is a word replaced,
    not a listed act.
    """
    cited = {c for node in nodes for c in citations(_QUOTED.sub("", node.text))}
    return act in cited or any(c.rsplit("-", 1)[0] == act for c in cited)


def global_replacements(document: Document, act: str) -> Iterator[tuple[str, Node]]:
    """(part label, node) for every global replacement the member states over a list citing act.

    A replacement the substitution grammar reads (``… endres til «Y»:`` with sections per act)
    is left to that grammar.
    """
    for part in document.parts:
        nodes = list(part.nodes)
        for index, node in enumerate(nodes):
            shaped = _GLOBAL.match(node.text) and not _SUBSTITUTE.match(node.text)
            if shaped and _cites(nodes[index:], act):
                yield part.label, node


def _known_from(document: Document) -> date | None:
    published = document.header.published_at
    return published.date() if published else None


def _global(document: Document, act: str) -> list[Silence]:
    refid, member, known = document.header.refid, document.member, _known_from(document)
    return [
        Silence(
            problem=f"{refid}#{label}: {GLOBAL_REPLACEMENT} ({member}; quote sha256 "
            f"{sha256(node.text.encode('utf-8')).hexdigest()})",
            known_from=known,
        )
        for label, node in global_replacements(document, act)
    ]


def silences(act: str, amenders: tuple[Document, ...], read: list[Event]) -> list[Silence]:
    """Every act-level problem owed by a member that lists ``act`` but is not read for it.

    ``read`` is every event the engine took from the amenders: those aimed at ``act`` and
    those naming no act (which carry their own D7 problems).
    """
    speaking = {event.member for event in read}
    found: list[Silence] = []
    for document in amenders:
        replaced = _global(document, act)
        if not replaced and document.member not in speaking:
            problem = f"{document.header.refid}: {SILENT} ({document.member})"
            replaced = [Silence(problem=problem, known_from=_known_from(document))]
        found.extend(replaced)
    return found


def blanket(state: ReplayState, owed: list[Silence]) -> ReplayState:
    """The state with every problem known by its date added to its act-level problems."""
    extra = tuple(s.problem for s in owed if s.known_from is None or s.known_from <= state.at)
    if not extra:
        return state
    return state.model_copy(update={"act_level_problems": (*state.act_level_problems, *extra)})
