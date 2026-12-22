"""The second confirmation of a Besl. O. chain, read from a capture (ADR-0032 D-A2, D-A3).

Only the capture's `confirmation` stage is read: the Lagting meetings of each
session (`eksport/moter`) and their agendas (`eksport/dagsorden`), every body
re-hashed against its manifest entry. A session is complete only when its
listing parses, names at least one Lagting meeting, and every such meeting's
agenda is captured and parses as that meeting's. Per record, exactly one of:

- CONFIRMED_TWICE: the decision session is complete, at least one agenda item
  heads this Besl. O., every such item is on the agenda of a Lagting meeting of
  that session, has the record's sak_id and names exactly one Innst. O., the
  record's proposal;
- CONFLICT: an item heads this Besl. O. with another sak_id, another Innst. O.
  or several, or on the agenda of a meeting outside the decision session;
- SINGLE_SOURCE: the session is complete and no item heads it;
- UNVERIFIABLE: the session is not complete.

Nothing is chosen; the outcome is recorded as it is.
"""

from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from lovspor.crosswalk.cache import Entry, Manifest, cached_body
from lovspor.crosswalk.errors import CrosswalkError
from lovspor.crosswalk.identity import (
    identity_sha256,
    lagting_item_identity,
    lagting_meetings_identity,
)
from lovspor.errors import LovsporError
from lovspor.lagting_agenda import (
    LAGTING_AGENDA_PARSER_VERSION,
    LAGTING_MEETINGS_PARSER_VERSION,
    Agenda,
    Item,
    Ref,
    lagting_agenda,
    lagting_meetings,
)

STAGE = "confirmation"
ROLE = "decision_confirmation"
SESSION_ROLE = "confirmation_session"
CONFIRMED, CONFLICT, SINGLE, UNVERIFIABLE = (
    "CONFIRMED_TWICE",
    "CONFLICT",
    "SINGLE_SOURCE",
    "UNVERIFIABLE",
)


@dataclass
class LagtingIndex:
    """Each complete session's listing entry and meeting ids, and every head item."""

    sessions: dict[str, tuple[Entry, tuple[int, ...]]] = field(default_factory=dict)
    # Only an agenda of a meeting a captured eksport/moter marks lagting is read (O-B2).
    lagting: frozenset[int] = frozenset()
    items: dict[Ref, list[tuple[Entry, Item]]] = field(default_factory=lambda: defaultdict(list))


def _entries(manifest: Manifest, kind: str) -> dict[object, Entry]:
    found: dict[object, Entry] = {}
    for entry in manifest["stortinget"]:
        if entry["stage"] == STAGE and entry["kind"] == kind:
            if entry["key"] in found:
                raise CrosswalkError(f"the capture holds {kind} {entry['key']} twice")
            found[entry["key"]] = entry
    return found


def _read(cache: Path, entry: Entry | None, mote_id: int) -> Agenda | None:
    body = cached_body(cache, entry)
    if body is None:
        return None
    try:
        return lagting_agenda(body, mote_id)
    except LovsporError:
        return None


def _meetings(cache: Path, entry: Entry) -> tuple[int, ...] | None:
    body = cached_body(cache, entry)
    if body is None:
        return None
    try:
        return lagting_meetings(body, str(entry["key"]))
    except LovsporError:
        return None


def lagting_index(cache: Path, manifest: Manifest) -> LagtingIndex:
    """Every captured agenda's head items, and the sessions captured in full."""
    listings = {
        str(session): (entry, _meetings(cache, entry))
        for session, entry in _entries(manifest, "moter").items()
    }
    lagting = frozenset(m for _, meetings in listings.values() for m in meetings or ())
    agendas = {k: e for k, e in _entries(manifest, "dagsorden").items() if k in lagting}
    read = {key: _read(cache, entry, int(str(key))) for key, entry in agendas.items()}
    index = LagtingIndex(lagting=lagting)
    for key, agenda in read.items():
        for item in agenda.items if agenda else ():
            index.items[item.decision].append((agendas[key], item))
    for session, (entry, meetings) in listings.items():
        if meetings and all(read.get(m) is not None for m in meetings):
            index.sessions[session] = (entry, meetings)
    return index


