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
later. The train refreshes a PR only at its turn: one final matrix per PR, plus one
for each time `main` moves under it during its own validation (an external merge; at
most 3 refreshes, then it stops).

It does not make merges faster. Under `strict` final validations are serial whatever
runs them (about 35 minutes each here: refresh, fast-ci, matrix).

## Authorisation

- Only `enqueue` grants it, for the PRs the owner named. A green or ready PR is never
  merged because it is green; a PR nobody queued is never touched.
- **It is the enqueuing agent's assertion that the owner said so.** Nothing in the train
  authenticates the owner: the agents use the owner's account. Treat a recorded
  authorisation as an agent's claim unless it is checked against the conversation.
- **What is stored, in this public repository:** an authorisation id, the repository,
  the PR numbers, the approved head of each, the time, the scope (merge, or merge as a
  chain), the status (active, revoked) and the source ("asserted by the enqueuing agent
  session, not authenticated"). Never the owner's words. A session that must keep them
  passes `--private-note`, which appends them, with the authorisation id, to
  `~/lovspor-ops/merge-train/authorisations.jsonl` on the machine, outside the
  repository.
- **The approved head is pinned.** A later head is accepted only when git proves it a
  mechanical refresh. The proof runs in the train's own bare repository
  (`~/lovspor-ops/merge-train/mirrors/<owner>__<repo>.git`, from `--repo`, never a
  session's clone). `main` and the PR head are fetched into the train's own refs
  (`refs/merge-train/*`), so no tag or branch named `origin/main` can stand in. The merge
  is computed with no attributes (`attr.tree` = the empty tree) and no global or system
  git configuration, so no `.gitattributes` merge driver or local setting can turn a
  conflict into a clean merge. Git runs there with a HOME of the train's own and
  `core.attributesFile=/dev/null`. The train refuses a mirror it did not create (marker
  file, bare), one with `info/attributes`, and one with local configuration that could
  rewrite URLs, merges, filters or hooks. Someone who can write the machine's files can
  still replace git itself; this protects proofs from sessions and repositories, not
  from the machine's owner. Git 2.42 or later is required. The conditions:
  - it is a merge commit whose first parent is the approved head or a head already
    proven, and whose second parent is a commit of `main`;
  - its tree is exactly the tree `git merge-tree --write-tree` computes from those two
    parents;
  - a chain of such merges (several refreshes in a row) is followed back, at most 10.

  Anything else needs a new `enqueue`: a new commit, a force-push, a conflict the
  author resolved, a merge with an extra edit in it, a merge of a branch other than
  `main`, an octopus merge. Mode changes, renames and binary changes fall under the
  same rule, because any tree other than the clean merge is refused. A fetch that fails,
  or a PR ref that does not yet point at the head GitHub reports, is retried on a later
  pass; a commit git cannot read after a successful fetch is refused. A merge of an
  older `main` commit is mechanical too: it brings in nothing but `main`.
- **Why not a diff fingerprint.** The first version hashed the PR's added and removed
  lines. Review (2026-12-21) showed `return True` in a() and in b() hash alike; that
  test is now a regression case.
- `revoke` withdraws an authorisation, and the record shows which PRs were revoked.

## What it checks before every merge

When it plans the step:
- the head is the approved head or a proven refresh (before any refresh is spent on it).

Right before the merge call, in this order:
1. The PR, re-read: open, not a draft, base `main`, the same head, GitHub calls it
   mergeable `clean` (or `has_hooks`), no `needs-implementation-fix` or
   `needs-human:pipeline` label.
2. Every check the `main` ruleset requires (read from the ruleset), and `ready` (the
   independent author round): completed `success` on that exact head, as the newest
   GitHub Actions run of its name. A green workflow with a skipped matrix is no
   evidence.
3. Freshness, read directly (`compare main...head`, `behind_by` 0), because GitHub's
   merge state lags after `main` moves.
4. The queue state, re-read last: the PR is still authorised at the same approval, and
   this runner still holds a live lease.

Approval by review is not read separately: GitHub's `clean` stands for it, and a PR
waiting for a review shows `blocked`.

The merge is a squash pinned to that head (`sha`), never `--admin`.

## Base freshness: what the train cannot guarantee

The final checks and the merge call are separate requests: several reads (PR, check
runs, ruleset, compare, state), each with bounded retries, then the merge. The merge
endpoint pins the head (`sha`), not the base. Observed on the sandbox, one run each
(2026-12-21):

- **With the owner as bypass actor on the ruleset that holds the checks** (production
  until the split on 2026-12-22): the final check passed, an outside merge landed in between, and the
  train's merge then merged the stale head. The ruleset did not stop it, because a bypass
  actor's REST merge overrides `strict`.
- **Without a bypass on that ruleset:** the same sequence was refused by GitHub, at the
  moment of the merge (`5 of 5 required status checks are expected`). Only then is
  freshness enforced at the moment of the merge, in that run.

That is why production runs the split-ruleset model, measured first on the sandbox:

- ruleset A on `main`: required checks, `strict`, squash only, **no bypass actor**;
- ruleset B on `main`: the pull-request rule with code-owner review, **owner bypass in
  `pull_request` mode**.

On the sandbox:
- a fresh, green owner PR on a CODEOWNERS path merged (B's review bypassed);
- the same kind of PR, BEHIND `main`, was refused by A despite B's bypass;
- an ordinary PR merged.

Production since 2026-12-22 (`main-ci-enforcement` created, `main-branch-protection`
reduced to the review rule), read the same day with
`gh api repos/bartoszkobylinski/lovspor/rulesets/<id>`:

| ruleset | id | rules | bypass |
| --- | --- | --- | --- |
| `main-ci-enforcement` (A) | 30197234 | `required_status_checks` (`fast-ci`, `test (3.12)`, `test (3.13)`, `test (3.14)`, `strict`), `pull_request` (squash only), `non_fast_forward`, `deletion` | none |
| `main-branch-protection` (B) | 20274337 | `pull_request` (code-owner review, stale reviews dismissed, squash only) | owner, `pull_request` mode |

With no bypass on A, a head BEHIND `main` should be refused at the moment of the merge,
whoever calls it, as it was on the sandbox. That refusal has not yet been observed on
production. Changing the rulesets stays the owner's decision.

A PR whose every check passed but which GitHub still reports `blocked` after a 5-minute
grace (GitHub recomputes its merge state once the last check ends) is waiting for a rule
other than checks: a required review. A PR on a CODEOWNERS path is written by the
owner's own account, which cannot approve it. The train stops such a PR at once with
that reason and moves on. The owner merges it, or the ruleset changes (a separate
workstream).

## Lifecycle of one PR

1. `queued`: waits for its predecessor (`--chain`) and for its base to be `main`.
2. Behind `main`: refreshed (`update-branch`, pinned to the head it saw), at most 3
   times; then `blocked: main moved 3 times`.
3. Checks running: it waits, at most 120 minutes per head. If the required matrix has
   not appeared after 20 minutes (a PR whose `ready` came before E9, a fork), it adds
   the `merge-gate` fallback label once. Then `blocked` with the reason.
4. All passed and `clean`: merged. Merged outside the train: recorded. Closed: dropped.

A blocked PR, a PR waiting for its base or predecessor, and a PR whose step failed
(three times in a row, then blocked) do not hold the others up: the next one in queue
order moves. A PR whose checks are running does hold the train: that is the serial
final validation, bounded by the 120-minute wait. A chain stops at a predecessor that
ended without merging.

## Commands

```bash
# the owner said "merge #1401, #1402 and #1403 when ready"
uv run python scripts/ops/merge_train.py enqueue --pr 1401 1402 1403
# keep the owner's words outside the repository, if needed
uv run python scripts/ops/merge_train.py enqueue --pr 1404 --private-note '<the words>'
# a stacked chain, merged in this order
uv run python scripts/ops/merge_train.py enqueue --chain --pr 1405 1406
uv run python scripts/ops/merge_train.py run            # bounded: --max-minutes 360
uv run python scripts/ops/merge_train.py run --dry-run  # decide and report, touch no PR
uv run python scripts/ops/merge_train.py status         # read-only
uv run python scripts/ops/merge_train.py revoke --pr 1402 --reason 'owner withdrew'
```

The token: the script asks `gh auth token` itself, so do not export `GH_TOKEN` first.
A `GH_TOKEN` that is set wins. With `--api` other than `https://api.github.com` only
`GH_TOKEN` is used.

Exit codes: 0 done, 2 GitHub error, 3 another runner holds the lease.

## State, concurrency, recovery

- The queue is one JSON document in the git ref `refs/merge-train/state`, each version
  a commit whose parent is the previous one. A write is a fast-forward update of the
  ref, so two writers of the same version cannot both win; the loser re-reads.
  Sessions, worktrees and machines share it; it survives crashes.
- One runner at a time: a lease (holder, expiry, 15 minutes, renewed every pass) in the
  same document. A second `run` exits 3. A crashed runner's lease expires and the next
  `run` takes over where the state says.
- Every action on GitHub (refresh, label, merge) is first claimed in the state. The
  claim fails if the PR was revoked, re-authorised or finished meanwhile, or if this
  runner lost its lease. The state is read once more as the last check before the merge
  call. A revoke landing after that read and before the merge call is late, and the
  merge is recorded as what happened. That window is one request. A step planned for an earlier authorisation never
  overwrites a newer one.
- If a runner dies after an action and before recording it, the next pass reads the
  outcome from GitHub: a merge shows as "found merged on GitHub", and a refresh
  shows as a new head. A write that got no answer is not sent again, and the refresh
  count was raised by the claim.
- Leases compare expiry on each machine's clock. A clock more than 15 minutes ahead
  could take over a live lease; the claim before each action still refuses the old
  holder.
- No service: a session runs `run` when the owner names PRs and it ends when the queue is
  empty or its time is up. If no session runs it, nothing merges and nothing breaks:
  E9 validation is unaffected.
- Recovery: `status` shows every PR's state and the last 200 events. A `blocked` PR
  needs its reason fixed and a new `enqueue`.

## Limits and remaining redundancy

- The queue state lives in a git ref of the repository, which no ruleset protects: any
  credential that can write the repository's contents could edit an authorisation. The
  same credentials can merge directly, so the ref adds no new power; it is a record of
  agents' assertions, not a security boundary.
- The lease holder is a random id (the state is public: no host or user name).

- One development matrix (E9, after `ready`) plus one final matrix per PR whenever
  `main` moved between them, which at 8.6 merges a day is the usual case. Removing it
  needs reuse of a green result by tree identity across SHAs, or skipping the
  development matrix for a PR that is behind; neither is in this change.
- Wall clock is serial: about 35 minutes per PR.
- External merges and pushes are handled (re-evaluated every pass), but each one that
  lands during a validation costs that PR a refresh and a matrix.
- A fork PR never reaches `ready`, so the train blocks it after 120 minutes.
- A PR on a CODEOWNERS path stops as `blocked: a required review?` (see above).
- API error bodies are not stored: notes keep the status code only.
- `--dry-run` reads only: no lease, no state, no PR. It shows what the next pass would do.
- A GitHub outage or a failed fetch is noted and retried on the next pass; after 30
  passes in a row the PR is blocked. Errors that persist (a missing PR, a refusal) block
  after three.
- A refresh attempt counts towards the limit of 3 even when GitHub refuses it.

## Rollback

Stop using it: delete the script and this page, or simply run nothing. The state ref can
be removed with `gh api -X DELETE repos/bartoszkobylinski/lovspor/git/refs/merge-train/state`.
