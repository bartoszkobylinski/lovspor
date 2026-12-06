"""The wiring of the sharded Test workflow: what makes `test (3.x)` fail closed.

suite_shards.py's gate is tested on its own (test_suite_shards.py). These tests read
.github/workflows/test.yml and pin the parts of the wiring whose drift would let a
required check pass on less than the whole suite, or drop the coverage threshold.
"""

from collections import Counter
from pathlib import Path
from typing import Any

import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "test.yml"


def _jobs() -> dict[str, Any]:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]


def _shard_entries() -> list[dict[str, Any]]:
    return _jobs()["test-shard"]["strategy"]["matrix"]["include"]


def _gate_entries() -> dict[str, dict[str, Any]]:
    matrix = _jobs()["test"]["strategy"]["matrix"]
    return {entry["python-version"]: entry for entry in matrix["include"]}


def _step(job: str, prefix: str) -> dict[str, Any]:
    return next(s for s in _jobs()[job]["steps"] if s.get("name", "").startswith(prefix))


def test_retargeting_a_pr_runs_the_required_test_checks() -> None:
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    # PyYAML's YAML 1.1 loader parses the GitHub Actions key "on" as True.
    pull_request = workflow[True]["pull_request"]

    assert pull_request is None or "edited" in pull_request.get("types", [])


class TestShardPlan:
    def test_every_gated_interpreter_has_exactly_its_declared_shards(self) -> None:
        shards = _shard_entries()
        per_version = Counter(entry["python-version"] for entry in shards)

        for version, gate in _gate_entries().items():
            assert per_version[version] == gate["shards"], version
            numbers = sorted(e["shard"] for e in shards if e["python-version"] == version)
            assert numbers == list(range(1, gate["shards"] + 1)), version
            assert {e["shards"] for e in shards if e["python-version"] == version} == {
                gate["shards"]
            }

    def test_the_gate_covers_every_interpreter_it_shards_and_no_other(self) -> None:
        gated = set(_jobs()["test"]["strategy"]["matrix"]["python-version"])

        assert gated == set(_gate_entries()) == {e["python-version"] for e in _shard_entries()}


class TestCoverage:
    def test_the_shards_and_the_gate_agree_on_which_interpreter_measures_coverage(self) -> None:
        for entry in _shard_entries():
            assert entry["coverage"] is _gate_entries()[entry["python-version"]]["coverage"]

    def test_coverage_is_measured_on_3_12(self) -> None:
        """3.12 is what production runs (`.python-version`); the threshold must hold there."""
        assert _gate_entries()["3.12"]["coverage"] is True

    def test_the_threshold_and_the_coverage_evidence_follow_the_matrix_flag(self) -> None:
        threshold = _step("test", "Coverage threshold")
        gate = _step("test", "Every shard passed")

        assert threshold["if"] == "matrix.coverage"
        assert "--fail-under=90" in threshold["run"]
        assert gate["env"]["COVERAGE"] == "${{ matrix.coverage && '--require-coverage' || '' }}"


class TestGateFailsClosed:
    def test_the_gate_runs_whatever_the_shards_did_but_not_on_a_draft(self) -> None:
        jobs = _jobs()
        condition = " ".join(jobs["test"]["if"].split())

        assert condition.startswith("!cancelled() &&")
        assert " ".join(jobs["test-shard"]["if"].split()) in condition
        assert jobs["test"]["needs"] == "test-shard"

    def test_the_gate_requires_the_shard_jobs_success_and_the_evidence_check(self) -> None:
        gate = _step("test", "Every shard passed")

        assert gate["env"]["SHARDS_RESULT"] == "${{ needs.test-shard.result }}"
        run = gate["run"]
        assert run.index('"$SHARDS_RESULT" != "success"') < run.index("suite_shards.py gate")
        assert '--sha "$sha"' in run and "sha=$(git rev-parse HEAD)" in run

    def test_every_piece_of_evidence_the_gate_reads_is_uploaded(self) -> None:
        upload = _step("test-shard", "Upload the shard's evidence")["with"]

        for name in ("collected.txt", "junit.xml", "sha.txt", "passed", ".coverage.shard-*"):
            assert f"/shard/{name}" in upload["path"], name
        assert upload["include-hidden-files"] is True
        assert upload["overwrite"] is True

    def test_a_shard_records_its_commit_before_and_its_pass_after_pytest(self) -> None:
        run = _step("test-shard", "Pytest")["run"]

        assert run.index('git rev-parse HEAD > "$OUT/sha.txt"') < run.index("uv run pytest")
        assert run.index("uv run pytest") < run.index('echo passed > "$OUT/passed"')


class TestRetarget:
    """A base change reruns the suite; any other edit runs nothing (#1158, Codex round 1)."""

    CHANGED_BASE = "(github.event.action != 'edited' || github.event.changes.base != null)"

    def test_both_jobs_run_on_a_base_change_and_skip_other_edits(self) -> None:
        for job in ("test-shard", "test"):
            assert self.CHANGED_BASE in " ".join(_jobs()[job]["if"].split()), job

    def test_edited_is_a_trigger_beside_the_defaults_and_ready(self) -> None:
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        types = set(workflow[True]["pull_request"]["types"])

        assert types >= {"opened", "synchronize", "reopened", "ready_for_review", "edited"}
