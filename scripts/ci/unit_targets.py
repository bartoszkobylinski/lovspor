#!/usr/bin/env python3
"""The unit test paths fast-ci runs: the pull request's scope (docs/ci-performance.md).

fast-ci is the quick answer on every push, drafts included. The full suite on
every interpreter, with coverage on 3.12, is `test (3.x)`'s job, and that check
is required to merge. So fast-ci runs what the change can reach, chosen by the
deep gate's own rules (scripts/quality/unit_scope.py): the whole unit suite on
a shared-infrastructure change, an unparsable source, a Python change no test
reaches, a diff git cannot list, or any change under ``.github/``; otherwise the
test files that import, or name, what changed, plus the repository-wide tests
listed in ``scripts/quality/always_run.txt`` whenever the diff is not docs only.

Reads the diff from ``PRE_COMMIT_FROM_REF`` to ``PRE_COMMIT_TO_REF`` (the
names the deep gate already reads). Prints one path per line for pytest, and
nothing when no unit test reaches the change; the reason goes to stderr.

Usage::

    PRE_COMMIT_FROM_REF=<base sha> PRE_COMMIT_TO_REF=HEAD scripts/ci/unit_targets.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "quality"))

import unit_scope  # noqa: E402
from run_suite import scope_line  # noqa: E402
from unit_scope import Scope  # noqa: E402

FULL = "tests/unit/"


def targets(scope: Scope) -> list[str]:
    """What pytest is given for ``scope``: the unit suite, its files, or nothing."""
    return [FULL] if scope.full is not None else list(scope.tests)


CI_CONFIG = ".github/"


def with_always_run(changed: list[str] | None, scope: Scope, always: tuple[str, ...]) -> Scope:
    """A narrow scope plus the repository-wide tests (D10), unless the diff is docs only.

    Those tests read src/ as text, walk it or run the quality scripts, so a change can
    break them without being imported by them; the import graph would never select
    them (the one real miss on history, docs/ci-performance.md §8).
    """
    if scope.full is not None or not changed or unit_scope.docs_only(changed):
        return scope
    tests = tuple(sorted(set(scope.tests) | {path for path in always if (ROOT / path).is_file()}))
    return Scope(full=None, tests=tests, changed=scope.changed, python_changed=scope.python_changed)


def ci_scope(changed: list[str] | None, scope: Scope) -> Scope:
    """``scope``, widened to the whole unit suite when the diff touches CI configuration.

    Workflow files and CI data are judged by tests that find them by glob (the add-only
    contract over every workflow, the workflow pins), which the name-based mapping cannot
    see; a new workflow file would otherwise select nothing (review of #1158).
    """
    hits = [path for path in changed or [] if path.startswith(CI_CONFIG)]
    if scope.full is not None or not hits:
        return scope
    return Scope(
        full=f"{hits[0]} is CI configuration", tests=(), changed=scope.changed, python_changed=True
    )


def main() -> int:
    changed = unit_scope.changed_paths(ROOT, os.environ)
    scope = ci_scope(changed, unit_scope.scope_for_push(ROOT, os.environ))
    scope = with_always_run(changed, scope, unit_scope.always_run(ROOT))
    print(scope_line(scope), file=sys.stderr)
    for path in targets(scope):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
