"""Boundary checks for research decision-hint provenance."""

import pytest

from lovspor.crosswalk.contract import record_problems, schema_problems
from tests.unit.test_crosswalk_contract_research import besl_o_attested


@pytest.mark.parametrize(
    "query",
    [
        "sesjonid=2008-2009&sesjonid=2008-2009",
        "sesjonid=2008-2009&sesjonid=2007-2008",
        "sesjonid=2008-2009&extra=1",
        "sesjonid=",
        "other=2008-2009",
    ],
)
def test_hint_query_must_identify_only_its_listing(query: str) -> None:
    record = besl_o_attested()
    hint = next(e for e in record["evidence"] if e["role"] == "decision_hint")
    hint["source_url"] = f"https://data.stortinget.no/eksport/saker?{query}"
    assert schema_problems(record) == []
    assert any("decision_hint" in problem for problem in record_problems(record))


def test_every_hint_must_name_an_allowed_session() -> None:
    record = besl_o_attested()
    hint = next(e for e in record["evidence"] if e["role"] == "decision_hint").copy()
    hint["upstream_id"] = "saker/2006-2007"
    hint["source_url"] = "https://data.stortinget.no/eksport/saker?sesjonid=2006-2007"
    record["evidence"].append(hint)
    assert schema_problems(record) == []
    assert any("decision_hint saker/2006-2007" in p for p in record_problems(record))


def test_research_schema_refuses_released_state() -> None:
    record = besl_o_attested()
    record["release_state"] = "released"
    assert any(p.startswith("/release_state:") for p in schema_problems(record))