@dataclass(frozen=True)
class Verdict:
    outcome: str
    reason: str | None
    session: tuple[Entry, tuple[int, ...]] | None
    items: tuple[tuple[Entry, Item], ...]


def _matches(
    pair: tuple[Entry, Item], meetings: tuple[int, ...], sak_id: int, proposal: Ref
) -> bool:
    entry, item = pair
    return int(entry["key"]) in meetings and item.sak_id == sak_id and item.innst_o == (proposal,)


def confirm(index: LagtingIndex, decision: Ref, sak_id: int, proposal: Ref) -> Verdict:
    """D-A2 for one record; any doubt is a refusal, never a choice (D-A3)."""
    session = index.sessions.get(decision.session_id)
    items = tuple(index.items.get(decision, ()))
    if session is None:
        why = f"the Lagting agendas of {decision.session_id} are not all captured"
        return Verdict(UNVERIFIABLE, why, None, items)
    if not items:
        return Verdict(SINGLE, "no Lagting agenda item heads this Besl. O.", session, ())
    if all(_matches(pair, session[1], sak_id, proposal) for pair in items):
        return Verdict(CONFIRMED, None, session, items)
    why = "a Lagting agenda item heads this Besl. O. with another sak_id, Innst. O. or session"
    return Verdict(CONFLICT, why, session, items)


def _one(law: Entry) -> Ref:
    """The chain's one Innst. O.; an attested release chain never has another count."""
    innst = law["besl_o_discovery"]["innst_o"]
    if len(innst) != 1:
        raise CrosswalkError(f"{law['amending_lov_id']}: no single Innst. O. to confirm")
    return Ref(innst[0]["session_id"], innst[0]["number"])


def attach_confirmations(cache: Path, manifest: Manifest, laws: list[Entry]) -> None:
    """Give each attested Besl. O. chain its second-confirmation verdict, in place."""
    index = lagting_index(cache, manifest)
    for law in laws:
        found = law.get("besl_o_discovery")
        if found is None or law["chain"]["status"] != "attested":
            continue
        decision = Ref(found["decision"]["session_id"], found["decision"]["number"])
        law["second_confirmation"] = confirm(index, decision, law["chain"]["sak_id"], _one(law))


def _evidence(role: str, entry: Entry, upstream: str, identity: dict[str, Any]) -> Entry:
    parser = LAGTING_AGENDA_PARSER_VERSION if role == ROLE else LAGTING_MEETINGS_PARSER_VERSION
    return {
        "role": role,
        "source_url": entry["source_url"],
        "capture_level": "raw_body_captured",
        "upstream_id": upstream,
        "body_sha256": entry["sha256"],
        "parsed_identity_sha256": identity_sha256(identity),
        "retrieved_at": entry["retrieved_at"],
        "parser_version": parser,
    }


def _item_evidence(entry: Entry, item: Item) -> Entry:
    decision = {"kind": "besl_o", **asdict(item.decision)}
    innst = [asdict(ref) for ref in item.innst_o]
    place = (int(entry["key"]), item.number)
    identity = lagting_item_identity(decision, item.sak_id, innst, place)
    return _evidence(ROLE, entry, f"dagsorden/{entry['key']}", identity)


def confirmation_evidence(verdict: Verdict) -> list[Entry]:
    """The session listing once completeness is established; the items only when confirmed."""
    if verdict.session is None:
        return []
    entry, meetings = verdict.session
    identity = lagting_meetings_identity(str(entry["key"]), meetings)
    found = [_evidence(SESSION_ROLE, entry, f"moter/{entry['key']}", identity)]
    if verdict.outcome == CONFIRMED:
        found += [_item_evidence(agenda, item) for agenda, item in verdict.items]
    return found


def confirmation_field(verdict: Verdict) -> Entry:
    """The record's typed outcome; a reason for anything short of CONFIRMED_TWICE."""
    kept: Entry = {"outcome": verdict.outcome, "parser_version": LAGTING_AGENDA_PARSER_VERSION}
    return kept if verdict.reason is None else {**kept, "reason": verdict.reason}
