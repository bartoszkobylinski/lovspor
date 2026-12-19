"""codex-tests must end in a verdict, never in a silent cancel (#854, #839).

The verdict lane ran the unit suite serially. At 24 640 tests it reached 33 %
in the job's 30 minutes (PR #1062, run 46506444383), and GitHub cancelled the
job: every `failure()` step skipped, the out-of-job reporter fires only on
`failure`, and the PR was left with no label and no comment. These tests pin:

* the suite runs under xdist, as fast-ci runs the same suite, within its own
  wall-clock budget that ends in an explicit PIPELINE ERROR (exit 124), never
  a cancel and never a pass;
* the convergence verdict reads any status other than 0/1, and a missing junit
  report, as a pipeline error, never a pass;
* a pipeline error is labelled `needs-human:pipeline`, a failing test
  `needs-implementation-fix`;
* the job's own limit is a backstop above both suite budgets, and a lane that
  still hits it is reported as a timeout.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SUITE = ROOT / "scripts" / "ci" / "codex_suite.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "pr-pipeline.yml"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "ci" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


cc = _load("codex_convergence")
lanes = _load("classify_lane_failure")


def _jobs() -> dict[str, Any]:
    workflow: dict[str, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return workflow["jobs"]


def _step(job: str, name: str) -> dict[str, Any]:
    return next(step for step in _jobs()[job]["steps"] if step.get("name") == name)


# --- the bounded suite runner, run for real against a stand-in `uv` ---------


def _fake_uv(tmp_path: Path, body: str) -> dict[str, str]:
    """A `uv` that records its arguments and then runs `body`."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    uv = bin_dir / "uv"
    uv.write_text(f'#!/bin/sh\necho "uv $*"\n{body}\n', encoding="utf-8")
    uv.chmod(0o755)
    return {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}


