"""#1069, #1074: a decision_hint's parsed identity is what the listing proposed, per Innst. O.

Each `decision_hint` evidence item names a saker listing of the decision session or
the one before. Its `parsed_identity_sha256` (`besl-o-discovery-4`) is the hash of
`{session_id, innst_o_parser_version, proposals}`: for each distinct Innst. O. of the
act's header (read by the named Innst. O. parser), the
cases that listing's own `henvisning` items propose for it. Two listings that
propose the same cases for different Innst. O. get different identities;
reordering or repeating an item, or the order of the header's references, keeps
it. Raw bytes stay pinned by `body_sha256`. A listing that does not parse gives no
hint at all, and correcting the identity changes no outcome.
"""

from pathlib import Path
from typing import Any

import pytest
from pytest_httpx import HTTPXMock

from lovspor.crosswalk import capture as cap
from lovspor.crosswalk.build import BuildOptions, build
from lovspor.crosswalk.canonical import parse_records
from lovspor.crosswalk.check import check, require_reproduced
from lovspor.crosswalk.identity import besl_o_hint_identity, identity_sha256
from lovspor.legislative_chain import INNST_O_PARSER_VERSION
from tests.unit.crosswalk_besl_o_support import (
    ACTS,
    EXPECTED,
    LAWS,
    SEVERAL_INNST_O,
    D,
    besl_sak,
    cases,
    listings,
    mock_besl_o_scenario,
)
from tests.unit.crosswalk_support import COMMIT, EKSPORT, PRODUCER, FakeClock, saker

ACT = "LOV-2002-06-07-18"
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

SEVERAL = SEVERAL_INNST_O
# The same two Innst. O., named in the other order and without the Ot.prp.
SEVERAL_REVERSED = {
    **ACTS,
    ACT: (
        ACTS[ACT][0],
        f"Innst.O.nr.31 (2001{D}2002), Innst.O.nr.30 (2001{D}2002), Besl.O.nr.45 (2001{D}2002).",
    ),
}
TO_30 = "Innst. O. nr. 30 (2001-2002)"
TO_31 = "Innst. O. nr. 31 (2001-2002)"
CASE_23064 = {f"{CASE}23064": besl_sak(23064, "2001-2002")}
STRAIGHT = {f"{SAKER}2001-2002": saker((23063, TO_30), (23064, TO_31)), **CASE_23064}
SWAPPED = {f"{SAKER}2001-2002": saker((23063, TO_31), (23064, TO_30)), **CASE_23064}
SHUFFLED = {
    f"{SAKER}2001-2002": saker((23064, TO_31), (23063, TO_30), (23064, TO_31)),
    **CASE_23064,
}
INNST_30 = {"session_id": "2001-2002", "number": 30}
INNST_31 = {"session_id": "2001-2002", "number": 31}


def _capture(
    tmp_path: Path,
    httpx_mock: HTTPXMock,
    name: str,
    changed: dict[str, bytes],
    acts: dict[str, tuple[str, str]] | None = None,
) -> Path:
    mock_besl_o_scenario(httpx_mock, stortinget=False, acts=acts)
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


def _identity(session: str, *proposals: tuple[dict[str, Any], list[int]]) -> str:
    found = [{"innst_o": innst, "sak_ids": sak_ids} for innst, sak_ids in proposals]
    version = INNST_O_PARSER_VERSION
    return identity_sha256(
        {"session_id": session, "innst_o_parser_version": version, "proposals": found}
    )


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


