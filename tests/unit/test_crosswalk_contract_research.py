"""The 2.0.0-research crosswalk contract: attested Besl. O. records, research only (E18, P1).

1.0.0-rc promises that a `besl_o` decision is never attested and that an attested
case edge rests on the session's Lovvedtak publication list. An attested Besl. O.
record breaks both promises, so it lives only in a separate, major-versioned
research schema; 1.0.0-rc and its file stay byte for byte as frozen.
"""

import copy
from collections.abc import Callable
from hashlib import sha256
from importlib.resources import files
from typing import Any

import pytest

from lovspor.crosswalk import contract
from lovspor.crosswalk.contract import record_problems, schema_problems, validate_records
from lovspor.crosswalk.errors import CrosswalkContractError, CrosswalkError
from lovspor.stortinget_besl_o import BESL_O_CASE_PARSER_VERSION, BESL_O_DISCOVERY_PARSER_VERSION
from tests.unit.crosswalk_support import ARCHIVE, ARCHIVE_URL, attested, besl_o, evidence

RC_SCHEMA_SHA256 = "6462e99921f0a2cd8002933c6531dba4c89f44703ea64ac892dec72957e95509"
HINT_URL = "https://data.stortinget.no/eksport/saker?sesjonid=2008-2009"
CASE_URL = "https://data.stortinget.no/eksport/sak?sakid=41000"
MEMBER = "lti/2009/nl-20090619-107.xml"
Record = dict[str, Any]


def besl_o_attested() -> dict[str, Any]:
    """LOV-2009-06-19-107 as a Besl. O. chain: header decision, hinted and typed sak."""
    record = besl_o()
    record.update(
        schema_version=contract.RESEARCH_SCHEMA_VERSION,
        status="attested",
        edge_status=dict.fromkeys(("law_identity", "law_decision", "decision_case"), "attested"),
        sak_id=41000,
        sanction_events=[
            {
                "law_id": "LOV-2009-06-19-107",
                "kind": "unclassified_sanction",
                "source_url": ARCHIVE_URL,
            }
        ],
    )
    for key in ("reason", "reason_code"):
        record.pop(key)
    record["evidence"] = [
        evidence("law_identity", ARCHIVE_URL, f"{ARCHIVE}!{MEMBER}", "lovtidend-identity-1"),
        evidence("law_decision_pair", ARCHIVE_URL, f"{ARCHIVE}!{MEMBER}", "besl-o-header-1"),
        evidence("decision_hint", HINT_URL, "saker/2008-2009", BESL_O_DISCOVERY_PARSER_VERSION),
        evidence("decision_case", CASE_URL, "sak/41000", BESL_O_CASE_PARSER_VERSION),
    ]
    return record


def _without(record: dict[str, Any], role: str) -> dict[str, Any]:
    record = copy.deepcopy(record)
    record["evidence"] = [e for e in record["evidence"] if e["role"] != role]
    return record


def test_the_frozen_rc_schema_file_is_unchanged() -> None:
    text = files("lovspor.crosswalk").joinpath("legislative-crosswalk-1.0.0-rc.schema.json")
    assert sha256(text.read_bytes()).hexdigest() == RC_SCHEMA_SHA256
    assert contract.SCHEMA_VERSION == "1.0.0-rc"


def test_the_research_schema_is_a_new_major_version() -> None:
    assert contract.RESEARCH_SCHEMA_VERSION == "2.0.0-research"
    research = contract.schema(contract.RESEARCH_SCHEMA_VERSION)
    assert research["properties"]["schema_version"] == {"const": "2.0.0-research"}
    assert research["properties"]["release_state"]["enum"] == ["research_only"]


def test_an_attested_besl_o_record_is_refused_by_the_rc_contract() -> None:
    record = besl_o_attested()
    record["schema_version"] = "1.0.0-rc"
    assert schema_problems(record)


def test_an_attested_besl_o_record_passes_the_research_contract() -> None:
    assert record_problems(besl_o_attested()) == []


@pytest.mark.parametrize("role", ["decision_hint", "decision_case", "law_decision_pair"])
def test_an_attested_besl_o_record_needs_each_of_its_evidence_roles(role: str) -> None:
    assert schema_problems(_without(besl_o_attested(), role))


