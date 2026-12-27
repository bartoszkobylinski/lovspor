"""Besl. O. evidence over a capture, research only (E18, rulings P2-P5).

Which acts have a single Besl. O. decision in their own Lovtidend header, which
saker listings may hint at its case (the decision session and the one before),
which cases those hints propose through the header's exact Innst. O. reference,
and what each candidate's own export says. Nothing here fetches, chooses or
promotes: the outcome of `stortinget_besl_o.discover_besl_o` is recorded as is.
"""

from dataclasses import asdict, dataclass
from pathlib import Path

from lovspor.crosswalk.cache import Entry, Manifest, case_snapshot, latest, parsed_listing, parses
from lovspor.crosswalk.errors import CrosswalkError
from lovspor.crosswalk.identity import besl_o_case_identity, besl_o_hint_identity, identity_sha256
from lovspor.stortinget_besl_o import (
    BESL_O_CASE_PARSER_VERSION,
    BESL_O_COMPETITOR_PARSER_VERSION,
    BESL_O_DISCOVERY_PARSER_VERSION,
    competing_candidates,
    discover_besl_o,
    innst_o_candidates,
    typed_besl_o,
)
from lovspor.stortinget_case_source import CaseSnapshot, LawDecision
from lovspor.stortinget_discovery import SakHint, previous_session


@dataclass(frozen=True)
class HintReader:
    """How a saker listing proposes the cases of a Besl. O. decision.

    The research reading (version 4) takes a sak whose henvisning holds the header's
    Innst. O. as a whole comma item. The release reading (version 5, #1405) takes
    every sak whose henvisning names that Innst. O. or the Besl. O. anywhere, and
    attests only a header with exactly one Innst. O., the proposal it records.
    """

    version: str
    competitors: bool

    def proposed(
        self, hints: list[SakHint], innst: list[LawDecision], decision: LawDecision
    ) -> tuple[int, ...]:
        if self.competitors:
            return competing_candidates(hints, innst, decision)
        return tuple(sorted({s for i in innst for s in innst_o_candidates(hints, i)}))


RESEARCH_READER = HintReader(BESL_O_DISCOVERY_PARSER_VERSION, competitors=False)
RELEASE_READER = HintReader(BESL_O_COMPETITOR_PARSER_VERSION, competitors=True)
_LISTING_FIELDS = ("kind", "key", "source_url", "sha256", "retrieved_at", "http_status", "error")


def besl_o_decision(law: Entry) -> LawDecision | None:
    """The act's one Besl. O. decision, read from its header; None for anything else."""
    header = law.get("header", {})
    if law["law_decision"].get("kind") != "besl_o" or len(header.get("besl_o", [])) != 1:
        return None
    return LawDecision(**header["besl_o"][0])


def _sessions(decision: LawDecision) -> tuple[str, str]:
    return decision.session_id, previous_session(decision.session_id)


def besl_o_listing_keys(laws: list[Entry]) -> list[tuple[str, str]]:
    found = (besl_o_decision(law) for law in laws)
    return sorted({("saker", s) for d in found if d is not None for s in _sessions(d)})


def _hints(cache: Path, manifest: Manifest, decision: LawDecision) -> list[SakHint] | None:
    parsed = [parsed_listing(cache, manifest, "saker", s) for s in _sessions(decision)]
    if any(found is None for found in parsed):
        return None
    return [hint for found in parsed for hint in found]


def _innst(law: Entry) -> list[LawDecision]:
    return [LawDecision(**i) for i in law.get("header", {}).get("innst_o", [])]


def law_candidates(
    cache: Path, manifest: Manifest, law: Entry, reader: HintReader = RESEARCH_READER
) -> tuple[int, ...] | None:
    """Cases the act's listings propose; None when a listing was not read."""
    decision = besl_o_decision(law)
    hints = _hints(cache, manifest, decision) if decision else None
    if decision is None or hints is None:
        return None
    return reader.proposed(hints, _innst(law), decision)


