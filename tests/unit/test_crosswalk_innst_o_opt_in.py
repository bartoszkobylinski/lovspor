"""The Innst. O. hint is read only on the Besl. O. research path (E18, #1064 review).

A default capture and a default build keep the law record exactly as before: no
`innst_o` field and no Innst. O. parser version. Only an explicit opt-in (the
`--besl-o` research capture, or a caller passing `innst_o=True`) reads the
header's Innst. O. references, and then the record names the parser that read
them, so no field is ever serialized without its version.
"""

from hashlib import sha256
from pathlib import Path
from typing import Any

from pytest_httpx import HTTPXMock

from lovspor.crosswalk import cache
from lovspor.crosswalk import capture as cap
from lovspor.crosswalk.besl_o import besl_o_discovery
from lovspor.crosswalk.cache import law_records, load_manifest
from lovspor.legislative_chain import INNST_O_PARSER_VERSION, LovtidendMember
from tests.unit.crosswalk_besl_o_support import LAWS, mock_besl_o_scenario
from tests.unit.crosswalk_support import COMMIT, FakeClock, document
from tests.unit.test_crosswalk_capture_shapes import _ARCHIVE, LAW, MEMBER, _match

BESL_O = "Ot.prp.nr.35 (2001-2002), Innst.O.nr.30 (2001-2002) og Besl.O.nr.45 (2001-2002)."
INNST = [{"session_id": "2001-2002", "number": 30}]
DEFAULT_VERSIONS = {
    "lovtidend_identity": "lovtidend-identity-1",
    "lovtidend_besl_o": "besl-o-header-1",
}


def _member(misc: str) -> LovtidendMember:
    body = document(LAW, misc)
    return LovtidendMember(LAW, MEMBER, body, sha256(body).hexdigest())


def _record(misc: str, **opt_in: bool) -> dict[str, Any]:
    member = _member(misc)
    return cache.law_record(LAW, [(_ARCHIVE, member)], **opt_in)


def test_the_default_law_record_of_a_besl_o_act_is_unchanged() -> None:
    member = _member(BESL_O)
    assert cache.law_record(LAW, [(_ARCHIVE, member)]) == {
        "amending_lov_id": LAW,
        "law_year": 2022,
        "lovdata_matches": [_match(member)],
        "parser_versions": DEFAULT_VERSIONS,
        "law_identity": {"status": "attested", "reason": None},
        "header": {"lovvedtak": [], "besl_o": [{"session_id": "2001-2002", "number": 45}]},
        "law_decision": {
            "status": "unsupported",
            "kind": "besl_o",
            "reason": "header cites Besl. O.; the reader types Lovvedtak only",
        },
    }


def test_the_research_law_record_carries_innst_o_with_its_parser_version() -> None:
    member = _member(BESL_O)
    record = cache.law_record(LAW, [(_ARCHIVE, member)], innst_o=True)
    assert record == {
        "amending_lov_id": LAW,
        "law_year": 2022,
        "lovdata_matches": [_match(member)],
        "parser_versions": {**DEFAULT_VERSIONS, "lovtidend_innst_o": "innst-o-header-1"},
        "law_identity": {"status": "attested", "reason": None},
        "header": {
            "lovvedtak": [],
            "besl_o": [{"session_id": "2001-2002", "number": 45}],
            "innst_o": INNST,
        },
        "law_decision": {
            "status": "unsupported",
            "kind": "besl_o",
            "reason": "header cites Besl. O.; the reader types Lovvedtak only",
        },
    }
    assert INNST_O_PARSER_VERSION == "innst-o-header-1"


def test_the_header_reads_innst_o_only_on_the_opt_in() -> None:
    member = _member(BESL_O)
    assert "innst_o" not in cache.law_header(member)
    assert cache.law_header(member, innst_o=True)["innst_o"] == INNST


def test_no_innst_o_and_no_version_for_an_act_with_a_lovvedtak_or_no_besl_o() -> None:
    lovvedtak = "Innst.O.nr.30 (2001-2002), Lovvedtak 85 (2001-2002)."
    neither = "Ot.prp.nr.35 (2001-2002), Innst.O.nr.30 (2001-2002)."
    for misc in (lovvedtak, neither):
        record = _record(misc, innst_o=True)
        assert "innst_o" not in record["header"], misc
        assert record["parser_versions"] == DEFAULT_VERSIONS, misc


def _sources(tmp_path: Path) -> cap.Sources:
    clock = FakeClock()
    return cap.Sources(pacer=cap.Pacer(tmp_path / "progress.log", clock=clock, sleep=clock.sleep))


def test_the_default_capture_records_no_innst_o(tmp_path: Path, httpx_mock: HTTPXMock) -> None:
    mock_besl_o_scenario(httpx_mock, stortinget=False)
    manifest = cap.capture(tmp_path / "c", LAWS, COMMIT, _sources(tmp_path))
    laws = law_records(tmp_path / "c", manifest["lovdata"], LAWS)
    assert all("innst_o" not in law.get("header", {}) for law in laws)
    assert all(law["parser_versions"] == DEFAULT_VERSIONS for law in laws)


def test_the_research_discovery_names_the_innst_o_parser(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    mock_besl_o_scenario(httpx_mock)
    cap.capture_with_besl_o(tmp_path / "c", LAWS, COMMIT, _sources(tmp_path))
    manifest = load_manifest(tmp_path / "c")
    laws = law_records(tmp_path / "c", manifest["lovdata"], LAWS, innst_o=True)
    found = [besl_o_discovery(tmp_path / "c", manifest, law) for law in laws]
    found = [f for f in found if f is not None and f["innst_o"]]
    assert found
    for discovery in found:
        assert discovery["innst_o_parser_version"] == "innst-o-header-1"
        assert discovery["parser_version"] != discovery["innst_o_parser_version"]
