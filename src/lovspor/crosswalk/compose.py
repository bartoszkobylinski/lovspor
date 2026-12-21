"""`lovspor ops crosswalk compose`: one 2.0.0-rc input from verified parts (E19.01, D5).

Each part is a fresh 2.0.0-rc build and the capture it was built from; it must
pass `check --strict` against that capture before anything is taken from it. A
part contributes the acts whose decision kind it was asked for. An act several
parts hold must say the same in every one (its `substance`: everything but its
revision, pins and capture-specific bytes and times); the first part named keeps
it, and any difference refuses the whole composition: nothing is silently
replaced. Every current candidate link of the baseline release, when given, must
be in the result unchanged (act, decision, case, edges), or nothing is written.
"""

from collections import Counter
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path

from lovspor.crosswalk.build import substance
from lovspor.crosswalk.canonical import Record, canonical_json, parse_records, serialize_records
from lovspor.crosswalk.check import check, current_records, require_passed, require_reproduced
from lovspor.crosswalk.composition import (
    COMPOSITION_VERSION,
    Baseline,
    Composition,
    CompositionPart,
    DecisionKind,
    ExcludedAct,
    baseline_candidates,
    baseline_problems,
    capture_sha256,
    part_facts,
)
from lovspor.crosswalk.contract import RC2_SCHEMA_VERSION, SCHEMA_VERSION, validate_records
from lovspor.crosswalk.errors import CrosswalkContractError, CrosswalkError

DECISION_KINDS = ("lovvedtak", "besl_o")


@dataclass(frozen=True)
class Part:
    """A 2.0.0-rc build, the capture it was built from, and the decision kinds taken."""

    data: bytes
    cache: Path
    kinds: tuple[DecisionKind, ...]


@dataclass(frozen=True)
class Composed:
    data: bytes
    composition: Composition
    report: dict[str, object]


def _fresh(records: list[Record], index: int) -> None:
    """A part is one build: revision 1 of each act, research_only, the 2.0.0-rc contract."""
    if any(
        r["schema_version"] != RC2_SCHEMA_VERSION
        or r["record_revision"] != 1
        or r["release_state"] != "research_only"
        for r in records
    ):
        raise CrosswalkError(f"part {index + 1}: not a fresh {RC2_SCHEMA_VERSION} build")


def verified_part(part: Part, index: int) -> list[Record]:
    """The part's records, after `check --strict` against its own capture."""
    if not part.kinds or set(part.kinds) - set(DECISION_KINDS):
        raise CrosswalkError(f"part {index + 1}: decision kinds are {', '.join(DECISION_KINDS)}")
    report = check(part.data, cache=part.cache)
    require_passed(report)
    require_reproduced(report)
    _fresh(report.records, index)
    return report.records


def _kind(record: Record) -> str | None:
    decision = record["decision"]
    return str(decision["kind"]) if decision else None


@dataclass
class _Union:
    taken: dict[str, Record]
    owner: dict[str, int]
    duplicates: list[str]
    conflicts: list[str]
    left_out: dict[str, ExcludedAct] = field(default_factory=dict)


def _left_out(record: Record, kinds: tuple[DecisionKind, ...], index: int) -> ExcludedAct:
    kind = _kind(record)
    why = "no single decision" if kind is None else f"decision kind {kind} not taken"
    return ExcludedAct.model_validate(
        {
            "act_id": record["amending_lov_id"],
            "part": index + 1,
            "decision_kind": kind,
            "status": record["status"],
            "reason": f"{why} by part {index + 1} (kinds {', '.join(kinds)})",
        }
    )


def _baseline(union: _Union, baseline: bytes | None) -> Baseline | None:
    if baseline is None:
        return None
    before = parse_records(baseline)
    validate_records(before)
    if {r["schema_version"] for r in before} != {SCHEMA_VERSION}:
        raise CrosswalkError(f"the baseline release is not a {SCHEMA_VERSION} file")
    problems = baseline_problems(union.taken, before)
    if problems:
        raise CrosswalkContractError(problems)
    kept = len(baseline_candidates(before))
    return Baseline(
        release_candidate_sha256=sha256(baseline).hexdigest(),
        schema_version="1.0.0-rc",
        preserved_acts=kept,
    )


