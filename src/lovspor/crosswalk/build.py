"""`lovspor ops crosswalk build`: canonical JSONL from a pinned capture, offline (#610, P3).

No network: the build reads only the capture manifest and the bytes it pins, each
re-hashed against its recorded digest. Discovery reads only the capture's
`discovery` stage, so the #617 labels a study's verification pass captured can
never stand in for discovery evidence. The same capture, scope, commits and
previous release always give byte-identical output.

History is append-only (ruling D6): a law whose record is unchanged in substance
keeps its previous revisions and gets nothing new; a changed record is appended
as the next revision; a law absent from this capture keeps its history; nothing
is rewritten or dropped. Supersession is derived from the highest revision.
"""

import copy
from dataclasses import dataclass
from pathlib import Path

from lovspor.crosswalk.besl_o import RELEASE_READER, RESEARCH_READER, attach_besl_o
from lovspor.crosswalk.cache import (
    Entry,
    Manifest,
    cited_decisions,
    law_records,
    load_manifest,
    parsed_listing,
)
from lovspor.crosswalk.canonical import (
    canonical_json,
    canonical_record,
    parse_records,
    serialize_records,
)
from lovspor.crosswalk.capture import checked_scope
from lovspor.crosswalk.confirmation import attach_confirmations
from lovspor.crosswalk.contract import (
    RC2_SCHEMA_VERSION,
    RESEARCH_SCHEMA_VERSION,
    SCHEMA_VERSION,
    validate_records,
)
from lovspor.crosswalk.discovery import attach_discovery, discovery_record
from lovspor.crosswalk.errors import CrosswalkError
from lovspor.crosswalk.records import Context, Record, build_record, decision_key
from lovspor.crosswalk.rights import NLOD_2_0, licence_basis
from lovspor.stortinget_case_source import LawDecision

_VOLATILE_EVIDENCE = ("body_sha256", "retrieved_at")


@dataclass(frozen=True)
class BuildOptions:
    """Inputs beside the capture. The scope comes from the manifest when it records one."""

    producer_commit: str
    lovverk_commit: str | None = None
    law_ids: tuple[str, ...] | None = None
    previous: bytes | None = None
    besl_o: bool = False
    # E19.01: 2.0.0-rc reads Besl. O. chains only from a capture that opted in to
    # their sources; None keeps the 1.0.0-rc or the research build as before.
    contract: str | None = None


def _agree(given: object, recorded: object, name: str) -> None:
    if given is not None and recorded is not None and given != recorded:
        raise CrosswalkError(f"the build's {name} differ from the capture's recorded scope")


NO_SCOPE = (
    "this capture records no scope (it predates recorded scopes): recapture it with "
    "`lovspor ops crosswalk capture --laws FILE --lovverk-commit SHA`"
)


def _scope(manifest: Manifest, options: BuildOptions) -> tuple[list[str], str]:
    """The capture's recorded scope, or the caller's; never one inferred from the bytes."""
    recorded = manifest.get("scope") or {}
    if not recorded and not options.law_ids:
        raise CrosswalkError(NO_SCOPE)
    kept_laws, kept_commit = recorded.get("law_ids"), recorded.get("lovverk_commit")
    laws = sorted(set(options.law_ids)) if options.law_ids else None
    _agree(laws, sorted(set(kept_laws)) if kept_laws else None, "law ids")
    _agree(options.lovverk_commit, kept_commit, "Lovverk commit")
    commit = options.lovverk_commit or kept_commit
    return checked_scope(laws or kept_laws or [], commit), str(commit)


def archive_pins(manifest: Manifest) -> list[Record]:
    """Every archive the capture searched, with the licence basis this file has on record."""
    return [
        {
            "source_url": entry["source_url"],
            "sha256": entry["sha256"],
            "size_bytes": entry["size_bytes"],
            "last_modified": entry["last_modified"],
            "retrieved_at": entry["retrieved_at"],
            "licence": NLOD_2_0,
            "licence_basis": licence_basis(entry["filename"]),
        }
        for entry in manifest["lovdata"]
    ]


def _sanctioned(laws: list[Entry]) -> dict[str, list[Entry]]:
    found: dict[str, list[Entry]] = {}
    for law in laws:
        if law["law_decision"]["status"] == "attested":
            found.setdefault(decision_key(law["law_decision"]["decision"]), []).append(law)
    return found