def _suite(
    tmp_path: Path, env: dict[str, str], budget: str = "20"
) -> tuple[subprocess.CompletedProcess[str], str]:
    log = tmp_path / "suite.log"
    done = subprocess.run(
        [str(SUITE), budget, str(log), "tests/unit/", "-n", "auto"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=90,
    )
    return done, log.read_text(encoding="utf-8") if log.is_file() else ""


def test_a_passing_suite_exits_0_and_keeps_its_log(tmp_path: Path) -> None:
    done, log = _suite(tmp_path, _fake_uv(tmp_path, 'echo "24640 passed"; exit 0'))

    assert done.returncode == 0
    assert "uv run pytest tests/unit/ -n auto" in log
    assert "24640 passed" in log
    assert "PIPELINE ERROR" not in log + done.stderr


def test_failing_tests_exit_1_which_is_a_test_verdict(tmp_path: Path) -> None:
    done, log = _suite(tmp_path, _fake_uv(tmp_path, 'echo "1 failed"; exit 1'))

    assert done.returncode == 1
    assert "1 failed" in log
    assert "PIPELINE ERROR" not in log + done.stderr


@pytest.mark.parametrize("status", [2, 3, 4, 5])
def test_a_crash_or_collection_error_keeps_its_own_status(tmp_path: Path, status: int) -> None:
    done, _ = _suite(tmp_path, _fake_uv(tmp_path, f"exit {status}"))

    assert done.returncode == status


def test_a_suite_past_its_budget_is_stopped_as_a_pipeline_error(tmp_path: Path) -> None:
    """The budget, not GitHub's job limit, ends the run: the step reports 124,
    so the verdict and every escalation step still run."""
    marker = tmp_path / "worker.pid"
    # A background child stands in for an xdist worker: it must die with the run,
    # or it holds the log pipe open and the step hangs until the job limit.
    env = _fake_uv(tmp_path, f"sleep 300 & echo $! > {marker}\nsleep 300")
    started = time.monotonic()

    done, log = _suite(tmp_path, env, budget="5")

    assert done.returncode == 124
    assert time.monotonic() - started < 40
    assert "PIPELINE ERROR" in log
    assert "did not finish within 5s" in log
    worker = int(marker.read_text(encoding="utf-8").strip())
    with pytest.raises(ProcessLookupError):
        os.kill(worker, 0)


def test_without_timeout_on_path_the_budget_cannot_be_enforced_so_no_verdict(
    tmp_path: Path,
) -> None:
    env = _fake_uv(tmp_path, "exit 0")
    tools = tmp_path / "tools"
    tools.mkdir()
    for tool in ("bash", "tee", "dirname"):
        found = shutil.which(tool)
        assert found
        (tools / tool).symlink_to(found)
    env["PATH"] = f"{tmp_path / 'bin'}{os.pathsep}{tools}"

    done, _ = _suite(tmp_path, env)

    assert done.returncode not in (0, 1)
    assert "timeout(1)" in done.stderr


# --- the convergence verdict: an unknown outcome is never a pass ------------


def _repo(tmp_path: Path) -> Path:
    (tmp_path / "tests" / "unit").mkdir(parents=True)
    (tmp_path / "tests" / "unit" / "test_thing.py").write_text(
        "def test_new_contract(): ...\n", encoding="utf-8"
    )
    return tmp_path


def test_a_timed_out_suite_is_a_pipeline_error_with_its_own_words(tmp_path: Path) -> None:
    verdict = cc.classify(
        round_number=1, cap=3, failures=[], added=set(), repo=_repo(tmp_path), pytest_status=124
    )

    assert verdict.blocks
    assert verdict.pipeline_error is not None
    assert "budget" in verdict.pipeline_error
    comment = cc.render_comment(verdict, "https://run")
    assert comment.startswith("codex-tests PIPELINE ERROR")
    assert cc.BLOCKED_PHRASE not in comment


def test_failures_seen_before_a_pipeline_error_are_not_a_counted_round(tmp_path: Path) -> None:
    """A partial junit is not a verdict: its failures are shown, and the round
    counter (which reads the blocked phrase) does not count the round."""
    test = cc.TestId("tests/unit/test_thing.py", "test_new_contract")
    verdict = cc.classify(
        round_number=1, cap=3, failures=[test], added={test}, repo=_repo(tmp_path), pytest_status=2
    )

    comment = cc.render_comment(verdict, "https://run")

    assert verdict.blocks
    assert comment.startswith("codex-tests PIPELINE ERROR")
    assert cc.BLOCKED_PHRASE not in comment
    assert test.node in comment


@pytest.mark.parametrize("status", [-15, 2, 3, 4, 5, 124, 125, 137])
@pytest.mark.parametrize("advisory_only", [False, True])
def test_no_unknown_status_ever_becomes_a_pass(
    tmp_path: Path, status: int, advisory_only: bool
) -> None:
    """Beyond the cap every author failure is advisory, the one way a red suite
    reads green. It must never extend to a run that ended without a verdict."""
    test = cc.TestId("tests/unit/test_thing.py", "test_new_contract")
    verdict = cc.classify(
        round_number=9 if advisory_only else 1,
        cap=3,
        failures=[test] if advisory_only else [],
        added={test},
        repo=_repo(tmp_path),
        pytest_status=status,
    )

    assert verdict.blocks
    assert verdict.pipeline_error is not None


def _cli(tmp_path: Path, status: int, junit: str | None) -> dict[str, Any]:
    repo = _repo(tmp_path)
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "base"]):
        subprocess.run(["git", *args], cwd=repo, env=env, check=True)
    junit_path = tmp_path / "junit.xml"
    if junit is not None:
        junit_path.write_text(junit, encoding="utf-8")
    out = tmp_path / "verdict.json"
    cc.main(
        [
            "--repo",
            str(repo),
            "--before-sha",
            "HEAD",
            "--junit",
            str(junit_path),
            "--sticky-body",
            str(tmp_path / "none.md"),
            "--pytest-status",
            str(status),
            "--verdict",
            str(out),
            "--comment",
            str(tmp_path / "comment.md"),
        ]
    )
    result: dict[str, Any] = json.loads(out.read_text(encoding="utf-8"))
    return result


PASSING_JUNIT = (
    '<?xml version="1.0"?><testsuites><testsuite name="pytest">'
    '<testcase classname="tests.unit.test_thing" name="test_new_contract"/>'
    "</testsuite></testsuites>"
)


