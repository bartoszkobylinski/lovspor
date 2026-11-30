"""#1069: a decision_hint's parsed identity is what the listing proposed, not the request key.

Each `decision_hint` evidence item names a saker listing of the decision session or
the one before. Its `parsed_identity_sha256` must change with the cases that
listing's own `henvisning` items propose for the header's Innst. O., and with
nothing else: reordering or repeating an item keeps it, a different proposal
changes it. Raw bytes stay pinned by `body_sha256`. A listing that does not parse
gives no hint at all, and correcting the identity changes no outcome.
"""

from pathlib import Path
from typing import Any

import pytest
from pytest_httpx import HTTPXMock

from lovspor.crosswalk import capture as cap
from lovspor.crosswalk.build import BuildOptions, build
from lovspor.crosswalk.canonical import parse_records
from lovspor.crosswalk.check import check, require_reproduced
from lovspor.crosswalk.identity import identity_sha256
from tests.unit.crosswalk_besl_o_support import (
    EXPECTED,
    LAWS,
    besl_sak,
    cases,
    listings,
    mock_besl_o_scenario,
)
from tests.unit.crosswalk_support import COMMIT, EKSPORT, PRODUCER, FakeClock, saker

ACT = "LOV-2002-06-07-18"
INNST = [{"session_id": "2001-2002", "number": 30}]
SAKER = f"{EKSPORT}/saker?sesjonid="
CASE = f"{EKSPORT}/sak?sakid="
ONE = (23063, "Ot.prp. nr. 35 (2001-2002), Innst. O. nr. 30 (2001-2002)")
OTHER = (23064, "Innst. O. nr. 31 (2001-2002)")
EXTRA = (23065, "Innst. O. nr. 30 (2001-2002)")
WIDER = {
    f"{SAKER}2001-2002": saker(ONE, OTHER, EXTRA),
    f"{CASE}23065": besl_sak(23065, "2001-2002"),
}
REORDERED = {**WIDER, f"{SAKER}2001-2002": saker(EXTRA, OTHER, ONE, ONE)}
MALFORMED = {f"{SAKER}2000-2001": b"<saker_oversikt xmlns='http://data.stortinget.no'><saker"}


def _capture(tmp_path: Path, httpx_mock: HTTPXMock, name: str, changed: dict[str, bytes]) -> Path:
    mock_besl_o_scenario(httpx_mock, stortinget=False)
    for url, body in {**listings(), **cases(), **changed}.items():
        httpx_mock.add_response(url=url, content=body, headers={"Content-Type": "text/xml"})
    clock = FakeClock()
    pacer = cap.Pacer(tmp_path / f"{name}.log", clock=clock, sleep=clock.sleep)
    cap.capture_with_besl_o(tmp_path / name, LAWS, COMMIT, cap.Sources(pacer=pacer))
    return tmp_path / name


def _records(cache: Path) -> dict[str, dict[str, Any]]:
    data = build(cache, BuildOptions(PRODUCER, besl_o=True))
    return {r["amending_lov_id"]: r for r in parse_records(data)}


def _hints(record: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {e["upstream_id"]: e for e in record["evidence"] if e["role"] == "decision_hint"}


def _outcomes(records: dict[str, dict[str, Any]]) -> dict[str, tuple[object, ...]]:
    return {k: (r["status"], r.get("reason_code"), r["sak_id"]) for k, r in records.items()}


def test_listings_proposing_other_cases_get_other_hint_identities(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    base = _records(_capture(tmp_path, httpx_mock, "base", {}))
    wider = _records(_capture(tmp_path, httpx_mock, "wider", WIDER))
    before, after = _hints(base[ACT])["saker/2001-2002"], _hints(wider[ACT])["saker/2001-2002"]
    assert before["body_sha256"] != after["body_sha256"]
    assert before["parsed_identity_sha256"] != after["parsed_identity_sha256"]
    assert _outcomes(base) == _outcomes(wider) == EXPECTED


def test_reordered_or_repeated_items_keep_the_hint_identity(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    wider = _records(_capture(tmp_path, httpx_mock, "wider", WIDER))
    shuffled = _records(_capture(tmp_path, httpx_mock, "shuffled", REORDERED))
    before, after = _hints(wider[ACT])["saker/2001-2002"], _hints(shuffled[ACT])["saker/2001-2002"]
    assert before["body_sha256"] != after["body_sha256"]
    assert before["parsed_identity_sha256"] == after["parsed_identity_sha256"]
    assert _outcomes(wider) == _outcomes(shuffled)


@pytest.mark.parametrize(
    ("changed", "session", "proposed"),
    [
        ({}, "2001-2002", [23063]),
        ({}, "2000-2001", []),
        (WIDER, "2001-2002", [23063, 23065]),
        (REORDERED, "2001-2002", [23063, 23065]),
    ],
)
def test_the_hint_identity_is_the_canonical_proposal_of_that_listing(
    tmp_path: Path,
    httpx_mock: HTTPXMock,
    changed: dict[str, bytes],
    session: str,
    proposed: list[int],
) -> None:
    hint = _hints(_records(_capture(tmp_path, httpx_mock, "c", changed))[ACT])[f"saker/{session}"]
    identity = {"session_id": session, "innst_o": INNST, "proposed_sak_ids": proposed}
    assert hint["parsed_identity_sha256"] == identity_sha256(identity)


def test_the_hint_keeps_its_provenance_under_the_new_parser_version(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    cache = _capture(tmp_path, httpx_mock, "base", {})
    hint = _hints(_records(cache)[ACT])["saker/2001-2002"]
    assert hint["source_url"] == f"{SAKER}2001-2002"
    assert hint["upstream_id"] == "saker/2001-2002"
    assert hint["parser_version"] == "besl-o-discovery-2"
    assert hint["capture_level"] == "raw_body_captured"
    assert len(hint["body_sha256"]) == 64 and hint["retrieved_at"]
    report = check(build(cache, BuildOptions(PRODUCER, besl_o=True)), cache=cache)
    require_reproduced(report)
    assert report.passed, report.problems


@pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
def test_a_listing_that_does_not_parse_gives_no_hint_and_no_chain(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    record = _records(_capture(tmp_path, httpx_mock, "broken", MALFORMED))[ACT]
    assert record["status"] == "unresolved"
    assert record["sak_id"] is None
    assert not {e["role"] for e in record["evidence"]} & {"decision_hint", "decision_case"}
