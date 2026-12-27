#!/usr/bin/env bash
# Verify the agent's commit in the push job, before any write credential exists (#1254).
#
# Usage: verify_agent_commit.sh <bundle> <base-sha> <commit-sha> <lane> <identity> <message>
#
# Run from a clean clone at <base-sha> that has never checked the commit out,
# with this script taken from a tree the agent cannot write. The job that ran
# the agent's tests built the commit and handed it over as a git bundle; code
# that ran in that job could have replaced the bundle, so nothing it says is
# taken on trust. The bundle is accepted only when it carries exactly one ref,
# naming <commit-sha>, and that commit:
#   - has exactly one parent, <base-sha> (the push is then a fast-forward of
#     the branch the round started from, or GitHub refuses it);
#   - has the pinned author and committer, `<identity> <<identity>@users.noreply.github.com>`;
#   - has exactly the pinned message;
#   - changes only what the lane's scope guard allows (assert_codex_scope.sh);
#   - adds no symlink and no submodule.
# Git checks every object against its id when it fetches the bundle, so the id
# pins the content. Exit 0 verified; 1 refused; 2 usage.
set -euo pipefail

if [ "$#" -ne 6 ]; then
  echo "usage: verify_agent_commit.sh <bundle> <base-sha> <commit-sha> <lane> <identity> <message>" >&2
  exit 2
fi
bundle="$1" base="$2" commit="$3" lane="$4" identity="$5" message="$6"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ref="refs/heads/agent-commit"

refuse() {
  echo "AGENT COMMIT REFUSED — $*; nothing is pushed." >&2
  exit 1
}

[[ "$base" =~ ^[0-9a-f]{40}$ ]] || refuse "the base '$base' is not a full commit id"
[[ "$commit" =~ ^[0-9a-f]{40}$ ]] || refuse "the commit '$commit' is not a full commit id"
[[ "$identity" =~ ^[a-z]+-ci$ ]] || refuse "the identity '$identity' is not <author>-ci"
[ -s "$bundle" ] || refuse "there is no bundle at $bundle"

git bundle verify -q "$bundle" >/dev/null 2>&1 || refuse "the bundle does not apply on $base"
heads="$(git bundle list-heads "$bundle")"
[ "$heads" = "$commit $ref" ] || refuse "the bundle carries '$heads', not exactly $commit as $ref"
git fetch -q --no-tags "$bundle" "$ref:refs/agent/commit"
[ "$(git rev-parse refs/agent/commit)" = "$commit" ] || refuse "the fetched ref is not $commit"

parents="$(git rev-list --parents -n 1 "$commit")"
[ "$parents" = "$commit $base" ] || refuse "$commit must have exactly one parent, $base; it has:${parents#"$commit"}"

want="$identity <$identity@users.noreply.github.com>"
author="$(git log -1 --format='%an <%ae>' "$commit")"
committer="$(git log -1 --format='%cn <%ce>' "$commit")"
[ "$author" = "$want" ] || refuse "the author is '$author', not '$want'"
[ "$committer" = "$want" ] || refuse "the committer is '$committer', not '$want'"
[ "$(git log -1 --format=%B "$commit")" = "$message" ] || refuse "the message is not the pinned marker '$message'"

# Mode 120000 is a symlink, 160000 a submodule: neither is a test, and either
# can point the tree at something the scope guard never reads.
special="$(git diff-tree -r --no-renames --raw "$base" "$commit" \
  | awk -F'\t' '{ split($1, m, " "); if (m[2] == "120000" || m[2] == "160000") print "  " $2 }')"
[ -z "$special" ] || refuse "the commit adds a symlink or a submodule:
$special"

"$here/assert_codex_scope.sh" "$base" "$lane" "$commit" || refuse "the scope guard rejected $commit"

echo "verified $commit: one commit on $base, $want, the pinned message, within the $lane scope"