def test_one_full_pass_is_green(tmp_path: Path) -> None:
    verdict = _cli(tmp_path, 0, PASSING_JUNIT)

    assert verdict["blocks"] is False
    assert verdict["pipeline_error"] is None


def test_a_missing_junit_report_is_never_a_pass(tmp_path: Path) -> None:
    """Exit 0 with no report at all is not evidence that anything ran."""
    verdict = _cli(tmp_path, 0, None)

    assert verdict["blocks"] is True
    assert "junit" in verdict["pipeline_error"]


# --- the workflow ----------------------------------------------------------


def test_the_verdict_lane_runs_the_rounds_scope_in_parallel() -> None:
    """The scope scripts/ci/codex_targets.sh names (what the PR and the agent's tests
    reach, or the whole unit suite), under the xdist fast-ci also runs with; only the
    junit report is added. `test (3.x)` runs every test before merge (E8)."""
    fast = _step("fast-ci", "Unit tests")["run"]
    codex = _step("codex-tests", "Run tests on Codex additions")["run"]

    assert 'uv run pytest "${targets[@]}" -n auto' in fast
    assert "scripts/ci/codex_suite.sh" in codex
    assert '"${targets[@]}" -n auto' in codex
    assert 'scripts/ci/codex_targets.sh "$BASE_SHA" "$TARGETS"' in codex
    assert 'echo "tests/unit/" > "$TARGETS"' in codex
    assert '--junitxml="$RUNNER_TEMP/codex-junit.xml"' in codex
    assert '"$CODEX_SUITE_BUDGET_SECONDS"' in codex


def test_the_suite_status_reaches_the_verdict_unaltered() -> None:
    step = _step("codex-tests", "Run tests on Codex additions")
    lines = step["run"].splitlines()

    assert lines[0] == "set +e"
    assert 'echo "status=$?" >> "$GITHUB_OUTPUT"' in lines
    assert not any(line.startswith("exit") for line in lines)
    verdict = _step("codex-tests", "Convergence verdict")
    assert verdict["env"]["PYTEST_STATUS"] == "${{ steps.codex-pytest.outputs.status || '1' }}"


def test_the_advisory_recheck_is_the_same_scope_and_fails_as_a_pipeline_error() -> None:
    run = _step("codex-tests", "Convergence verdict")["run"]
    recheck = run[run.index('if [ "$advisory" -gt 0 ]; then') :]

    assert "scripts/ci/codex_suite.sh" in recheck
    assert '"${targets[@]}" -q -n auto' in recheck
    assert 'mapfile -t targets < "$RUNNER_TEMP/codex-targets.txt"' in recheck
    assert "targets=(tests/unit/)" in recheck
    assert 'echo "recheck_error=true" >> "$GITHUB_OUTPUT"' in recheck
    assert "codex-tests PIPELINE ERROR" in recheck
    assert recheck.index("recheck_error=true") < recheck.index("exit 1")


def test_the_verdict_publishes_a_pipeline_error_before_it_fails() -> None:
    run = _step("codex-tests", "Convergence verdict")["run"]

    assert '"pipeline_error"' in run
    assert run.index('echo "pipeline_error=') < run.index('if [ "$blocks" = "true" ]; then')


def test_a_pipeline_error_is_labelled_for_a_human_and_a_failing_test_for_a_fix() -> None:
    step = _step("codex-tests", "Escalate — Codex test exposed an implementation defect")

    assert step["env"]["PIPELINE_ERROR"] == (
        "${{ steps.verdict.outputs.pipeline_error }}${{ steps.verdict.outputs.recheck_error }}"
    )
    run = step["run"]
    fix = run.index('--add-label "needs-implementation-fix"')
    human = run.index('--add-label "needs-human:pipeline"')
    assert run.index('[ "$PIPELINE_ERROR" = "false" ]; then') < fix < run.index("else") < human


def test_the_job_limit_is_a_backstop_above_both_suite_budgets() -> None:
    """Measured: fast-ci's xdist `Unit tests` took at most 1 387 s over 52
    green runs (2026-11-30). The budget leaves headroom for growth; the job
    limit leaves 15 minutes for set-up, the verdict and the push after two full
    runs, so the budget always fires first."""
    job = _jobs()["codex-tests"]
    budget = int(job["env"]["CODEX_SUITE_BUDGET_SECONDS"])

    kill_after = 60
    assert budget >= 1387 * 1.5
    assert job["timeout-minutes"] * 60 > 2 * (budget + kill_after) + 15 * 60


