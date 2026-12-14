"""fast-ci's unit test targets: the PR's scope, read with the deep gate's own rules."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "scripts/ci/unit_targets.py"
sys.path.insert(0, str(HELPER.parent))
sys.path.insert(0, str(ROOT / "scripts/quality"))

import unit_targets  # noqa: E402
from unit_scope import Scope  # noqa: E402

FULL_SCOPE = Scope(
    full="uv.lock is shared infrastructure", tests=(), changed=1, python_changed=True
)
TWO_FILES = ("tests/unit/test_a.py", "tests/unit/test_b.py")
FILES_SCOPE = Scope(full=None, tests=TWO_FILES, changed=2, python_changed=True)
NO_SCOPE = Scope(full=None, tests=(), changed=1, python_changed=False)


@pytest.mark.parametrize(
    ("scope", "targets"),
    [(FULL_SCOPE, ["tests/unit/"]), (FILES_SCOPE, list(TWO_FILES)), (NO_SCOPE, [])],
)
def test_a_scope_becomes_the_paths_pytest_is_given(scope: Scope, targets: list[str]) -> None:
    assert unit_targets.targets(scope) == targets


@pytest.mark.parametrize(
    "path",
    [
        ".github/workflows/brand-new.yml",
        ".github/workflows/test.yml",
        ".github/test-shard-weights.json",
    ],
)
def test_a_ci_configuration_change_widens_a_narrow_scope_to_the_whole_suite(path: str) -> None:
    widened = unit_targets.ci_scope([path, "src/lovspor/x.py"], FILES_SCOPE)

    assert widened.full == f"{path} is CI configuration"
    assert unit_targets.targets(widened) == ["tests/unit/"]


@pytest.mark.parametrize("scope", [FILES_SCOPE, NO_SCOPE])
def test_a_diff_outside_ci_configuration_keeps_its_scope(scope: Scope) -> None:
    assert unit_targets.ci_scope(["src/lovspor/x.py", "docs/a.md", "github/x"], scope) == scope


ALWAYS = ("tests/unit/test_quality_ratchets.py", "tests/unit/test_gone_from_disk.py")


def test_a_narrow_scope_gets_the_repository_wide_tests() -> None:
    widened = unit_targets.with_always_run(["src/lovspor/x.py"], FILES_SCOPE, ALWAYS)

    assert widened.full is None
    assert widened.tests == (*TWO_FILES, "tests/unit/test_quality_ratchets.py")


def test_an_empty_scope_of_a_code_change_still_gets_them() -> None:
    widened = unit_targets.with_always_run(["scripts/x.json"], NO_SCOPE, ALWAYS)

    assert widened.tests == ("tests/unit/test_quality_ratchets.py",)


def test_mixed_docs_and_code_adds_always_run_without_duplicates() -> None:
    scope = Scope(
        full=None, tests=("tests/unit/test_quality_ratchets.py",), changed=2, python_changed=True
    )

    widened = unit_targets.with_always_run(["docs/a.md", "src/lovspor/x.py"], scope, ALWAYS)

    assert widened.tests == ("tests/unit/test_quality_ratchets.py",)
    assert widened.changed == 2
    assert widened.python_changed is True


@pytest.mark.parametrize("changed", [["docs/a.md"], ["README.md", "docs/b/c.md"], [], None])
def test_a_docs_only_or_unknown_diff_gets_nothing_extra(changed: list[str] | None) -> None:
    assert unit_targets.with_always_run(changed, NO_SCOPE, ALWAYS) == NO_SCOPE


def test_a_full_scope_stays_full() -> None:
    assert unit_targets.with_always_run(["src/lovspor/x.py"], FULL_SCOPE, ALWAYS) == FULL_SCOPE


def test_an_unknown_diff_keeps_whatever_the_deep_gate_decided() -> None:
    assert unit_targets.ci_scope(None, FULL_SCOPE) == FULL_SCOPE


def test_the_full_suite_is_named_when_asked_for() -> None:
    env = {**os.environ, "VERIFY_DEEP_FULL": "1"}

    done = subprocess.run(
        [sys.executable, str(HELPER)], capture_output=True, text=True, check=False, env=env
    )

    assert done.returncode == 0, done.stderr
    assert done.stdout == "tests/unit/\n"
    assert "full (VERIFY_DEEP_FULL=1)" in done.stderr


def test_a_base_git_cannot_read_runs_the_full_suite() -> None:
    env = {**os.environ, "PRE_COMMIT_FROM_REF": "f" * 40, "PRE_COMMIT_TO_REF": "HEAD"}
    env.pop("VERIFY_DEEP_FULL", None)

    done = subprocess.run(
        [sys.executable, str(HELPER)], capture_output=True, text=True, check=False, env=env
    )

    assert done.returncode == 0, done.stderr
    assert done.stdout == "tests/unit/\n"


PIPELINE = ROOT / ".github" / "workflows" / "pr-pipeline.yml"


def _unit_tests_step() -> str:
    workflow = yaml.safe_load(PIPELINE.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["fast-ci"]["steps"]
    return next(step["run"] for step in steps if step.get("name") == "Unit tests")


def _run_step(tmp_path: Path, selector: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    """The real `Unit tests` block, with `uv` stubbed: `uv run python ...unit_targets.py`
    runs ``selector`` (a shell snippet), `uv run pytest ...` records its argv."""
    work = tmp_path / "work"
    (work / "scripts" / "ci").mkdir(parents=True)
    script = work / "scripts" / "ci" / "unit_targets.py"
    script.write_text("#!/bin/sh\n", encoding="utf-8")
    script.chmod(0o755)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "pytest-argv.txt"
    uv = bin_dir / "uv"
    uv.write_text(
        "#!/usr/bin/env bash\n"
        'if [ "$3" = "scripts/ci/unit_targets.py" ]; then\n'
        f"{selector}\n"
        "fi\n"
        f'if [ "$2" = "pytest" ]; then shift 2; printf "%s\\n" "$@" > "{log}"; exit 0; fi\n'
        "exit 99\n",
        encoding="utf-8",
    )
    uv.chmod(0o755)
    temp = tmp_path / "runner-temp"
    temp.mkdir()
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "RUNNER_TEMP": str(temp),
        "HOME": str(tmp_path),
    }
    done = subprocess.run(
        ["bash", "-c", _unit_tests_step()],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return done, log


class TestFastCiUnitStep:
    """The fast-ci step itself, run as GitHub runs it (bash -e), with the selector faked."""

    def test_a_crashed_selector_fails_the_step_instead_of_running_nothing(
        self, tmp_path: Path
    ) -> None:
        done, log = _run_step(tmp_path, "  echo 'Traceback: boom' >&2; exit 1")

        assert done.returncode != 0
        assert not log.exists()
        assert "No unit test reaches this change" not in done.stdout

    def test_a_selector_that_prints_then_crashes_still_fails(self, tmp_path: Path) -> None:
        done, log = _run_step(tmp_path, "  echo tests/unit/test_a.py; exit 3")

        assert done.returncode != 0
        assert not log.exists()

    def test_the_selected_files_are_what_pytest_runs(self, tmp_path: Path) -> None:
        selector = "  printf 'tests/unit/test_a.py\\ntests/unit/test_b.py\\n'; exit 0"

        done, log = _run_step(tmp_path, selector)

        assert done.returncode == 0, done.stderr
        argv = log.read_text(encoding="utf-8").split()
        assert argv == ["tests/unit/test_a.py", "tests/unit/test_b.py", "-n", "auto"]

    def test_an_empty_scope_passes_without_pytest_only_when_the_selector_succeeded(
        self, tmp_path: Path
    ) -> None:
        done, log = _run_step(tmp_path, "  exit 0")

        assert done.returncode == 0, done.stderr
        assert not log.exists()
        assert "No unit test reaches this change" in done.stdout
