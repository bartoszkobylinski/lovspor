"""#1070: a 2.0.0-research file is refused by the real release functions, not only the gate.

`require_release_schema` is called from `release.promote` and from
`manifest.build_manifest`. These tests send a valid research file, the research
build of a `--besl-o` capture that passes `check` against that capture, through
both functions and both CLI commands. The
refusal must name the research schema, and nothing may be written: no promoted
file, no manifest. Each test fails when its function's gate call is deleted.
"""

from pathlib import Path

import pytest
from pytest_httpx import HTTPXMock

from lovspor.crosswalk import approval as approvals
from lovspor.crosswalk import capture as cap
from lovspor.crosswalk.build import BuildOptions, build
from lovspor.crosswalk.canonical import parse_records
from lovspor.crosswalk.check import check
from lovspor.crosswalk.commands import manifest_impl, release_candidate_impl
from lovspor.crosswalk.errors import CrosswalkError
from lovspor.crosswalk.manifest import build_manifest
from lovspor.crosswalk.release import Approval, promote
from tests.unit.crosswalk_besl_o_support import LAWS, mock_besl_o_scenario
from tests.unit.crosswalk_signing import Signing, approval_body, approval_dir, new_signer, trust
from tests.unit.crosswalk_support import COMMIT, PRODUCER, FakeClock, make_capture

REFUSAL = r"schema \['2\.0\.0-research'\] is research only and never a release candidate"


@pytest.fixture
def capture_dir(tmp_path: Path, httpx_mock: HTTPXMock) -> Path:
    return make_capture(tmp_path / "capture", httpx_mock)


@pytest.fixture
def release_file(capture_dir: Path) -> bytes:
    return build(capture_dir, BuildOptions(producer_commit=PRODUCER))


@pytest.fixture
def research_cache(tmp_path: Path, httpx_mock: HTTPXMock) -> Path:
    mock_besl_o_scenario(httpx_mock)
    clock = FakeClock()
    pacer = cap.Pacer(tmp_path / "progress.log", clock=clock, sleep=clock.sleep)
    cache = tmp_path / "research-capture"
    cap.capture_with_besl_o(cache, LAWS, COMMIT, cap.Sources(pacer=pacer))
    return cache


@pytest.fixture
def research_file(research_cache: Path) -> bytes:
    """The research build: attested Besl. O. chains, valid, reproduced, never releasable."""
    return build(research_cache, BuildOptions(PRODUCER, besl_o=True))


@pytest.fixture
def signer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Signing:
    made = new_signer(tmp_path / "keys")
    trust(monkeypatch, made)
    return made


def _files(directory: Path) -> set[Path]:
    return {path for path in directory.rglob("*") if path.is_file()}


def test_the_research_file_passes_check_so_only_the_schema_gate_can_refuse_it(
    research_file: bytes, research_cache: Path
) -> None:
    report = check(research_file, cache=research_cache)
    assert report.passed, report.problems
    assert not report.unverified and not report.drifted
    assert {r["schema_version"] for r in report.records} == {"2.0.0-research"}
    assert any(
        (r["decision"] or {}).get("kind") == "besl_o" and r["status"] == "attested"
        for r in report.records
    )
    assert {r["release_state"] for r in report.records} == {"research_only"}


def test_promote_refuses_a_research_file_under_a_matching_approval(
    research_file: bytes, research_cache: Path
) -> None:
    approval = Approval.model_validate(approval_body(research_file))
    with pytest.raises(CrosswalkError, match=REFUSAL):
        promote(research_file, approval, research_cache)


def test_build_manifest_refuses_a_research_file_with_and_without_a_capture(
    research_file: bytes, research_cache: Path
) -> None:
    with pytest.raises(CrosswalkError, match=REFUSAL):
        build_manifest(research_file, "research.jsonl", research_cache)
    with pytest.raises(CrosswalkError, match=REFUSAL):
        build_manifest(research_file, "research.jsonl")


def test_the_release_candidate_command_writes_nothing_for_a_research_file(
    research_file: bytes, research_cache: Path, tmp_path: Path, signer: Signing
) -> None:
    proof = approval_dir(tmp_path / "proof", research_file, signer)
    data = tmp_path / "research.jsonl"
    data.write_bytes(research_file)
    output = tmp_path / "out" / "candidate.jsonl"
    output.parent.mkdir()
    before = _files(tmp_path)
    with pytest.raises(CrosswalkError, match=REFUSAL):
        release_candidate_impl(data, proof / approvals.APPROVAL_FILE, research_cache, output)
    assert not output.exists()
    assert _files(tmp_path) == before


def test_the_manifest_command_writes_nothing_for_a_research_file(
    research_file: bytes, research_cache: Path, tmp_path: Path
) -> None:
    data = tmp_path / "research.jsonl"
    data.write_bytes(research_file)
    output = tmp_path / "out" / "manifest.json"
    output.parent.mkdir()
    before = _files(tmp_path)
    for cache in (research_cache, None):
        with pytest.raises(CrosswalkError, match=REFUSAL):
            manifest_impl(data, output, cache)
    assert not output.exists()
    assert _files(tmp_path) == before


def test_the_same_records_under_1_0_0_rc_still_promote_and_describe(
    release_file: bytes, capture_dir: Path
) -> None:
    approval = Approval.model_validate(approval_body(release_file))
    promoted, counts = promote(release_file, approval, capture_dir)
    assert counts["promoted"] > 0
    after = parse_records(promoted)
    assert all(record in after for record in parse_records(release_file))
    described = build_manifest(release_file, "rc.jsonl", capture_dir)
    assert described["schema_version"] == "1.0.0-rc"
    assert described["release_state"] == "research_only"