def test_a_lane_that_still_hits_the_job_limit_is_reported() -> None:
    reporter = _jobs()["codex-tests-report"]

    assert "needs.codex-tests.result == 'cancelled'" in reporter["if"]
    assert reporter["if"].startswith("${{ !cancelled() && ")
    message = next(
        step["run"]
        for step in reporter["steps"]
        if step.get("name") == "Report a codex-tests job that never reached its own escalation"
    )
    assert '"${{ steps.classify.outputs.kind }}" = "timeout"' in message
    assert "codex-tests PIPELINE ERROR" in message


def test_a_cancelled_lane_job_classifies_as_a_timeout_at_its_running_step() -> None:
    jobs = [
        {
            "name": "codex-tests",
            "conclusion": "cancelled",
            "steps": [
                {"name": "Install uv", "status": "completed", "conclusion": "success"},
                {
                    "name": "Run tests on Codex additions",
                    "status": "completed",
                    "conclusion": "cancelled",
                },
                {"name": "Convergence verdict", "status": "completed", "conclusion": "skipped"},
            ],
        }
    ]

    verdict = lanes.classify(
        jobs,
        ["codex-author", "codex-tests"],
        annotations=["The job has exceeded the maximum execution time of 30m0s"],
    )

    assert verdict.kind == "timeout"
    assert verdict.job == "codex-tests"
    assert verdict.step == "Run tests on Codex additions"
    assert not verdict.is_infrastructure


# --- the step itself, run as GitHub runs it, on a head with and without the script


def _run_step(tmp_path: Path, uv_body: str, *, with_script: bool, budget: str) -> str:
    """Run the workflow's pytest step text under `bash -eo pipefail`, as GitHub
    does, and return the status it hands to the verdict."""
    env = _fake_uv(tmp_path, uv_body)
    head = tmp_path / "head"
    (head / "scripts" / "ci").mkdir(parents=True)
    if with_script:
        shutil.copy2(SUITE, head / "scripts" / "ci" / SUITE.name)
    output = tmp_path / "github_output"
    output.touch()
    env |= {
        "CODEX_SUITE_BUDGET_SECONDS": budget,
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_OUTPUT": str(output),
    }
    run = _step("codex-tests", "Run tests on Codex additions")["run"]
    subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", run],
        cwd=head,
        env=env,
        check=True,
        capture_output=True,
        timeout=90,
    )
    lines = output.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1, lines
    return lines[0]


@pytest.mark.parametrize("with_script", [True, False], ids=["this-head", "older-head"])
@pytest.mark.parametrize(
    ("uv_body", "budget", "status"),
    [
        ("exit 0", "20", "status=0"),
        ("exit 1", "20", "status=1"),
        ("exit 2", "20", "status=2"),
        ("sleep 300", "3", "status=124"),
    ],
    ids=["pass", "failed", "crash", "budget"],
)
def test_the_step_hands_the_verdict_the_suites_own_status(
    tmp_path: Path, with_script: bool, uv_body: str, budget: str, status: str
) -> None:
    """The step never fails on its own and never turns a status into another,
    whether the PR head carries the script or predates it (#381)."""
    assert _run_step(tmp_path, uv_body, with_script=with_script, budget=budget) == status


# --- xdist reports a collection error and a dead worker as exit 1 (review of #1082)
# Captured from pytest 9.0.3 + pytest-xdist 3.8.0 (bodies trimmed): serially the
# collection error exits 2 and the crash never writes a report; under -n auto both
# exit 1 with an <error> testcase, which must not read as a test verdict.

