"""#1075: the parsed identity fields documented per parser version are the code's.

`docs/crosswalk-producer.md` ("Parsed identities") lists, per parser version, the
evidence roles it serves and the fields its parsed identity hashes. This reads that
table and compares it with the parser version constants, the keys each builder in
`lovspor.crosswalk.identity` returns, and the (version, role) pairs a research
build emits, so documentation, code and tests cannot drift apart silently.
"""

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pytest_httpx import HTTPXMock

from lovspor.crosswalk import capture as cap
from lovspor.crosswalk import identity
from lovspor.crosswalk.build import BuildOptions, build
from lovspor.crosswalk.canonical import parse_records
from lovspor.legislative_chain import CHAIN_PARSER_VERSION, ODELSTING_PARSER_VERSION
from lovspor.stortinget_besl_o import BESL_O_CASE_PARSER_VERSION, BESL_O_DISCOVERY_PARSER_VERSION
from lovspor.stortinget_case_source import SAK_PARSER_VERSION
from lovspor.stortinget_discovery import DISCOVERY_PARSER_VERSION
from tests.unit.crosswalk_besl_o_support import LAWS, mock_besl_o_scenario
from tests.unit.crosswalk_support import COMMIT, PRODUCER, FakeClock

DOC = Path(__file__).resolve().parents[2] / "docs" / "crosswalk-producer.md"
SECTION = re.compile(r"<!-- parsed-identities:start -->(.*?)<!-- parsed-identities:end -->", re.S)
BUILDERS: dict[str, Callable[[], dict[str, Any]]] = {
    CHAIN_PARSER_VERSION: lambda: identity.law_identity("LOV-x", []),
    ODELSTING_PARSER_VERSION: lambda: identity.besl_o_identity("LOV-x", []),
    SAK_PARSER_VERSION: lambda: identity.case_identity(1, "2001-2002", []),
    DISCOVERY_PARSER_VERSION: lambda: identity.publication_identity("2001-2002", []),
    BESL_O_DISCOVERY_PARSER_VERSION: lambda: identity.besl_o_hint_identity("2001-2002", []),
    BESL_O_CASE_PARSER_VERSION: lambda: identity.besl_o_case_identity(1, []),
}


def _names(cell: str) -> set[str]:
    return set(re.findall(r"`([^`]+)`", cell))


def _table() -> dict[str, tuple[set[str], set[str]]]:
    found = SECTION.search(DOC.read_text(encoding="utf-8"))
    assert found is not None, "the parsed identities table is missing"
    rows = [line.strip("|").split("|") for line in found.group(1).splitlines() if "`" in line]
    return {_names(v).pop(): (_names(roles), _names(fields)) for v, roles, fields in rows}


def test_the_table_lists_exactly_the_parser_versions_with_an_identity() -> None:
    assert set(_table()) == set(BUILDERS)


def test_each_documented_field_list_is_what_the_builder_hashes() -> None:
    table = _table()
    for version, made in BUILDERS.items():
        assert table[version][1] == set(made()), version


def test_each_version_and_role_a_research_build_emits_is_documented(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    mock_besl_o_scenario(httpx_mock)
    clock = FakeClock()
    pacer = cap.Pacer(tmp_path / "progress.log", clock=clock, sleep=clock.sleep)
    cap.capture_with_besl_o(tmp_path / "c", LAWS, COMMIT, cap.Sources(pacer=pacer))
    records = parse_records(build(tmp_path / "c", BuildOptions(PRODUCER, besl_o=True)))
    emitted = {(e["parser_version"], e["role"]) for r in records for e in r["evidence"]}
    documented = {(v, role) for v, (roles, _) in _table().items() for role in roles}
    assert (BESL_O_DISCOVERY_PARSER_VERSION, "decision_hint") in emitted
    assert emitted <= documented
