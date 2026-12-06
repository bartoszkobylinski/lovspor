"""A check with a capture compares each record's verdict with its rebuild (#1139, #1047).

Reproduced evidence is not a reproduced verdict: a record can cite exactly the
evidence the capture yields and still name another Lovvedtak, another status or
another reason. With a capture, every check (not only ``--strict``) compares the
substance of each current record with the record rebuilt from that capture, the
same ``substance`` the build uses to decide whether a revision is new.
"""

import shutil
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from pytest_httpx import HTTPXMock

from lovspor.crosswalk import capture as cap
from lovspor.crosswalk.build import BuildOptions, build
from lovspor.crosswalk.cache import load_manifest, write_manifest
from lovspor.crosswalk.canonical import parse_records, serialize_records
from lovspor.crosswalk.check import check, require_passed
from lovspor.crosswalk.errors import CrosswalkContractError
from tests.unit.crosswalk_support import (
    API,
    COMMIT,
    PRODUCER,
    FakeClock,
    make_capture,
    saker,
    tar_bytes,
)

OPTIONS = BuildOptions(producer_commit=PRODUCER)
AMBIGUOUS = "LOV-2023-01-01-6"
ATTESTED = "LOV-2022-06-17-63"
SHARED_SAK = "LOV-2025-04-25-13"
SOLE_FOR_LAW = "LOV-2003-01-10-3"
SOLE_FOR_MEMBER = "lti/2003/sf-20030110-0003.xml"


@pytest.fixture
def capture_dir(tmp_path: Path, httpx_mock: HTTPXMock) -> Path:
    return make_capture(tmp_path, httpx_mock)


@pytest.fixture
def built(capture_dir: Path) -> bytes:
    return build(capture_dir, OPTIONS)


def _changed(data: bytes, law_id: str, **fields: Any) -> bytes:
    records = parse_records(data)
    record = next(r for r in records if r["amending_lov_id"] == law_id)
    record.update(fields)
    return serialize_records(records)


def _record(data: bytes, law_id: str) -> dict[str, Any]:
    return next(r for r in parse_records(data) if r["amending_lov_id"] == law_id)


def _problem(law_id: str, *fields: str) -> str:
    return f"{law_id}: record differs from its rebuild from the capture in {', '.join(fields)}"


# --- #1047: the decision is part of the verdict -----------------------------------


def test_a_changed_decision_number_with_its_evidence_kept_is_a_problem(
    built: bytes, capture_dir: Path
) -> None:
    decision = {**_record(built, ATTESTED)["decision"], "number": 9999}
    data = _changed(built, ATTESTED, decision=decision)
    report = check(data, cache=capture_dir)
    assert report.problems == [_problem(ATTESTED, "decision")]
    assert report.unverified == report.drifted == []
    with pytest.raises(CrosswalkContractError):
        require_passed(report)


def test_a_changed_decision_is_not_a_problem_without_a_capture(built: bytes) -> None:
    decision = {**_record(built, ATTESTED)["decision"], "number": 9999}
    assert check(_changed(built, ATTESTED, decision=decision)).passed


# --- #1139: a non-attested verdict is compared too --------------------------------


def _unresolved(data: bytes, law_id: str) -> bytes:
    edge = {**_record(data, law_id)["edge_status"], "decision_case": "unresolved"}
    return _changed(
        data,
        law_id,
        status="unresolved",
        edge_status=edge,
        reason="no sak found",
        reason_code="case_not_found",
    )


def test_ambiguous_swapped_for_unresolved_is_a_problem(built: bytes, capture_dir: Path) -> None:
    report = check(_unresolved(built, AMBIGUOUS), cache=capture_dir)
    assert report.problems == [
        _problem(AMBIGUOUS, "edge_status", "reason", "reason_code", "status")
    ]


def _without_candidates(capture_dir: Path, tmp_path: Path) -> Path:
    """A copy of the capture whose 2022-2023 saker list types no Lovvedtak 8."""
    copy = tmp_path / "no-candidates"
    shutil.copytree(capture_dir, copy)
    manifest = load_manifest(copy)
    entry = next(
        item
        for item in manifest["stortinget"]
        if (item["stage"], item["kind"], item["key"]) == ("discovery", "saker", "2022-2023")
    )
    body = saker((90001, "Lovvedtak 7 (2022-2023)"))
    (copy / entry["path"]).write_bytes(body)
    entry["sha256"] = sha256(body).hexdigest()
    write_manifest(copy, manifest)
    return copy


def test_unresolved_swapped_for_ambiguous_is_a_problem(
    built: bytes, capture_dir: Path, tmp_path: Path
) -> None:
    elsewhere = build(_without_candidates(capture_dir, tmp_path), OPTIONS)
    assert _record(elsewhere, AMBIGUOUS)["status"] == "unresolved"
    assert check(elsewhere, cache=_without_candidates(capture_dir, tmp_path / "b")).passed
    report = check(elsewhere, cache=capture_dir)
    assert report.problems == [
        _problem(AMBIGUOUS, "edge_status", "reason", "reason_code", "status")
    ]


def test_a_changed_reason_alone_is_a_problem(built: bytes, capture_dir: Path) -> None:
    data = _changed(built, AMBIGUOUS, reason="typed in saker [90002]")
    assert check(data, cache=capture_dir).problems == [_problem(AMBIGUOUS, "reason")]


def _one_sanction(data: bytes) -> bytes:
    events = _record(data, SHARED_SAK)["sanction_events"]
    assert len(events) == 2
    return _changed(data, SHARED_SAK, sanction_events=events[:1])