XDIST_COLLECTION_ERROR = (
    '<?xml version="1.0" encoding="utf-8"?><testsuites name="pytest tests">'
    '<testsuite name="pytest" errors="1" failures="0" skipped="0" tests="2">'
    '<testcase classname="" name="tests.unit.test_b" time="0.000">'
    '<error message="collection failure">ImportError while importing test module'
    "</error></testcase>"
    '<testcase classname="tests.unit.test_a" name="test_ok" time="0.001" />'
    "</testsuite></testsuites>"
)
XDIST_WORKER_CRASH = (
    '<?xml version="1.0" encoding="utf-8"?><testsuites name="pytest tests">'
    '<testsuite name="pytest" errors="1" failures="0" skipped="0" tests="2">'
    '<testcase classname="tests.unit.test_c" name="test_crash" time="0.000">'
    "<error message=\"failed on setup with &quot;worker 'gw1' crashed while running "
    "'tests/unit/test_c.py::test_crash'&quot;\">worker 'gw1' crashed while running "
    "'tests/unit/test_c.py::test_crash'</error></testcase>"
    '<testcase classname="tests.unit.test_a" name="test_ok" time="0.001" />'
    "</testsuite></testsuites>"
)


@pytest.mark.parametrize(
    ("junit", "words"),
    [(XDIST_COLLECTION_ERROR, "collection"), (XDIST_WORKER_CRASH, "worker")],
    ids=["collection-error", "worker-crash"],
)
def test_an_xdist_exit_1_that_is_no_test_verdict_is_a_pipeline_error(
    tmp_path: Path, junit: str, words: str
) -> None:
    verdict = _cli(tmp_path, 1, junit)

    assert verdict["blocks"] is True
    assert words in verdict["pipeline_error"]
    comment = (tmp_path / "comment.md").read_text(encoding="utf-8")
    assert comment.startswith("codex-tests PIPELINE ERROR")
    assert cc.BLOCKED_PHRASE not in comment
    assert "Pre-existing tests broken" not in comment


def test_an_ordinary_xdist_error_in_a_test_is_still_a_test_verdict(tmp_path: Path) -> None:
    junit = (
        '<?xml version="1.0"?><testsuites><testsuite name="pytest">'
        '<testcase classname="tests.unit.test_thing" name="test_new_contract">'
        '<error message="failed on setup with &quot;KeyError&quot;">x</error></testcase>'
        "</testsuite></testsuites>"
    )

    verdict = _cli(tmp_path, 1, junit)

    assert verdict["pipeline_error"] is None
    assert verdict["foreign"] == ["tests/unit/test_thing.py::test_new_contract"]


def test_a_verdict_that_never_completed_is_labelled_for_a_human() -> None:
    """If the convergence script itself dies, no pipeline_error output exists:
    only an explicit `false` may blame the implementation."""
    run = _step("codex-tests", "Escalate — Codex test exposed an implementation defect")["run"]

    assert '[ "$PIPELINE_ERROR" = "false" ]; then' in run
    assert run.index('= "false" ]; then') < run.index("needs-implementation-fix")
    assert run.index("needs-implementation-fix") < run.index("needs-human:pipeline")
    assert '[ -s "$RUNNER_TEMP/escalation.md" ] ||' in run


def test_the_recheck_reports_through_its_own_output_and_keeps_its_log() -> None:
    verdict = _step("codex-tests", "Convergence verdict")
    run = verdict["run"]
    upload = _step("codex-tests", "Upload Codex tests and log")
    escalate = _step("codex-tests", "Escalate — Codex test exposed an implementation defect")

    assert run.count('echo "pipeline_error=') == 1
    assert 'echo "recheck_error=true" >> "$GITHUB_OUTPUT"' in run
    assert "${{ steps.verdict.outputs.recheck_error }}" in escalate["env"]["PIPELINE_ERROR"]
    assert "codex-recheck.log" in upload["with"]["path"]
    assert "advisory" in run[run.index("recheck_error=true") :]


def test_a_lane_job_cancelled_without_the_time_limit_annotation_is_no_timeout() -> None:
    """A manual or concurrency cancel is not a blocked PR; only GitHub's own
    time-limit annotation makes a cancelled lane a timeout."""
    job = {
        "name": "codex-tests",
        "conclusion": "cancelled",
        "steps": [
            {
                "name": "Run tests on Codex additions",
                "status": "completed",
                "conclusion": "cancelled",
            }
        ],
    }

    assert lanes.classify([job], ["codex-tests"]).kind == "cancelled"
    timed_out = lanes.classify(
        [job],
        ["codex-tests"],
        annotations=["The job has exceeded the maximum execution time of 30m0s"],
    )
    assert timed_out.kind == "timeout"
    assert timed_out.step == "Run tests on Codex additions"


