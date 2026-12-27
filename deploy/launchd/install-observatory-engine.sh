#!/bin/bash
# Provision or move the pinned engine the nightly observatory runs (issue #1222).
#
# Idempotent: the same command installs the engine on a fresh machine,
# recreates it after it was deleted, and moves the pin after a merge. It
#
#   1. fetches origin and resolves --commit, refusing anything not on
#      origin/main (the pin is a merged commit, never a branch; #219);
#   2. creates the engine as a detached git worktree, or moves an existing one
#      to that commit (it refuses one with local changes);
#   3. locks the worktree, so `git worktree prune` and `git worktree remove`
#      without a double --force leave it alone;
#   4. runs `uv sync --frozen` in it and checks the installed `lovspor` starts;
#   5. copies the launcher from the pinned commit to --launcher, outside every
#      worktree, so the launchd job keeps a program to run, and a loud failure,
#      even when the engine is gone.
#
# It never touches launchd. The plist points at the launcher once, and a pin
# move needs no reload; see docs/operations.md, "Installing the job".
#
# Usage:
#   deploy/launchd/install-observatory-engine.sh [--commit REF] [--engine DIR]
#                                                [--launcher PATH] [--repo DIR]
# Defaults: --commit origin/main, --engine ~/lovspor-ops/observatory-engine,
#           --launcher ~/lovspor-ops/bin/observatory-nightly, --repo this checkout.
set -euo pipefail

readonly LOCK_REASON="observatory nightly engine run by launchd (issue #1222); move it with deploy/launchd/install-observatory-engine.sh"
readonly LAUNCHER_SOURCE="deploy/launchd/observatory-nightly-launcher.sh"

die() {
  echo "install-observatory-engine: $1" >&2
  exit 1
}

commit="origin/main"
engine="$HOME/lovspor-ops/observatory-engine"
launcher="$HOME/lovspor-ops/bin/observatory-nightly"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --commit | --engine | --launcher | --repo)
      [ "$#" -ge 2 ] || die "$1 needs a value"
      declare "${1#--}=$2"
      shift 2
      ;;
    *) die "unknown argument: $1" ;;
  esac
done
case "$engine" in /*) ;; *) die "--engine must be an absolute path: $engine" ;; esac
case "$launcher" in /*) ;; *) die "--launcher must be an absolute path: $launcher" ;; esac

registered() {
  git -C "$repo" worktree list --porcelain | grep -Fxq "worktree $engine"
}

locked() {
  git -C "$repo" worktree list --porcelain |
    awk -v want="worktree $engine" '$0 == want {hit=1; next} /^worktree / {hit=0} hit && /^locked/ {found=1} END {exit !found}'
}

git -C "$repo" fetch --quiet origin
sha="$(git -C "$repo" rev-parse --verify --quiet "$commit^{commit}")" || die "no such commit: $commit"
git -C "$repo" merge-base --is-ancestor "$sha" origin/main ||
  die "$commit ($sha) is not on origin/main; the engine is pinned to merged commits only"

if [ -d "$engine" ]; then
  common="$(cd "$engine" && cd "$(git rev-parse --git-common-dir)" && pwd -P)" ||
    die "$engine exists and is not a git checkout"
  [ "$common" = "$(cd "$repo" && cd "$(git rev-parse --git-common-dir)" && pwd -P)" ] ||
    die "$engine is a checkout of another repository"
  [ -z "$(git -C "$engine" status --porcelain --untracked-files=no)" ] ||
    die "$engine has local changes; the engine runs reviewed code only"
  git -C "$engine" checkout --quiet --detach "$sha"
  echo "engine: moved $engine to $sha"
else
  mkdir -p "$(dirname "$engine")"
  if registered; then
    # The entry is ours and its directory is gone: deleted under a lock. A
    # double --force is what git asks for to reuse a locked, missing entry.
    git -C "$repo" worktree add --quiet --force --force --detach "$engine" "$sha"
  else
    git -C "$repo" worktree add --quiet --detach "$engine" "$sha"
  fi
  echo "engine: created $engine at $sha"
fi

locked || git -C "$repo" worktree lock --reason "$LOCK_REASON" "$engine"
echo "engine: worktree locked"

(cd "$engine" && uv sync --frozen)
"$engine/.venv/bin/lovspor" --help >/dev/null || die "$engine/.venv/bin/lovspor does not start"

# Shadow (P0, not enforced): what CI concluded about the pinned commit. It only
# logs; the pin stands whatever it says. Skipped when this checkout predates it.
checker="$repo/scripts/ci/published_sha.py"
if [ -f "$checker" ]; then
  "$engine/.venv/bin/python" "$checker" --path observatory \
    --sha "$(git -C "$engine" rev-parse HEAD)" --expected "$sha" || echo "published-sha observatory: check did not run" >&2
fi

mkdir -p "$(dirname "$launcher")"
install -m 755 "$engine/$LAUNCHER_SOURCE" "$launcher"
echo "launcher: installed $launcher from $sha"
echo "plist: ProgramArguments[0] = $launcher, EnvironmentVariables:LOVSPOR_OBSERVATORY_ENGINE = $engine"
