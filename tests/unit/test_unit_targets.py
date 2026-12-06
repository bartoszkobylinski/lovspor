"""fast-ci's unit test targets: the PR's scope, read with the deep gate's own rules."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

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
