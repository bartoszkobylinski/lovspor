"""#1075: the parsed identity fields documented per parser version are the code's.

`docs/crosswalk-producer.md` ("Parsed identities") lists, per parser version, the
evidence roles it serves and the fields its parsed identity hashes. This reads that
table and compares it with the parser version constants, the keys each builder in
`lovspor.crosswalk.identity` returns, and the (version, role) pairs that a
Lovvedtak build, a Besl. O. research build and a 2.0.0-rc build emit together, so documentation,
code and tests cannot drift apart silently.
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
from lovspor.lagting_agenda import LAGTING_AGENDA_PARSER_VERSION, LAGTING_MEETINGS_PARSER_VERSION
from lovspor.legislative_chain import (
    CHAIN_PARSER_VERSION,
    INNST_O_PARSER_VERSION,
    ODELSTING_PARSER_VERSION,
)
from lovspor.stortinget_besl_o import (
    BESL_O_CASE_PARSER_VERSION,
    BESL_O_COMPETITOR_PARSER_VERSION,
    BESL_O_DISCOVERY_PARSER_VERSION,
)
from lovspor.stortinget_case_source import SAK_PARSER_VERSION
from lovspor.stortinget_discovery import DISCOVERY_PARSER_VERSION
from tests.unit.crosswalk_besl_o_support import LAWS, mock_besl_o_scenario
from tests.unit.crosswalk_rc2_support import with_lagting
from tests.unit.crosswalk_support import COMMIT, PRODUCER, FakeClock, make_capture

DOC = Path(__file__).resolve().parents[2] / "docs" / "crosswalk-producer.md"
SECTION = re.compile(r"<!-- parsed-identities:start -->(.*?)<!-- parsed-identities:end -->", re.S)
BUILDERS: dict[str, Callable[[], dict[str, Any]]] = {
    CHAIN_PARSER_VERSION: lambda: identity.law_identity("LOV-x", []),
    ODELSTING_PARSER_VERSION: lambda: identity.besl_o_identity("LOV-x", []),
    SAK_PARSER_VERSION: lambda: identity.case_identity(1, "2001-2002", []),
    DISCOVERY_PARSER_VERSION: lambda: identity.publication_identity("2001-2002", []),
    BESL_O_DISCOVERY_PARSER_VERSION: lambda: identity.besl_o_hint_identity(
        "2001-2002", [], INNST_O_PARSER_VERSION
    ),
    BESL_O_COMPETITOR_PARSER_VERSION: lambda: identity.besl_o_hint_identity(
        "2001-2002", [], INNST_O_PARSER_VERSION
    ),
    BESL_O_CASE_PARSER_VERSION: lambda: identity.besl_o_case_identity(1, []),
    LAGTING_MEETINGS_PARSER_VERSION: lambda: identity.lagting_meetings_identity("2001-2002", []),
    LAGTING_AGENDA_PARSER_VERSION: lambda: identity.lagting_item_identity({}, 1, [], (1, 1)),
}


def _names(cell: str) -> set[str]:
    return set(re.findall(r"`([^`]+)`", cell))


def _table() -> dict[str, tuple[set[str], set[str]]]:
    found = SECTION.search(DOC.read_text(encoding="utf-8"))
    assert found is not None, "the parsed identities table is missing"
    rows = [line.strip("|").split("|") for line in found.group(1).splitlines() if "`" in line]
    table = {}
    for version, roles, fields in rows:
        (name,) = _names(version)
        table[name] = (_names(roles), _names(fields))
    assert len(table) == len(rows), "a parser version is listed twice"
    return table


def test_the_table_lists_exactly_the_parser_versions_with_an_identity() -> None:
    assert set(_table()) == set(BUILDERS)


def test_each_documented_field_list_is_what_the_builder_hashes() -> None:
    table = _table()
    for version, made in BUILDERS.items():
        assert table[version][1] == set(made()), version


def _emitted(records: list[dict[str, Any]]) -> set[tuple[str, str]]:
    return {(e["parser_version"], e["role"]) for r in records for e in r["evidence"]}


def test_the_documented_roles_are_exactly_those_the_builds_emit(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    lovvedtak = parse_records(
        build(make_capture(tmp_path / "l", httpx_mock), BuildOptions(PRODUCER))
    )
    mock_besl_o_scenario(httpx_mock)
    clock = FakeClock()
    pacer = cap.Pacer(tmp_path / "progress.log", clock=clock, sleep=clock.sleep)
    cap.capture_with_besl_o(tmp_path / "b", LAWS, COMMIT, cap.Sources(pacer=pacer))
    besl_o = parse_records(build(tmp_path / "b", BuildOptions(PRODUCER, besl_o=True)))
    confirmed = with_lagting(tmp_path, tmp_path / "b")
    release = parse_records(build(confirmed, BuildOptions(PRODUCER, contract="2.0.0-rc")))
    documented = {(v, role) for v, (roles, _) in _table().items() for role in roles}
    assert _emitted(lovvedtak) | _emitted(besl_o) | _emitted(release) == documented
