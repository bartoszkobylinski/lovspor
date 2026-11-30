#!/usr/bin/env bash
# Run the unit suite for the codex-tests verdict lane within a wall-clock budget
# (#854, #839).
#
# usage: codex_suite.sh BUDGET_SECONDS LOG PYTEST_ARGS...
#
# Exits with pytest's own status: 0 passed, 1 tests failed, anything else is
# not a test verdict. When the budget runs out the whole process group (pytest
# and its xdist workers) is stopped and the status is 124 (137 if it had to be
# killed), with a PIPELINE ERROR line in the log. The budget exists so the
# step ends on its own: GitHub's job limit cancels the job instead, and a
# cancelled job runs none of its `failure()` escalation steps.
set -uo pipefail

if [ "$#" -lt 3 ]; then
  echo "usage: codex_suite.sh BUDGET_SECONDS LOG PYTEST_ARGS..." >&2
  exit 2
fi
budget="$1"
log="$2"
shift 2

timeout_bin="$(command -v timeout || true)"
if [ -z "$timeout_bin" ]; then
  # 125 is timeout(1)'s own "could not run": not a pytest status, so the
  # verdict reads it as a pipeline error, never as a pass.
  echo "::error::PIPELINE ERROR: no timeout(1) on PATH, so the ${budget}s suite budget cannot be enforced" >&2
  exit 125
fi

# Without --foreground, timeout(1) runs the command in its own process group
# and signals that group, so xdist workers stop with the controller and cannot
# hold the log pipe open.
"$timeout_bin" --signal=TERM --kill-after=60 "$budget" uv run pytest "$@" 2>&1 | tee "$log"
status=${PIPESTATUS[0]}

if [ "$status" -eq 124 ] || [ "$status" -eq 137 ]; then
  echo "::error::PIPELINE ERROR: the unit suite did not finish within ${budget}s (status $status, #854); no test verdict" \
    | tee -a "$log" >&2
fi
exit "$status"
