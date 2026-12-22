"""End to end (E19.01): the 2.0.0-rc build of a Besl. O. capture, and its check.

Capture through the real code (HTTP mocked), build offline under 2.0.0-rc, check
against the same capture. The Besl. O. outcomes are research's, the attested
chain records its Innst. O. proposal and the release hint reading, and a
competing case the research reading never proposed (#1405) refuses the chain.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from pytest_httpx import HTTPXMock

from lovspor.crosswalk import capture as cap
from lovspor.crosswalk.build import BuildOptions, build
from lovspor.crosswalk.check import check, fully_reproduced
from lovspor.crosswalk.contract import RC2_SCHEMA_VERSION, require_release_schema
from lovspor.crosswalk.errors import CrosswalkError
from tests.unit.crosswalk_besl_o_support import (
    API,
    EKSPORT,
    EXPECTED,
    LAWS,
    archives,
    besl_sak,
    cases,
    link,
    listings,
    mock_besl_o_scenario,
)
from tests.unit.crosswalk_support import COMMIT, PRODUCER, FakeClock, make_capture, saker

ATTESTED = "LOV-2002-06-07-18"
COMPETITOR = 23070


def _capture(tmp_path: Path, name: str = "capture") -> Path:
    clock = FakeClock()
    pacer = cap.Pacer(tmp_path / f"{name}.log", clock=clock, sleep=clock.sleep)
    cache = tmp_path / name
    cap.capture_with_besl_o(cache, LAWS, COMMIT, cap.Sources(pacer=pacer))
    return cache


@pytest.fixture
def besl_o_cache(tmp_path: Path, httpx_mock: HTTPXMock) -> Path:
    mock_besl_o_scenario(httpx_mock)
    return _capture(tmp_path)


def _rc2(cache: Path) -> bytes:
    return build(cache, BuildOptions(PRODUCER, contract=RC2_SCHEMA_VERSION))


def _records(data: bytes) -> dict[str, dict[str, Any]]:
    return {r["amending_lov_id"]: r for r in map(json.loads, data.splitlines())}


def test_every_act_keeps_the_research_outcome_under_the_release_contract(
    besl_o_cache: Path,
) -> None:
    records = _records(_rc2(besl_o_cache))
    found = {k: (r["status"], r.get("reason_code"), r["sak_id"]) for k, r in records.items()}
    assert found == EXPECTED
    assert {r["schema_version"] for r in records.values()} == {RC2_SCHEMA_VERSION}
    assert {r["release_state"] for r in records.values()} == {"research_only"}


def test_the_attested_chain_records_its_innst_o_proposal(besl_o_cache: Path) -> None:
    record = _records(_rc2(besl_o_cache))[ATTESTED]
    assert record["decision"] == {
        "kind": "besl_o",
        "session_id": "2001-2002",
        "number": 45,
        "proposal": {"kind": "innst_o", "session_id": "2001-2002", "number": 30},
    }
    hints = {e["parser_version"] for e in record["evidence"] if e["role"] == "decision_hint"}
    assert hints == {"besl-o-discovery-5"}


def test_only_an_attested_chain_has_a_proposal(besl_o_cache: Path) -> None:
    for record in _records(_rc2(besl_o_cache)).values():
        has = "proposal" in (record["decision"] or {})
        assert has == (record["status"] == "attested" and record["decision"]["kind"] == "besl_o")


def test_the_release_build_is_checked_and_reproduced_from_its_capture(besl_o_cache: Path) -> None:
    data = _rc2(besl_o_cache)
    report = check(data, cache=besl_o_cache)
    assert report.passed, report.problems
    assert fully_reproduced(report)
    require_release_schema(report.records)
    assert _rc2(besl_o_cache) == data


def test_a_lovvedtak_capture_builds_lovvedtak_only(tmp_path: Path, httpx_mock: HTTPXMock) -> None:
    cache = make_capture(tmp_path, httpx_mock)
    data = _rc2(cache)
    one = build(cache, BuildOptions(PRODUCER))
    assert data.replace(b'"schema_version":"2.0.0-rc"', b'"schema_version":"1.0.0-rc"') == one
    assert check(data, cache=cache).passed


def test_the_research_build_never_writes_another_contract(besl_o_cache: Path) -> None:
    with pytest.raises(CrosswalkError, match="research build"):
        build(besl_o_cache, BuildOptions(PRODUCER, besl_o=True, contract=RC2_SCHEMA_VERSION))
    with pytest.raises(CrosswalkError, match="no build writes contract"):
        build(besl_o_cache, BuildOptions(PRODUCER, contract="2.0.0-research"))


def _competing(httpx_mock: HTTPXMock, case: bytes | None) -> None:
    """The scenario, its 2001-2002 listing naming Innst. O. 30 also in a `jf.` text."""
    found = archives()
    httpx_mock.add_response(
        url=f"{API}/list",
        json=[
            {
                "filename": n,
                "description": "d",
                "sizeBytes": len(b),
                "lastModified": "2026-10-01T00:00:00Z",
            }
            for n, b in found.items()
        ],
    )
    for name, body in found.items():
        httpx_mock.add_response(url=f"{API}/get/{name}", content=body)
    sources = {**listings(), **cases()}
    sources[f"{EKSPORT}/saker?sesjonid=2001-2002"] = saker(
        (23063, "Ot.prp. nr. 35 (2001-2002), Innst. O. nr. 30 (2001-2002)"),
        (23064, "Innst. O. nr. 31 (2001-2002)"),
        (COMPETITOR, "Lov om endringar, jf. Innst. O. nr. 30 (2001-2002) og Ot.prp. nr. 35"),
    )
    for url, body in sources.items():
        httpx_mock.add_response(url=url, content=body, headers={"Content-Type": "text/xml"})
    url = f"{EKSPORT}/sak?sakid={COMPETITOR}"
    if case is None:
        httpx_mock.add_response(url=url, status_code=404)
    else:
        httpx_mock.add_response(url=url, content=case, headers={"Content-Type": "text/xml"})


def test_a_competitor_that_types_the_same_decision_is_ambiguous(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    _competing(
        httpx_mock,
        besl_sak(COMPETITOR, "2001-2002", ("Besl. O. nr. 45 (2001-2002)", link("2001-2002", 45))),
    )
    cache = _capture(tmp_path)
    record = _records(_rc2(cache))[ATTESTED]
    assert (record["status"], record["reason_code"]) == ("ambiguous", "multiple_candidates")
    research = _records(build(cache, BuildOptions(PRODUCER, besl_o=True)))[ATTESTED]
    assert research["status"] == "attested"


def test_a_competitor_never_read_leaves_the_chain_unresolved(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    _competing(httpx_mock, None)
    cache = _capture(tmp_path)
    record = _records(_rc2(cache))[ATTESTED]
    assert (record["status"], record["reason_code"]) == ("unresolved", "source_unreadable")
    assert str(COMPETITOR) in record["reason"]
    assert "proposal" not in record["decision"]


def test_a_competitor_that_types_nothing_keeps_the_chain(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    _competing(httpx_mock, besl_sak(COMPETITOR, "2001-2002"))
    record = _records(_rc2(_capture(tmp_path)))[ATTESTED]
    assert (record["status"], record["sak_id"]) == ("attested", 23063)
