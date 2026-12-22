"""The release-candidate gate: deliberately separate and explicit (#610, P4, rulings R1, R2).

The build never promotes anything. This gate promotes only when an approval
file exists that the owner wrote for these exact input bytes (by SHA-256), with
R1 ruled `approved`. It never writes, edits or infers an approval. Then:

- a record is promoted only when the file passes `check` against the capture;
- the record is attested, active and reproduced from the cached bytes;
- every archive its evidence and sanction events cite has a licence basis the
  rulings accept: `stated_for_file` and `stated_for_dataset` (ADR-0021) always,
  `stated_for_endpoint` only when R2 is `approved`, and `inferred_same_dataset`
  never;
- every member it cites from a `stated_for_dataset` archive lies in that
  archive's Avdeling I year, where the dataset-level basis holds;
- it carries no correction (R4 is BLOCKED).

Promotion appends a new revision with `release_state: release_candidate` and
rewrites nothing. Every other record stays `research_only`. There is no
`released` state; publication is outside this tool.
"""

import json
from datetime import date
from hashlib import sha256
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from lovspor.crosswalk.besl_o_gate import Consent, besl_o_ineligibility
from lovspor.crosswalk.besl_o_ruling import pinned
from lovspor.crosswalk.canonical import Record, serialize_records
from lovspor.crosswalk.check import CheckReport, check, current_records, require_passed
from lovspor.crosswalk.composition import Source, require_baseline
from lovspor.crosswalk.contract import (
    ARCHIVE_URL,
    archive_member,
    rc2_problems,
    require_release_schema,
    validate_records,
)
from lovspor.crosswalk.errors import CrosswalkError
from lovspor.crosswalk.rights import (
    STATED_FOR_DATASET,
    STATED_FOR_ENDPOINT,
    STATED_FOR_FILE,
    within_dataset,
)


class Approval(BaseModel):
    """The owner's approval of one input file. Written by the owner, never by this tool."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    input_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    approved_by: str = Field(min_length=1)
    approved_on: date
    r1: Literal["approved"] = Field(alias="R1")
    r2: Literal["approved", "rejected"] = Field(alias="R2")


class BeslOApproval(Approval):
    """A 2.0.0-rc approval that also signs the pinned Besl. O. ruling (ADR-0032 C2).

    The five fields of `Approval` are unchanged; a 1.0.0-rc input refuses this model.
    """

    besl_o_ruling_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise CrosswalkError("approval refused: a field is named twice")
    return dict(pairs)


def parse_approval(raw: bytes) -> Approval:
    """The five-field approval, or the 2.0.0-rc one when it names a Besl. O. ruling.

    The 2.0.0-rc approval is read refusing a field named twice; the 1.0.0-rc path is
    the one RC 1518 was approved under, unchanged.
    """
    if b'"besl_o_ruling_sha256"' not in raw:
        return Approval.model_validate_json(raw)
    try:
        json.loads(raw, object_pairs_hook=_unique_keys)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise CrosswalkError("approval refused: not JSON") from exc
    return BeslOApproval.model_validate_json(raw)


def consent_of(approval: Approval) -> Consent:
    """The ruling pinned in this code and the ruling digest the approval signed, if any."""
    return Consent(pinned(), getattr(approval, "besl_o_ruling_sha256", None))


UNRULED = Consent(None, None)


def accepted_bases(approval: Approval) -> frozenset[str]:
    """R2 rules only the endpoint statement; the dataset-level basis rests on ADR-0021."""
    if approval.r2 == "approved":
        return frozenset({STATED_FOR_FILE, STATED_FOR_DATASET, STATED_FOR_ENDPOINT})
    return frozenset({STATED_FOR_FILE, STATED_FOR_DATASET})


def cited_archives(record: Record) -> set[str]:
    """Archive URLs the record's evidence and sanction events rest on, not merely pins."""
    cited = {e["source_url"] for e in record["sanction_events"]}
    for item in record["evidence"]:
        found = archive_member(item["upstream_id"])
        if found is not None:
            cited.add(ARCHIVE_URL.format(found[0]))
        elif "!" in item["upstream_id"]:
            raise CrosswalkError(f"malformed archive member id: {item['upstream_id']}")
    return cited


def ineligibility(record: Record, bases: frozenset[str], consent: Consent = UNRULED) -> str | None:
    """Why a current record stays research_only, or None when it may be promoted."""
    if record["release_state"] != "research_only":
        return "already a release candidate"
    if record["status"] != "attested" or record["record_state"] != "active":
        return "not an active attested record"
    return _source_ineligibility(record, bases) or besl_o_ineligibility(record, consent)


def _source_ineligibility(record: Record, bases: frozenset[str]) -> str | None:
    """The rest of the rules, in the same order for every contract and decision kind."""
    if any(item["role"] == "correction" for item in record["evidence"]):
        return "carries a correction (R4 is blocked)"
    pins = {p["source_url"]: p["licence_basis"] for p in record["source_pins"]["lovdata_archives"]}
    if any(pins.get(url) not in bases for url in cited_archives(record)):
        return "rests on an archive whose licence basis is not accepted"
    if not all(within_dataset(*found) for found in _cited_members(record)):
        return "cites a member outside its archive's dataset"
    return "breaks a 2.0.0-rc release invariant" if rc2_problems(record) else None


def _cited_members(record: Record) -> list[tuple[str, str]]:
    found = (archive_member(item["upstream_id"]) for item in record["evidence"])
    return [member for member in found if member is not None]


def _unproven(report: CheckReport, law_id: str) -> str | None:
    if law_id in report.unverified:
        return "not reproduced from the capture"
    if law_id in report.drifted:
        return "raw bytes are not those of this capture"
    return None


def _promotions(
    report: CheckReport, bases: frozenset[str], consent: Consent
) -> tuple[list[Record], dict[str, int]]:
    appended, counts = [], {"promoted": 0}
    for law_id, record in sorted(current_records(report.records).items()):
        why = _unproven(report, law_id) or ineligibility(record, bases, consent)
        if why is not None:
            counts[why] = counts.get(why, 0) + 1
            continue
        revision = record["record_revision"] + 1
        appended.append(
            {**record, "release_state": "release_candidate", "record_revision": revision}
        )
        counts["promoted"] += 1
    return appended, counts


def _require_research_input(records: list[Record]) -> None:
    """A 2.0.0-rc input is research_only throughout: a carried candidate was never approved."""
    if any(r["schema_version"] == "2.0.0-rc" for r in records) and any(
        r["release_state"] != "research_only" for r in records
    ):
        raise CrosswalkError("a 2.0.0-rc input to the gate holds research_only records only")


def _require_five_fields(records: list[Record], approval: Approval) -> None:
    if isinstance(approval, BeslOApproval) and any(
        r["schema_version"] != "2.0.0-rc" for r in records
    ):
        raise CrosswalkError("an approval of a 1.0.0-rc input has exactly five fields")


def promote(data: bytes, approval: Approval, cache: Source) -> tuple[bytes, dict[str, int]]:
    """The input plus one promoted revision per eligible record; counts per outcome."""
    if sha256(data).hexdigest() != approval.input_sha256:
        raise CrosswalkError("the approval names other bytes than this input")
    report = check(data, cache=cache)
    require_passed(report)
    require_release_schema(report.records)
    require_baseline(report.records, cache)
    _require_five_fields(report.records, approval)
    _require_research_input(report.records)
    appended, counts = _promotions(report, accepted_bases(approval), consent_of(approval))
    records = report.records + appended
    validate_records(records)
    return serialize_records(records), counts
