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

from lovspor.legaltime.actwide_decide import Context, decided, records
from lovspor.legaltime.archive import Evidence, pins
from lovspor.legaltime.baseline import Commencement, baseline_commencement
from lovspor.legaltime.clause_units import dated_units
from lovspor.legaltime.commencement import Decisions, resolve_timings
from lovspor.legaltime.dated_titles import reading
from lovspor.legaltime.document import Document
from lovspor.legaltime.hosts import nested_timings
from lovspor.legaltime.instructions import Operation, interpret
from lovspor.legaltime.lapsed import lapse
from lovspor.legaltime.later import floored
from lovspor.legaltime.localized import localize
from lovspor.legaltime.nesting import nesting
from lovspor.legaltime.replay import Event, ReplayState, replay
from lovspor.legaltime.silence import Silence, blanket, silences
from lovspor.legaltime.silence_chain import chain
from lovspor.legaltime.silence_intermediate import intermediate_silences
from lovspor.legaltime.sunset import lapses
from lovspor.legaltime.units import UNPLACED, inserted_chapter
from lovspor.legaltime.verify import verify

REPLAY_VERSION = "legaltime-replay-58"  # #1402: notes are not decision text (56: #1109 chained)


def _stamp(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def chapter_map(evidence: Evidence) -> dict[str, str]:
    """Section key → chapter, from the act's enacting structure and each insertion's own source.

    Text existence only (ADR-0020 Decision 3a): a key is placed in the chapter the
    announcement that carries it names, whether or not that text is in force at any date.
    """
    placed = {p.key: p.chapter for p in evidence.baseline.provisions if p.chapter is not None}
    for amender in evidence.amenders:
        for op in interpret(amender).operations:
            new, chapter = op.new_provision, inserted_chapter(op)  # #935: the source's only
            if op.act == evidence.act and new is not None and chapter is not UNPLACED:
                placed.setdefault(new.key, chapter)
    return placed


def _events_of(amender: Document, act: str | None, decisions: Decisions, start: int) -> list[Event]:
    """The member's operations aimed at ``act``; ``None`` selects those naming no act."""
    result = interpret(amender)
    regions = nesting(amender, result)  # #893: an item's date is its host's, not this law's
    timings = resolve_timings(amender, regions.clauses, result.operations, decisions)
    timings = dated_units(amender, (regions.clauses, result.operations), decisions, timings)
    timings = floored(amender, (regions.clauses, result.operations), decisions, timings)  # 7b
    timings = nested_timings(regions, timings, decisions)
    ends = lapses(amender, regions.clauses, result.operations)  # #1116
    return [
        Event(
            sequence=start + index,
            law=amender.header.refid,
            member=amender.member,
            operation=op,
            timing=timings[op.id],
            published_at=amender.header.published_at,
            lapses=ends.get(op.id),
        )
        for index, op in enumerate(result.operations)
        if op.act == act
    ]


def decisions_for(evidence: Evidence) -> Decisions:
    """#1134: the short title of every amended act with a certain pinned Lovtidend title."""
    return Decisions(
        documents=evidence.decisions, chapter_of=chapter_map(evidence),
        host_acts=evidence.hosts, host_decisions=evidence.host_decisions,
        short_titles={t.act: t.name for t in evidence.titles if t.name is not None},
        dated_titles=evidence.dated_titles,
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
    """ADR-0020 D7 (#1097): what members listing the act owe it when not read for it, and what
    laws reached only through its amenders owe it at every date (#1109)."""
    title = evidence.baseline.header.title
    ties = chain(evidence.act, title, evidence.amenders, every)
    found = silences(evidence.act, evidence.amenders, every, title)
    return [*found, *intermediate_silences(ties, evidence.chained)]


def state_at(evidence: Evidence, events: list[Event], at: date) -> ReplayState:
    every = [*events, *unattributed_for(evidence)]
    terms = _terms(evidence, commencement_for(evidence, events), every)
    state = replay(evidence.baseline, terms.commencement, decided(terms, at), at)  # #1196 B
    return blanket(localize(lapse(state, every), every), list(terms.owed))


def _terms(evidence: Evidence, commencement: Commencement, every: list[Event]) -> Context:
    owed = tuple(silences_for(evidence, every))
    return Context(evidence=evidence, commencement=commencement, every=tuple(every), owed=owed)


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
        "refusal": op.refusal,  # #1268: the audit trail, whatever the timing
        "payload": payload,
    }


def _event_record(event: Event) -> dict[str, Any]:
    return {
        "law": event.law,
        "member": event.member,
        "published_at": _stamp(event.published_at),
        "operation": _operation_record(event.operation),
        "timing": event.timing.model_dump(mode="json"),
        "lapses": event.lapses.isoformat() if event.lapses else None,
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
        "unattributed_operations": _unattributed(document)
        if role in ("amending", "chained")
        else 0,
    }


def _members(evidence: Evidence) -> list[dict[str, Any]]:
    return [
        _member_record(evidence.baseline, "enacting"),
        *(_member_record(d, "amending") for d in evidence.amenders),
        *(_member_record(d, "decision") for d in evidence.decisions),
        *(_member_record(d, "chained") for d in evidence.chained),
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


def _sources(evidence: Evidence) -> dict[str, Any]:
    """The archives, the members read, each amended act's title with its digests (#1134), and
    each owner-approved dated identity with its audit and its reading for every decision (R2)."""
    return {
        "archives": _archive_records(evidence),
        "members": _members(evidence),
        "short_titles": [t.model_dump(mode="json") for t in evidence.titles],
        "dated_titles": [t.model_dump(mode="json") for t in evidence.dated_titles],
        "dated_readings": [  # each approved identity against each decision, refusals with reasons
            reading(t, d).model_dump(mode="json")
            for d in evidence.decisions
            for t in evidence.dated_titles
        ],
    }


def _states(terms: Context, dates: list[date]) -> list[tuple[ReplayState, list[Event]]]:
    """Each state, with the events it replayed: #1196 B's decisions are per date."""
    every, owed, replayed = list(terms.every), list(terms.owed), []
    for at in sorted(dates):
        events = decided(terms, at)
        state = replay(terms.evidence.baseline, terms.commencement, events, at)
        replayed.append((blanket(localize(lapse(state, every), every), owed), events))
    return replayed


def build_report(
    evidence: Evidence, dates: list[date], oracle: Document | None, archives: list[Path]
) -> dict[str, Any]:
    """Deterministic report: same archives, same act, same dates → identical JSON."""
    events, unattributed = events_for(evidence), unattributed_for(evidence)
    commencement = commencement_for(evidence, events)
    terms = _terms(evidence, commencement, [*events, *unattributed])
    replayed = _states(terms, dates)
    states = [state for state, _ in replayed]
    report: dict[str, Any] = {
        "replay_version": REPLAY_VERSION,
        "act": evidence.act,
        "inputs": pins(sorted(archives, key=lambda p: p.name)),
        **_sources(evidence),
        "baseline_timing": commencement.default.model_dump(mode="json"),
        "commencement": _commencement_record(commencement),
        "events": [_event_record(e) for e in events],
        "unattributed_events": [_event_record(e) for e in unattributed],
        "states": [_state_record(s) | {"actwide": records(terms, e, s)} for s, e in replayed],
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
