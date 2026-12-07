#!/usr/bin/env python
"""The deep gate's unit step: the push's scope, in a machine-wide slot (issue #864).

Several agent sessions push at once on one 8-core Mac that also hosts the CI
runners; a full single-core suite per push drove the load to 12 and a 15-minute
gate past an hour. This step runs only the unit test files the push reaches
(``unit_scope.py``; the whole suite on a shared-infrastructure change or with
``VERIFY_DEEP_FULL=1``), and at most ``LOVSPOR_SUITE_SLOTS`` (default 2) of
these runs at a time across every worktree, each at a lower nice value (nice 10).

Not the network-marked tests: they answer for the operator's third-party
credential, not for the change being pushed (issue #359).

A change that reaches everything (shared infrastructure, a doubt) no longer runs
the whole unit suite here (owner decision D8, 2026-12-06): it took 75-110 min
serially on the contended dev Mac, and CI runs it anyway, fast-ci on the pull
request and the required ``test (3.x)`` before merge. Here such a push runs the
changed unit test files and the repository-wide list
(``scripts/quality/always_run.txt``). ``VERIFY_DEEP_FULL=1`` still runs the
whole suite locally.

CI runs the whole suite on every PR and stays authoritative.

Usage::

    uv run python scripts/quality/run_suite.py
"""

from __future__ import annotations

import fcntl
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TextIO

import unit_scope
from unit_scope import Scope

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SLOTS = 2
POLL_SECONDS = 5.0
NO_TESTS_COLLECTED = 5

__all__ = ["Scope", "main"]


def qos_prefix(which: Callable[[str], str | None] = shutil.which) -> list[str]:
    """A lower nice value, else nothing.

    Never ``taskpolicy -b``: background QoS pins the suite to the efficiency
    cores on Apple Silicon even when the performance cores are idle (#864).
    """
    nice = which("nice")
    return [nice, "-n", "10"] if nice else []


def slot_dir() -> Path:
    return Path.home() / ".cache" / "lovspor" / "suite-slots"


def slot_count(env: Mapping[str, str]) -> int:
    try:
        return max(1, int(env.get("LOVSPOR_SUITE_SLOTS", DEFAULT_SLOTS)))
    except ValueError:
        return DEFAULT_SLOTS


def try_slot(directory: Path, count: int) -> TextIO | None:
    """The first free slot's open lock file, held; None when all are taken."""
    directory.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        handle = (directory / f"slot-{index}.lock").open("a", encoding="utf-8")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            continue
        return handle
    return None


def acquire_slot(
    directory: Path,
    count: int,
    poll: float = POLL_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
) -> TextIO:
    """Wait for a slot; the lock is held until the handle closes or the process exits."""
    handle = try_slot(directory, count)
    if handle is None:
        print(f"waiting for a test slot ({count} busy)", flush=True)
    while handle is None:
        sleep(poll)
        handle = try_slot(directory, count)
    return handle


def pytest_argv(scope: Scope) -> list[str]:
    targets = ["tests/unit/"] if scope.full is not None else list(scope.tests)
    return [sys.executable, "-m", "pytest", "-q", "-m", "not network", *targets]


def scope_line(scope: Scope) -> str:
    if scope.full is not None:
        return f"unit scope: full ({scope.full})"
    if scope.tests:
        return f"unit scope: {len(scope.tests)} test files from {scope.changed} changed paths"
    if scope.python_changed:
        return "unit scope: nothing to run (no unit test reaches the change)"
    return "unit scope: nothing to run (no Python change)"


def run_pytest(argv: list[str]) -> int:
    argv = [*qos_prefix(), *argv]
    return subprocess.run(argv, cwd=ROOT, check=False).returncode  # noqa: S603 -- list argv, no shell


def handed_to_ci(scope: Scope, changed: list[str], always: tuple[str, ...]) -> Scope:
    """A whole-suite scope as the local gate runs it (D8): changed tests and the always-run list."""
    tests = {path for path in changed if path.startswith(unit_scope.UNIT) and path.endswith(".py")}
    tests = {path for path in tests if path.rsplit("/", 1)[-1].startswith("test_")}
    tests |= set(always)
    kept = tuple(sorted(path for path in tests if (ROOT / path).is_file()))
    return Scope(full=None, tests=kept, changed=scope.changed, python_changed=True)


def local_scope(env: Mapping[str, str]) -> Scope:
    """The push's scope; a whole-suite one is left to CI unless VERIFY_DEEP_FULL=1."""
    scope = unit_scope.scope_for_push(ROOT, env)
    print(scope_line(scope), flush=True)
    if scope.full is None or env.get("VERIFY_DEEP_FULL") == "1":
        return scope
    changed = unit_scope.changed_paths(ROOT, env) or []
    local = handed_to_ci(scope, changed, unit_scope.always_run(ROOT))
    print(
        f"deep gate: the whole unit suite runs in CI (fast-ci, then test (3.x) before merge);"
        f" here {len(local.tests)} files: the changed tests and {unit_scope.ALWAYS_RUN}."
        " VERIFY_DEEP_FULL=1 runs everything here (D8).",
        flush=True,
    )
    return local


def main(env: Mapping[str, str]) -> int:
    scope = local_scope(env)
    if scope.full is None and not scope.tests:
        return 0
    with acquire_slot(slot_dir(), slot_count(env)):
        code = run_pytest(pytest_argv(scope))
    # A scope whose files hold only network-marked tests collects nothing; a
    # full run that collects nothing is broken.
    return 0 if code == NO_TESTS_COLLECTED and scope.full is None else code


if __name__ == "__main__":
    sys.exit(main(os.environ))