def test_changed_sanction_events_are_a_problem(built: bytes, capture_dir: Path) -> None:
    problems = check(_one_sanction(built), cache=capture_dir).problems
    assert problems == [_problem(SHARED_SAK, "sanction_events")]


def test_every_differing_record_is_named_in_order(built: bytes, capture_dir: Path) -> None:
    data = _one_sanction(_unresolved(built, AMBIGUOUS))
    assert check(data, cache=capture_dir).problems == [
        _problem(AMBIGUOUS, "edge_status", "reason", "reason_code", "status"),
        _problem(SHARED_SAK, "sanction_events"),
    ]


def test_a_changed_identity_keeps_its_own_problem(built: bytes, capture_dir: Path) -> None:
    records = parse_records(built)
    record = next(r for r in records if r["amending_lov_id"] == ATTESTED)
    record["evidence"][0]["parsed_identity_sha256"] = "f" * 64
    assert check(serialize_records(records), cache=capture_dir).problems == [
        f"{ATTESTED}: evidence identities are not reproduced from the capture"
    ]


def test_identity_mismatch_takes_precedence_over_changed_substance(
    built: bytes, capture_dir: Path
) -> None:
    records = parse_records(built)
    record = next(r for r in records if r["amending_lov_id"] == ATTESTED)
    record["evidence"][0]["parsed_identity_sha256"] = "f" * 64
    record["decision"]["number"] = 9999
    report = check(serialize_records(records), cache=capture_dir)
    assert report.problems == [
        f"{ATTESTED}: evidence identities are not reproduced from the capture"
    ]
    assert report.unverified == report.drifted == []


def test_changed_substance_takes_precedence_over_byte_drift(
    built: bytes, capture_dir: Path
) -> None:
    records = parse_records(built)
    record = next(r for r in records if r["amending_lov_id"] == ATTESTED)
    record["evidence"][0]["body_sha256"] = "f" * 64
    record["decision"]["number"] = 9999
    report = check(serialize_records(records), cache=capture_dir)
    assert report.problems == [_problem(ATTESTED, "decision")]
    assert report.unverified == report.drifted == []


# --- what the comparison leaves alone ---------------------------------------------


def test_a_fresh_build_has_no_verdict_problem(built: bytes, capture_dir: Path) -> None:
    report = check(built, cache=capture_dir)
    assert (report.problems, report.unverified, report.drifted) == ([], [], [])


def test_another_producer_commit_is_not_a_problem(capture_dir: Path) -> None:
    other = build(capture_dir, BuildOptions(producer_commit="c" * 40))
    report = check(other, cache=capture_dir)
    assert (report.problems, report.unverified, report.drifted) == ([], [], [])


def test_byte_drift_stays_drift_not_a_verdict_problem(built: bytes, capture_dir: Path) -> None:
    records = parse_records(built)
    record = next(r for r in records if r["amending_lov_id"] == ATTESTED)
    record["evidence"][0]["body_sha256"] = "f" * 64
    report = check(serialize_records(records), cache=capture_dir)
    assert (report.problems, report.drifted) == ([], [ATTESTED])


# --- #1093: an act whose only member is a regulation ------------------------------


def _regulation() -> bytes:
    return (
        b'<html lang="no"><body><header class="documentHeader"><dl>'
        b'<dd class="legacyID">FOR-2003-01-10-3</dd>'
        b'<dd class="dokid">LTI/forskrift/2003-01-10-3</dd>'
        b'<dd class="miscInformation">Hjemmel: lov.</dd>'
        b'<dd class="refid">forskrift/2003-01-10-3</dd>'
        b"</dl></header></body></html>"
    )


def _sole_regulation_capture(tmp_path: Path, httpx_mock: HTTPXMock) -> Path:
    archives = {
        "lovtidend-avd1-2001-2025.tar.bz2": tar_bytes({SOLE_FOR_MEMBER: _regulation()}),
        "lovtidend-avd1-2026.tar.bz2": tar_bytes({}),
    }
    listing = [
        {
            "filename": n,
            "description": "d",
            "sizeBytes": len(b),
            "lastModified": "2026-10-01T00:00:00Z",
        }
        for n, b in archives.items()
    ]
    httpx_mock.add_response(url=f"{API}/list", json=listing)
    for name, body in archives.items():
        httpx_mock.add_response(url=f"{API}/get/{name}", content=body)
    clock = FakeClock()
    pacer = cap.Pacer(tmp_path / "progress.log", clock=clock, sleep=clock.sleep)
    cache = tmp_path / "sole-regulation"
    cap.capture(cache, [SOLE_FOR_LAW], COMMIT, cap.Sources(pacer=pacer))
    return cache


def test_a_verdict_with_no_evidence_on_either_side_is_still_compared(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    """The record the pre-#1059 build wrote for this capture: no evidence, another reason.

    Before the #1059 member filter the regulation was read as the act and refused
    as an identity mismatch; today it is no member at all. Both sides cite no
    evidence, so only the verdict can tell them apart.
    """
    cache = _sole_regulation_capture(tmp_path, httpx_mock)
    data = build(cache, OPTIONS)
    assert _record(data, SOLE_FOR_LAW)["evidence"] == []
    assert check(data, cache=cache).passed
    before = _changed(
        data,
        SOLE_FOR_LAW,
        reason=f"ParseError: Lovdata law identity mismatch: {SOLE_FOR_MEMBER}",
        reason_code="source_unreadable",
    )
    assert check(before, cache=cache).problems == [_problem(SOLE_FOR_LAW, "reason", "reason_code")]