def _take(
    union: _Union, records: list[Record], kinds: tuple[DecisionKind, ...], index: int
) -> None:
    """Take the part's acts of these kinds; compare every act an earlier part already holds."""
    for record in records:
        law_id = record["amending_lov_id"]
        kept = union.taken.get(law_id)
        if kept is not None:
            same = substance(kept) == substance(record)
            (union.duplicates if same else union.conflicts).append(law_id)
        elif _kind(record) in kinds:
            union.taken[law_id], union.owner[law_id] = record, index
            union.left_out.pop(law_id, None)
        else:
            union.left_out.setdefault(law_id, _left_out(record, kinds, index))


def _entry(part: Part, union: _Union, index: int) -> CompositionPart:
    mine = sorted(law for law, owner in union.owner.items() if owner == index)
    facts = part_facts([union.taken[law] for law in mine])
    return CompositionPart.model_validate(
        {**facts, "capture_manifest_sha256": capture_sha256(part.cache), "act_ids": mine}
    )


def _by_kind(records: list[Record]) -> dict[str, dict[str, int]]:
    found: dict[str, Counter[str]] = {}
    for record in records:
        found.setdefault(_kind(record) or "none", Counter())[record["status"]] += 1
    return {kind: dict(sorted(c.items())) for kind, c in sorted(found.items())}


def _part_report(part: Part, records: list[Record], union: _Union, index: int) -> Record:
    acts = {r["amending_lov_id"] for r in records}
    taken = sum(owner == index for owner in union.owner.values())
    held = len(acts & set(union.duplicates + union.conflicts))
    return {
        "file_sha256": sha256(part.data).hexdigest(),
        "kinds_asked": list(part.kinds),
        "records": len(records),
        "taken": taken,
        "held_by_an_earlier_part": held,
        "not_of_its_kinds": len(records) - taken - held,
    }


def compose(parts: list[Part], baseline: bytes | None = None) -> Composed:
    """The unified input, its composition and the reconciliation report; refuses any doubt."""
    union, reports = _Union({}, {}, [], []), []
    for index, part in enumerate(parts):
        records = verified_part(part, index)
        _take(union, records, part.kinds, index)
        reports.append(_part_report(part, records, union, index))
    if union.conflicts:
        raise CrosswalkContractError(
            [f"{law}: the parts disagree on this act" for law in sorted(union.conflicts)]
        )
    kept = _baseline(union, baseline)
    data = serialize_records(union.taken.values())
    validate_records(parse_records(data))
    composition = _composition(data, parts, union, kept)
    return Composed(data, composition, _report(union, reports, kept))


def _composition(
    data: bytes, parts: list[Part], union: _Union, kept: Baseline | None
) -> Composition:
    return Composition(
        composition_version=COMPOSITION_VERSION,
        schema_version="2.0.0-rc",
        output_sha256=sha256(data).hexdigest(),
        parts=[_entry(part, union, index) for index, part in enumerate(parts)],
        baseline=kept,
        excluded=[union.left_out[law] for law in sorted(union.left_out)],
    )


def _report(union: _Union, parts: list[Record], kept: Baseline | None) -> dict[str, object]:
    current = list(current_records(list(union.taken.values())).values())
    return {
        "parts": parts,
        "duplicates": len(union.duplicates),
        "conflicts": len(union.conflicts),
        "union": len(current),
        "by_kind_status": _by_kind(current),
        "baseline": None if kept is None else kept.model_dump(),
        "excluded": [union.left_out[law].model_dump() for law in sorted(union.left_out)],
    }


def render_composition(composition: Composition) -> bytes:
    return (canonical_json(composition.model_dump()) + "\n").encode()