def besl_o_candidates(cache: Path, manifest: Manifest, laws: list[Entry]) -> list[int]:
    """What a capture fetches: the release reading's candidates, a superset of research's."""
    found = (
        law_candidates(cache, manifest, law, RELEASE_READER) for law in laws if besl_o_decision(law)
    )
    return sorted({sak for candidates in found if candidates for sak in candidates})


@dataclass(frozen=True)
class _Reading:
    cache: Path
    manifest: Manifest
    reader: HintReader


def _proposals(
    reading: _Reading, law: Entry, decision: LawDecision, session: str
) -> list[Entry] | None:
    """Per distinct Innst. O. of the header, the cases this one listing proposes for it.

    In (session, number) order, each list sorted; None when the listing did not parse.
    """
    hints = parsed_listing(reading.cache, reading.manifest, "saker", session)
    if hints is None:
        return None
    innst = sorted(set(_innst(law)), key=lambda i: (i.session_id, i.number))
    return [
        {"innst_o": asdict(i), "sak_ids": list(reading.reader.proposed(hints, [i], decision))}
        for i in innst
    ]


def _listings(reading: _Reading, law: Entry, decision: LawDecision) -> list[Entry]:
    found = []
    for session in _sessions(decision):
        record = latest(reading.manifest, "discovery", "saker", session)
        if record is not None:
            fields = {f: record.get(f) for f in _LISTING_FIELDS}
            proposals = _proposals(reading, law, decision, session)
            found.append({**fields, "proposals": proposals})
    return found


def _case_summary(snapshot: CaseSnapshot) -> Entry:
    return {
        "sak_id": snapshot.sak_id,
        "typed_besl_o": [asdict(r) for r in typed_besl_o(snapshot)],
        "source_url": snapshot.source_url,
        "sha256": snapshot.source_sha256,
        "retrieved_at": snapshot.observed_at.isoformat(),
        "parser_version": BESL_O_CASE_PARSER_VERSION,
    }


def innst_o_version(law: Entry) -> str:
    """The parser that read the act's Innst. O.; refused when it never ran (F2).

    A law record built without the research opt-in has no Innst. O. reading, and
    discovery over it would report a `no_hint` that no parser established.
    """
    version = law.get("parser_versions", {}).get("lovtidend_innst_o")
    if version is None or "innst_o" not in law.get("header", {}):
        law_id = law.get("amending_lov_id")
        raise CrosswalkError(f"{law_id}: its Innst. O. was not read (no Besl. O. opt-in)")
    return str(version)


def _base(reading: _Reading, law: Entry, decision: LawDecision) -> Entry:
    return {
        "decision": asdict(decision),
        "innst_o": [asdict(i) for i in _innst(law)],
        "innst_o_parser_version": innst_o_version(law),
        "listings": _listings(reading, law, decision),
        "parser_version": reading.reader.version,
    }


def _outcome(
    cache: Path, manifest: Manifest, decision: LawDecision, candidates: tuple[int, ...]
) -> Entry:
    pairs = [case_snapshot(cache, manifest, "discovery", s) for s in candidates]
    cases = [snap for snap, _ in pairs if snap is not None and parses(snap)]
    failed = [s for s in candidates if s not in {c.sak_id for c in cases}]
    found = discover_besl_o(decision, cases, failed)
    return {
        "outcome": found.outcome,
        "reason": None,
        "sak_ids": list(found.sak_ids),
        "candidates": list(found.candidates),
        "failed": list(found.failed),
        "cases": [_case_summary(c) for c in cases if c.sak_id in found.sak_ids],
    }


def besl_o_discovery(
    cache: Path, manifest: Manifest, law: Entry, reader: HintReader = RESEARCH_READER
) -> Entry | None:
    """The act's Besl. O. discovery, or None when its header holds no single Besl. O."""
    decision = besl_o_decision(law)
    if decision is None:
        return None
    base = _base(_Reading(cache, manifest, reader), law, decision)
    candidates = law_candidates(cache, manifest, law, reader)
    if candidates is None:
        unread = "a saker listing was not read or did not parse"
        return {**base, "outcome": "incomplete", "reason": unread}
    return {**base, **_outcome(cache, manifest, decision, candidates)}


# --- the research build (E18, P5, P7): edges, chain and evidence -------------------

