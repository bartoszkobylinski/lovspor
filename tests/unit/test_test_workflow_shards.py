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


def _gate() -> str:
    """The expression that decides whether this event runs the full matrix."""
    return " ".join(_step("decide", "Run, carry or none")["env"]["GATE"].split())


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
    def test_the_shards_run_only_when_decide_says_run(self) -> None:
        shard = _jobs()["test-shard"]

        assert shard["needs"] == "decide"
        assert shard["if"] == "${{ !cancelled() && needs.decide.outputs.mode == 'run' }}"

    def test_the_verdict_runs_whatever_the_shards_did_and_on_a_failed_decide(self) -> None:
        """Skipped only on `none`, before the matrix expands: no required context is
        touched. A failed `decide` is red, never skipped (a skipped check passes)."""
        verdict = _jobs()["test"]
        condition = " ".join(verdict["if"].split())

        assert verdict["needs"] == ["decide", "test-shard"]
        assert condition == (
            "!cancelled() && (needs.decide.result != 'success' || "
            "needs.decide.outputs.mode == 'run' || needs.decide.outputs.mode == 'carry')"
        )
        run = _step("test", "Every shard passed")["run"]
        assert run.index('"$DECIDE_RESULT" != "success"') < run.index("suite_shards.py gate")

    def test_the_gate_requires_the_shard_jobs_success_and_the_evidence_check(self) -> None:
        gate = _step("test", "Every shard passed")

        assert gate["env"]["SHARDS_RESULT"] == "${{ needs.test-shard.result }}"
        run = gate["run"]
        assert run.index('"$SHARDS_RESULT" != "success"') < run.index("suite_shards.py gate")
        assert '--sha "$sha"' in run and "sha=$(git rev-parse HEAD)" in run

    def test_a_run_requires_its_own_shards_success_and_only_carry_reads_another_run(
        self,
    ) -> None:
        run = _step("test", "Every shard passed")["run"]
        download = _step("test", "Download every shard's evidence")["with"]

        assert 'elif [ "$SHARDS_RESULT" != "success" ]' in run
        assert download["run-id"] == (
            "${{ needs.decide.outputs.mode == 'carry' && needs.decide.outputs.run_id "
            "|| github.run_id }}"
        )

    def test_carried_evidence_must_name_one_commit_and_is_gated_again(self) -> None:
        run = _step("test", "Every shard passed")["run"]
        carry = run[run.index('if [ "$MODE" = "carry" ]') : run.index("elif")]

        assert 'sha=$(cat "$RUNNER_TEMP"/shards/*/sha.txt | sort -u)' in carry
        assert "-ne 1" in carry and "exit 1" in carry
        assert run.index("elif") < run.index("suite_shards.py gate")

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

    def test_the_gate_runs_on_a_base_change_and_skips_other_edits(self) -> None:
        assert self.CHANGED_BASE in _gate()

    def test_edited_and_labeled_are_triggers_beside_the_defaults_and_ready(self) -> None:
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        types = set(workflow[True]["pull_request"]["types"])

        assert types >= {
            "opened",
            "synchronize",
            "reopened",
            "ready_for_review",
            "edited",
            "labeled",
        }


class TestMergeGate:
    """MERGE_GATE_MODE (docs/ci-performance.md §25): unset keeps today's behaviour;
    `auto` (or `label`, its older name) leaves a PR's matrix to the PR Pipeline after
    `ready` (E9), and this workflow runs it on a PR only for a retarget or the fallback
    label."""

    def test_a_push_always_runs_the_matrix(self) -> None:
        assert _gate().startswith("${{ github.event_name != 'pull_request' ||")

    def test_a_draft_never_runs_the_matrix(self) -> None:
        assert "(github.event.pull_request.draft == false &&" in _gate()

    def test_in_the_gate_modes_only_a_retarget_or_the_label_runs_the_matrix(self) -> None:
        assert (
            "(((vars.MERGE_GATE_MODE == 'auto' || vars.MERGE_GATE_MODE == 'label') && "
            "((github.event.action == 'edited' && github.event.changes.base != null) || "
            "(github.event.action == 'labeled' && github.event.label.name == 'merge-gate'))) ||"
        ) in _gate()

    def test_any_other_mode_is_todays_gate_and_ignores_labels(self) -> None:
        assert (
            "(vars.MERGE_GATE_MODE != 'auto' && vars.MERGE_GATE_MODE != 'label' && "
            "(github.event.action != 'edited' || github.event.changes.base != null) && "
            "github.event.action != 'labeled')"
        ) in _gate()

    def test_decide_passes_the_gate_head_and_draft_to_the_script(self) -> None:
        step = _step("decide", "Run, carry or none")

        assert step["env"]["HEAD_SHA"] == "${{ github.event.pull_request.head.sha || github.sha }}"
        assert step["env"]["DRAFT"] == "${{ github.event.pull_request.draft == true }}"
        assert '--head "$HEAD_SHA" --gate "$GATE" --draft "$DRAFT"' in step["run"]
        assert '--retarget "$RETARGET" --this-run "$GITHUB_RUN_ID"' in step["run"]
        assert step["env"]["PR"] == "${{ github.event.pull_request.number }}"
        assert step["env"]["RETARGET"] == (
            "${{ github.event.action == 'edited' && github.event.changes.base != null }}"
        )
        assert "[ -x scripts/ci/gate_mode.py ]" in step["run"]


