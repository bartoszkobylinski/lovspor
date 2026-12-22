"""The 1.0.0-rc crosswalk contract: JSON Schema plus the producer invariants (#610).

The schema (`legislative-crosswalk-1.0.0-rc.schema.json`, shipped in this package)
holds what JSON Schema can say. The invariants below are the cross-field and
cross-record rules of proposal item l that it cannot: they run only on a record
the schema accepted, because each assumes the structure the schema guarantees.
Nothing here reads bytes or the network; provenance against cached bytes is the
check stage's work.
"""

import json
import re
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, date, datetime
from functools import cache
from importlib.resources import files
from typing import Any
from urllib.parse import parse_qs, urlsplit

from jsonschema import Draft202012Validator, FormatChecker

from lovspor.crosswalk.canonical import Record, record_key
from lovspor.crosswalk.errors import CrosswalkContractError, CrosswalkError
from lovspor.lagting_agenda import LAGTING_AGENDA_PARSER_VERSION, LAGTING_MEETINGS_PARSER_VERSION
from lovspor.legislative_chain import (
    CHAIN_PARSER_VERSION,
    ODELSTING_PARSER_VERSION,
    member_names_law,
)
from lovspor.stortinget_besl_o import BESL_O_CASE_PARSER_VERSION, BESL_O_COMPETITOR_PARSER_VERSION
from lovspor.stortinget_case_source import SAK_PARSER_VERSION
from lovspor.stortinget_discovery import DISCOVERY_PARSER_VERSION, previous_session

SCHEMA_VERSION = "1.0.0-rc"
SCHEMA_RESOURCE = "legislative-crosswalk-1.0.0-rc.schema.json"
# E18, P1: attested Besl. O. chains break two promises of 1.0.0-rc (a besl_o
# decision is never attested; an attested case rests on the Lovvedtak list), so
# they get a separate major version that is research only and never released.
RESEARCH_SCHEMA_VERSION = "2.0.0-research"
# E19.01: the release contract that admits both decision kinds. A new file, never
# 2.0.0-research renamed: research stays refused by every release path.
RC2_SCHEMA_VERSION = "2.0.0-rc"
SCHEMA_RESOURCES = {
    SCHEMA_VERSION: SCHEMA_RESOURCE,
    RESEARCH_SCHEMA_VERSION: "legislative-crosswalk-2.0.0-research.schema.json",
    RC2_SCHEMA_VERSION: "legislative-crosswalk-2.0.0-rc.schema.json",
}
RELEASE_SCHEMA_VERSIONS = frozenset({SCHEMA_VERSION, RC2_SCHEMA_VERSION})
ARCHIVE_URL = "https://api.lovdata.no/v1/publicData/get/{}"
_MEMBER_ID = re.compile(r"(?P<archive>[^!]+)!(?P<member>[^!]+)")


@cache
def schema(version: str = SCHEMA_VERSION) -> dict[str, Any]:
    resource = SCHEMA_RESOURCES[version]
    text = files("lovspor.crosswalk").joinpath(resource).read_text(encoding="utf-8")
    loaded: dict[str, Any] = json.loads(text)
    return loaded


# The patterns fix the shape; these checkers refuse a shape that names no real
# instant (2026-02-30, 24:00), so a bad date is a contract problem, never a ValueError.
# Python 3.14 reads 24:00 as the next midnight, so the parsed instant must print
# back to the stamp's own date and time.
_FORMATS = FormatChecker(formats=())


@_FORMATS.checks("date-time", raises=ValueError)
def _instant(value: object) -> bool:
    return not isinstance(value, str) or _names_itself(value)


def _names_itself(stamp: str) -> bool:
    return datetime.fromisoformat(stamp).strftime("%Y-%m-%dT%H:%M:%S") == stamp[:19]


@_FORMATS.checks("date", raises=ValueError)
def _day(value: object) -> bool:
    return not isinstance(value, str) or bool(date.fromisoformat(value))


