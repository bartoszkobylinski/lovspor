"""The pilot end to end: evidence → events → states per date → report.

The report is the pilot's only product. It carries identities, dates,
verdicts, counts and the instruction addresses ("§ 89 skal lyde:"); the
sentences a date was read from are carried as digests. No provision text
leaves the archive, so a report can be committed as evidence.
"""

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from lovspor.legaltime import amended
from lovspor.legaltime.archive import Evidence, pins
from lovspor.legaltime.baseline import Commencement, baseline_commencement
from lovspor.legaltime.commencement import Decisions, resolve_timings
from lovspor.legaltime.document import Document
from lovspor.legaltime.hosts import nested_timings
from lovspor.legaltime.instructions import Operation, interpret
from lovspor.legaltime.nesting import nesting
from lovspor.legaltime.replay import Event, ReplayState, replay
from lovspor.legaltime.silence import Silence, amending_laws, blanket, chain, silences
from lovspor.legaltime.verify import verify

REPLAY_VERSION = (
    "legaltime-replay-11"  # #1106: an operation of a law amending the act is owed to it
)


def _stamp(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def chapter_map(evidence: Evidence) -> dict[str, str]:
    """Section key → chapter, from the act's enacting structure and every chapter-stamped insertion.

    Text existence only (ADR-0020 Decision 3a): a key is placed in the chapter the
    announcement that carries it names, whether or not that text is in force at any date.
    """
    placed = {p.key: p.chapter for p in evidence.baseline.provisions if p.chapter is not None}
    for amender in evidence.amenders:
        for op in interpret(amender).operations:
            new = op.new_provision
            if op.act == evidence.act and new is not None and new.chapter is not None:
                placed.setdefault(new.key, new.chapter)
    return placed


def _events_of(amender: Document, act: str | None, decisions: Decisions, start: int) -> list[Event]:
    """The member's operations aimed at ``act``; ``None`` selects those naming no act."""
    result = interpret(amender)
    regions = nesting(amender, result)  # #893: an item's date is its host's, not this law's
    timings = resolve_timings(amender, regions.clauses, result.operations, decisions)
    timings = nested_timings(regions, timings, decisions)
    events = []
    for index, op in enumerate(result.operations):
        if op.act != act:
            continue
        events.append(
            Event(
                sequence=start + index,
                law=amender.header.refid,
                member=amender.member,
                operation=op,
                timing=timings[op.id],
                published_at=amender.header.published_at,
            )
        )
    return events


def decisions_for(evidence: Evidence) -> Decisions:
    return Decisions(
        documents=evidence.decisions, chapter_of=chapter_map(evidence),
        host_acts=evidence.hosts, host_decisions=evidence.host_decisions,
    )  # fmt: skip


def _collect(evidence: Evidence, act: str | None) -> list[Event]:
    events: list[Event] = []
    decisions = decisions_for(evidence)
    for amender in evidence.amenders:
        events.extend(_events_of(amender, act, decisions, len(events)))
    return events


def events_for(evidence: Evidence) -> list[Event]:
    """Every operation aimed at the act, across all amenders, in document order."""
    return _collect(evidence, evidence.act)


def unattributed_for(evidence: Evidence) -> list[Event]:
    """Every operation an amender states without a recognisable act (ADR-0020 D7, #859).

    Each may be aimed at the act; the replay never applies one, and keeps every state it
    may be in effect at unproven.
    """
    return _collect(evidence, None)


def commencement_for(evidence: Evidence, events: list[Event]) -> Commencement:
    """The act's commencement per unit, from its header, its decisions and other instruments."""
    return baseline_commencement(evidence.baseline, decisions_for(evidence), events)


def silences_for(evidence: Evidence, every: list[Event]) -> list[Silence]:
    """ADR-0020 D7 (#1097): what members listing the act owe it when not read for it."""
    return silences(evidence.act, evidence.amenders, every, evidence.baseline.header.title)


def chained_for(evidence: Evidence, every: list[Event]) -> list[Event]:
    """Every operation a member attributes to a law that itself amends the act (#1106)."""
    laws = amending_laws(evidence.act, evidence.amenders, every) - {evidence.act}
    decisions = decisions_for(evidence)
    found: list[Event] = []
    for amender in evidence.amenders:
        acts = {op.act for op in interpret(amender).operations if op.act in laws}
        for law in sorted(a for a in acts if a is not None):
            found.extend(_events_of(amender, law, decisions, len(found)))
    return found


Prepared = tuple[list[Event], list[Silence], amended.Outcome | None]


def _experiment(
    evidence: Evidence, events: list[Event], every: list[Event], owed: list[Silence]
) -> Prepared:
    """Unchanged unless the #1106 option-B experiment is switched on (``amended.enabled``)."""
    if not amended.enabled():
        return events, owed, None
    ties = chain(evidence.act, evidence.baseline.header.title, evidence.amenders, every)
    chained = chained_for(evidence, every)
    outcome = amended.rewrite(ties, events, chained, evidence.amenders)
    return list(outcome.events), amended.release(owed, outcome), outcome


def _prepared(evidence: Evidence, events: list[Event]) -> tuple[Prepared, list[Event]]:
    """(the act's events, the debts, the experiment's outcome), and every event replayed."""
    unattributed = unattributed_for(evidence)
    every = [*events, *unattributed]
    prepared = _experiment(evidence, events, every, silences_for(evidence, every))
    return prepared, [*prepared[0], *unattributed]


def state_at(evidence: Evidence, events: list[Event], at: date) -> ReplayState:
    (events, owed, _), every = _prepared(evidence, events)
    state = replay(evidence.baseline, commencement_for(evidence, events), every, at)
    return blanket(state, owed)


def _operation_record(op: Operation) -> dict[str, Any]:
    payload = {
        "provision": op.new_provision.key if op.new_provision else None,
        "ledd": len(op.ledd),
    }
    return {
        "id": op.id,
        "kind": op.kind,
        "part": op.part,
        "instruction": op.instruction,
        "address": op.address.model_dump(exclude_defaults=True),
        "destination": op.destination,
        "change_part": list(op.change_part),
        "host_section": op.host_section,
        "absorbed_by": op.absorbed_by,
        "payload": payload,
    }


def _event_record(event: Event) -> dict[str, Any]:
    return {
        "law": event.law,
        "member": event.member,
        "published_at": _stamp(event.published_at),
        "operation": _operation_record(event.operation),
        "timing": event.timing.model_dump(mode="json"),
    }


def _provision_record(state: ReplayState) -> list[dict[str, Any]]:
    """Per provision; the legal-effectiveness fields appear only where they say something."""
    records = []
    for p in state.provisions:
        record: dict[str, Any] = {
            "key": p.key,
            "status": p.status,
            "repealed": p.repealed,
            "ledd": len(p.ledd),
            "applied": list(p.applied),
            "problems": list(p.problems),
        }
        if p.in_force != "in_force":
            record["in_force"] = p.in_force
        if p.ledd_not_in_force:
            record["ledd_not_in_force"] = list(p.ledd_not_in_force)
        records.append(record)
    return records


def _state_record(state: ReplayState) -> dict[str, Any]:
    return {
        "at": state.at.isoformat(),
        "status": state.status,
        "applied": list(state.applied),
        "future": list(state.future),
        "pending": list(state.pending),
        "unresolved": [list(pair) for pair in state.unresolved],
        "act_level_problems": list(state.act_level_problems),
        "withheld": list(state.withheld),
        "not_in_force": list(state.not_in_force),
        "pending_commencement": list(state.pending_commencement),
        "unresolved_commencement": list(state.unresolved_commencement),
        "provisions": _provision_record(state),
    }


def _unattributed(document: Document) -> int:
    """Operations the amending law states without a recognisable act: never silently lost."""
    return sum(1 for op in interpret(document).operations if op.act is None)


def _member_record(document: Document, role: str) -> dict[str, Any]:
    return {
        "role": role,
        "member": document.member,
        "sha256": document.sha256,
        "refid": document.header.refid,
        "title": document.header.title,
        "date_in_force": document.header.date_in_force,
        "published_at": _stamp(document.header.published_at),
        "unattributed_operations": _unattributed(document) if role == "amending" else 0,
    }


def _members(evidence: Evidence) -> list[dict[str, Any]]:
    return [
        _member_record(evidence.baseline, "enacting"),
        *(_member_record(d, "amending") for d in evidence.amenders),
        *(_member_record(d, "decision") for d in evidence.decisions),
    ]


def _archive_records(evidence: Evidence) -> list[dict[str, Any]]:
    return [
        {
            "archive": i.archive,
            "sha256": i.sha256,
            "members": len(i.members),
            "horizon": i.horizon,
            "skipped_members": list(i.skipped),
        }
        for i in sorted(evidence.archives, key=lambda i: i.archive)
    ]


def _states(
    evidence: Evidence, commencement: Commencement, every: list[Event], dates: list[date]
) -> list[ReplayState]:
    owed = silences_for(evidence, every)
    return [
        blanket(replay(evidence.baseline, commencement, every, at), owed) for at in sorted(dates)
    ]


def _experimental_states(
    evidence: Evidence, dates: list[date]
) -> tuple[list[Event], list[ReplayState], amended.Outcome | None]:
    """The act's events and its states, through the experiment when it is switched on."""
    (events, owed, outcome), every = _prepared(evidence, events_for(evidence))
    commencement = commencement_for(evidence, events)
    states = [
        blanket(replay(evidence.baseline, commencement, every, at), owed) for at in sorted(dates)
    ]
    return events, states, outcome


def build_report(
    evidence: Evidence, dates: list[date], oracle: Document | None, archives: list[Path]
) -> dict[str, Any]:
    """Deterministic report: same archives, same act, same dates → identical JSON."""
    if amended.enabled():
        return _experiment_report(evidence, dates, oracle, archives)
    events, unattributed = events_for(evidence), unattributed_for(evidence)
    commencement = commencement_for(evidence, events)
    every = [*events, *unattributed]
    states = _states(evidence, commencement, every, dates)
    return _report(evidence, (events, unattributed, commencement, states), oracle, archives)


def _experiment_report(
    evidence: Evidence, dates: list[date], oracle: Document | None, archives: list[Path]
) -> dict[str, Any]:
    """The #1106 option-B experiment's report: its own version and the verdict per candidate."""
    events, states, outcome = _experimental_states(evidence, dates)
    read = (events, unattributed_for(evidence), commencement_for(evidence, events), states)
    report = _report(evidence, read, oracle, archives)
    report["replay_version"] = REPLAY_VERSION + amended.VERSION_SUFFIX
    report["amended_amendments"] = outcome.record() if outcome else {}
    return report


_Read = tuple[list[Event], list[Event], Commencement, list[ReplayState]]


def _report(
    evidence: Evidence, read: _Read, oracle: Document | None, archives: list[Path]
) -> dict[str, Any]:
    events, unattributed, commencement, states = read
    report: dict[str, Any] = {
        "replay_version": REPLAY_VERSION,
        "act": evidence.act,
        "inputs": pins(sorted(archives, key=lambda p: p.name)),
        "archives": _archive_records(evidence),
        "members": _members(evidence),
        "baseline_timing": commencement.default.model_dump(mode="json"),
        "commencement": _commencement_record(commencement),
        "events": [_event_record(e) for e in events],
        "unattributed_events": [_event_record(e) for e in unattributed],
        "states": [_state_record(s) for s in states],
    }
    if oracle is not None:
        report["oracle"] = {"member": oracle.member, "sha256": oracle.sha256}
        report["verification"] = _verifications(states, oracle)
    return report


def _commencement_record(commencement: Commencement) -> dict[str, Any]:
    """The default and every unit dated apart from it, with each unit's timing and proofs."""
    return {
        "default": commencement.default.model_dump(mode="json"),
        "units": [
            {
                "unit": entry.unit.describe(),
                "part": entry.part,
                "timing": entry.timing.model_dump(mode="json"),
            }
            for entry in commencement.units
        ],
    }


def _verifications(states: list[ReplayState], oracle: Document) -> list[dict[str, Any]]:
    """One JSON-native verdict record per replayed state; non-replayed states have none."""
    return [
        json.loads(verify(state, oracle).model_dump_json())
        for state in states
        if state.status == "replayed"
    ]