PIPELINE = WORKFLOW.parent / "pr-pipeline.yml"


def _pipeline() -> dict[str, Any]:
    return yaml.safe_load(PIPELINE.read_text(encoding="utf-8"))


class TestPipelineMatrix:
    """E9: the PR Pipeline runs the required matrix after `ready`, with no label."""

    def test_the_shard_and_verdict_jobs_are_test_yml_s_exactly(self) -> None:
        jobs = _pipeline()["jobs"]

        for job in ("test-shard", "test"):
            assert jobs[job] == _jobs()[job], job

    def test_the_shards_run_past_a_skipped_author_round(self) -> None:
        """Sandbox, 2026-12-20: on a later push the author lane is skipped, and GitHub
        skips every job below a skipped one unless its condition holds a status
        function. Without `!cancelled()` the shards were skipped on mode=run and
        `test (3.x)` turned red on every PR's second push."""
        assert _pipeline()["jobs"]["test-shard"]["if"].startswith("${{ !cancelled() && ")

    def test_decide_waits_for_ready_and_always_answers(self) -> None:
        """`!cancelled()`: a skipped or failed `ready` must still reach a decision of
        none, or the verdict would run on a failed `decide` and turn red."""
        decide = _pipeline()["jobs"]["decide"]

        assert decide["needs"] == ["ready"]
        assert decide["if"] == "${{ !cancelled() }}"
        assert decide["permissions"] == {"contents": "read", "pull-requests": "read"}

    def test_decide_hands_the_script_ready_the_mode_and_the_head(self) -> None:
        step = next(s for s in _pipeline()["jobs"]["decide"]["steps"] if s.get("id") == "mode")

        assert step["env"]["READY"] == "${{ needs.ready.result }}"
        assert step["env"]["MERGE_GATE_MODE"] == "${{ vars.MERGE_GATE_MODE }}"
        assert step["env"]["HEAD_SHA"] == "${{ github.event.pull_request.head.sha || github.sha }}"
        assert '--pipeline-ready "$READY" --merge-gate-mode "$MERGE_GATE_MODE"' in step["run"]
        assert "[ -x scripts/ci/gate_mode.py ]" in step["run"]

    def test_a_fork_pr_is_told_its_matrix_will_not_start_by_itself(self) -> None:
        """Review of E9: a fork never reaches `ready`, so it would wait with no reason."""
        step = next(s for s in _pipeline()["jobs"]["decide"]["steps"] if s.get("id") == "mode")

        assert step["env"]["FORK"] == (
            "${{ github.event_name == 'pull_request' && "
            "github.event.pull_request.head.repo.full_name != github.repository }}"
        )
        assert "::warning::fork PR: no automatic matrix" in step["run"]

    def test_ready_cannot_hold_the_matrix_for_six_hours(self) -> None:
        assert _pipeline()["jobs"]["ready"]["timeout-minutes"] <= 15

    def test_no_metadata_event_can_start_a_newer_pipeline_run(self) -> None:
        """The ruleset reads the newest run of a workflow on a head (#1360). The
        pipeline listens to no edit or label event, so none hides its matrix."""
        types = set(_pipeline()[True]["pull_request"]["types"])

        assert types == {"opened", "synchronize", "reopened", "ready_for_review"}


class TestCarry:
    """Review of the first draft: carried evidence is this PR's, on this head and base."""

    def test_every_shard_records_the_head_and_base_it_ran_for(self) -> None:
        pytest_step = _step("test-shard", "Pytest")
        upload = _step("test-shard", "Upload the shard's evidence")["with"]["path"]

        assert 'echo "$HEAD_SHA" > "$OUT/head.txt"' in pytest_step["run"]
        assert 'echo "$BASE_REF" > "$OUT/base.txt"' in pytest_step["run"]
        assert pytest_step["env"]["HEAD_SHA"] == (
            "${{ github.event.pull_request.head.sha || github.sha }}"
        )
        assert pytest_step["env"]["BASE_REF"] == (
            "${{ github.event.pull_request.base.ref || github.ref_name }}"
        )
        assert "/shard/head.txt" in upload and "/shard/base.txt" in upload

    def test_carry_refuses_evidence_for_another_head_or_base(self) -> None:
        gate = _step("test", "Every shard passed")
        run = gate["run"]
        carry = run[run.index('if [ "$MODE" = "carry" ]') : run.index("elif")]

        assert (
            gate["env"]["BASE_REF"]
            == "${{ github.event.pull_request.base.ref || github.ref_name }}"
        )
        assert '!= "$HEAD_SHA" ]' in carry and '!= "$BASE_REF" ]' in carry

    def test_runs_on_one_head_queue_and_are_never_cancelled(self) -> None:
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))

        assert workflow["concurrency"] == {
            "group": "test-${{ github.event.pull_request.number || 'push' }}-"
            "${{ github.event.pull_request.head.sha || github.sha }}",
            "cancel-in-progress": False,
        }