@cache
def _validator(version: str = SCHEMA_VERSION) -> Draft202012Validator:
    Draft202012Validator.check_schema(schema(version))
    return Draft202012Validator(schema(version), format_checker=_FORMATS)


def _schema_version(record: object) -> str:
    """The schema a record names; any other value is judged, and refused, by 1.0.0-rc."""
    named = record.get("schema_version") if isinstance(record, dict) else None
    # A list or dict is unhashable: test the type before the membership.
    if isinstance(named, str) and named in SCHEMA_RESOURCES:
        return named
    return SCHEMA_VERSION


def schema_problems(record: object) -> list[str]:
    errors = _validator(_schema_version(record)).iter_errors(record)
    found = {
        f"/{'/'.join(str(p) for p in error.absolute_path)}: {error.message}" for error in errors
    }
    return sorted(found)


def _query(url: str) -> dict[str, list[str]]:
    return parse_qs(urlsplit(url).query, keep_blank_values=True)


def _by_role(record: Record, role: str) -> list[Record]:
    return [item for item in record["evidence"] if item["role"] == role]


def _sanctioned_law(record: Record) -> list[str]:
    """Invariant 1: an attested law -> decision edge names the amending act as sanctioned."""
    if record["edge_status"]["law_decision"] != "attested":
        return []
    laws = {event["law_id"] for event in record["sanction_events"]}
    return [] if record["amending_lov_id"] in laws else ["amending law is not a sanction event"]


def _sanction_links(record: Record) -> list[str]:
    """Invariant 2: one event per law; a correction names another event of the record."""
    laws = [event["law_id"] for event in record["sanction_events"]]
    problems = ["two sanction events share a law_id"] if len(laws) != len(set(laws)) else []
    for event in record["sanction_events"]:
        target = event.get("corrects_law_id")
        if target is not None and (target == event["law_id"] or target not in laws):
            problems.append(f"corrects_law_id {target} names no other event of the record")
    return problems


def _case_named(record: Record) -> list[str]:
    """Invariant 3: case evidence is the record's own sak, by URL and by upstream id."""
    problems = []
    for item in _by_role(record, "decision_case"):
        wanted = str(record["sak_id"])
        if (
            _query(item["source_url"]) != {"sakid": [wanted]}
            or item["upstream_id"] != f"sak/{wanted}"
        ):
            problems.append(f"decision_case evidence {item['upstream_id']} is not sak {wanted}")
    return problems


def _publication_named(record: Record) -> list[str]:
    """The publication list read is the decision's own session's Lovvedtak list."""
    decision = record["decision"]
    problems = []
    for item in _by_role(record, "decision_publication"):
        session = decision["session_id"] if decision else None
        expected = {"publikasjontype": ["lovvedtak"], "sesjonid": [str(session)]}
        if (
            _query(item["source_url"]) != expected
            or item["upstream_id"] != f"publikasjoner/{session}"
        ):
            problems.append(f"decision_publication {item['upstream_id']} is not session {session}")
    return problems


def _hint_named(record: Record) -> list[str]:
    """A decision hint is the saker listing of the decision session or the one before."""
    decision, problems = record["decision"], []
    sessions = (
        {decision["session_id"], previous_session(decision["session_id"])} if decision else set()
    )
    for item in _by_role(record, "decision_hint"):
        named = item["upstream_id"].removeprefix("saker/")
        if (
            named not in sessions
            or item["upstream_id"] != f"saker/{named}"
            or _query(item["source_url"]) != {"sesjonid": [named]}
        ):
            problems.append(
                f"decision_hint {item['upstream_id']} is not a saker listing of the decision"
            )
    return problems


def archive_member(upstream_id: str) -> tuple[str, str] | None:
    """`(archive, member)` of an `<archive>!<member>` upstream id; None for a sak or list."""
    match = _MEMBER_ID.fullmatch(upstream_id)
    return (match["archive"], match["member"]) if match else None


