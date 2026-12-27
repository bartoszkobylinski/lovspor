"""End to end (E18): research build of Besl. O. chains from a research capture.

Capture through the real code (HTTP mocked), build offline with `besl_o`, then
check against the same capture. Every outcome stays in the file, nothing is
chosen, every record is research_only under 2.0.0-research, and the default
build of the same capture is the 1.0.0-rc file it always was.
"""

import json
from pathlib import Path

import pytest
from pytest_httpx import HTTPXMock
from typer.testing import CliRunner

from lovspor.cli import app
from lovspor.crosswalk import capture as cap
from lovspor.crosswalk.build import BuildOptions, build
from lovspor.crosswalk.check import check
from lovspor.crosswalk.contract import (
    RESEARCH_SCHEMA_VERSION,
    SCHEMA_VERSION,
    require_release_schema,
)
from lovspor.crosswalk.errors import CrosswalkError
from tests.unit.cli_output import said
from tests.unit.crosswalk_besl_o_support import EXPECTED, LAWS, mock_besl_o_scenario
from tests.unit.crosswalk_support import COMMIT, PRODUCER, FakeClock


@pytest.fixture
def research_cache(tmp_path: Path, httpx_mock: HTTPXMock) -> Path:
    mock_besl_o_scenario(httpx_mock)
    clock = FakeClock()
    pacer = cap.Pacer(tmp_path / "progress.log", clock=clock, sleep=clock.sleep)
    cache = tmp_path / "capture"
    cap.capture_with_besl_o(cache, LAWS, COMMIT, cap.Sources(pacer=pacer))
    return cache


def _records(data: bytes) -> dict[str, dict]:
    return {r["amending_lov_id"]: r for r in map(json.loads, data.splitlines())}


def _research(cache: Path) -> bytes:
    return build(cache, BuildOptions(PRODUCER, besl_o=True))


def test_every_act_keeps_its_own_outcome(research_cache: Path) -> None:
    records = _records(_research(research_cache))
    assert sorted(records) == LAWS
    found = {k: (r["status"], r.get("reason_code"), r["sak_id"]) for k, r in records.items()}
    assert found == EXPECTED


def test_every_research_record_is_research_only_and_versioned(research_cache: Path) -> None:
    records = _records(_research(research_cache)).values()
    assert {r["schema_version"] for r in records} == {RESEARCH_SCHEMA_VERSION}
    assert {r["release_state"] for r in records} == {"research_only"}


def test_an_attested_besl_o_chain_carries_its_sources(research_cache: Path) -> None:
    record = _records(_research(research_cache))["LOV-2002-06-07-18"]
    assert record["decision"] == {"kind": "besl_o", "session_id": "2001-2002", "number": 45}
    roles = {(e["role"], e["upstream_id"], e["parser_version"]) for e in record["evidence"]}
    assert ("decision_case", "sak/23063", "sak-besl-o-1") in roles
    assert {u for r, u, _ in roles if r == "decision_hint"} == {
        "saker/2001-2002",
        "saker/2000-2001",
    }
    assert (
        "law_decision_pair",
        "lovtidend-avd1-2001-2025.tar.bz2!lti/2002/nl-20020607-018.xml",
        "besl-o-header-1",
    ) in roles
    assert not any(e["role"] == "decision_publication" for e in record["evidence"])
    assert [e["law_id"] for e in record["sanction_events"]] == ["LOV-2002-06-07-18"]
    assert all(
        e["body_sha256"] and e["retrieved_at"] and e["source_url"] for e in record["evidence"]
    )


def test_the_research_file_checks_strictly_against_its_capture(research_cache: Path) -> None:
    report = check(_research(research_cache), cache=research_cache)
    assert report.problems == [] and report.unverified == []


def test_the_research_build_is_byte_reproducible(research_cache: Path) -> None:
    assert _research(research_cache) == _research(research_cache)


def test_the_default_build_of_the_same_capture_is_unchanged_1_0_0_rc(research_cache: Path) -> None:
    records = _records(build(research_cache, BuildOptions(PRODUCER))).values()
    assert {r["schema_version"] for r in records} == {SCHEMA_VERSION}
    assert {(r["status"], r["reason_code"]) for r in records} == {
        ("unsupported", "decision_kind_not_supported")
    }


def test_a_research_build_needs_a_research_capture(tmp_path: Path, httpx_mock: HTTPXMock) -> None:
    mock_besl_o_scenario(httpx_mock, stortinget=False)
    clock = FakeClock()
    pacer = cap.Pacer(tmp_path / "progress.log", clock=clock, sleep=clock.sleep)
    cap.capture(tmp_path / "c", LAWS, COMMIT, cap.Sources(pacer=pacer))
    with pytest.raises(CrosswalkError, match="--besl-o"):
        build(tmp_path / "c", BuildOptions(PRODUCER, besl_o=True))


def test_release_tooling_refuses_the_research_file(research_cache: Path) -> None:
    records = list(_records(_research(research_cache)).values())
    with pytest.raises(CrosswalkError, match="research only"):
        require_release_schema(records)


def test_the_build_research_command_writes_the_research_file(
    research_cache: Path, tmp_path: Path
) -> None:
    out = tmp_path / "research.jsonl"
    args = [
        "ops",
        "crosswalk",
        "build-research",
        "--cache",
        str(research_cache),
        "--output",
        str(out),
        "--producer-commit",
        PRODUCER,
    ]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    assert out.read_bytes() == _research(research_cache)


def test_the_build_research_command_does_not_overwrite(
    research_cache: Path, tmp_path: Path
) -> None:
    out = tmp_path / "research.jsonl"
    out.write_bytes(b"existing data\n")
    result = CliRunner().invoke(
        app,
        [
            "ops",
            "crosswalk",
            "build-research",
            "--cache",
            str(research_cache),
            "--output",
            str(out),
            "--producer-commit",
            PRODUCER,
        ],
    )
    assert result.exit_code == 1
    assert said("refusing to overwrite", result.output)
    assert out.read_bytes() == b"existing data\n"
    assert not (tmp_path / ".research.jsonl.partial").exists()


def test_the_build_research_command_refuses_a_default_capture_without_output(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    mock_besl_o_scenario(httpx_mock, stortinget=False)
    clock = FakeClock()
    pacer = cap.Pacer(tmp_path / "progress.log", clock=clock, sleep=clock.sleep)
    cache, out = tmp_path / "capture", tmp_path / "research.jsonl"
    cap.capture(cache, LAWS, COMMIT, cap.Sources(pacer=pacer))
    result = CliRunner().invoke(
        app,
        [
            "ops",
            "crosswalk",
            "build-research",
            "--cache",
            str(cache),
            "--output",
            str(out),
            "--producer-commit",
            PRODUCER,
        ],
    )
    assert result.exit_code == 1
    assert said("this capture holds no Besl. O. sources", result.output)
    assert not out.exists()
    assert not (tmp_path / ".research.jsonl.partial").exists()


def test_the_default_build_command_has_no_research_switch() -> None:
    result = CliRunner().invoke(
        app, ["ops", "crosswalk", "build", "--help"], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 0 and said("--producer-commit", result.output)
    assert not said("--besl-o", result.output)