def _publications(
    cache: Path, manifest: Manifest, decisions: list[LawDecision]
) -> dict[str, frozenset[str] | None]:
    sessions = sorted({decision.session_id for decision in decisions})
    return {s: parsed_listing(cache, manifest, "publikasjoner", s) for s in sessions}


def schema_version_of(options: BuildOptions) -> str:
    """The contract a build writes: 1.0.0-rc unless research or 2.0.0-rc is asked for."""
    if options.contract not in (None, RC2_SCHEMA_VERSION):
        raise CrosswalkError(f"no build writes contract {options.contract}")
    if options.contract is not None and options.besl_o:
        raise CrosswalkError("a research build writes 2.0.0-research, never another contract")
    if options.besl_o:
        return RESEARCH_SCHEMA_VERSION
    return options.contract or SCHEMA_VERSION


def _reads_besl_o(manifest: Manifest, options: BuildOptions, version: str) -> bool:
    if options.besl_o:
        _require_besl_o_sources(manifest)
        return True
    return version == RC2_SCHEMA_VERSION and has_besl_o_sources(manifest)


def derive_records(cache: Path, manifest: Manifest, options: BuildOptions) -> list[Record]:
    """Revision-1 records of every act in scope, attested or not: no act is dropped."""
    law_ids, lovverk_commit = _scope(manifest, options)
    version = schema_version_of(options)
    besl_o = _reads_besl_o(manifest, options, version)
    laws = law_records(cache, manifest["lovdata"], law_ids, innst_o=besl_o)
    decisions = cited_decisions(laws)
    found = [discovery_record(cache, manifest, decision) for decision in decisions]
    attach_discovery(laws, found)
    if besl_o:
        _attach_besl_o(cache, manifest, laws, version)
    ctx = Context(
        pins=archive_pins(manifest),
        commits=(lovverk_commit, options.producer_commit),
        sanctioned=_sanctioned(laws),
        discoveries={decision_key(d["decision"]): d for d in found},
        publications=_publications(cache, manifest, decisions),
        schema_version=version,
    )
    return [build_record(law, ctx) for law in laws]


def _attach_besl_o(cache: Path, manifest: Manifest, laws: list[Entry], version: str) -> None:
    """Besl. O. chains; under 2.0.0-rc also the #1405 reading and the second confirmation."""
    if version != RC2_SCHEMA_VERSION:
        attach_besl_o(cache, manifest, laws, RESEARCH_READER)
        return
    attach_besl_o(cache, manifest, laws, RELEASE_READER)
    attach_confirmations(cache, manifest, laws)


def has_besl_o_sources(manifest: Manifest) -> bool:
    return "besl_o" in (manifest.get("scope") or {}).get("decision_kinds", ())


def _require_besl_o_sources(manifest: Manifest) -> None:
    if not has_besl_o_sources(manifest):
        raise CrosswalkError("this capture holds no Besl. O. sources: recapture it with --besl-o")


def substance(record: Record) -> str:
    """What a record says, without its revision, pins or capture-specific bytes and times.

    ``release_state`` is the gate's verdict, not the record's content: a rebuild that
    reads the same evidence must not append a research_only revision over a candidate.
    """
    kept = copy.deepcopy(canonical_record(record))
    for name in ("record_revision", "observed_on", "source_pins", "release_state"):
        kept.pop(name, None)
    for item in kept.get("evidence", []):
        for name in _VOLATILE_EVIDENCE:
            item.pop(name, None)
    return canonical_json(kept)


def append_revisions(fresh: list[Record], previous: list[Record]) -> list[Record]:
    """Previous revisions untouched; a changed act gets the next revision, an unchanged none."""
    latest: dict[str, Record] = {}
    for record in previous:
        current = latest.get(record["amending_lov_id"])
        if current is None or record["record_revision"] > current["record_revision"]:
            latest[record["amending_lov_id"]] = record
    appended = []
    for record in fresh:
        last = latest.get(record["amending_lov_id"])
        if last is not None and substance(last) == substance(record):
            continue
        revision = 1 if last is None else last["record_revision"] + 1
        appended.append({**record, "record_revision": revision})
    return previous + appended


def build(cache: Path, options: BuildOptions) -> bytes:
    """The canonical JSONL of the whole history after this capture, validated before return."""
    previous = parse_records(options.previous) if options.previous is not None else []
    validate_records(previous)
    records = append_revisions(derive_records(cache, load_manifest(cache), options), previous)
    validate_records(records)
    return serialize_records(records)
