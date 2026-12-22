"""The 2.0.0-rc release contract: both decision kinds, Innst. O. proposal, invariants (E19.01).

A separate major version, never 2.0.0-research renamed: research stays research
only and refused by every release path, 1.0.0-rc stays byte for byte as frozen.
"""

import copy
from hashlib import sha256
from importlib.resources import files
from typing import Any

import pytest

from lovspor.crosswalk import contract
from lovspor.crosswalk.contract import (
    rc2_problems,
    record_problems,
    require_release_schema,
    schema_problems,
    validate_records,
)
from lovspor.crosswalk.errors import CrosswalkContractError, CrosswalkError
from lovspor.stortinget_besl_o import BESL_O_CASE_PARSER_VERSION, BESL_O_COMPETITOR_PARSER_VERSION
from tests.unit.crosswalk_support import ARCHIVE, ARCHIVE_URL, attested, besl_o, evidence

RC2_SCHEMA_SHA256 = "ca9b20059fdbde574696256b1f0c1c8bd0b9f00bab8e3c5fac99704299947eb1"
RESEARCH_SCHEMA_SHA256 = "50276d0749e512def44ab5637ff2a5bc05345198b7e20fb8656bd6bfd0cef043"
RC_SCHEMA_SHA256 = "6462e99921f0a2cd8002933c6531dba4c89f44703ea64ac892dec72957e95509"
HINT = "https://data.stortinget.no/eksport/saker?sesjonid={}"
CASE_URL = "https://data.stortinget.no/eksport/sak?sakid=41000"
MEMBER = "lti/2009/nl-20090619-107.xml"
MOTER_URL = "https://data.stortinget.no/eksport/moter?sesjonid=2008-2009"
AGENDA_URL = "https://data.stortinget.no/eksport/dagsorden?moteid=3002"
PROPOSAL = {"kind": "innst_o", "session_id": "2008-2009", "number": 77}
Record = dict[str, Any]


def lovvedtak_rc2() -> Record:
    record = attested()
    record["schema_version"] = "2.0.0-rc"
    return record


def _hint(session: str) -> Record:
    return evidence(
        "decision_hint", HINT.format(session), f"saker/{session}", BESL_O_COMPETITOR_PARSER_VERSION
    )


