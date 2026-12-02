"""Experiment, OFF by default: an amendment of an amendment read one level deep (#1106, option B).

Owner GO 2026-12-02 for a bounded experiment; the semantics are proposed (ADR-0031 draft), not
accepted. Nothing here runs unless ``LOVSPOR_LEGALTIME_AMENDED_AMENDMENTS=1``; with it unset the
replay and its report are those of #1107.

Law M changes the wording of an instruction that law L (itself an amender of act A) states for
A: ``lov 2024-06-21-47`` V "I lov 29. april 2022 nr. 26 om endringer i grenseloven,
utlendingsloven og politiregisterloven (…) skal utlendingsloven ny § 9 a i del I lyde:". L's
instruction is then replayed with M's wording, at L's own proven date, only when every guard
holds; each guard is read from the sources, never from the relation between the acts:

1. The address (up to ``lyde:``; the governing intro when the node cites no act) cites L by date
   and number, cites no act but L and A, names exactly one part of L (``del I``) and, after its
   last ``skal``, names A and exactly one section, with no unit below it (ledd, punktum,
   bokstav, nr.). M's operation carries a whole provision of that section.
2. Exactly one operation of L read for A touches that section, it is in the named part, and it
   inserts or replaces the whole section. One M source per L operation.
3. M's operation and L's are both ``dated``; M's is not retroactive and takes effect strictly
   before L's. An equal, unordered, pending or unresolved date refuses.
4. One level only: no member read for A amends M or lists M as amended, and the source node
   states nothing but this operation.

A refused candidate changes nothing: #1107's act-level problem stays. An accepted one drops
only that node's #1106 debt, and the rewritten event cites both members' proofs.
"""

import os
import re
from collections import Counter
from hashlib import sha256

from lovspor.legaltime.commencement import Event, Timing
from lovspor.legaltime.document import Document, Frozen
from lovspor.legaltime.instructions import Operation, interpret
from lovspor.legaltime.silence import (
    AMENDMENT,
    CHAINED,
    Chain,
    Silence,
    _address,
    _hidden_after_payload,
    _readings,
    position,
)
from lovspor.legaltime.silence_listing import mentions, names
from lovspor.legaltime.text import section_key

EXPERIMENT = "LOVSPOR_LEGALTIME_AMENDED_AMENDMENTS"
VERSION_SUFFIX = "+amended-amendments-1"
_PART = re.compile(r"\bdel\s+([IVXLC]+)\b")
_SKAL = re.compile(r"\bskal\b")
_UNIT = re.compile(r"\b(?:ledd|punktum|bokstav|nr\.?|overskrift\w*)(?=\W|$)", re.I)
_WHOLE = frozenset({"insert_section", "replace_section"})


def enabled() -> bool:
    """The experiment runs only when the operator sets the variable to exactly ``1``."""
    return os.environ.get(EXPERIMENT) == "1"


class Rewrite(Frozen):
    source: str  # M's operation
    target: str  # L's operation, replayed with M's wording
    member: str
    quote_sha256: str


class Refusal(Frozen):
    source: str
    reason: str


class Outcome(Frozen):
    events: tuple[Event, ...]
    rewrites: tuple[Rewrite, ...]
    refusals: tuple[Refusal, ...]

    def record(self) -> dict[str, list[dict[str, str]]]:
        return {
            "applied": [r.model_dump() for r in self.rewrites],
            "refused": [r.model_dump() for r in self.refusals],
        }


class _Read(Frozen):
    """What M's source node says: the address read, the part of L it names, its section."""

    address: str
    part: str
    key: str


def _source_text(document: Document, op: Operation) -> tuple[list[str], int] | None:
    """The node's readings (own text, or intro + text) and how many operations it yields."""
    at = position(op.id)
    if at is None:
        return None
    nodes = list(document.parts[at[0]].nodes)
    count = sum(1 for o in interpret(document).operations if position(o.id) == at)
    if _hidden_after_payload(nodes[at[1]].text):
        return None
    return _readings(nodes, at[1]), count


def _segment(address: str) -> str:
    """The address after its last ``skal``: where the changed instruction's unit is named."""
    found = list(_SKAL.finditer(address))
    return address[found[-1].end() :] if found else ""


def _read_address(text: str, law: str, chain: Chain) -> _Read | str:
    address = _address(text)
    cited = mentions(address)
    if not names(cited, law) or not all(names({c}, law) or names({c}, chain.act) for c in cited):
        return "address does not cite the amended law alone by date and number"
    parts = set(_PART.findall(address))
    if len(parts) != 1:
        return "address names no single part of the amended law"
    segment = _segment(address)
    if not chain.names_act(segment) or segment.count("§") != 1 or "§§" in segment:
        return "address does not name the act and exactly one section"
    if _UNIT.search(segment):
        return "address changes a unit below the section"
    key = section_key(segment[segment.index("§") :])
    return _Read(address=address, part=parts.pop(), key=key) if key else "section not read"


def _addressed(event: Event, document: Document, chain: Chain) -> _Read | str:
    """Guard 1 on M's source node."""
    source = _source_text(document, event.operation)
    if source is None:
        return "source node states more than this instruction"
    readings, count = source
    if count != 1:
        return "source node states more than this instruction"
    law = event.operation.act or ""
    read = _read_address(readings[-1], law, chain)
    provision = event.operation.new_provision
    if isinstance(read, _Read) and (provision is None or provision.key != read.key):
        return "no whole-provision wording for the named section"
    return read


def _touches(op: Operation, key: str) -> bool:
    provision = op.new_provision
    return op.address.section == key or (provision is not None and provision.key == key)


