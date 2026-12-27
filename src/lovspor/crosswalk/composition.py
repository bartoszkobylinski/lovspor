"""One 2.0.0-rc input from several verified captures, and what binds it (E19.01, D5).

A capture is write-once, so a file whose acts rest on two captures (the RC 1518
capture for its Lovvedtak, a Besl. O. capture for the Besl. O. chains) names, per
act, the capture that reproduces it. That naming is `composition.json`: per part,
the digest of the capture manifest, the commits its records pin and the act ids
taken from it. The composition is data, never trusted: every check, promotion and
manifest re-verifies each act against its own part's capture, and the baseline
release, when the composition names one, is read again and compared again.

Nothing here reads a cached body; provenance is `check`'s work.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from lovspor.crosswalk.cache import MANIFEST
from lovspor.crosswalk.canonical import Record, serialize_records
from lovspor.crosswalk.errors import CrosswalkError

COMPOSITION_VERSION: Literal[1] = 1
_SHA256 = r"^[0-9a-f]{64}$"
_EDGES = ("law_identity", "law_decision", "decision_case")
DecisionKind = Literal["lovvedtak", "besl_o"]


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class CompositionPart(_Frozen):
    """One capture and the acts of the unified file it alone reproduces.

    Every field but the capture digest is recomputed from the file it describes:
    `records_sha256` is the canonical serialization of the part's research_only
    records, `decision_kinds` the kinds of its acts, the commits their pins.
    """

    capture_manifest_sha256: str = Field(pattern=_SHA256)
    records_sha256: str = Field(pattern=_SHA256)
    decision_kinds: list[DecisionKind]
    producer_commits: list[str]
    lovverk_commits: list[str]
    act_ids: list[str]


class ExcludedAct(_Frozen):
    """An act a part holds that the unified file leaves out, and why."""

    act_id: str
    part: int = Field(ge=1)
    decision_kind: DecisionKind | None
    status: str
    reason: str


class Baseline(_Frozen):
    """The deployed release whose every candidate link the unified file keeps."""

    release_candidate_sha256: str = Field(pattern=_SHA256)
    schema_version: Literal["1.0.0-rc"]
    preserved_acts: int = Field(ge=0)


class Composition(_Frozen):
    composition_version: Literal[1]
    schema_version: Literal["2.0.0-rc"]
    output_sha256: str = Field(pattern=_SHA256)
    parts: list[CompositionPart] = Field(min_length=1)
    baseline: Baseline | None
    excluded: list[ExcludedAct]


def capture_sha256(cache: Path) -> str:
    try:
        return sha256((cache / MANIFEST).read_bytes()).hexdigest()
    except OSError as exc:
        raise CrosswalkError(f"capture manifest unreadable: {cache / MANIFEST}") from exc


@dataclass(frozen=True)
class Captures:
    """A verified composition: its parts' captures, in its order, and the baseline bytes."""

    composition: Composition
    composition_sha256: str
    caches: tuple[Path, ...]
    baseline: bytes | None

    def owners(self) -> dict[str, int]:
        """Act id -> the index of the one part that reproduces it."""
        return {law: i for i, part in enumerate(self.composition.parts) for law in part.act_ids}


def parse_composition(raw: bytes) -> Composition:
    try:
        return Composition.model_validate_json(raw)
    except ValidationError as exc:
        fields = sorted({".".join(str(p) for p in e["loc"]) or "document" for e in exc.errors()})
        raise CrosswalkError(f"composition refused: invalid {', '.join(fields)}") from exc


def _disjoint(parts: Iterable[CompositionPart]) -> None:
    seen: set[str] = set()
    for part in parts:
        if seen & set(part.act_ids) or len(set(part.act_ids)) != len(part.act_ids):
            raise CrosswalkError("composition refused: an act is named twice")
        seen |= set(part.act_ids)


def _baseline_bytes(composition: Composition, baseline: bytes | None) -> bytes | None:
    named = composition.baseline
    if named is None:
        if baseline is not None:
            raise CrosswalkError("the composition names no baseline: give none")
        return None
    if baseline is None:
        raise CrosswalkError("the composition names a baseline release: give --baseline")
    if sha256(baseline).hexdigest() != named.release_candidate_sha256:
        raise CrosswalkError("the baseline is not the release the composition names")
    return baseline


def load_captures(raw: bytes, caches: list[Path], baseline: bytes | None = None) -> Captures:
    """The composition, its captures matched part by part, and its baseline re-read."""
    composition = parse_composition(raw)
    if len(caches) != len(composition.parts):
        raise CrosswalkError("give one --part-cache per part of the composition, in its order")
    for index, (part, cache) in enumerate(zip(composition.parts, caches, strict=True)):
        if capture_sha256(cache) != part.capture_manifest_sha256:
            raise CrosswalkError(f"part {index + 1}: the capture is not the one the part names")
    _disjoint(composition.parts)
    kept = _baseline_bytes(composition, baseline)
    return Captures(composition, sha256(raw).hexdigest(), tuple(caches), kept)


