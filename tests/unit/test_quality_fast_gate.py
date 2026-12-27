"""The local quality gates (issue #323, docs/decisions.md §9d).

`scripts/quality/verify-fast.sh` is the commit-time gate and
`scripts/quality/verify-deep.sh` the push-time one (the fast gate, then the
fail-closed security scan, then the unit suite). Both run here for real,
with stub `uv` and `gitleaks` first on PATH. A stub records its command line and
the directory it ran in, and fails when told to, so every verdict below comes
from the scripts' own control flow rather than from reading their text.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, NamedTuple

import pytest
import yaml  # type: ignore[import-untyped]

REPO_ROOT = Path(__file__).resolve().parents[2]
FAST = REPO_ROOT / "scripts" / "quality" / "verify-fast.sh"
DEEP = REPO_ROOT / "scripts" / "quality" / "verify-deep.sh"

FAST_CHECKS = {
    "gitleaks": "gitleaks git --pre-commit --redact --staged --verbose",
    "ruff-check": "uv run ruff check",
    "ruff-format": "uv run ruff format --check",
    "mypy": "uv run mypy src/",
    "equivalents": "uv run python scripts/ci/mutation_to_json.py --check-equivalents",
    "ratchets": "uv run python scripts/quality/check_ratchets.py",
    "boundaries": "uv run python scripts/quality/check_boundaries.py",
    "dependency-policy": "uv run python scripts/quality/check_dependency_policy.py",
    "owner-changes": ("uv run lovspor ops owner-changes check --file ops/lovverk-owner-changes"),
    "release-contracts": (
        "uv run pytest tests/unit/test_release_contracts.py -q -p no:cacheprovider"
    ),
}
# Not a stubbed tool: the gate runs the real script, which asks the real git.
CONFLICT_MARKERS = "scripts/quality/check_conflict_markers.sh"
TESTS_TREE = "scripts/quality/check_tests_tree.sh"
RELEASE_CONTRACTS = REPO_ROOT / "tests" / "unit" / "test_release_contracts.py"
# The push's scope of the unit suite, in a machine-wide slot (issue #864). The
# `-m "not network"` argument (issue #359) is pinned in test_quality_run_suite.py.
UNIT_SUITE = "uv run python scripts/quality/run_suite.py"
SECURITY_SCAN = "uv run python scripts/quality/check_security_scan.py"
STUB_TOOLS = ("uv", "gitleaks")

# Logs "<cwd>\t<command>\t<repo variables>"; a command listed in GATE_STUB_FAIL
# fails, with its last line coloured the way gitleaks colours its log even into
# a pipe. The third field is how a test sees whether a hook's repository context
# reached the check (issues #369, #370).
_STUB = """#!/bin/sh
line="@TOOL@ $*"
git_context="${GIT_DIR-unset}|${GIT_WORK_TREE-unset}|${GIT_INDEX_FILE-unset}|${GIT_PREFIX-unset}"
git_context="$git_context|${GIT_COMMON_DIR-unset}|${GIT_OBJECT_DIRECTORY-unset}"
git_context="$git_context|${GIT_FUTURE_EXPORTED_VARIABLE-unset}"
printf '%s\\t%s\\t%s\\n' "$(pwd -P)" "$line" "$git_context" >> "$GATE_STUB_LOG"
if printf '%s\\n' "$GATE_STUB_FAIL" | grep -Fqx "$line"; then
  echo "detail for $line"
  printf '\\033[31mstub: %s failed\\033[0m\\n\\n' "$line"
  exit 3
