#!/usr/bin/env bash
# The unit test paths the codex-tests lane runs (E8; docs/agentic-ci.md, "Scope").
#
# usage: codex_targets.sh BASE_SHA OUT
#
# What the pull request and the author's tests can reach, by fast-ci's own rules
# (scripts/ci/unit_targets.py), over the diff from the PR's base to the tree in
# the working copy: the PR's commits plus the agent's applied tests. The whole
# unit suite whenever those rules say so (shared infrastructure, a conftest,
# fixtures, CI configuration, any doubt), and whenever this script cannot answer:
# no base, a tree or commit git cannot write, a selector that fails or selects
# nothing. Writes one path per line to OUT and always exits 0.
#
# Every test the lane no longer runs is one the required `test (3.x)` matrix runs
# on the same code before merge. Changes no ref and no index: the tree goes
# through a scratch index, and the commit object it makes is referenced by nothing.
set -uo pipefail

if [ "$#" -ne 2 ]; then
  echo "usage: codex_targets.sh BASE_SHA OUT" >&2
  exit 2
fi
base="$1"
out="$2"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT

full() {
  echo "codex-tests scope: the whole unit suite ($1)" >&2
  echo "tests/unit/" > "$out"
  exit 0
}

[ -n "$base" ] || full "no base commit"
git cat-file -e "$base^{commit}" 2>/dev/null || full "base $base is not in this checkout"
tree="$(GIT_INDEX_FILE="$scratch/index" sh -c 'git add -A && git write-tree')" ||
  full "the working tree could not be written"
commit="$(git -c user.name=codex-scope -c user.email=codex-scope@invalid \
  commit-tree --no-gpg-sign "$tree" -p HEAD -m "codex-tests scope")" || full "no commit for the tree"
PRE_COMMIT_FROM_REF="$base" PRE_COMMIT_TO_REF="$commit" \
  uv run python scripts/ci/unit_targets.py > "$scratch/targets" || full "unit_targets.py failed"
grep -q "[^[:space:]]" "$scratch/targets" || full "no unit test reaches the change"
grep -v "^[[:space:]]*$" "$scratch/targets" > "$out"
echo "codex-tests scope: $(wc -l < "$out" | tr -d ' ') path(s) the change reaches" >&2