_CHAIN = {
    "ambiguous": ("ambiguous", "typed in saker {sak_ids}"),
    "contradicted": ("contradicted", "a case's typed Besl. O. and its link disagree"),
    "incomplete": ("unresolved", "discovery incomplete: {reason}"),
    "unreadable": (
        "unresolved",
        "discovery incomplete: candidate saker not read or not parsed: {failed}",
    ),
    "not_found": ("unresolved", "discovery not_found"),
    "no_hint": ("unresolved", "discovery no_hint: no Innst. O. of the act names a case"),
    "several_innst_o": ("ambiguous", "the header cites several Innst. O.: no single proposal"),
    "no_innst_o": ("unresolved", "the header cites no Innst. O.: no proposal to record"),
}


def besl_o_chain(found: Entry) -> Entry:
    """The chain verdict of a Besl. O. discovery; only one confirmation attests."""
    if found["outcome"] == "discovered":
        return {"status": "attested", "reason": None, "sak_id": found["sak_ids"][0]}
    outcome = found["outcome"]
    if outcome == "incomplete" and found.get("reason") is None:
        outcome = "unreadable"
    status, text = _CHAIN[outcome]
    detail = text.format(
        sak_ids=found.get("sak_ids"), reason=found.get("reason"), failed=found.get("failed")
    )
    return {"status": status, "reason": detail}


_SEVERAL = {"status": "ambiguous", "kind": "several", "reason": "header cites several Besl. O."}


def _several_besl_o(law: Entry) -> bool:
    """P4: a header citing several Besl. O. and no Lovvedtak is ambiguous, never a choice."""
    header = law.get("header", {})
    edge = law["law_decision"]
    return edge.get("kind") == "besl_o" and len(header.get("besl_o", [])) > 1


def _single_proposal(found: Entry, reader: HintReader) -> Entry:
    """Release reading: a confirmed case attests only with exactly one Innst. O. to record."""
    count = len(found["innst_o"])
    if not reader.competitors or found["outcome"] != "discovered" or count == 1:
        return found
    return {**found, "outcome": "several_innst_o" if count > 1 else "no_innst_o"}


def attach_besl_o(
    cache: Path, manifest: Manifest, laws: list[Entry], reader: HintReader = RESEARCH_READER
) -> None:
    """Give each single-Besl. O. act its decision edge, discovery and chain, in place."""
    for law in laws:
        if _several_besl_o(law):
            law["law_decision"] = _SEVERAL
            continue
        found = besl_o_discovery(cache, manifest, law, reader)
        if found is None:
            continue
        found = _single_proposal(found, reader)
        decision = {"kind": "besl_o", **found["decision"]}
        law["law_decision"] = {"status": "attested", "kind": "besl_o", "decision": decision}
        law["besl_o_discovery"] = found
        law["discovery"] = {
            k: found.get(k) for k in ("outcome", "reason", "sak_ids", "candidates", "failed")
        }
        law["chain"] = {**besl_o_chain(found), "other_case_decisions": []}


def _evidence(role: str, record: Entry, upstream: str, identity: Entry) -> Entry:
    return {
        "role": role,
        "source_url": record["source_url"],
        "capture_level": "raw_body_captured",
        "upstream_id": upstream,
        "body_sha256": record["sha256"],
        "parsed_identity_sha256": identity_sha256(identity),
        "retrieved_at": record["retrieved_at"],
        "parser_version": record["parser_version"],
    }


def besl_o_evidence(found: Entry | None, case_attested: bool) -> list[Entry]:
    """The hint listings read and the one confirming case, only for an attested case edge."""
    if found is None or not case_attested:
        return []
    hints = [
        _evidence(
            "decision_hint",
            {**x, "parser_version": found["parser_version"]},
            f"saker/{x['key']}",
            besl_o_hint_identity(x["key"], x["proposals"], found["innst_o_parser_version"]),
        )
        for x in found["listings"]
        if x["error"] is None
    ]
    case = found["cases"][0]
    identity = besl_o_case_identity(case["sak_id"], case["typed_besl_o"])
    return [*hints, _evidence("decision_case", case, f"sak/{case['sak_id']}", identity)]