def test_a_research_lovvedtak_record_still_needs_the_publication_list() -> None:
    record = attested()
    record["schema_version"] = contract.RESEARCH_SCHEMA_VERSION
    assert record_problems(record) == []
    assert schema_problems(_without(record, "decision_publication"))


def test_a_research_record_is_never_a_release_candidate() -> None:
    record = besl_o_attested()
    record["release_state"] = "release_candidate"
    assert schema_problems(record)


def test_an_unsupported_besl_o_record_is_still_valid_in_research() -> None:
    record = besl_o()
    record["schema_version"] = contract.RESEARCH_SCHEMA_VERSION
    assert record_problems(record) == []


@pytest.mark.parametrize(
    ("session", "ok"),
    [("2008-2009", True), ("2007-2008", True), ("2006-2007", False), ("2009-2010", False)],
)
def test_the_hint_is_the_decision_session_or_the_one_before(session: str, ok: bool) -> None:
    record = besl_o_attested()
    hint = next(e for e in record["evidence"] if e["role"] == "decision_hint")
    hint["source_url"] = f"https://data.stortinget.no/eksport/saker?sesjonid={session}"
    hint["upstream_id"] = f"saker/{session}"
    assert (record_problems(record) == []) is ok


def test_the_hint_url_and_upstream_id_name_the_same_listing() -> None:
    record = besl_o_attested()
    hint = next(e for e in record["evidence"] if e["role"] == "decision_hint")
    hint["upstream_id"] = "saker/2007-2008"
    assert any("decision_hint" in p for p in record_problems(record))


def test_a_besl_o_case_must_be_the_record_sak() -> None:
    record = besl_o_attested()
    record["sak_id"] = 41001
    assert any("decision_case" in p for p in record_problems(record))


def test_a_file_never_mixes_schema_versions() -> None:
    other = attested()
    validate_records([besl_o_attested()])
    validate_records([other])
    with pytest.raises(CrosswalkContractError, match="schema versions"):
        validate_records([besl_o_attested(), other])


@pytest.mark.parametrize("make", [attested, besl_o_attested])
def test_each_known_schema_version_judges_its_own_record(make: Callable[[], Record]) -> None:
    record = make()
    assert record["schema_version"] in contract.SCHEMA_RESOURCES
    assert record_problems(record) == []
    validate_records([record])


# A file is untrusted input: whatever its schema_version holds, the record is
# judged by 1.0.0-rc and refused there with a diagnostic, never a TypeError.
_NOT_A_KNOWN_VERSION = [
    pytest.param([], id="empty-list"),
    pytest.param({}, id="empty-dict"),
    pytest.param(["2.0.0-research"], id="list"),
    pytest.param({"schema_version": "2.0.0-research"}, id="dict"),
    pytest.param([["1.0.0-rc"]], id="nested-list"),
    pytest.param({"v": {"v": "1.0.0-rc"}}, id="nested-dict"),
    pytest.param(None, id="null"),
    pytest.param(2, id="int"),
    pytest.param(2.0, id="float"),
    pytest.param(True, id="bool"),
    pytest.param("", id="empty-string"),
    pytest.param("3.0.0-research", id="unknown-string"),
]


@pytest.mark.parametrize("version", _NOT_A_KNOWN_VERSION)
@pytest.mark.parametrize("make", [attested, besl_o_attested])
def test_a_schema_version_naming_no_known_schema_is_a_schema_problem(
    make: Callable[[], Record], version: object
) -> None:
    record = make()
    record["schema_version"] = version
    problems = schema_problems(record)
    assert any(problem.startswith("/schema_version:") for problem in problems)
    assert record_problems(record) == problems
    with pytest.raises(CrosswalkContractError) as refused:
        validate_records([record])
    assert any("/schema_version:" in problem for problem in refused.value.problems)


def test_release_tooling_refuses_a_research_file() -> None:
    with pytest.raises(CrosswalkError, match="2.0.0-research"):
        contract.require_release_schema([besl_o_attested()])
    contract.require_release_schema([attested()])