def _target(read: _Read, law: str, events: tuple[Event, ...]) -> Event | str:
    """Guard 2: the one operation of L for A on that section, in that part, whole."""
    found = [e for e in events if e.law == law and _touches(e.operation, read.key)]
    if len(found) != 1:
        return "not exactly one instruction of the amended law for that section"
    target = found[0]
    if target.operation.part != read.part or target.operation.kind not in _WHOLE:
        return "the instruction found is not a whole-section instruction in the named part"
    return target


def _ordered(changing: Timing, changed: Timing) -> str | None:
    """Guard 3: both proven, M not retroactive, M strictly before L."""
    if changing.status != "dated" or changing.effective is None:
        return "the amending instruction's commencement is not proven"
    if changed.status != "dated" or changed.effective is None:
        return "the amended instruction's commencement is not proven"
    if changing.retroactive:
        return "the amending instruction is retroactive"
    if not changing.effective < changed.effective:
        return "the amending instruction does not take effect strictly before the amended one"
    return None


def _amended_laws(amenders: tuple[Document, ...]) -> frozenset[str]:
    """Every law a member read for the act amends or lists as amended (guard 4)."""
    found = {c for d in amenders for c in d.header.changes_to_documents}
    found |= {op.act for d in amenders for op in interpret(d).operations if op.act}
    return frozenset(found)


def _timing(target: Timing, change: Timing) -> Timing:
    """L's own date, both members' proofs, and the later of the two knowledge days."""
    known = [d for d in (target.known_from, change.known_from) if d is not None]
    later = max(known) if known else None
    late = later is not None and target.effective is not None and target.effective < later
    proofs = (*target.proofs, *change.proofs)
    return target.model_copy(update={"proofs": proofs, "known_from": later, "retroactive": late})


def _rewritten(target: Event, change: Event) -> Event:
    """L's event replayed with M's wording of the section."""
    old, new = target.operation.new_provision, change.operation.new_provision
    if old is None or new is None:
        raise ValueError(f"{target.operation.id}: no whole provision to reword")
    wording = old.model_copy(update={"label": new.label, "heading": new.heading, "ledd": new.ledd})
    operation = target.operation.model_copy(update={"new_provision": wording, "ledd": new.ledd})
    timing = _timing(target.timing, change.timing)
    return target.model_copy(update={"operation": operation, "timing": timing})


class _Context:
    """What every candidate is judged against: the act's chain, its events, the members."""

    def __init__(self, chain: Chain, events: list[Event], amenders: tuple[Document, ...]) -> None:
        self.chain, self.events = chain, tuple(events)
        self.documents = {d.member: d for d in amenders}
        self.amended = _amended_laws(amenders)

    def node(self, change: Event) -> tuple[str, str]:
        """(``refid#label:node``, sha256 of the node's text) of M's source."""
        at = position(change.operation.id)
        if at is None:
            raise ValueError(f"{change.operation.id}: no source position")
        part = self.documents[change.member].parts[at[0]]
        digest = sha256(part.nodes[at[1]].text.encode("utf-8")).hexdigest()
        return f"{change.law}#{part.label}:{at[1]}", digest

    def owed(self, change: Event) -> bool:
        """#1107 owes this source to the act: only those are candidates."""
        at = position(change.operation.id)
        if at is None:
            return False
        nodes = list(self.documents[change.member].parts[at[0]].nodes)
        acts = {change.operation.act or ""}
        return any(self.chain.owes(t, acts) for t in _readings(nodes, at[1]))

    def judge(self, change: Event) -> Event | str:
        """L's event M rewords, or why M is refused."""
        if change.law in self.amended:
            return "the amending law is itself amended (deeper than one level)"
        read = _addressed(change, self.documents[change.member], self.chain)
        if isinstance(read, str):
            return read
        target = _target(read, change.operation.act or "", self.events)
        if isinstance(target, str):
            return target
        return _ordered(change.timing, target.timing) or target


def _verdicts(context: _Context, chained: list[Event]) -> list[tuple[Event, Event | str]]:
    """Each owed candidate with its verdict; two candidates on one target refuse both."""
    judged = [(c, context.judge(c)) for c in chained if context.owed(c)]
    hits = Counter(v.operation.id for _, v in judged if isinstance(v, Event))
    several = "several instructions amend the same instruction"
    return [
        (c, several if isinstance(v, Event) and hits[v.operation.id] > 1 else v) for c, v in judged
    ]


def rewrite(
    chain: Chain, events: list[Event], chained: list[Event], amenders: tuple[Document, ...]
) -> Outcome:
    """The act's events with every accepted rewording applied, and every candidate's verdict.

    ``chained``: the operations that members read for the act attribute to a law amending it.
    """
    context = _Context(chain, events, amenders)
    accepted: dict[str, Event] = {}
    rewrites, refusals = [], []
    for change, verdict in _verdicts(context, chained):
        node, digest = context.node(change)
        if isinstance(verdict, str):
            refusals.append(Refusal(source=node, reason=verdict))
            continue
        accepted[verdict.operation.id] = change
        target = verdict.operation.id
        rewrites.append(
            Rewrite(source=node, target=target, member=change.member, quote_sha256=digest)
        )
    replaced = [
        _rewritten(e, accepted[e.operation.id]) if e.operation.id in accepted else e for e in events
    ]
    return Outcome(events=tuple(replaced), rewrites=tuple(rewrites), refusals=tuple(refusals))


def release(owed: list[Silence], outcome: Outcome) -> list[Silence]:
    """#1107's debts without the #1106 debt of each source whose rewording was accepted."""
    done = {f"{r.source}: {reason} (" for r in outcome.rewrites for reason in (AMENDMENT, CHAINED)}
    return [s for s in owed if not any(s.problem.startswith(prefix) for prefix in done)]
