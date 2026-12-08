#!/bin/bash
# The program the nightly observatory launchd job runs (issue #1222).
#
# Installed by deploy/launchd/install-observatory-engine.sh to a path outside
# every git worktree, so deleting or pruning the engine checkout cannot take
# this file with it. It checks that the pinned engine is still there and then
# hands over with exec: the engine stays the process launchd watches, and its
# arguments, environment and exit status pass through unchanged.
#
# Why: in November 2026 the pinned worktree `.claude/worktrees/nightly`
# disappeared. launchd then had no program to start and failed with 78
# (EX_CONFIG) before anything of ours ran: no run record, no log line, no /fail
# ping, only a heartbeat that stopped arriving. The observatory took no capture
# for four weeks. A missing engine is now a failed run that says so: lines on
# stderr naming the path and the repair, and a /fail ping to the dead-man switch.
#
# Reads LOVSPOR_OBSERVATORY_ENGINE (the pinned checkout) and, when set,
# LOVSPOR_OBSERVATORY_HEARTBEAT_URL. The endpoint is never printed.
#
# Only bash and curl: the engine's virtualenv is the thing that may be missing,
# so nothing here may depend on it.
set -uo pipefail

readonly EX_CONFIG=78
readonly REPAIR="deploy/launchd/install-observatory-engine.sh"

ping_fail() {
  local base="${LOVSPOR_OBSERVATORY_HEARTBEAT_URL:-}"
  base="${base%/}"
  if [ -z "$base" ]; then
    echo "observatory-nightly: no dead-man switch is armed; this failure reaches nobody but this log" >&2
    return 0
  fi
  if /usr/bin/curl -fsS -m 10 --retry 2 -o /dev/null \
    --data-raw "observatory-nightly launcher: $1" "$base/fail" >/dev/null 2>&1; then
    echo "observatory-nightly: heartbeat: failure reported" >&2
  else
    echo "observatory-nightly: heartbeat: NOT DELIVERED" >&2
  fi
}

fail() {
  echo "observatory-nightly: ENGINE MISSING: $1" >&2
  echo "observatory-nightly: no sweep ran; restore the pinned engine with $REPAIR (docs/operations.md, \"Installing the job\")" >&2
  ping_fail "$1"
  exit "$EX_CONFIG"
}

engine="${LOVSPOR_OBSERVATORY_ENGINE:-}"
[ -n "$engine" ] || fail "LOVSPOR_OBSERVATORY_ENGINE is not set in the job's environment"
[ -d "$engine" ] || fail "the engine checkout $engine does not exist"
[ -e "$engine/.git" ] || fail "$engine is not a git checkout"
bin="$engine/.venv/bin/lovspor"
[ -x "$bin" ] || fail "$bin is missing or not executable (uv sync --frozen in $engine)"

exec "$bin" "$@"
