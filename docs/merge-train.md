# Merge train (E10)

`scripts/ops/merge_train.py` merges the pull requests the owner named, one at a time,
each on a fresh base, pinned to the head it validated. It is how the owner's sentence
"merge #1401, #1402 and #1403 when ready" becomes merges without the owner refreshing
branches, adding labels or polling. Decision and measurements:
docs/ci-performance.md §26.

## Why

`main` is `strict`: a PR merges only when its head contains `main`'s tip, and its
required checks belong to that head. Every merge makes every other open PR BEHIND, and
each refresh is a new head that needs the whole required matrix again (E9 runs it after
`ready`). Sessions that refresh and merge on their own race each other: with N PRs
approved at once, up to N(N+1)/2 final matrices, most on a base that is gone minutes
later. The train refreshes a PR only at its turn: one final matrix per PR.

It does not make merges faster. Under `strict` final validations are serial whatever
runs them (about 35 minutes each here: refresh, fast-ci, matrix).

## Authorisation

- Only `enqueue` grants it, for the PRs the owner named, with the owner's words
  recorded verbatim (`--authorised-by`). A green or ready PR is never merged because
  it is green; a PR nobody queued is never touched.
- At `enqueue` the train records the approved head and a fingerprint of the PR's own
  change (its diff against its base, hunk positions removed).
- A refresh that only brings `main` in leaves the fingerprint unchanged and needs no
  new word. Any other change (a new commit, a conflict resolution, an agent commit
  after approval) stops the PR as `blocked: needs re-authorisation`; the owner's new
  word is a new `enqueue`.
- `revoke` withdraws it. Merge authorisation is otherwise unchanged: the owner's.

## What it checks before every merge

The repository and the PR; base `main`; the PR's current head; that GitHub calls it
mergeable `clean` (fresh against `main`, nothing failing); every check the `main`
ruleset requires, read from the ruleset, completed `success` on that exact head as the
newest GitHub Actions run of its name (a green workflow with a skipped matrix is no
evidence); `ready` `success` on that head (the independent author round); no
`needs-implementation-fix` or `needs-human:pipeline` label; the fingerprint. The merge
is a squash pinned to that head (`sha`), never `--admin`, never a bypass.

## Lifecycle of one PR

1. `queued`: waits for its predecessor (`--chain`) and for its base to be `main`.
2. Behind `main`: refreshed (`update-branch`, pinned to the head it saw), at most 3
   times; then `blocked: main moved 3 times`.
3. Checks running: it waits, at most 120 minutes per head. If the required matrix has
   not appeared after 20 minutes (a PR whose `ready` came before E9, a fork), it adds
   the `merge-gate` fallback label once. Then `blocked` with the reason.
4. All passed and `clean`: merged. Merged outside the train: recorded. Closed: dropped.

A blocked or waiting PR does not hold the others up: the next one in queue order moves.
A chain stops at a predecessor that ended without merging.

## Commands

```bash
export GH_TOKEN="$(gh auth token)"
# the owner said: "merge #1401, #1402 and #1403 when ready"
uv run python scripts/ops/merge_train.py enqueue --pr 1401 1402 1403 \
  --authorised-by 'owner, 2026-12-21: "merge #1401, #1402 and #1403 when ready"'
# a stacked chain, merged in this order
uv run python scripts/ops/merge_train.py enqueue --chain --pr 1404 1405 --authorised-by '...'
uv run python scripts/ops/merge_train.py run            # bounded: --max-minutes 360
uv run python scripts/ops/merge_train.py run --dry-run  # decide and report, touch no PR
uv run python scripts/ops/merge_train.py status         # read-only
uv run python scripts/ops/merge_train.py revoke --pr 1402 --reason 'owner withdrew'
```

Exit codes: 0 done, 2 GitHub error, 3 another runner holds the lease.

## State, concurrency, recovery

- The queue is one JSON document in the git ref `refs/merge-train/state`, each version
  a commit whose parent is the previous one. A write is a fast-forward update of the
  ref, so two writers of the same version cannot both win; the loser re-reads.
  Sessions, worktrees and machines share it; it survives crashes.
- One runner at a time: a lease (holder, expiry, 15 minutes, renewed every pass) in the
  same document. A second `run` exits 3. A crashed runner's lease expires and the next
  `run` takes over where the state says.
- No service: a session runs `run` when the owner names PRs and it ends when the queue is
  empty or its time is up. If no session runs it, nothing merges and nothing breaks:
  E9 validation is unaffected.
- Recovery: `status` shows every PR's state and the last 200 events. A `blocked` PR
  needs its reason fixed and a new `enqueue`.

## Limits and remaining redundancy

- One development matrix (E9, after `ready`) plus one final matrix per PR whenever
  `main` moved between them, which at 8.6 merges a day is the usual case. Removing it
  needs reuse of a green result by tree identity across SHAs, or skipping the
  development matrix for a PR that is behind; neither is in this change.
- Wall clock is serial: about 35 minutes per PR.
- External merges and pushes are handled (re-evaluated every pass), but each one that
  lands during a validation costs that PR a refresh and a matrix.
- A fork PR never reaches `ready`, so the train blocks it after 120 minutes.

## Rollback

Stop using it: delete the script and this page, or simply run nothing. The state ref can
be removed with `gh api -X DELETE repos/bartoszkobylinski/lovspor/git/refs/merge-train/state`.