def test_the_reporter_runs_after_a_job_limit_and_stays_silent_on_a_plain_cancel() -> None:
    reporter = _jobs()["codex-tests-report"]
    classify = next(s for s in reporter["steps"] if s.get("name") == "Classify the lane failure")
    report = next(
        s["run"]
        for s in reporter["steps"]
        if s.get("name") == "Report a codex-tests job that never reached its own escalation"
    )

    assert reporter["if"].startswith("${{ !cancelled() && ")
    assert "check-runs/$id/annotations" in classify["run"]
    assert "--annotations" in classify["run"]
    assert report.index('= "cancelled" ]; then') < report.index(
        '--add-label "needs-human:pipeline"'
    )


def test_a_cancelled_round_reports_itself_before_the_job_ends() -> None:
    """The first line for #854: a step that runs on a cancel, labels the PR for a
    human and says PIPELINE ERROR. It must be the job's last step, and it must
    not fire for a round that never started."""
    steps = _jobs()["codex-tests"]["steps"]
    step = steps[-1]

    assert step["name"] == "Report a round cancelled before its verdict"
    assert step["if"].startswith("always() && job.status == 'cancelled'")
    assert "needs.codex-author.result == 'success'" in step["if"]
    assert "needs.codex-author.outputs.skip != 'true'" in step["if"]
    assert '--add-label "needs-human:pipeline"' in step["run"]
    assert "codex-tests PIPELINE ERROR" in step["run"]
    assert "scripts/ci/pr_sticky_comment.sh pipeline" in step["run"]


def test_only_a_blocking_verdict_without_a_pipeline_error_blames_the_head() -> None:
    """Round 2 of the review: `pipeline_error=false` is written before the
    advisory formatting and recheck, so a failure there must not read as an
    implementation defect. Blame needs both: the verdict blocked, and it found
    no pipeline error."""
    step = _step("codex-tests", "Escalate — Codex test exposed an implementation defect")
    verdict = _step("codex-tests", "Convergence verdict")["run"]
    recheck = verdict[verdict.index('if [ "$advisory" -gt 0 ]; then') :]

    assert step["env"]["BLOCKS"] == "${{ steps.verdict.outputs.blocks }}"
    assert 'if [ "$BLOCKS" = "true" ] && [ "$PIPELINE_ERROR" = "false" ]; then' in step["run"]
    # the formatter runs inside the region whose failure is a recheck error
    assert recheck.index("set +e") < recheck.index("uv run ruff format tests/")
    assert recheck.index("uv run ruff format tests/") < recheck.index("recheck=$?")


def _recheck_block() -> str:
    run = _step("codex-tests", "Convergence verdict")["run"]
    start = run.index('if [ "$advisory" -gt 0 ]; then')
    end = run.index('if [ "$recheck" -ne 0 ]; then')
    return run[start:end] + "fi\n"


@pytest.mark.parametrize(
    ("uv_body", "stage", "status"),
    [
        ("exit 0", "the recheck of the round's unit scope", "0"),
        ('[ "$2" = "ruff" ] && exit 2; exit 0', "formatting the marked tests", "2"),
        ('[ "$2" = "ruff" ] && exit 0; exit 1', "the recheck of the round's unit scope", "1"),
    ],
    ids=["green", "format-fails", "recheck-fails"],
)
def test_the_recheck_names_the_stage_and_status_that_failed(
    tmp_path: Path, uv_body: str, stage: str, status: str
) -> None:
    """Run the recheck block as GitHub would: the status it keeps is the failing
    stage's own, never the exit of a shell test."""
    env = _fake_uv(tmp_path, uv_body)
    env |= {"CODEX_SUITE_BUDGET_SECONDS": "20", "RUNNER_TEMP": str(tmp_path)}
    script = "advisory=1\n" + _recheck_block() + 'echo "$recheck_stage|$recheck"\n'
    done = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
        cwd=tmp_path,
        env=env,
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert done.stdout.strip().splitlines()[-1] == f"{stage}|{status}"