def _pinned_archives(record: Record) -> set[str]:
    return {pin["source_url"] for pin in record["source_pins"]["lovdata_archives"]}


def _archives_pinned(record: Record) -> list[str]:
    """Invariant 4: every archive a record cites is pinned, by the URL that names it."""
    pinned, problems = _pinned_archives(record), []
    for item in record["evidence"]:
        cited = archive_member(item["upstream_id"])
        if cited and (
            item["source_url"] != ARCHIVE_URL.format(cited[0]) or item["source_url"] not in pinned
        ):
            problems.append(f"evidence {item['upstream_id']} cites an archive that is not pinned")
    for event in record["sanction_events"]:
        if event["source_url"] not in pinned:
            problems.append(f"sanction event {event['law_id']} cites an archive that is not pinned")
    return problems


def _law_member(record: Record) -> list[str]:
    """Law identity evidence is the amending act's own Lovtidend document."""
    law_id, problems = record["amending_lov_id"], []
    for item in _by_role(record, "law_identity") + _by_role(record, "law_decision_pair"):
        cited = archive_member(item["upstream_id"])
        if cited is None or not member_names_law(cited[1], law_id):
            problems.append(f"evidence {item['upstream_id']} is not the document of {law_id}")
    return problems


def _one_parser_per_role(record: Record) -> list[str]:
    """Invariant 5: an edge's evidence never mixes parser versions."""
    versions: dict[str, set[str]] = defaultdict(set)
    for item in record["evidence"]:
        versions[item["role"]].add(item["parser_version"])
    return [
        f"{role} evidence mixes parser versions"
        for role, v in sorted(versions.items())
        if len(v) > 1
    ]


def _utc_date(stamp: str) -> str:
    return datetime.fromisoformat(stamp).astimezone(UTC).date().isoformat()


def _observed_on(record: Record) -> list[str]:
    """`observed_on` is the UTC date of the latest capture the record rests on: no wall clock."""
    stamps = [item["retrieved_at"] for item in record["evidence"]]
    stamps += [pin["retrieved_at"] for pin in record["source_pins"]["lovdata_archives"]]
    latest = max((_utc_date(stamp) for stamp in stamps), default=None)
    if latest is None or record["observed_on"] == latest:
        return []
    return [f"observed_on {record['observed_on']} is not the latest capture date {latest}"]


_INVARIANTS = (
    _sanctioned_law,
    _sanction_links,
    _case_named,
    _publication_named,
    _hint_named,
    _archives_pinned,
    _law_member,
    _one_parser_per_role,
    _observed_on,
)


# 2.0.0-rc binds each evidence role to the one parser that reads it for the
# decision's kind; a role absent here is not evidence of that kind at all.
RC2_PARSERS = {
    "lovvedtak": {
        "law_identity": CHAIN_PARSER_VERSION,
        "law_decision_pair": CHAIN_PARSER_VERSION,
        "decision_publication": DISCOVERY_PARSER_VERSION,
        "decision_case": SAK_PARSER_VERSION,
    },
    "besl_o": {
        "law_identity": CHAIN_PARSER_VERSION,
        "law_decision_pair": ODELSTING_PARSER_VERSION,
        "decision_hint": BESL_O_COMPETITOR_PARSER_VERSION,
        "decision_case": BESL_O_CASE_PARSER_VERSION,
        "confirmation_session": LAGTING_MEETINGS_PARSER_VERSION,
        "decision_confirmation": LAGTING_AGENDA_PARSER_VERSION,
    },
    None: {"law_identity": CHAIN_PARSER_VERSION},
}


def _kind(record: Record) -> str | None:
    decision = record["decision"]
    return str(decision["kind"]) if decision else None


def _parsers_bound(record: Record) -> list[str]:
    """2.0.0-rc: every evidence item is read by its kind's parser for that role."""
    bound = RC2_PARSERS[_kind(record)]
    return [
        f"{item['role']} evidence by {item['parser_version']} is not {_kind(record)} evidence"
        for item in record["evidence"]
        if item["role"] != "correction" and bound.get(item["role"]) != item["parser_version"]
    ]


