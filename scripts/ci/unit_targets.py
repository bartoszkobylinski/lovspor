#!/usr/bin/env python3
"""The unit test paths fast-ci runs: the pull request's scope (docs/ci-performance.md).

fast-ci is the quick answer on every push, drafts included. The full suite on
every interpreter, with coverage on 3.12, is `test (3.x)`'s job, and that check
is required to merge. So fast-ci runs what the change can reach, chosen by the
deep gate's own rules (scripts/quality/unit_scope.py): the whole unit suite on
a shared-infrastructure change, an unparsable source, a Python change no test
reaches, or a diff git cannot list; otherwise the test files that import, or
name, what changed.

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


def main() -> int:
    scope = unit_scope.scope_for_push(ROOT, os.environ)
    print(scope_line(scope), file=sys.stderr)
    for path in targets(scope):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