def test_the_same_cases_proposed_for_other_innst_o_get_another_identity(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    straight = _records(_capture(tmp_path, httpx_mock, "straight", STRAIGHT, SEVERAL))
    swapped = _records(_capture(tmp_path, httpx_mock, "swapped", SWAPPED, SEVERAL))
    before, after = (
        _hints(straight[ACT])["saker/2001-2002"],
        _hints(swapped[ACT])["saker/2001-2002"],
    )
    assert before["parsed_identity_sha256"] != after["parsed_identity_sha256"]
    assert _outcomes(straight) == _outcomes(swapped)
    assert straight[ACT]["status"] == "attested" and straight[ACT]["sak_id"] == 23063


def test_several_innst_o_keep_the_identity_under_reorder_repeat_and_header_order(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    straight = _records(_capture(tmp_path, httpx_mock, "straight", STRAIGHT, SEVERAL))
    shuffled = _records(_capture(tmp_path, httpx_mock, "shuffled", SHUFFLED, SEVERAL_REVERSED))
    before, after = (
        _hints(straight[ACT])["saker/2001-2002"],
        _hints(shuffled[ACT])["saker/2001-2002"],
    )
    assert before["body_sha256"] != after["body_sha256"]
    assert before["parsed_identity_sha256"] == after["parsed_identity_sha256"]
    assert _outcomes(straight) == _outcomes(shuffled)


@pytest.mark.parametrize(
    ("changed", "acts", "session", "expected"),
    [
        ({}, None, "2001-2002", _identity("2001-2002", (INNST_30, [23063]))),
        ({}, None, "2000-2001", _identity("2000-2001", (INNST_30, []))),
        (WIDER, None, "2001-2002", _identity("2001-2002", (INNST_30, [23063, 23065]))),
        (REORDERED, None, "2001-2002", _identity("2001-2002", (INNST_30, [23063, 23065]))),
        (
            STRAIGHT,
            SEVERAL,
            "2001-2002",
            _identity("2001-2002", (INNST_30, [23063]), (INNST_31, [23064])),
        ),
        (
            SWAPPED,
            SEVERAL_REVERSED,
            "2001-2002",
            _identity("2001-2002", (INNST_30, [23064]), (INNST_31, [23063])),
        ),
        (CASE_23064, SEVERAL, "2000-2001", _identity("2000-2001", (INNST_30, []), (INNST_31, []))),
    ],
    ids=["one", "none-before", "wider", "reordered", "several", "several-swapped", "several-none"],
)
def test_the_hint_identity_is_the_canonical_proposal_per_innst_o(
    tmp_path: Path,
    httpx_mock: HTTPXMock,
    changed: dict[str, bytes],
    acts: dict[str, tuple[str, str]] | None,
    session: str,
    expected: str,
) -> None:
    records = _records(_capture(tmp_path, httpx_mock, "c", changed, acts))
    assert _hints(records[ACT])[f"saker/{session}"]["parsed_identity_sha256"] == expected


def test_the_hint_keeps_its_provenance_under_the_new_parser_version(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    cache = _capture(tmp_path, httpx_mock, "base", STRAIGHT, SEVERAL)
    hint = _hints(_records(cache)[ACT])["saker/2001-2002"]
    assert hint["source_url"] == f"{SAKER}2001-2002"
    assert hint["upstream_id"] == "saker/2001-2002"
    assert hint["parser_version"] == "besl-o-discovery-4"
    assert hint["capture_level"] == "raw_body_captured"
    assert len(hint["body_sha256"]) == 64 and hint["retrieved_at"]
    report = check(build(cache, BuildOptions(PRODUCER, besl_o=True)), cache=cache)
    require_reproduced(report)
    assert report.passed, report.problems


@pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
@pytest.mark.parametrize("acts", [None, SEVERAL])
def test_a_listing_that_does_not_parse_gives_no_hint_and_no_chain(
    tmp_path: Path, httpx_mock: HTTPXMock, acts: dict[str, tuple[str, str]] | None
) -> None:
    changed = {**MALFORMED, **CASE_23064} if acts else MALFORMED
    record = _records(_capture(tmp_path, httpx_mock, "broken", changed, acts))[ACT]
    assert record["status"] == "unresolved"
    assert record["sak_id"] is None
    assert not {e["role"] for e in record["evidence"]} & {"decision_hint", "decision_case"}


def test_the_identity_merges_a_repeated_innst_o_and_ignores_every_order() -> None:
    messy = [
        {"innst_o": INNST_31, "sak_ids": [23064, 23064]},
        {"innst_o": INNST_30, "sak_ids": [23065]},
        {"innst_o": INNST_30, "sak_ids": [23063, 23065]},
    ]
    assert besl_o_hint_identity("2001-2002", messy, INNST_O_PARSER_VERSION) == {
        "session_id": "2001-2002",
        "innst_o_parser_version": INNST_O_PARSER_VERSION,
        "proposals": [
            {"innst_o": INNST_30, "sak_ids": [23063, 23065]},
            {"innst_o": INNST_31, "sak_ids": [23064]},
        ],
    }


def test_the_same_union_under_another_mapping_is_another_identity() -> None:
    straight = [{"innst_o": INNST_30, "sak_ids": [1]}, {"innst_o": INNST_31, "sak_ids": [2]}]
    swapped = [{"innst_o": INNST_30, "sak_ids": [2]}, {"innst_o": INNST_31, "sak_ids": [1]}]
    shared = [{"innst_o": INNST_30, "sak_ids": [1, 2]}, {"innst_o": INNST_31, "sak_ids": [1, 2]}]
    found = {
        identity_sha256(besl_o_hint_identity("2001-2002", p, INNST_O_PARSER_VERSION))
        for p in (straight, swapped, shared)
    }
    assert len(found) == 3


def test_the_same_innst_o_number_in_another_session_is_another_proposal() -> None:
    earlier = {"session_id": "2000-2001", "number": 30}
    found = besl_o_hint_identity(
        "2001-2002",
        [{"innst_o": INNST_30, "sak_ids": [1]}, {"innst_o": earlier, "sak_ids": [2]}],
        INNST_O_PARSER_VERSION,
    )
    assert found["proposals"] == [
        {"innst_o": earlier, "sak_ids": [2]},
        {"innst_o": INNST_30, "sak_ids": [1]},
    ]
