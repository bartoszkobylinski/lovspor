"""#1069: Besl. O. discovery records what each hint listing proposed, read from its body.

The proposal of one saker listing is the sorted set of cases whose `henvisning`
names the header's exact Innst. O., or None when the listing's bytes do not
parse. It is what a decision_hint's parsed identity is made of
(`besl-o-discovery-2`).
"""

from pathlib import Path

import pytest
from pytest_httpx import HTTPXMock

from lovspor.crosswalk import capture as cap
from lovspor.crosswalk.besl_o import besl_o_discovery
from lovspor.crosswalk.cache import law_records, load_manifest
from lovspor.stortinget_besl_o import BESL_O_DISCOVERY_PARSER_VERSION
from tests.unit.crosswalk_besl_o_support import LAWS, cases, listings, mock_besl_o_scenario
from tests.unit.crosswalk_support import COMMIT, EKSPORT, FakeClock, saker

ACT = "LOV-2002-06-07-18"
SAKER = f"{EKSPORT}/saker?sesjonid="


def _discovery(tmp_path: Path, httpx_mock: HTTPXMock, changed: dict[str, bytes]) -> dict:
    mock_besl_o_scenario(httpx_mock, stortinget=False)
    for url, body in {**listings(), **cases(), **changed}.items():
        httpx_mock.add_response(url=url, content=body, headers={"Content-Type": "text/xml"})
    clock = FakeClock()
    pacer = cap.Pacer(tmp_path / "progress.log", clock=clock, sleep=clock.sleep)
    cache = tmp_path / "capture"
    cap.capture_with_besl_o(cache, LAWS, COMMIT, cap.Sources(pacer=pacer))
    manifest = load_manifest(cache)
    law = next(
        x for x in law_records(cache, manifest["lovdata"], LAWS) if x["amending_lov_id"] == ACT
    )
    found = besl_o_discovery(cache, manifest, law)
    assert found is not None
    return found


def _proposals(found: dict) -> dict[str, list[int] | None]:
    return {x["key"]: x["proposed_sak_ids"] for x in found["listings"]}


def test_each_listing_carries_its_own_sorted_proposal(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    found = _discovery(tmp_path, httpx_mock, {})
    assert _proposals(found) == {"2001-2002": [23063], "2000-2001": []}
    assert found["parser_version"] == BESL_O_DISCOVERY_PARSER_VERSION == "besl-o-discovery-2"
    assert found["outcome"] == "discovered"


def test_repeated_and_reordered_items_give_one_sorted_proposal(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    items = [(23065, "Innst. O. nr. 30 (2001-2002)"), (23063, "Innst. O. nr. 30 (2001-2002)")]
    changed = {f"{SAKER}2001-2002": saker(*items, items[1])}
    httpx_mock.add_response(
        url=f"{EKSPORT}/sak?sakid=23065",
        content=b"<detaljert_sak xmlns='http://data.stortinget.no'><id>23065</id></detaljert_sak>",
        headers={"Content-Type": "text/xml"},
    )
    assert _proposals(_discovery(tmp_path, httpx_mock, changed))["2001-2002"] == [23063, 23065]


@pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
def test_a_listing_that_does_not_parse_has_no_proposal_and_the_discovery_is_incomplete(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    changed = {f"{SAKER}2000-2001": b"<saker_oversikt xmlns='http://data.stortinget.no'><saker"}
    found = _discovery(tmp_path, httpx_mock, changed)
    assert _proposals(found) == {"2001-2002": [23063], "2000-2001": None}
    assert found["outcome"] == "incomplete"
    assert "sak_ids" not in found
