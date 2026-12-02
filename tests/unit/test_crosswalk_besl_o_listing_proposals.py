"""#1069, #1074: Besl. O. discovery records what each hint listing proposed, per Innst. O.

For every saker listing it read, the discovery (`besl-o-discovery-3`) records one
proposal per distinct Innst. O. of the act's header: the cases whose `henvisning`
names exactly that Innst. O. The order is deterministic: proposals in (session,
number) order, the cases in each sorted and distinct, whatever the order or
repetition of the listing's items. A listing whose bytes do not parse has no
proposals (None) and leaves the discovery incomplete, never a seeming match.
This module builds no decision_hint evidence; that, and its parsed identity, is
the downstream research build's (#1065).
"""

from pathlib import Path
from typing import Any

import pytest
from pytest_httpx import HTTPXMock

from lovspor.crosswalk import capture as cap
from lovspor.crosswalk.besl_o import besl_o_discovery
from lovspor.crosswalk.cache import law_records, load_manifest
from lovspor.stortinget_besl_o import BESL_O_DISCOVERY_PARSER_VERSION
from tests.unit.crosswalk_besl_o_support import (
    LAWS,
    SEVERAL_INNST_O,
    besl_sak,
    cases,
    listings,
    mock_besl_o_scenario,
)
from tests.unit.crosswalk_support import COMMIT, EKSPORT, FakeClock, saker

ACT = "LOV-2002-06-07-18"
SAKER = f"{EKSPORT}/saker?sesjonid="
CASE = f"{EKSPORT}/sak?sakid="
INNST_30 = {"session_id": "2001-2002", "number": 30}
INNST_31 = {"session_id": "2001-2002", "number": 31}


def _discovery(
    tmp_path: Path,
    httpx_mock: HTTPXMock,
    changed: dict[str, bytes],
    acts: dict[str, tuple[str, str]] | None = None,
) -> dict[str, Any]:
    mock_besl_o_scenario(httpx_mock, stortinget=False, acts=acts)
    for url, body in {**listings(), **cases(), **changed}.items():
        httpx_mock.add_response(url=url, content=body, headers={"Content-Type": "text/xml"})
    clock = FakeClock()
    pacer = cap.Pacer(tmp_path / "progress.log", clock=clock, sleep=clock.sleep)
    cache = tmp_path / "capture"
    cap.capture_with_besl_o(cache, LAWS, COMMIT, cap.Sources(pacer=pacer))
    manifest = load_manifest(cache)
    research = law_records(cache, manifest["lovdata"], LAWS, innst_o=True)
    law = next(x for x in research if x["amending_lov_id"] == ACT)
    found = besl_o_discovery(cache, manifest, law)
    assert found is not None
    return found


def _proposals(found: dict[str, Any]) -> dict[str, list[dict[str, Any]] | None]:
    return {x["key"]: x["proposals"] for x in found["listings"]}


def test_each_listing_carries_its_own_proposal_per_innst_o(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    found = _discovery(tmp_path, httpx_mock, {})
    assert _proposals(found) == {
        "2001-2002": [{"innst_o": INNST_30, "sak_ids": [23063]}],
        "2000-2001": [{"innst_o": INNST_30, "sak_ids": []}],
    }
    assert found["parser_version"] == BESL_O_DISCOVERY_PARSER_VERSION == "besl-o-discovery-3"
    assert found["outcome"] == "discovered"


def test_repeated_and_reordered_items_give_one_sorted_proposal(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    items = [(23065, "Innst. O. nr. 30 (2001-2002)"), (23063, "Innst. O. nr. 30 (2001-2002)")]
    changed = {
        f"{SAKER}2001-2002": saker(*items, items[1]),
        f"{CASE}23065": besl_sak(23065, "2001-2002"),
    }
    assert _proposals(_discovery(tmp_path, httpx_mock, changed))["2001-2002"] == [
        {"innst_o": INNST_30, "sak_ids": [23063, 23065]}
    ]


def test_several_innst_o_keep_which_cases_each_one_proposed(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    both = "Innst. O. nr. 31 (2001-2002), Innst. O. nr. 30 (2001-2002)"
    items = [
        (23065, both),
        (23064, "Innst. O. nr. 31 (2001-2002)"),
        (23063, "Innst. O. nr. 30 (2001-2002)"),
    ]
    changed = {
        f"{SAKER}2001-2002": saker(*items),
        f"{CASE}23064": besl_sak(23064, "2001-2002"),
        f"{CASE}23065": besl_sak(23065, "2001-2002"),
    }
    found = _discovery(tmp_path, httpx_mock, changed, SEVERAL_INNST_O)
    assert _proposals(found)["2001-2002"] == [
        {"innst_o": INNST_30, "sak_ids": [23063, 23065]},
        {"innst_o": INNST_31, "sak_ids": [23064, 23065]},
    ]
    assert found["candidates"] == [23063, 23064, 23065]


@pytest.mark.httpx_mock(assert_all_responses_were_requested=False)
def test_a_listing_that_does_not_parse_has_no_proposal_and_the_discovery_is_incomplete(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    changed = {f"{SAKER}2000-2001": b"<saker_oversikt xmlns='http://data.stortinget.no'><saker"}
    found = _discovery(tmp_path, httpx_mock, changed)
    assert _proposals(found) == {
        "2001-2002": [{"innst_o": INNST_30, "sak_ids": [23063]}],
        "2000-2001": None,
    }
    assert found["outcome"] == "incomplete"
    assert "sak_ids" not in found