fi
echo "stub: $line ok"
"""


class GateRun(NamedTuple):
    returncode: int
    output: str
    commands: list[str]
    cwds: set[str]
    git_contexts: set[str]

    def fail_lines(self) -> list[str]:
        return [line for line in self.output.splitlines() if line.startswith("FAIL ")]


def _sandbox_env(
    tmp_path: Path,
    failing: tuple[str, ...],
    tools: tuple[str, ...],
    git_context: dict[str, str] | None = None,
) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in tools:
        stub = bin_dir / tool
        stub.write_text(_STUB.replace("@TOOL@", tool), encoding="utf-8")
        stub.chmod(0o755)
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "GATE_STUB_LOG": str(tmp_path / "commands.log"),
        "GATE_STUB_FAIL": "\n".join(failing),
    }
    if git_context is not None:
        env.update(git_context)
    return env


def _run_gate(
    script: Path,
    tmp_path: Path,
    failing: tuple[str, ...] = (),
    tools: tuple[str, ...] = STUB_TOOLS,
    git_context: dict[str, str] | None = None,
) -> GateRun:
    """Run a gate from a directory outside the repository."""
    env = _sandbox_env(tmp_path, failing, tools, git_context)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    result = subprocess.run(
        [str(script)], cwd=elsewhere, env=env, check=False, text=True, capture_output=True
    )
    log = Path(env["GATE_STUB_LOG"])
    records = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    rows = [record.split("\t") for record in records]
    return GateRun(
        returncode=result.returncode,
        output=result.stdout + result.stderr,
        commands=[command for _, command, _ in rows],
        cwds={cwd for cwd, _, _ in rows},
        git_contexts={git_context for _, _, git_context in rows},
    )


class TestFastGate:
    def test_runs_every_fast_check_from_the_repo_root_whatever_the_cwd(
        self, tmp_path: Path
    ) -> None:
        run = _run_gate(FAST, tmp_path)

        assert run.returncode == 0, run.output
        assert run.commands == list(FAST_CHECKS.values())
        assert run.cwds == {str(REPO_ROOT)}
        assert run.fail_lines() == []
        assert run.output.rstrip().endswith("verify-fast: all checks passed")

    def test_never_runs_the_unit_suite(self, tmp_path: Path) -> None:
        """~256 s of tests on every commit is exactly what issue #323 moved out; the one
        pytest run left is a single named module, the release contracts (D1/D2)."""
        run = _run_gate(FAST, tmp_path)

        pytest_runs = [command for command in run.commands if "pytest" in command]
        assert pytest_runs == [FAST_CHECKS["release-contracts"]]
        assert UNIT_SUITE not in run.commands

    def test_the_release_contracts_it_names_exist(self) -> None:
        """A renamed module would make pytest collect nothing and the check fail on every commit;
        the pin names the file so that rename fails here, naming the path."""
        assert RELEASE_CONTRACTS.is_file()
        assert str(RELEASE_CONTRACTS.relative_to(REPO_ROOT)) in FAST_CHECKS["release-contracts"]

    def test_runs_the_ratchet_at_commit_time(self, tmp_path: Path) -> None:
        """A function or file that crosses a CLAUDE.md limit is cheapest to
        split in the commit that wrote it, not one push or one review later."""
        run = _run_gate(FAST, tmp_path)

        assert FAST_CHECKS["ratchets"] in run.commands

    def test_runs_the_architecture_boundaries_at_commit_time(self, tmp_path: Path) -> None:
        """A call reaching across a seam is one line to move back while it is
        still the only one; by review it has callers of its own."""
        run = _run_gate(FAST, tmp_path)

        assert FAST_CHECKS["boundaries"] in run.commands

    def test_runs_the_dependency_policy_at_commit_time(self, tmp_path: Path) -> None:
        """Issue #465: a direct import of a transitive dependency is one line
        to declare while it is still the only one; a staged backup file is
        cheapest to unstage before the commit that would carry it."""
        run = _run_gate(FAST, tmp_path)

        assert FAST_CHECKS["dependency-policy"] in run.commands

    def test_runs_the_equivalents_register_check_at_commit_time(self, tmp_path: Path) -> None:
        """Issue #558: fast-ci failed PR #554 on two stale entries every local
        gate had passed, because only fast-ci ran the check."""
        run = _run_gate(FAST, tmp_path)

        assert FAST_CHECKS["equivalents"] in run.commands

    def test_runs_the_conflict_marker_script_fast_ci_runs(self, tmp_path: Path) -> None:
        run = _run_gate(FAST, tmp_path)

        assert f"==> conflict-markers: {CONFLICT_MARKERS}\n" in run.output
        assert not any(line.startswith("FAIL conflict-markers") for line in run.fail_lines())

    def test_runs_the_tests_tree_script_fast_ci_runs(self, tmp_path: Path) -> None:
        """Issue #596: an agent report tracked under tests/ is cheapest to drop
        in the commit that staged it."""
        run = _run_gate(FAST, tmp_path)

        assert f"==> tests-tree: {TESTS_TREE}\n" in run.output
        assert not any(line.startswith("FAIL tests-tree") for line in run.fail_lines())

    def test_never_runs_the_security_scan(self, tmp_path: Path) -> None:
        """It belongs to the push gate; the commit loop stays about a second."""
        run = _run_gate(FAST, tmp_path)

        assert SECURITY_SCAN not in run.commands

    @pytest.mark.parametrize(("name", "command"), sorted(FAST_CHECKS.items()))
    def test_a_failing_check_fails_the_gate_in_one_line_naming_it(
        self, tmp_path: Path, name: str, command: str
    ) -> None:
        run = _run_gate(FAST, tmp_path, failing=(command,))

        assert run.returncode != 0
        assert run.fail_lines() == [f"FAIL {name}: stub: {command} failed (exit 3)"]

    def test_the_tool_output_stays_visible_for_the_repair(self, tmp_path: Path) -> None:
        run = _run_gate(FAST, tmp_path, failing=(FAST_CHECKS["mypy"],))

        assert f"detail for {FAST_CHECKS['mypy']}" in run.output

    def test_a_failure_does_not_stop_the_remaining_checks(self, tmp_path: Path) -> None:
        run = _run_gate(FAST, tmp_path, failing=(FAST_CHECKS["gitleaks"],))

        assert set(FAST_CHECKS.values()) <= set(run.commands)

    def test_every_failure_is_reported_not_only_the_first(self, tmp_path: Path) -> None:
        failing = (FAST_CHECKS["ruff-check"], FAST_CHECKS["mypy"])

        run = _run_gate(FAST, tmp_path, failing=failing)

        assert run.returncode != 0
        assert [line.partition(":")[0] for line in run.fail_lines()] == [
            "FAIL ruff-check",
            "FAIL mypy",
        ]

    def test_a_missing_tool_fails_closed(self, tmp_path: Path) -> None:
        """A scanner that is not installed has scanned nothing."""
        run = _run_gate(FAST, tmp_path, tools=("uv",))

        assert run.returncode != 0
        [line] = run.fail_lines()
        assert line.startswith("FAIL gitleaks: ")
        assert "not found" in line

    def test_the_hooks_git_repository_context_never_reaches_a_check(self, tmp_path: Path) -> None:
        """Git exports GIT_DIR to a hook; from a worktree that is
        .git/worktrees/<name>, and a check that inherits it — the unit suite
        spawning git in temp directories — works on the real repository
        (issues #369, #370)."""
        run = _run_gate(
            FAST,
            tmp_path,
            git_context={
                "GIT_DIR": str(tmp_path / ".git" / "worktrees" / "x"),
                "GIT_WORK_TREE": str(tmp_path / "worktree"),
                "GIT_INDEX_FILE": str(tmp_path / "index"),
                "GIT_PREFIX": "nested/",
                # Not exported by a hook today; the contract is every GIT_*
                # variable, as tests.unit.site_fixtures.git_env drops them.
                "GIT_COMMON_DIR": str(tmp_path / ".git"),
                "GIT_OBJECT_DIRECTORY": str(tmp_path / ".git" / "objects"),
                "GIT_FUTURE_EXPORTED_VARIABLE": "must-not-reach-checks",
            },
        )

        assert run.returncode == 0, run.output
        assert run.git_contexts == {"unset|unset|unset|unset|unset|unset|unset"}

    def test_the_failure_line_carries_no_terminal_colour_codes(self, tmp_path: Path) -> None:
        """Real gitleaks colours its log even into a pipe; the summary line is
        read by agents and in CI logs, where escape codes are noise."""
        run = _run_gate(FAST, tmp_path, failing=(FAST_CHECKS["gitleaks"],))

        assert run.fail_lines() != []
        assert "\x1b" not in "".join(run.fail_lines())


class TestDeepGate:
    def test_runs_the_fast_gate_then_the_security_scan_then_the_unit_suite(
        self, tmp_path: Path
    ) -> None:
        run = _run_gate(DEEP, tmp_path)

        assert run.returncode == 0, run.output
        assert run.commands == [*FAST_CHECKS.values(), SECURITY_SCAN, UNIT_SUITE]
        assert run.cwds == {str(REPO_ROOT)}
        assert run.output.rstrip().endswith("verify-deep: all checks passed")

    def test_the_unit_step_names_a_script_that_exists(self) -> None:
        """A renamed step script would fail every push with a missing-file error."""
        assert (REPO_ROOT / UNIT_SUITE.rsplit(" ", 1)[-1]).is_file()

    def test_a_failing_security_scan_fails_the_gate_naming_it(self, tmp_path: Path) -> None:
        """A scanner that skipped files reports through this gate or nowhere."""
        run = _run_gate(DEEP, tmp_path, failing=(SECURITY_SCAN,))

        assert run.returncode != 0
        assert run.fail_lines() == [f"FAIL security-scan: stub: {SECURITY_SCAN} failed (exit 3)"]

    def test_a_failing_unit_suite_fails_the_gate_naming_it(self, tmp_path: Path) -> None:
        run = _run_gate(DEEP, tmp_path, failing=(UNIT_SUITE,))

        assert run.returncode != 0
        assert run.fail_lines() == [f"FAIL unit-suite: stub: {UNIT_SUITE} failed (exit 3)"]

    def test_a_failing_fast_gate_stops_before_the_unit_suite(self, tmp_path: Path) -> None:
        run = _run_gate(DEEP, tmp_path, failing=(FAST_CHECKS["mypy"],))

        assert run.returncode != 0
        assert run.fail_lines() == [f"FAIL mypy: stub: {FAST_CHECKS['mypy']} failed (exit 3)"]
        assert UNIT_SUITE not in run.commands
        assert SECURITY_SCAN not in run.commands

    def test_a_stale_equivalents_register_stops_before_push_time_checks(
        self, tmp_path: Path
    ) -> None:
        """§9d: the newly added commit check must also block the push gate."""
        run = _run_gate(DEEP, tmp_path, failing=(FAST_CHECKS["equivalents"],))

        assert run.returncode != 0
        assert run.fail_lines() == [
            f"FAIL equivalents: stub: {FAST_CHECKS['equivalents']} failed (exit 3)"
        ]
        assert run.commands == list(FAST_CHECKS.values())
        assert SECURITY_SCAN not in run.commands
        assert UNIT_SUITE not in run.commands


@pytest.mark.parametrize("script", [FAST, DEEP], ids=["commit", "push"])
@pytest.mark.parametrize("marker", ["<<<<<<< HEAD", ">>>>>>> branch"])
def test_real_conflict_markers_fail_local_gates_without_stopping_fast_checks(
    tmp_path: Path, script: Path, marker: str
) -> None:
    """§9d/#558: the shared conflict check blocks both local gates.

    Use a disposable repository so no conflict text or index changes touch
    the checkout. Only the external tools are stubbed; git and the shared
    conflict-marker script run for real.
    """
    repo = tmp_path / "repo"
    quality = repo / "scripts" / "quality"
    quality.mkdir(parents=True)
    shared = (REPO_ROOT / CONFLICT_MARKERS, REPO_ROOT / TESTS_TREE)
    for source in (FAST, DEEP, FAST.parent / "gate.sh", *shared):
        shutil.copy2(source, quality / source.name)
    subprocess.run(["git", "init", "--quiet", str(repo)], check=True)
    (repo / "tracked.txt").write_text(f"ordinary text\n{marker}\n", encoding="utf-8")
    subprocess.run(["git", "add", "tracked.txt"], cwd=repo, check=True)

    run = _run_gate(quality / script.name, tmp_path)

    assert run.returncode == 1, run.output
    assert f"tracked.txt:2:{marker}" in run.output
    assert run.fail_lines() == [
        "FAIL conflict-markers: ::error::unresolved merge-conflict markers are committed (exit 1)"
    ]
    assert run.commands == list(FAST_CHECKS.values())
    assert run.cwds == {str(repo.resolve())}
    assert SECURITY_SCAN not in run.commands
    assert UNIT_SUITE not in run.commands


PIPELINE = REPO_ROOT / ".github" / "workflows" / "pr-pipeline.yml"

# fast-ci `run:` steps with no counterpart in verify-fast.sh, each with the
# reason. Anything not listed here must run locally at commit time, by the
# same command, or the parity test below fails (issue #558: the register check
# ran only in fast-ci, so PR #554 passed every local gate and failed CI).
CI_ONLY = {
    "Sync dependencies": (
        "provisions the hosted runner's venv; locally every check's `uv run` syncs it"
    ),
    "Owner-change pin file is changed alone": (
        "reads the pull request's files and commits from the GitHub API; no local counterpart"
    ),
}
# fast-ci steps that run locally at push instead of commit, mapped to the
# verify-deep.sh command that is their counterpart.
PUSH_TIME = {
    # ~2 s; §9f placed it at push and test_never_runs_the_security_scan pins it.
    "Security scan (fail-closed)": SECURITY_SCAN,
    # ~260 s: the cost §9d moved out of the commit loop. Locally only the push's
    # scope (#864) and without the network-marked tests, which answer for a
    # credential CI does not hold (#359); CI runs the whole suite.
    "Unit tests": UNIT_SUITE,
}


def _gate_checks(script: Path) -> list[str]:
    """Each `check NAME COMMAND...` line of a gate script, as the command it runs."""
    lines = script.read_text(encoding="utf-8").splitlines()
    return [" ".join(shlex.split(line)[2:]) for line in lines if line.startswith("check ")]


def _fast_ci_run_steps() -> dict[str, str]:
    workflow: dict[str, Any] = yaml.safe_load(PIPELINE.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["fast-ci"]["steps"]
    return {step["name"]: step["run"].strip() for step in steps if "run" in step}


def _command(run: str) -> str:
    """A one-line step as the argv a gate would pass; a script block stays as written."""
    return " ".join(shlex.split(run)) if "\n" not in run else run


class TestFastCiParity:
    """verify-fast.sh mirrors fast-ci (issue #558), read from the real workflow."""

    def test_every_fast_ci_step_runs_in_the_fast_gate_or_is_listed(self) -> None:
        local = set(_gate_checks(FAST))
        listed = CI_ONLY.keys() | PUSH_TIME.keys()

        missing = [
            name
            for name, run in _fast_ci_run_steps().items()
            if _command(run) not in local and name not in listed
        ]

        assert missing == [], f"fast-ci steps with no verify-fast.sh counterpart: {missing}"

    def test_the_lists_name_only_fast_ci_steps_the_fast_gate_lacks(self) -> None:
        """A listed step that was renamed, removed or moved into the fast gate
        would otherwise keep excusing a step that no longer needs it."""
        steps = _fast_ci_run_steps()
        local = set(_gate_checks(FAST))

        for name in CI_ONLY.keys() | PUSH_TIME.keys():
            assert name in steps, name
            assert _command(steps[name]) not in local, name

    @pytest.mark.parametrize(("name", "command"), sorted(PUSH_TIME.items()))
    def test_a_push_time_step_runs_in_the_deep_gate(self, name: str, command: str) -> None:
        assert command in _gate_checks(DEEP), name


@pytest.mark.parametrize("fd", [1, 2], ids=["stdout", "stderr"])
def test_gate_clears_nonblocking_output_fds(tmp_path: Path, fd: int) -> None:
    """A hook's stdout/stderr can be a non-blocking pipe (issue #1293).

    A large write must wait for the reader instead of failing with EAGAIN.
    """
    read_fd, write_fd = os.pipe()
    os.set_blocking(write_fd, False)
    stream = "sys.stdout" if fd == 1 else "sys.stderr"
    command = (
        f'source "$1"; python3 -c "import sys; {stream}.write(\'x\' * 1048576); {stream}.flush()"'
    )
    kwargs: dict[str, Any] = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    kwargs["stdout" if fd == 1 else "stderr"] = write_fd
    proc = subprocess.Popen(
        ["bash", "-c", command, "_", str(FAST.parent / "gate.sh")],
        **kwargs,
    )
    os.close(write_fd)
    time.sleep(0.2)
    chunks = []
    while True:
        chunk = os.read(read_fd, 65536)
        if not chunk:
            break
        chunks.append(chunk)
    os.close(read_fd)
    assert proc.wait(timeout=10) == 0
    assert sum(len(chunk) for chunk in chunks) == 1048576