Source = Path | Captures


def source_sha256(source: Source) -> str:
    """What a proof was replayed against: one capture's manifest, or the composition."""
    if isinstance(source, Captures):
        return source.composition_sha256
    return capture_sha256(source)


def link(record: Record) -> tuple[object, ...]:
    """What a link says: verdict, decision identity, case and edges; never evidence bytes."""
    decision = record["decision"] or {}
    return (
        record["status"],
        decision.get("kind"),
        decision.get("session_id"),
        decision.get("number"),
        record["sak_id"],
        tuple(record["edge_status"][edge] for edge in _EDGES),
    )


def _attested_lovvedtak(record: Record) -> tuple[object, ...]:
    decision = record["decision"] or {}
    session, number = decision.get("session_id"), decision.get("number")
    return ("attested", "lovvedtak", session, number, record["sak_id"], ("attested",) * 3)


def baseline_candidates(baseline: list[Record]) -> list[Record]:
    """The baseline's current release_candidate records, by act."""
    latest: dict[str, Record] = {}
    for record in baseline:
        law_id = record["amending_lov_id"]
        if law_id not in latest or record["record_revision"] > latest[law_id]["record_revision"]:
            latest[law_id] = record
    found = (r for r in latest.values() if r["release_state"] == "release_candidate")
    return sorted(found, key=lambda r: str(r["amending_lov_id"]))


def baseline_problems(current: dict[str, Record], baseline: list[Record]) -> list[str]:
    """Every current candidate link of the baseline, kept: same act, decision, case and edges."""
    problems = []
    for record in baseline_candidates(baseline):
        law_id, mine = record["amending_lov_id"], current.get(record["amending_lov_id"])
        wanted = _attested_lovvedtak(record)
        if mine is None:
            problems.append(f"{law_id}: a link of the baseline release is missing")
        elif link(record) != wanted or link(mine) != wanted:
            problems.append(f"{law_id}: a link of the baseline release is changed")
    return problems


def research_sha256(records: Iterable[Record]) -> str:
    """The canonical bytes of the research_only revisions: the input any promotion started from."""
    kept = [r for r in records if r["release_state"] == "research_only"]
    return sha256(serialize_records(kept)).hexdigest()


def _kind(record: Record) -> str | None:
    decision = record["decision"]
    return str(decision["kind"]) if decision else None


def part_facts(records: list[Record]) -> dict[str, object]:
    """What a part's entry states about its records, recomputed from them."""
    pins = [r["source_pins"] for r in records]
    return {
        "records_sha256": research_sha256(records),
        "decision_kinds": sorted({k for r in records if (k := _kind(r)) is not None}),
        "producer_commits": sorted({p["producer_commit"] for p in pins}),
        "lovverk_commits": sorted({p["lovverk_commit"] for p in pins}),
    }


def _part_problems(part: CompositionPart, records: list[Record], index: int) -> list[str]:
    facts = part_facts(records)
    stated = part.model_dump(include=set(facts))
    return [
        f"part {index + 1}: its {name} is not its records'"
        for name in sorted(facts)
        if stated[name] != facts[name]
    ]


def composition_problems(records: list[Record], captures: Captures) -> list[str]:
    """Every fact the composition states about the file, recomputed from the file."""
    composition, owners = captures.composition, captures.owners()
    found = []
    if research_sha256(records) != composition.output_sha256:
        found.append("the composition's output_sha256 is not this file's research input")
    for index, part in enumerate(composition.parts):
        mine = [r for r in records if owners.get(r["amending_lov_id"]) == index]
        found += _part_problems(part, mine, index)
    acts = {r["amending_lov_id"] for r in records}
    found += [
        f"{x.act_id}: listed as excluded, but in the file"
        for x in composition.excluded
        if x.act_id in acts
    ]
    return found


NO_BASELINE = (
    "a 2.0.0-rc release keeps every link of the deployed 1.0.0-rc release: promote it "
    "through `composed` with a composition that names the baseline, and give --baseline"
)


def require_baseline(records: list[Record], source: Source | None) -> None:
    """A 2.0.0-rc candidate is made or described only against a verified baseline (fail closed).

    `check` compared the baseline link by link when the source carries one; a single
    capture, or a composition naming none, never meets one, so it is refused here.
    """
    if not any(r.get("schema_version") == "2.0.0-rc" for r in records):
        return
    if not isinstance(source, Captures) or source.baseline is None:
        raise CrosswalkError(NO_BASELINE)