def _hint_sessions(record: Record) -> list[str]:
    """2.0.0-rc: an attested Besl. O. case rests on both listings, S and the session before."""
    if _kind(record) != "besl_o" or record["edge_status"]["decision_case"] != "attested":
        return []
    session = record["decision"]["session_id"]
    wanted = sorted(f"saker/{s}" for s in (session, previous_session(session)))
    read = sorted(item["upstream_id"] for item in _by_role(record, "decision_hint"))
    return [] if read == wanted else [f"decision_hint evidence {read} is not {wanted}"]


def _confirmation_session(record: Record) -> list[str]:
    """2.0.0-rc: the second confirmation's completeness is that of the decision session."""
    found = [item["upstream_id"] for item in _by_role(record, "confirmation_session")]
    if not found:
        return []
    wanted = f"moter/{record['decision']['session_id']}"
    return [] if found == [wanted] else [f"confirmation_session evidence {found} is not {wanted}"]


_LAGTING_QUERY = {
    "confirmation_session": ("moter/", "sesjonid"),
    "decision_confirmation": ("dagsorden/", "moteid"),
}


def _lagting_named(record: Record) -> list[str]:
    """2.0.0-rc: a Lagting listing or agenda URL names what its upstream id names."""
    problems = []
    for item in record["evidence"]:
        named = _LAGTING_QUERY.get(item["role"])
        if named is None:
            continue
        prefix, field = named
        wanted = item["upstream_id"].removeprefix(prefix)
        if _query(item["source_url"]) != {field: [wanted]}:
            problems.append(f"{item['role']} {item['upstream_id']} is not its URL's {field}")
    return problems


_RC2_INVARIANTS = (_parsers_bound, _hint_sessions, _confirmation_session, _lagting_named)


def rc2_problems(record: Record) -> list[str]:
    """The release invariants 2.0.0-rc adds; none for a record of another schema."""
    if record.get("schema_version") != RC2_SCHEMA_VERSION:
        return []
    return [problem for check in _RC2_INVARIANTS for problem in check(record)]


def record_problems(record: object) -> list[str]:
    """Schema problems; and only when there are none, the invariant problems."""
    found = schema_problems(record)
    if found or not isinstance(record, dict):
        return found
    return [problem for check in _INVARIANTS for problem in check(record)] + rc2_problems(record)


def history_problems(records: Iterable[Record]) -> list[str]:
    """Invariant 6: per law, revisions are 1..n without gaps and never repeated."""
    revisions: dict[str, list[int]] = defaultdict(list)
    for record in records:
        law_id, revision = record_key(record)
        revisions[law_id].append(revision)
    return [
        f"{law_id}: revisions {sorted(found)} are not 1..{len(found)} without repeats"
        for law_id, found in sorted(revisions.items())
        if sorted(found) != list(range(1, len(found) + 1))
    ]


def _label(record: object) -> str:
    if not isinstance(record, dict):
        return "record"
    return f"{record.get('amending_lov_id')}@{record.get('record_revision')}"


def validate_records(records: list[Record]) -> None:
    """Raise with every problem of every record, then the history problems."""
    problems = [
        f"{_label(record)}: {problem}" for record in records for problem in record_problems(record)
    ]
    if not problems:
        problems = _mixed_versions(records) + history_problems(records)
    if problems:
        raise CrosswalkContractError(problems)


def _mixed_versions(records: list[Record]) -> list[str]:
    versions = sorted({str(record.get("schema_version")) for record in records})
    return [f"records mix schema versions {versions}"] if len(versions) > 1 else []


def require_release_schema(records: list[Record]) -> None:
    """Release tooling reads the release contracts only: research is never a candidate."""
    others = sorted({str(r.get("schema_version")) for r in records} - RELEASE_SCHEMA_VERSIONS)
    if others:
        raise CrosswalkError(f"schema {others} is research only and never a release candidate")