def besl_o_rc2() -> Record:
    """LOV-2009-06-19-107 as an attested 2.0.0-rc Besl. O. chain."""
    record = besl_o()
    record.update(
        schema_version="2.0.0-rc",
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
    record["decision"] = {**record["decision"], "proposal": dict(PROPOSAL)}
    for key in ("reason", "reason_code"):
        record.pop(key)
    record["evidence"] = [
        evidence("law_identity", ARCHIVE_URL, f"{ARCHIVE}!{MEMBER}", "lovtidend-identity-1"),
        evidence("law_decision_pair", ARCHIVE_URL, f"{ARCHIVE}!{MEMBER}", "besl-o-header-1"),
        _hint("2007-2008"),
        _hint("2008-2009"),
        evidence("decision_case", CASE_URL, "sak/41000", BESL_O_CASE_PARSER_VERSION),
        evidence("confirmation_session", MOTER_URL, "moter/2008-2009", "lagting-meetings-1"),
        evidence("decision_confirmation", AGENDA_URL, "dagsorden/3002", "lagting-agenda-1"),
    ]
    record["second_confirmation"] = {
        "outcome": "CONFIRMED_TWICE",
        "parser_version": "lagting-agenda-1",
    }
    return record


def _schema_bytes(name: str) -> bytes:
    return files("lovspor.crosswalk").joinpath(name).read_bytes()


def test_the_frozen_schemas_are_unchanged_and_the_release_schema_is_pinned() -> None:
    pins = {
        "legislative-crosswalk-1.0.0-rc.schema.json": RC_SCHEMA_SHA256,
        "legislative-crosswalk-2.0.0-research.schema.json": RESEARCH_SCHEMA_SHA256,
        "legislative-crosswalk-2.0.0-rc.schema.json": RC2_SCHEMA_SHA256,
    }
    assert {name: sha256(_schema_bytes(name)).hexdigest() for name in pins} == pins


def test_the_release_schema_admits_candidates_and_never_released() -> None:
    rc2 = contract.schema(contract.RC2_SCHEMA_VERSION)
    assert rc2["properties"]["schema_version"] == {"const": "2.0.0-rc"}
    assert rc2["properties"]["release_state"]["enum"] == ["research_only", "release_candidate"]
    research = contract.schema(contract.RESEARCH_SCHEMA_VERSION)
    assert research["properties"]["release_state"]["enum"] == ["research_only"]


@pytest.mark.parametrize("make", [lovvedtak_rc2, besl_o_rc2])
def test_both_decision_kinds_pass_the_release_contract(make: Any) -> None:
    record = make()
    assert record_problems(record) == []
    record["release_state"] = "release_candidate"
    record["record_revision"] = 2
    assert record_problems(record) == []


def test_the_allow_list_is_the_two_release_contracts() -> None:
    assert {"1.0.0-rc", "2.0.0-rc"} == contract.RELEASE_SCHEMA_VERSIONS
    require_release_schema([attested()])
    require_release_schema([lovvedtak_rc2(), besl_o_rc2()])


@pytest.mark.parametrize("version", ["2.0.0-research", "0.1.0-research", "2.0.0", "", None, 2])
def test_any_other_schema_is_never_a_release_candidate(version: object) -> None:
    record = besl_o_rc2()
    record["schema_version"] = version
    with pytest.raises(CrosswalkError, match="research only and never a release candidate"):
        require_release_schema([record])


def test_a_research_record_renamed_is_still_not_releasable_under_its_own_name() -> None:
    record = besl_o_rc2()
    record["schema_version"] = "2.0.0-research"
    record["release_state"] = "release_candidate"
    assert schema_problems(record)


def test_release_contracts_never_mix_in_one_file() -> None:
    other = besl_o_rc2()
    with pytest.raises(CrosswalkContractError, match="mix schema versions"):
        validate_records([attested(), other])


def _mutated(make: Any, change: Any) -> Record:
    record = copy.deepcopy(make())
    change(record)
    return record


def _set_decision(record: Record, **values: object) -> None:
    record["decision"] = {**record["decision"], **values}


def _drop_proposal(record: Record) -> None:
    record["decision"].pop("proposal")


SCHEMA_REFUSALS = {
    "besl_o without its proposal": (besl_o_rc2, _drop_proposal),
    "lovvedtak with a proposal": (lovvedtak_rc2, lambda r: _set_decision(r, proposal=PROPOSAL)),
    "proposal of another kind": (
        besl_o_rc2,
        lambda r: _set_decision(r, proposal={**PROPOSAL, "kind": "innst_s"}),
    ),
    "unknown decision kind": (besl_o_rc2, lambda r: _set_decision(r, kind="besl_l")),
    "malformed session": (besl_o_rc2, lambda r: _set_decision(r, session_id="2008-09")),
    "decision number zero": (besl_o_rc2, lambda r: _set_decision(r, number=0)),
    "sak_id zero": (besl_o_rc2, lambda r: r.update(sak_id=0)),
    "sak_id as text": (besl_o_rc2, lambda r: r.update(sak_id="41000")),
    "a vote field": (besl_o_rc2, lambda r: r.update(votes={"for": 1})),
    "a division field": (besl_o_rc2, lambda r: _set_decision(r, division="enstemmig")),
    "a representative field": (lovvedtak_rc2, lambda r: r.update(representatives=["x"])),
    "besl_o without hints": (
        besl_o_rc2,
        lambda r: r.update(evidence=[e for e in r["evidence"] if e["role"] != "decision_hint"]),
    ),
    "a released state": (besl_o_rc2, lambda r: r.update(release_state="released")),
    "besl_o without its second confirmation": (besl_o_rc2, lambda r: r.pop("second_confirmation")),
    "a lovvedtak with a second confirmation": (
        lovvedtak_rc2,
        lambda r: r.update(
            second_confirmation={"outcome": "CONFIRMED_TWICE", "parser_version": "lagting-agenda-1"}
        ),
    ),
    "CONFIRMED_TWICE without its agenda item": (
        besl_o_rc2,
        lambda r: r.update(
            evidence=[e for e in r["evidence"] if e["role"] != "decision_confirmation"]
        ),
    ),
    "an agenda item for a SINGLE_SOURCE record": (
        besl_o_rc2,
        lambda r: r["second_confirmation"].update(outcome="SINGLE_SOURCE", reason="x"),
    ),
    "an outcome short of CONFIRMED_TWICE without a reason": (
        besl_o_rc2,
        lambda r: r.update(
            second_confirmation={"outcome": "CONFLICT", "parser_version": "lagting-agenda-1"},
            evidence=[e for e in r["evidence"] if e["role"] != "decision_confirmation"],
        ),
    ),
    "another confirmation parser named": (
        besl_o_rc2,
        lambda r: r["second_confirmation"].update(parser_version="lagting-agenda-2"),
    ),
}


@pytest.mark.parametrize("case", sorted(SCHEMA_REFUSALS))
def test_the_schema_refuses(case: str) -> None:
    assert schema_problems(_mutated(*SCHEMA_REFUSALS[case]))


def test_a_non_attested_besl_o_record_carries_no_proposal() -> None:
    def unresolved(record: Record) -> None:
        record.update(status="unresolved", sak_id=None, reason="x", reason_code="case_not_found")
        record["edge_status"]["decision_case"] = "unresolved"
        record["evidence"] = record["evidence"][:2]

    record = _mutated(besl_o_rc2, unresolved)
    assert schema_problems(record)
    _drop_proposal(record)
    assert schema_problems(record)
    record.pop("second_confirmation")
    assert record_problems(record) == []


def _replace_role(role: str, new: Record) -> Any:
    def change(record: Record) -> None:
        record["evidence"] = [e for e in record["evidence"] if e["role"] != role] + [new]

    return change


def _parser(role: str, version: str) -> Any:
    def change(record: Record) -> None:
        for item in record["evidence"]:
            if item["role"] == role:
                item["parser_version"] = version

    return change


PUBLICATION = evidence(
    "decision_publication",
    "https://data.stortinget.no/eksport/publikasjoner?publikasjontype=lovvedtak&sesjonid=2008-2009",
    "publikasjoner/2008-2009",
    "lovvedtak-discovery-2",
)
INVARIANT_REFUSALS = {
    "besl_o with a publication list": (
        besl_o_rc2,
        lambda r: r["evidence"].append(copy.deepcopy(PUBLICATION)),
    ),
    "lovvedtak with a hint": (lovvedtak_rc2, lambda r: r["evidence"].append(_hint("2021-2022"))),
    "the research hint parser": (besl_o_rc2, _parser("decision_hint", "besl-o-discovery-4")),
    "a Lovvedtak case parser on besl_o": (besl_o_rc2, _parser("decision_case", "sak-xml-2")),
    "a Besl. O. case parser on lovvedtak": (
        lovvedtak_rc2,
        _parser("decision_case", "sak-besl-o-1"),
    ),
    "the header reader of the other kind": (
        besl_o_rc2,
        _parser("law_decision_pair", "lovtidend-identity-1"),
    ),
    "one hint only": (
        besl_o_rc2,
        lambda r: r.update(
            evidence=[e for e in r["evidence"] if e["upstream_id"] != "saker/2007-2008"]
        ),
    ),
    "a hint of a third session": (besl_o_rc2, _replace_role("decision_hint", _hint("2006-2007"))),
    "an agenda of another endpoint": (
        besl_o_rc2,
        _replace_role(
            "decision_confirmation",
            evidence(
                "decision_confirmation",
                "https://data.stortinget.no/eksport/sak?sakid=41000",
                "dagsorden/3002",
                "lagting-agenda-1",
            ),
        ),
    ),
    "an agenda URL naming another meeting": (
        besl_o_rc2,
        _replace_role(
            "decision_confirmation",
            evidence(
                "decision_confirmation",
                "https://data.stortinget.no/eksport/dagsorden?moteid=3003",
                "dagsorden/3002",
                "lagting-agenda-1",
            ),
        ),
    ),
    "a listing URL naming another session": (
        besl_o_rc2,
        _replace_role(
            "confirmation_session",
            evidence(
                "confirmation_session",
                "https://data.stortinget.no/eksport/moter?sesjonid=2007-2008",
                "moter/2008-2009",
                "lagting-meetings-1",
            ),
        ),
    ),
    "an agenda read by another parser": (
        besl_o_rc2,
        _parser("decision_confirmation", "sak-besl-o-1"),
    ),
    "the session listing of another session": (
        besl_o_rc2,
        _replace_role(
            "confirmation_session",
            evidence(
                "confirmation_session",
                "https://data.stortinget.no/eksport/moter?sesjonid=2007-2008",
                "moter/2007-2008",
                "lagting-meetings-1",
            ),
        ),
    ),
    "a case that is not the record's sak": (
        besl_o_rc2,
        _replace_role(
            "decision_case",
            evidence(
                "decision_case",
                "https://data.stortinget.no/eksport/sak?sakid=41001",
                "sak/41001",
                BESL_O_CASE_PARSER_VERSION,
            ),
        ),
    ),
}


@pytest.mark.parametrize("case", sorted(INVARIANT_REFUSALS))
def test_the_release_invariants_refuse(case: str) -> None:
    record = _mutated(*INVARIANT_REFUSALS[case])
    assert record_problems(record)


def test_the_release_invariants_never_judge_another_contract() -> None:
    record = besl_o_rc2()
    record["evidence"].append(copy.deepcopy(PUBLICATION))
    assert rc2_problems(record)
    for version in ("1.0.0-rc", "2.0.0-research"):
        assert rc2_problems({**record, "schema_version": version}) == []
