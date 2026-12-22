# CI performance: baseline, experiments, target architecture

Study of 2026-12-06 on `main` at `a400ac30`. Everything below was measured on GitHub-hosted
`ubuntu-latest` (4 vCPU, 16 GB) unless it says otherwise. No measurement ran on the Mac mini.
Experiment runs, with their artifacts: wave 1
[47625845364](https://github.com/bartoszkobylinski/lovspor/actions/runs/47625845364)
(single runner, 11 configurations), wave 2
[47629223807](https://github.com/bartoszkobylinski/lovspor/actions/runs/47629223807)
(sharded prototype and `-n 8`), wave 3
[47632606817](https://github.com/bartoszkobylinski/lovspor/actions/runs/47632606817)
(the committed `test.yml` and `fast-ci`, end to end; green). The experiment branches
(`perf/ci-experiments`, `perf/ci-experiments-w3`) trigger only themselves and are never merged.

## 1. Baseline

Source: the jobs API for every completed run from 2026-12-02 04:07Z to 2026-12-06 07:44Z
(500 runs, 1 828 jobs).

| job (event) | n | median min | max min |
|---|---|---|---|
| `test (3.12)` pull_request | 75 | 61.4 | 77.9 |
| `test (3.13)` pull_request | 75 | 54.6 | 67.6 |
| `test (3.14)` pull_request | 75 | 45.9 | 55.6 |
| `fast-ci` pull_request | 94 | 21.0 | 27.1 |
| `codex-tests` pull_request | 19 | 19.1 | 23.7 |
| `test (3.12 / 3.13 / 3.14)` push to main | 18 | 54.5 / 56.1 / 47.1 | 72.7 |
| `fast-ci` push to main | 18 | 21.7 | 25.0 |

- The pytest step is the whole of each job: 60.3 / 54.2 / 45.8 min in the Test legs, 20.4 min
  in fast-ci. Every other step (ruff, format, mypy, security scan, registers) is under 0.3 min.
- Per head SHA of a pull request: median **188.6 runner-minutes** (Test 156.3, PR Pipeline 22.9,
  determinism 1.1, audit 0.4). The required checks are green at a median of **64.7 min** after the
  push (p90 71.6). The long pole is always `test (3.12)`.
- Per merge, post-merge on `main`: 186.8 runner-minutes, 63.5 min.
- Queueing on hosted runners: median 0.0 min (max 5 min, the macOS determinism leg).
- Volume: ~4 270 ubuntu runner-minutes a day. The repository is public, so hosted minutes are not
  billed. What the waste costs is wall-clock, the 20-concurrent-job account cap, and the
  owner's time.
- Codex: 14 of the last 30 merged pull requests carry a `test: add independent coverage …
  [agent:codex-tests]` commit. Each such commit is a second full cycle (~189 runner-minutes,
  ~65 min) on the new head SHA.
- 18 of the last 40 merges to `main` have a tree identical to the PR head's: the post-merge run
  tested exactly the code the PR run had tested.

### The observations in the brief, checked

| claim | on a400ac30 |
|---|---|
| 26 094 tests, 25 880 unit | 26 067 collected (25 854 unit, 205 integration, 9 property). #1150 adds tests on top. |
| >104 k test executions per cycle | yes: fast-ci 25.9 k + three legs × 26.1 k = 104 k, plus 25.9 k (or 51.7 k with the recheck) in codex-tests on an author round |
| fast-ci uses xdist, the full suite with coverage runs serially | yes (`pr-pipeline.yml` `-n auto`; `test.yml` no `-n`) |
| ruff, mypy and tests duplicated across workflows | yes: ruff + format + mypy four times per SHA. The 3.12 unit suite runs twice: fast-ci and `test (3.12)` |
| codex-author on the self-hosted macOS runner | yes. 226 self-hosted jobs, 97 runner-min in 4 days, max 12 min. It runs no suite (`pr-pipeline.yml` comment; pinned by `test_agentic_ci_workflows.py`) |
| 3.12 required by the LLHB apparatus | yes, and enforced: `test_llhb_mcp_surface.py::TestApparatusCiLeg` requires `test.yml` → job `test` → matrix `python-version` ∋ "3.12" |
| publish determinism is cheap | yes: 1.1 runner-min per SHA, median job 0.2–0.4 min |
| 3.12 70:48 / 3.13 41:58 / 3.14 39:38 on #1150 | within the observed spread (3.12 median 61.4, max 77.9) |

Other facts the audit turned up:

- **The "checked parallel-safe" claim has no evidence on disk.** fast-ci's comment cites
  `docs/agentic-ci.md` for serial and xdist runs producing the same pass/skip/xfail counts, and no
  such comparison is there. This study is now that evidence (§2). It also found a counterexample:
  #1155.
- **The Test matrix ran serially with no recorded reason.** It predates the xdist adoption
  (111f4d17, 2026-11-11), and that commit did not touch `test.yml`.
- **Integration and property tests run only in the Test matrix.** fast-ci runs `tests/unit/`.
- **Production runs 3.12.** `.python-version` is 3.12 and the droplet and the Mac mini build with
  `uv sync`. That is inferred from the deploy scripts, not read on the hosts. Users run whatever
  `uvx` picks at ≥3.12. That is the documented reason for testing 3.13 and 3.14 (#99).
- **Ruleset `main-branch-protection`** requires `fast-ci`, `mutation`, `test (3.12)`,
  `test (3.13)`, `test (3.14)` by name. `strict_required_status_checks_policy` is false.
  `codex-tests` and `ready` are not required by the ruleset; the process requires them.

## 2. Experiments (frozen SHA a400ac30)

### One runner, whole suite

`wall` is pytest's own wall clock. `cpu` is GNU time's share for the process tree.
`mem` is the peak "used" from `free -m`, sampled every 5 s. `diff` counts tests whose outcome
differs from the reference run (`nocov-n4-312`).

| configuration | wall min | cpu | mem MB | failed | diff | coverage (lines / branches) |
|---|---|---|---|---|---|---|
| 3.12 cov serial (today's `test (3.12)`) | 61.4 | 86% | 2 052 | 0 | 0 | 98.022% 53 770 / 12 388 |
| 3.12 cov `-n 2` | 34.5 | 178% | 2 773 | 0 | 0 | 98.022% 53 770 / 12 388 |
| 3.12 cov `-n 4` r1 | 18.5 | 281% | 3 614 | 0 | 0 | 98.022% 53 770 / 12 388 |
| 3.12 cov `-n 4` r2 | 26.3 | 261% | 3 670 | **1** | 1 | 98.022% 53 770 / 12 388 |
| 3.12 cov `-n 4` r3 | 33.7 | 278% | 3 743 | 0 | 0 | 98.022% 53 770 / 12 388 |
| 3.12 cov `-n 4` r4 | 34.7 | 282% | 3 821 | 0 | 0 | 98.022% 53 770 / 12 388 |
| 3.12 cov `-n 4 --dist loadfile` | 18.3 | 341% | 3 970 | 0 | 0 | 98.022% 53 770 / 12 388 |
| 3.12 cov `-n 4 --dist worksteal` | 24.3 | 352% | 3 619 | **1** | 1 | 98.022% 53 770 / 12 388 |
| 3.12 cov `-n 6 --dist worksteal` | 20.2 | 372% | 4 540 | 0 | 0 | 98.022% 53 770 / 12 388 |
| 3.12 no cov `-n 4` | 18.1 | 264% | 3 518 | 0 | — | — |
| 3.12 no cov `-n 8` | 18.3 | 308% | 5 242 | 0 | 0 | — |
| 3.12 cov `-n 8` | 23.3 | 347% | 5 364 | 0 | 0 | 98.022% 53 770 / 12 388 |
| 3.13 no cov `-n 4` | 22.2 | 282% | 3 651 | 0 | 0 | — |
| 3.13 cov `-n 4 --dist worksteal` | 24.1 | 352% | 3 671 | 0 | 0 | 98.021% 53 769 / 12 388 |
| 3.14 cov `-n 4 --dist worksteal` | 15.0 | 319% | 8 356 | 0 | 0 | 97.938% 50 978 / 12 388 |
| 3.14 no cov `-n 4` | 15.4 | 262% | 4 448 | 0 | 0 | — |

What the table shows:

1. **xdist on one runner cuts 3.12 from 61 min to 18–35 min (four repeats: 18.5, 26.3, 33.7,
   34.7), and no further.**
   `-n 6` and `-n 8` do not beat `-n 4`, and CPU stays under 300% at `-n 4`. The suite waits on
   subprocesses (git) and the filesystem; it is not short of workers. Splitting it across
   runners is the only lever that scales.
2. **Under xdist, coverage costs almost nothing:** 18.5 vs 18.1 min. Coverage is not why
   the serial legs took an hour.
3. **Coverage does not depend on how the suite is run.** The serial run and every parallel run
   (`-n 2`, `-n 4` load / loadfile / worksteal, `-n 6`, `-n 8`) executed identical sets of lines
   and branches, with identical missing lines. Serial and parallel also agree on every test's
   outcome (diff 0), except #1155 below. That is the parallel-safety evidence fast-ci's comment
   referred to and the repository did not have.
   3.13 differs by one line. 3.14 counts statements differently (sys.monitoring) but covers the
   same 12 388 branches. Measuring coverage again on 3.13 and 3.14 repeats one fact.
4. **Runner variance is large.** The same configuration took 18.5, 26.3, 33.7 and 34.7 min. r3's
   tests summed to 98.9 test-minutes against r1's 58.1: the slowness is the machine, not the
   schedule. One measurement per configuration proves nothing; the shard plan has to leave
   headroom.
5. **`worksteal` is slower than `load` here** (24.3 vs 18.5 on 3.12). The repository's
   `scope_order.py` keeps modules contiguous, and stealing breaks that up.
6. **Flaky test, filed as #1155:** `test_forarbeider_publication_audit.py::test_the_audit_writes_nothing[B]`
   failed in 2 of the 15 single-runner parallel runs, once under `load` and once under `worksteal`,
   and in none of the sharded runs or the serial run. The remote's `objects/`
   listing changed during an audit that must write nothing. Until #1155 is resolved, any
   xdist run, the current fast-ci included, can go red on it.
7. **Profile.** Per-test time sums to 55.2 min (3.12, no coverage). The top 1 000 tests are
   59% of it, and 1 016 tests take over 1 s. Among phases over 0.25 s: call 24.9 min, setup
   15.8 min, teardown 0.9 min. The setup share comes from the forarbeider publication suites,
   which build git repositories per test: `test_forarbeider_publication_audit.py` 2.5 min,
   `…_ledger.py` 2.3, `…_attestation.py` 2.3. No single test dominates (max 30 s, a deliberate
   timeout test). Collection takes 24–50 s.

### Sharded (wave 2: prototype, wave 3: the committed workflow)

Files are assigned to shards by LPT over the per-file seconds of the `nocov-n4-312` junit
(`.github/test-shard-weights.json`). Each shard runs `-n 4`.

| interpreter | shards | slowest shard job (incl. setup) | runner-min | test-minutes per shard |
|---|---|---|---|---|
| 3.12 + coverage | 4 | 12.3 | 44.2 | 16.9 – 19.0 |
| 3.13 | 3 | 11.9 | 31.2 | 14.7 – 17.8 |
| 3.14 | 3 | 11.4 | 28.4 | 14.4 – 17.3 |

- **Completeness:** for each interpreter, every shard collected the same 26 067 node ids, and
  `suite_shards.py verify` found each of them exactly once across the shard reports. Nothing was
  missing, duplicated or extra.
- **Coverage:** the four 3.12 shards' data, combined, gives 98.022%. That is the same set of
  executed lines, executed branches and missing lines as the unsharded `-n 4`, `-n 2` and
  `loadfile` runs (difference 0 / 0 / 0).
- **Balance:** the shards land within ±6% of each other. A stale weight unbalances the shards
  but cannot drop a test: `verify` is the guarantee, the weights only steer the split.
- Wave 3's first attempt (run 47631093655) was red for the same reason on every interpreter: the
  experiment's own workflow file used a secret and changed `test_add_only_contract.py`'s
  workflow snapshot. One shard per interpreter failed, and each `test (3.x)` went red with
  "shard N of M did not pass". The rerun without that step is the green run above.
- Wave 2's gate jobs went red for a layout reason, not a test result: each artifact held
  paths from two roots, so `meta.txt` was not where the gate looked. Fail-closed working as
  intended. The verification above was run on the downloaded artifacts. The committed `test.yml` keeps
  all of a shard's evidence in one directory.

## 3. Target architecture

| tier | when | what | blocking |
|---|---|---|---|
| **draft** | every push to a draft | fast-ci: lint, format, mypy, security scan, registers, policy checks, and the unit tests the diff reaches (`unit_targets.py`, the deep gate's own `unit_scope.py` rules) | — |
| **blocking PR** | `opened` / `ready_for_review` / `synchronize` on a non-draft | fast-ci as above; `test (3.12)` = 4 shards + coverage ≥ 90 + LLHB hash; `test (3.13)`, `test (3.14)` = 3 shards each; publish determinism; security audit; `mutation` (trivial) | ruleset: fast-ci, test (3.x), mutation |
| **agent round** | once per PR, on ready | codex-author (Mac mini, unchanged), codex-tests (whole unit suite, unchanged), ready | process |
| **post-merge** | push to `main` | fast-ci over `before..after` (its unit tests dropped on this event since §22), test (3.x) shards, determinism, audit | — |
| **nightly** | 00:30 Oslo, launchd | mutation lane (unchanged) | — |
| **release** | `release: published` | release.yml (unchanged) | — |

Invariants kept: every test in the repository still runs under every supported interpreter
before a merge. Coverage ≥ 90 is still enforced on the code as merged. The LLHB leg is still
`test (3.12)` in `test.yml`. Codex's independence, lanes and verdict logic are untouched.
Mutation, determinism, the security scan and the audit are unchanged. Every new gate fails
closed: missing evidence is a red check, never a skip.

### Effect (implemented, phase 1)

| | before (median, history) | after (measured, waves 2–3) |
|---|---|---|
| required checks green after a push (ready PR) | 64.7 min | 13.3 min (wave 3: slowest shard 12.9 + gate 0.4) |
| Test runner-minutes per SHA | 156.3 | 105.9 (wave 3, gates included) |
| fast-ci per push | 21.0 min | 0.6–1.2 min in wave 3 (scope: 14 test files, 610 tests); ~20 min, as before, on a shared-infrastructure change |
| per ready SHA, Test + fast-ci | 177.3 runner-min | 106.5 runner-min (−40%) |
| per draft push | 188.6 runner-min, 65 min | fast-ci only: ~2–5 runner-min, ~2–5 min |
| post-merge per merge | 186.8 runner-min, 63.5 min | ~107 runner-min, ~13 min |

The wall-clock target (−50%) is met: −79% on the blocking path (64.7 → 13.3 min). The runner-minute target
(−50%) is met on drafts and across a PR's life. Today a PR's drafts pay the full matrix on every
push (median 2.5 Test runs per branch). Per ready SHA alone the saving is −40%. Phase 2 closes
the rest.

## 4. Owner decisions

**Recorded 2026-12-06** (owner, after the audit report):

| | decision | status in #1158 |
|---|---|---|
| D1 coverage on 3.12 only | ACCEPT | implemented |
| D2 drafts skip the Test matrix | ACCEPT, conditional on proving draft → ready safe | proven in §9; implemented |
| D3 / D9 fast-ci runs the diff's scope | ACCEPT, conditional on fixing selector error handling | fixed (a failed selector fails the step, with a test); implemented |
| D4 post-merge reuse by tree identity | DEFER: full post-merge CI stays | not implemented |
| D5 3.13 / 3.14 non-blocking | REJECT: all three interpreters stay blocking | unchanged |
| D6 the agent round's critical path | shard the full codex-tests suite; do not narrow its contract | separate PR (P1) |
| D7 fixture cost | ACCEPT, separate PR | separate PR (P2) |
| D10 unit_scope v2/v3 | ACCEPT, separate PR, with always-run guards and the fallback | separate PR (P1) |
| D11 incremental verdict for Codex commits | DEFER: no test verdict is reused for now | not implemented |

Follow-up priorities, each in its own PR: P0 #1156 (deep-gate timeouts, slot release,
dead-process detection; never kill another session's live run), P0 #1155 / #1157 (remove the
causes of flakiness, never mask them), P1 D10 and the M1 deep gate, P1 D6, P2 D7.

The proposals as they were put to the owner:

- **D1. Coverage on 3.12 only** (implemented, revert = one matrix flag). Evidence: §2 point 3.
- **D2. Drafts skip the Test matrix** (implemented). This follows the tiered-CI decision of
  2026-11-11. A draft cannot merge, so `test (3.x)` checks it never received block nothing.
  `ready_for_review` runs the matrix on the head SHA.
- **D3. fast-ci runs the change's unit scope** (implemented). `test (3.12)` stays the required
  whole-suite authority. The codex-tests verdict lane kept the whole unit suite until E8
  (2026-12-18, §24).
- **D4. Post-merge reuse by tree identity** (phase 2, not implemented). When the merge commit's
  tree equals the tested PR head's (18 of the last 40 merges), and `test (3.x)` passed on that
  head under the same `test.yml` (part of the tree), skip the post-merge shards and say so in
  the run. That is reusing a verdict for byte-identical code, the lockfile included; the runner
  image is the only thing that can differ. Saves ~110 runner-min on ~45% of merges.
- **D5. 3.13 / 3.14 as non-blocking compatibility checks** (not implemented; needs a ruleset
  edit and changes no declared support). On every PR, post-merge on `main`, and a weekly full
  run, but outside the required set. Saves ~60 runner-min per ready SHA. The legs have caught
  real divergences (3.13 docstring dedent, 3.14 robotparser), and both would still be caught,
  only after merge. My recommendation is to keep them blocking: phase 1 already puts them at
  ~12 min, so blocking costs no wall-clock.
- **D6. The agent round's critical path** (phase 2). With Test at ~12 min, the PR Pipeline is
  now the long pole: codex-tests runs the whole unit suite on one runner, 19 min median, and
  a Codex commit triggers another cycle. Options: shard codex-tests the same way, with `verify`
  on its junit; or limit codex-tests to the agent's test files and rely on the follow-up run's
  `test (3.x)` for the regression. The second changes the lane's contract and is the owner's call.
- **D7. Fixture cost** (phase 3). 15.8 of the 41.6 recorded minutes over 0.25 s are setup. The
  forarbeider publication rigs rebuild git repositories per test. A template repository copied
  per test (module-scoped build plus `copytree`) is the likely win. It touches many test files
  and needs per-file measurements, so it is a separate PR.

## 5. Risks

| risk | guard |
|---|---|
| a shard's evidence comes from another commit | each shard records `git rev-parse HEAD`; `test (3.x)` compares it with its own checkout of the same ref and fails on any difference (`suite_shards.py gate`, tested) |
| a shard is missing, extra, unreadable or without coverage data | `gate` counts the reports against the planned shard count, needs the passed marker, junit, collection and sha in each, and on 3.12 a non-empty coverage file per shard; a corrupt junit or coverage file is an error, never fewer tests (tested) |
| a re-run collides with or reuses stale evidence | `overwrite: true`; a re-run shard replaces its own evidence, and a shard that is not re-run keeps its passing evidence for the same commit. Observed in §9 |
| a crashed fast-ci selector reads as "nothing to run" | the selector's output goes through a file under `set -e`; a test runs the workflow's own block with a failing stub and fails against the old process-substitution form |
| a test falls between shards | `test (3.x)` requires every shard's `passed` marker and a junit holding each collected node id exactly once. Same collection hash on all shards. A missing or extra shard report is red |
| a skipped or failed shard leaves a skipped (= passing) required check | the gate job runs on `!cancelled()` and fails without the evidence. A cancelled run is a cancelled (not passing) check |
| a draft's skipped matrix counts as passing | observed on #1158: GitHub does not expand the matrix of a job skipped by its `if`, so a draft has no `test (3.12)`, `test (3.13)` or `test (3.14)` check at all, only one skipped `test (${{ matrix.python-version }})`. The required checks are missing, not passed. Marking the PR ready creates them on the head SHA |
| weights go stale | they affect balance only. Regenerate with `suite_shards.py weights` from any shard junit |
| fast-ci scope misses a reachable test | fast-ci is feedback; `test (3.x)` runs everything before merge. Scope rules are the deep gate's, which already fall back to the whole suite on any doubt |
| xdist flakiness (#1155) | pre-existing; it already affects fast-ci and codex-tests. Fix the test, never add retries |
| runner variance | the slowest of 4 shards sets the wall-clock: ~12 min on a quiet runner, more on a slow one. Still well under the old 61 min median |
| an interpreter-specific collection | each interpreter is planned and verified from its own collection |

## 6. Migration and rollback

1. **Phase 1 (this PR).** `suite_shards.py` + weights, sharded `test.yml`, scoped fast-ci.
   No ruleset change: the required check names are unchanged. Rollback is reverting the PR.
   Each commit is independent: reverting `perf(ci): shard the Test matrix…` alone restores the
   serial matrix, and reverting `perf(ci): fast-ci runs the unit tests the change can reach`
   alone restores the full unit run in fast-ci.
2. **Phase 2.** D4 (post-merge tree reuse) and D6 (agent round), each its own PR behind an
   owner decision.
3. **Phase 3.** D7 fixture work, measured per file against the weights in this PR.
4. **Weights upkeep.** Regenerate `.github/test-shard-weights.json` when a shard's share drifts
   past ~25%. It is visible in the shard jobs' durations.

## 7. The Mac mini

- CI puts little load on it during PRs: codex-author ran 97 runner-minutes in 4 days (max 12 min)
  and runs no suite. Nothing in this change moves work onto it.
- The heavy local load comes from agent sessions running pytest locally. During this study the
  load average reached 80 on 8 cores, with several worktrees running xdist suites and deep gates
  at once. The deep gate is already scope-only, serial, nice 10 and capped at two slots (#864).
  A new `scripts/ci/` file with no test that names it puts the deep gate on the whole serial unit
  suite. That is by design, but it is ~60 min on that machine: give every new CI script a test
  file in the same commit.
- Observed 2026-12-06 10:57 UTC: one session's deep gate had been running the whole unit suite
  serially (a full-scope push) for 1 h 49 min, and a second for 54 min. Both slots were taken,
  so a third push waited behind them; load average 59 on 8 cores. The same suite takes ~18 min
  under `-n 4` on a hosted runner, and the merge gate runs it there anyway.
- **D8 (proposal).** On a full-scope push, the deep gate runs `-n 2` inside its slot instead of
  serially, or the owner decides that a full-scope push runs only the fast gate plus the scope
  of the changed test files, leaving the whole suite to CI. The first keeps every test local and
  roughly halves the wall time at the same CPU-seconds. The second removes the hour-long local
  runs entirely and relies on the required `test (3.x)`. Either is a change to the gate's policy
  (#864), so it is the owner's call; nothing here implements it.
- The nightly mutation lane is dispatched by launchd on the Mac mini but runs on `ubuntu-latest`
  (`nightly-mutation.yml`). Unchanged.

## 8. Test impact analysis (TIA) and incremental CI

The repository already has a code-to-test dependency graph: `scripts/quality/unit_scope.py`
(#864). It reads the static import graph of `src/lovspor` and `tests/unit` with `ast`, including
dotted module names in strings. It maps non-Python paths to the test files that name them. On any
doubt it returns "everything": shared infrastructure, conftests, test helpers and fixtures,
unparsable source, a Python change no test reaches, or git unable to list the diff. Since this PR
fast-ci uses it (§3). This section measures it on history, replaying today's selector on the
historical commits.

### Method

- **Selection ratio:** the last 150 merged PRs, diff from the merge commit's first parent to the
  PR head. Selected test-minutes are summed from `.github/test-shard-weights.json`. Files absent
  from today's weights count 0, so ratios for old PRs read slightly low.
- **Recall:** every failed `test (3.x)`, `fast-ci` and `codex-tests` job on a pull request whose
  log Actions still holds (2026-08-09 → 2026-12-05): 630 failed jobs, 453 (head × failing test)
  pairs. A failure counts as caught when the selector chose its file or ran everything.
  Integration and property tests (0.33 min together) run in full under every variant and count
  as caught. Two kinds of base are measured. **PR-level** is the merge base with the main the PR
  merged into. **Incremental** is the head's most recent green ancestor on the same branch.
- Every miss was classified from the failing job's own log (`E` lines) and the diff.
- `codex-tests` failures are reported separately. That lane runs the suite with the agent's patch
  applied, which edits existing test files, so the failing file is not the one in the head tree.
  47 events whose test file did not exist at the head (agent-added) were excluded.

### Variants

- **v1:** `unit_scope` as it is.
- **v2:** a changed helper module under `tests/unit/` is traced through the import graph instead
  of forcing the whole suite. Integration and property changes no longer force the unit suite,
  because those two suites always run.
- **v3:** v2 plus an explicit always-run list of 65 unit test files, 7.2 test-minutes. The list
  is tests marked `structural`, tests that walk `src/`, tests that run `scripts/quality/`, and
  the repository-gate families (`test_quality_*`, `test_agentic_ci*`, `test_add_only_contract`,
  `*boundar*`, `test_release_contracts`, `test_security_*`). The list exists because one real
  miss came from that class (below), and a heuristic alone did not find the file that caused it.

### Results

| | v1 | v2 | v3 |
|---|---|---|---|
| PRs forced to the whole unit suite (150) | 61 (41%) | 16 (11%) | 16 (11%) |
| share of unit test-minutes run, mean / median | 46.0% / 19.8% | 23.4% / 7.9% | 34.7% / 20.9% |
| Test+fast-ci failures (506 events, 79 heads): run everything / selected / always / missed | 367 / 90 / 33 / 16 | 260 / 193 / 33 / 20 | 20 misses → **1 real** (see below), caught by the always-run list |
| incremental (258 events, 67 heads) missed | 130 events, 10 heads | same | 0 real |
| Codex test commits since 2026-10-15 (378, all tests-only) | — | 0 forced to everything | mean 13.2%, max 17.3% of unit test-minutes |

All 14 PR-level miss heads, classified from their logs:

| cause | heads | tests |
|---|---|---|
| git auto-maintenance (`.git/objects/maintenance.lock`) | 5 | `test_capture_add_only_baseline` ×3, `test_received_migration_survivors` ×2 (#1155) |
| SIGPIPE, exit 141 | 3 | `test_verify_lovverk_key_workflow` (#1157) |
| date / clock | 3 | `test_sync_cache_integration`, `test_crosswalk_calendar` ×2 (#1157) |
| process race | 1 | `test_forarbeider_control_plane_anchor` (#1157) |
| timing budget | 1 | `test_mutmut_pr_script` (#1157) |
| **real selector miss** | **1** | `test_quality_ratchets` on c5229dc4: the diff broke the size ratchet, and the test reaches `src/` only through `scripts/quality/check_ratchets.py` |

The incremental misses (10 heads) were the same flaky classes, plus one base breakage. A
remediation report committed under `tests/` on `main` (#596) failed `test_quality_fast_gate` in
every PR's merge ref until it was removed. No PR diff could have caused it.

### What this means

1. **Recall, measured.** v3 caught every failure the PR's own change caused on these 79 heads.
   The sample of real non-import regressions is one, so "100%" here means "no counterexample
   in four months", not a proof. Every other miss was flakiness or a broken base, which no
   selector should claim to catch.
2. **Incremental CI must diff tested trees, not heads.** CI tests the merge of head and base, so
   a base change is part of what a push changes. The selector has to read
   `previous tested merge tree → this merge tree`, never `previous head → head`.
3. **Flaky tests are the bigger risk to a selective gate.** 13 of 14 misses were noise. A
   selective run gives a flaky failure fewer chances to show up, which looks like an
   improvement and is not one. #1155 and #1157 come before any selective merge gate.

### Proposed use (owner decisions)

- **D9 (implemented, = D3):** fast-ci on every push runs v1's scope. It is feedback, never the
  merge gate.
- **D10 (proposal): v2 + v3 in `unit_scope.py`.** It cuts whole-suite fallbacks from 41% to 11%
  of PRs, both in fast-ci and in the local deep gate. That also shortens the hour-long local runs
  of §7 for every helper-only change. Changing `scripts/quality/` is itself a whole-suite change
  for the deep gate, so that PR is best pushed when the Mac is quiet. The always-run list needs a
  guard test that fails when a new test file runs `scripts/quality/` or walks `src/` without
  being on the list.
- **D11 (proposal): incremental verdict for Codex test commits only.** A synchronize whose diff
  from the last fully green *tested merge tree* touches only `tests/unit/test_*.py` files the
  agent added or changed reuses that run's `test (3.x)` result and runs v3's selection: the
  changed files plus the 65-file always-run list, ~13% of the unit minutes, under every
  interpreter. Anything else, including any uncertain classification, runs the full sharded
  suite. On the 378 Codex commits measured, nothing needed the fallback. This is verdict reuse:
  it needs the owner's explicit decision. Nothing here implements it. Its preconditions are
  #1155 and #1157, and the post-merge full run on `main` (§3) stays as the backstop.
- **Not proposed:** selective runs as the merge gate for ordinary code changes. With the sharded
  full suite at ~13 min, the full gate costs little wall-clock, and the measured recall rests on
  too few real regressions to stand in for it.


## 9. Draft ↔ ready: no window to merge without the full suite

The ruleset counts a **skipped** required check as passing, so D2 is only safe if a draft can
never carry a skipped `test (3.12)`, `test (3.13)` or `test (3.14)`. Experiment PR #1159 ran
this branch's `test.yml` against `main`'s real ruleset. It used a 12-file suite, a sleep and
the Codex round cancelled, which leaves the check semantics unchanged. A monitor recorded every
~5 s what the required contexts showed on the head SHA (57 states,
`docs/evidence/ci-performance-2026-12-06/transitions-monitor.jsonl`).

| scenario | what the required `test (3.x)` contexts showed |
|---|---|
| draft, first push and synchronize | **absent**. GitHub does not expand the matrix of a job skipped by its `if`, so the only check is one skipped `test (${{ matrix.python-version }})` |
| draft → ready (`ready_for_review`) | absent → queued → in progress → success. Satisfied only after the gate passed |
| ready → draft → push → ready | the new SHA had no `test (3.x)` until the ready run created them |
| one shard fails | each `test (3.x)` red, naming the shard (`test-shard-3.12-2: did not pass`, `no junit.xml`) |
| `gh run rerun --failed` | the red checks vanished (context absent), then new attempt → success. No moment showed an old result |
| run cancelled during the shards | the gate stayed unexpanded and `cancelled`; no `test (3.x)` context, so blocked. A full re-run then went green |
| base changed away from `main` and back | no workflow ran, and the checks stayed on the head SHA |

At no logged moment were the three `test (3.x)` contexts satisfied on a SHA before that SHA's
gates passed. A draft cannot be merged at all, and its required test contexts are missing, not
skipped. Merging is possible only after a `ready_for_review` or non-draft run passes.

**Retarget: closed in #1158 after the independent test author's round.** A base change fires
`edited`, which no workflow listened to (#572), so a retargeted PR kept checks computed against
the old base's merge. That was already true of the serial matrix. The Codex round on #1158
blocked on exactly this, with `test_retargeting_a_pr_runs_the_required_test_checks`.
`test.yml` now also listens to `edited`. Both jobs run when `github.event.changes.base` is set,
so the suite runs again on the new merge, and stay skipped (unexpanded, touching no required
context) on any other edit. `test_test_workflow_never_assumes_the_base_is_main` now forbids
conditions keyed on the base's name or ref, which was its purpose, instead of the word "base".

## 10. Throughput under the concurrent-job limit

The account's plan is not visible to the token, so both GitHub limits were modelled: 20
concurrent standard jobs (Free) and 40 (Pro). 4 days of real job arrivals were replayed
through a FIFO pool (`concurrency-simulation.txt`). Each shard's duration was scaled by a
random 0.85–1.6, and every Test run counted as ready (drafts not removed): both choices make
the sharded design look worse, not better.

| slots | Test run on a PR, median / p90 / max | job wait p95 / max | runner-minutes (4 days) |
|---|---|---|---|
| 20, today | 64.1 / 71.5 / 77.9 min | 0.0 / 1.0 min | 17 587 |
| 20, sharded | 19.6 / 22.3 / 30.5 min | 6.7 / 12.6 min | 14 306 |
| 40, sharded | 19.5 / 21.5 / 22.4 min | 0.0 / 0.0 min | 14 306 |

A burst of k PRs all marked ready at once, 20 slots (minutes until the last / the mean PR's
required checks):

| k | today | sharded |
|---|---|---|
| 1 | 61.4 / 61.4 | 16.7 / 16.7 |
| 3 | 61.6 / 61.5 | 26.7 / 19.9 |
| 4 | 61.8 / 61.5 | 31.7 / 24.9 |
| 6 | 82.8 / 65.2 | 44.4 / 36.5 |

Sharding uses more slots per PR at once (13 jobs instead of 3) but fewer job-minutes overall, so
other PRs queue behind it more often, and for less time. Under the 20-job cap, a burst of six
simultaneous PRs still finishes sooner than today. The cost is a visible queue (p95 wait
6.7 min) at busy moments, which the latency numbers above already include.


## 11. Independent review of #1158

A fresh reviewer, given the code and not this report's conclusions, looked for any way a required
check could end green, or skipped under its required name, on less than the whole suite. It
reproduced its findings where it could, e.g. real pytest 9.0.3 junit for adversarial parametrize
ids, and 847 tests from the files with the most special-character ids under `-n 4`. It found
**no such path** and 2 should-fix and 3 minor issues, all fixed in #1158 before it was marked
ready:

| finding | fix |
|---|---|
| fast-ci selected nothing for a new workflow file and too little for a `test.yml` change: tests that glob every workflow are not found by name | any change under `.github/` widens fast-ci to the whole unit suite (`unit_targets.ci_scope`) |
| `collected_ids` took every line with `::`, including a warnings summary that repeats an id: one third-party warning would make every PR's `test (3.x)` red | ids are read only from the block before the first blank line or `====` header |
| a re-run shard that fails before writing evidence leaves an earlier attempt's passing evidence | the gate also requires `needs.test-shard.result == success` (aggregate over all interpreters, so a failure on one turns all three red) |
| READY and the post-merge comment still implied the whole unit suite | comments corrected; the full suite is `test (3.x)`, which the ruleset requires |
| the coverage threshold was keyed on the literal `'3.12'` in two places, and dropping it would fail open | one `coverage` matrix flag in both jobs; `tests/unit/test_test_workflow_shards.py` pins counts, flag, threshold, conditions and uploaded evidence |

## 14. D7: the expensive forarbeider fixtures

Profile of one forarbeider publication test (cProfile): its rig spent 1.8 s in setup, nearly
all of it in subprocesses the production verification starts:
- 132 `ssh-keygen -Y verify` (1.27 s),
- 88 `git` (0.96 s).

Key generation is cheap (4 keys, 28 ms). Instrumenting `ssh_verify` over one whole test file
gave **9 797 calls for 1 601 distinct questions**. The rigs build fresh keys per test, so the
repeats sit inside each test.

Change (separate PR, `perf/d7-ssh-verify-memo`): `ssh_verify` remembers a definite answer per
process, keyed by every byte of the question. "Could not run" is never remembered. The cache
holds at most 1024 answers behind a lock, and `tests/conftest.py` clears it before each test.
No fixture is mocked; production gets the same saving.

Measured on hosted runners (run 47668763484): the 15 forarbeider files with the most setup
time (723 tests, `-n 4`) ran in 346 and 386 s on `main` and 151 and 204 s with D7, about −52%.
The same 723 tests had identical outcomes in all four runs.

The remaining 88 git calls per test are checkpoint and witness reads of the code under test.
Cutting them would change what those tests exercise, so they stay.


## 15. #1158 on its own ready run

Marked ready 2026-12-06 16:45 UTC (head caa969c8, `main` merged in server-side):
- `test (3.12)`, `test (3.13)`, `test (3.14)` were green **13.6 min** after the
  `ready_for_review` run was created, for 116 runner-minutes. The baseline median was 64.7 min
  and 156 runner-minutes for Test alone. All shards passed, the gates proved completeness, and
  coverage held at ≥ 90 on 3.12.
- fast-ci ran the whole unit suite (24.5 min), as it must on a `.github/` change.
- The independent test author's round (`codex-author` 1 min, `codex-tests` 16.7 min) ran
  25 999 passed tests and **blocked** on one new test, which demanded that a retarget rerun the
  required checks. That was a real gap, pre-existing and recorded in §9 as residual. It is fixed
  on the same branch (§9), and the author's test is kept as written.
## 12. D10 as implemented: measured on history

The committed `unit_scope.py` and `unit_targets.py`, replayed on the same history as §8. Each
historical head's tree was rebuilt and the actual functions were called, not a simulation of
them.

| | `main` before D10 (v1) | D10 |
|---|---|---|
| 150 merged PRs sent to the whole unit suite | 61 (41%) | 31 (21%) |
| unit test-minutes fast-ci runs, mean / median | 46.0% / 19.8% | 39.0% / 24.6% |
| Test + fast-ci failures (506 events): selected / whole suite / always run | 90 / 367 / 33 | 200 / 260 / 33 |
| missed failures | 16 | 13 |
| of those, caused by the PR's own change | 1 (`test_quality_ratchets`, c5229dc4) | **0** |

The 13 events D10 does not select fall into four groups:
- the git auto-maintenance race (#1155),
- the SIGPIPE fake, already fixed (#977),
- the midnight date in the sync test (#1157),
- the 3.14 `fromisoformat` defect, which no diff caused.

The median rises because every narrow scope now carries the 65 always-run files (~7
test-minutes on a 4-core runner, ~2 min under `-n auto`). That is the price of the one real miss.
Most of D10's remaining whole-suite runs are `.github/` changes (the #1158 review rule) and
`pyproject.toml`. The local deep gate gets D10's narrower fallbacks without the always-run list,
which matters on the M1.


## 16. D8: the local deep gate leaves the whole suite to CI

Owner decision 2026-12-06: **C**. A push whose scope is "everything" (shared infrastructure,
or any doubt) runs locally the changed unit test files plus `scripts/quality/always_run.txt`
(65 repository-wide test files), not the ~26 000-test suite. The whole suite stays CI's job:
fast-ci runs it for exactly these changes, and the required `test (3.x)` runs it before merge.
`VERIFY_DEEP_FULL=1` still runs everything locally.

Before: whole-suite serial deep-gate runs of 75–110 min on the contended M1, measured three
times on 2026-12-06. One of them exceeded #1156's first 90-min limit while still progressing.
After: measured by this branch's own push, whose diff touches `scripts/quality/` and is
therefore a whole-suite scope. See the PR description.

## 17. Runner-minutes over a pull request's whole life

Per ready SHA, #1158 cut runner-minutes by about 40% (§3). The ≥50% target is about the
work CI does for a change, and most of the old cost was spent on drafts. Measured on the 20
PRs whose whole life fell inside the 4-day baseline window:
- each real run is split into its draft phase and its ready phase, using the PR timeline's
  `ready_for_review` event;
- each run is priced as it ran (old), and in the #1158 layout (new):
  - Test: none on a draft, 116 runner-minutes per ready run (measured on #1158);
  - fast-ci: its old cost in the 21% of PRs whose scope is the whole suite (D10), 1.3 min
    otherwise;
  - all other jobs as they ran.

| | old | new |
|---|---|---|
| runner-minutes, 20 PRs | 11 555 | 3 038 (**−74%**) |
| per PR, median | 448 | 104 |

This is a model over real runs, not a post-merge measurement. It does not count D6
(codex-tests in shards), which adds runner-minutes and saves wall-clock. Script and per-PR data:
`docs/evidence/ci-performance-2026-12-06/lifecycle.py.txt`, `lifecycle.json`.

## 18. Status, measured results and the staged migration (2026-12-06, end of day)

### Target architecture as built

| tier | trigger | what runs | blocking |
|---|---|---|---|
| **local, commit** | pre-commit | fast gate (`verify-fast.sh`): gitleaks, conflict markers, ruff, format, mypy, registers, ratchets, boundaries, release contracts | yes (local) |
| **local, push** | pre-push | deep gate: security scan; unit tests the diff reaches. A whole-suite scope runs the changed tests plus the always-run list, and leaves the whole suite to CI (D8). A run that prints nothing for 20 min, or runs 4 h, is stopped and frees its slot (#1156) | yes (local) |
| **draft PR** | every push | fast-ci: lint, types, security, policy; the diff's unit scope (D10, always-run list; the whole unit suite on `.github/` or shared-infrastructure changes) | — |
| **blocking PR** | `ready_for_review`, `opened` non-draft, `synchronize` on ready, base change (`edited` with `changes.base`) | fast-ci; `test (3.12/3.13/3.14)`: whole suite in file shards, fail-closed gate, coverage ≥ 90 on 3.12; publish determinism; security audit; `mutation` (trivial) | ruleset |
| **agent round** | once per PR, on ready | codex-author on the Mac mini; codex-tests on hosted runners (D6, #1165: the whole unit suite in four verified shards, with an in-job whole-suite fallback) | process (`ready`) |
| **post-merge** | push to `main` | fast-ci without its `Unit tests` step (§22), and the sharded Test matrix, in full (D4 deferred: no verdict reuse) | — |
| **nightly** | 00:30 Oslo via launchd | mutation lane (unchanged) | — |
| **release** | `release: published` | release workflow (unchanged) | — |

### Measured against the targets

| target | baseline | measured | where |
|---|---|---|---|
| blocking wall-clock −50% | 64.7 min (median) | 13.6 min on #1158 (−79%); 10.6 min with D7 (−84%) | #1158 ready run; #1176 Test run |
| runner-minutes −50% | 188.6 per head SHA | per ready SHA: #1158 −40%, #1170 −35%, #1176 −45%. Those are CI-infrastructure PRs, so their fast-ci runs the whole unit suite (~17 min). With D7 and a narrow fast-ci (1.3 min, wave 3): 88.3 (−53%). Over a PR's whole life: −74% (§17, model over real runs) | §17; #1170, #1176 jobs |
| draft feedback 2–5 min | 21 min fast-ci + 65 min matrix | fast-ci 0.6–1.5 min on a narrow diff; no matrix on drafts | wave 3 run 47632606817 |
| full gate ≤ 20–30 min | 61–78 min | 10.6–14.1 min | #1158, #1170, #1176 |
| local M1 | 75–110 min serial per whole-suite push | 10–17 min per push, slot wait included (D8 branches) | push logs of #1172, #1174, #1175, #1176 |

The −53% figure for a typical code PR is not yet measured on `main`. It is fully observed only once D7 is on `main` and an ordinary code PR runs. Re-measure then: Test runner-minutes per ready SHA from the jobs API, against 188.6.

### Staged migration and rollback

| stage | PR | state | effect | rollback |
|---|---|---|---|---|
| 1 | #1158: sharded gate, scoped fast-ci, drafts skip Test, retarget rerun | **merged** | wall 64.7 → 13.6 min | revert the PR, or only `test.yml` (serial matrix back) or only the fast-ci commit |
| 1a | #1163: time-bomb test | **merged** | unblocked every branch | revert |
| 2 | #1170: D10 + D8 | ready, CLEAN | fallbacks 41% → 21%; local whole-suite push 75–110 → ~9 min | revert; `VERIFY_DEEP_FULL=1` restores a whole local run without reverting |
| 2a | #1164: #1157 date mask | ready, green | removes a midnight flake | revert |
| 3 | #1176: D7 `ssh_verify` memo | ready, Codex round done | Test −16% runner-min, gate 10.6 min | revert (src only; no data or format change) |
| 3 | #1172: temp cleanup | open | ~12 GB per local whole-suite session no longer kept | set `tmp_path_retention_policy` back to `all` |
| 3 | #1174: #1156 deep-gate idle limit and slot report | open | hung runs free their slot | revert; `LOVSPOR_SUITE_IDLE_SECONDS` / `..._TIMEOUT_SECONDS` to widen |
| 3 | #1175: #1155 quiet git in test repositories | open | flake rate 5/100 → 0/100 | revert |
| 4 | #1165: D6 codex-tests in shards | draft | READY path ~19 → ~10 min (estimate) | revert; any doubt already falls back to the in-job whole suite |

Merge order: #1170 first. #1172, #1174, #1175 and #1176 are stacked on it and retarget to `main` when it merges. #1175 and #1176 both touch `tests/conftest.py`, so the second needs a rebase.

### Decisions deferred, and what would bring them back

- **D4 (post-merge reuse by tree identity)** and **D11 (incremental verdict for agent test commits).** Both reuse a test verdict, which the owner ruled out for now. The measured preconditions are in §2 (18 of 40 merges had a tree identical to the PR head) and §8 (378 agent commits, all tests-only, ~13% of the unit minutes each). Both become safe to revisit once #1155 and #1157 have kept the suite free of flakes for a stretch of runs. A selective rerun is only as trustworthy as the tests it skips.

## 13. D6: the agent round's suite in shards

Owner decision 2026-12-06: shard the full codex-tests suite and keep its contract. Four
`codex-tests-shard` jobs (read-only, no push token) start when the author finishes. Each repeats
the same patch application and normalization and records `git write-tree` of the result. Each
runs one file share of the whole `tests/unit/` under the same bounded `codex_suite.sh` and
uploads its collection, junit, status and tree.

`codex-tests` keeps every step it had. In "Run tests on Codex additions" it computes its own
tree the same way and accepts the shards only if `suite_shards.py gate` holds:
- four reports,
- each with a test verdict (status 0 or 1),
- each on this tree,
- one collection,
- each collected test run exactly once.

It then merges the junits (`suite_shards.py merge`) for `codex_convergence`, unchanged, with
status 1 if any shard had a failing test, else 0. In any other case (a shard job that did not
succeed, a missing or extra shard, another tree, a status without a verdict) it runs the whole
suite itself, exactly as before. So the verdict is always over the whole unit suite, and the
fast path only removes a repetition. `tests/unit/test_codex_shards.py` runs that block under
bash in a real repository for each case.

Expected effect, from the 3.12 shard timings of §2 (no coverage, 4 shards: 7.5–12.2 min per job
including setup): the suite part of the READY path goes from ~19 min (codex-tests median) to
~10 min. That is an estimate, not a measurement. The first real author round after merge
measures it; it is not claimed here.

## 19. After integration: measured on ordinary pull requests (2026-12-07)

Every PR of the plan is on `main`: #1158, #1164, #1170 (D10, D8), #1176 (D7), #1172, #1174 (#1156),
#1175 (#1155), #1177 and #1165 (D6). The figures below are read from the GitHub Actions jobs API for
successful runs on 2026-12-07. They come from real PRs, not experiments. Raw lines are in
`docs/evidence/ci-performance-2026-12-06/after-integration-2026-12-07.txt`. Baseline is §2.

| | baseline | after integration |
|---|---|---|
| required `test (3.x)` green, wall | 64.7 min | 9.9–14.1 min (9 runs) |
| Test matrix runner-minutes per SHA | 156.3 | 77.8–116.3; median of the 8 runs after D7 merged: 86.1 (**−45%**) |
| Test + PR Pipeline per SHA, no author round | 188.6 | 89.3 (#1093), 99.1 (#1174), 101.8 (#1175), 105.5 (`main` 09820f85): **−44% to −53%** |
| fast-ci, docs-only diff | 16–21 min | 0.7–0.9 min |
| fast-ci, narrow `src/` diff (#1093) | 16–21 min | 7.0 min |
| fast-ci, shared-infrastructure diff (conftest, workflows, `run_suite.py`, `pyproject.toml`) | 16–21 min | 12–25 min: the whole unit suite, by design (D10) |
| local push on the M1, whole-suite scope | 75–110 min serial | 508 s (#1175, conftest) and 551 s (#1165 rebase, workflows), D8 |
| local push on the M1, narrow scope | (same) | 107 s (#1165 fix) |

**D6, the first real author round** (run 47814428826, #1165 at ea83178c): the codex suite part
(4 shards + verdict) took **9.2 min wall** against the ~19 min median of §2. It used **28.3
runner-minutes** against ~19 for the single job. So D6 buys about 10 minutes on the READY path
for about 9 extra runner-minutes per author round, which is roughly once per PR.

**The independent author found a real gap in D6 in that same round.** A failing shard whose
`status.txt` was missing read as a green suite, because the combined status came only from the
files that existed. `suite_shards.py gate --require-status` now refuses such a shard and the whole
suite runs (ccb103fd). The author's test is kept as written. It fails without the fix and passes
with it.

**Against the targets:**
- Blocking wall-clock: −81% to −85%. Met.
- Draft feedback: drafts get fast-ci only, 0.7–7 min unless the diff reaches shared infrastructure. Met.
- Full gate: 10–14 min. Met.
- M1 load: one whole-suite run per push became 8.5–9 min, from 75–110 min. Met.
- Runner-minutes: −45% on the Test matrix and −44% to −53% per SHA. **Not met as a floor.** The
  measured levers that remain are the ones the owner kept:
  - three blocking interpreters (D5);
  - no verdict reuse after merge, or for agent test commits (D4 and D11, deferred);
  - a docs-only PR still pays the full Test matrix, ~87 runner-minutes.
  Each is an owner decision, not an engineering gap.

No ruleset, production or deploy change was made.

## 20. D4 in shadow: would a post-merge reuse have been sound? (2026-12-07)

Owner decision 2026-12-07: D4 is analysis and shadow mode only. No test is skipped. The full study, with the per-merge table, is in
`docs/evidence/ci-performance-2026-12-06/d4-shadow-2026-12-07.md`. It covers 66 merges to `main` (#1024 to #1186, since 2026-11-23), each with one green PR Test run and one `main` Test run.

- **What a PR run tests.** It checks out `refs/pull/N/merge`, GitHub's merge of the head into `main` as `main` stood then, not the PR head. `main`'s tree equals that tested tree in **49 of 66** merges, and the PR head's tree in only 30.
- **One divergence, in the identical-tree class.** #1150, merge `3fc89392`: the PR run 47643825712 passed on commit `6b227cd`, and `main`'s run 47649953530 failed on all three interpreters. Everything else was identical:
  - the tree `9f5382e4…` (verified independently);
  - the runner image 20261129.15.1;
  - the Python patches and uv 0.10.0.
  
  The two runs were 1.1 h apart. The failing test was `test_cli_invalidate_and_prune_run`, the clock-dependent test of #1162: a fixed date met a real-clock 30-day expiry at 2026-12-06 12:00 UTC. **A reused verdict would have published a false green.** The 17 different-tree pairs had no divergences.
- **Environment.** `ubuntu-latest` floats, and a single run can mix image versions across its jobs. Every job had the same image in the PR and `main` runs in only 30 of the 49 identical-tree pairs.
- **Git context.** No test was found that reads the commit SHA, message, branch or the event's `GITHUB_*` variables. This holds by convention and is not enforced.
- **Possible gain, with hindsight**, as a share of 8,679 `main` Test runner-minutes in the window:
  - same tested tree and the same image on every job: 47.0%;
  - the same, without #1150: 45.1%;
  - same tree, any image: 74.6%.

**Conclusion.** Tree and environment identity are not enough. The one disagreement satisfied every structural condition. Before any reuse could be proposed:
- tests must stop depending on the real clock unseen, either through an injected or frozen clock or through a guard;
- hypothesis must be derandomized in CI;
- the image must be checked per job;
- the git-context property must become a structural test;
- a shadow job must run the suite anyway, record the would-reuse verdict next to the real one, and file every disagreement as an issue.

The `test (3.x)` gate refuses any SHA other than HEAD today, which is the correct fail-closed default. Nothing here changes it. Reuse stays an owner decision.

## 21. PRs that change only documentation (2026-12-07)

Owner request 2026-12-07: study the cost, accounting for documentation that is a contract or that structural tests read. Nothing was implemented. The full study is in
`docs/evidence/ci-performance-2026-12-06/docs-only-gate-2026-12-07.md`.

- **Frequency and cost.** Over 21 days, 6 of 146 PRs were docs-only by `unit_scope.docs_only()`: #1186, #1177, #1144, #997, and the drafts #959 and #960. None had a red check. Together they used 967 of 54,133 PR runner-minutes, **1.8%**. On current CI one costs about 128 runner-minutes: 89 for the Test shards and 31 for the codex shards that re-ran the suite after an author round that wrote nothing (#1189).
- **Saving.** A reduced path would save about 100–120 runner-minutes per such PR, roughly 900–1,000 a month (about 1.2%). These are hosted minutes, free on a public repository. The real gain is a faster green and one Codex slot.
- **Documentation that is a contract.**
  - `docs/` holds 47 data files (json, csv, gz, jsonl, log, txt) that tests read, and one test pins two of them by sha256.
  - About 16 unit test files assert on Markdown in this repository. For example, `docs/crosswalk-producer.md` has a parsed table, and #1144, a docs-only PR, changed exactly that file. `docs/mcp.md` is pinned to constants in `site/routes.py`.
  - `.github/codex/*.md` are prompts that the workflows pass to the agent.
  - `src/` never reads `docs/` or any `.md` in the repository at runtime.
- **Selection misses** (#1188). A test that builds a doc or data filename (f-string or glob) is never selected by the name match in `unit_scope`, so 5 measured paths select 0 tests. Today the required `test (3.x)` covers them, so a reduced docs path cannot rest on name matching. The same rule also over-selects on `README.md` (#1187).
- **Design sketch, not implemented.**
  - Classify fail-closed and rename-aware: only `*.md` outside `.github/`, `tests/` and other non-doc folders, never data under `docs/`.
  - On such a diff, run a committed list of docs-contract tests, kept complete by a guard test in the `always_run.txt` pattern.
  - Keep the required `test (3.x)` names always reported.
  - Skip the Codex author as for tests-only PRs, with a guard for a PR that gains code after it is marked ready.
  
  Whether `test (3.13)` may be green on that reduced run is the owner's decision.

## 22. Post-merge: fast-ci's unit tests left to test.yml (2026-12-15)

On a push to `main`, fast-ci's `Unit tests` step ran the merge's unit scope (`before..after`)
while test.yml ran the whole suite on the same commit, 3.12 included. Every test the step
selected is one test.yml's 3.12 shards run too, on the same commit and lockfile, with the same
pytest options, so the step repeated a subset. The two jobs' environments are not identical:
the shards install 3.12 with `uv python install`, fast-ci takes the runner's 3.12, and fast-ci
checks out the full history while the shards check out one commit. No test reads the
repository's own history (every git test builds its own repository under `tmp_path`), and a
pull request still runs both jobs, so neither environment goes untested.

- Measured, 102 post-merge runs from 2026-12-04 to 2026-12-15 (jobs API): one never started
  (`startup_failure`). In the other 101 the step took a median of 14.4 min, 1 304
  runner-minutes in all (the 99 green ones: median 14.1 min, p90 about 21 min).
- In 2 of the 101 the step failed. On `3fc89392` test (3.x) failed on all three interpreters too.
  On `db61e17b` test (3.x) passed: `test_capture_add_only_baseline.py` failed in fast-ci only
  (git refused a non-ASCII file name), an environment difference between the two jobs, not a
  defect of the merge.
- The step now runs on pull requests only. On a push to `main` fast-ci keeps lint, types, the
  scans and the policy checks.
- This is not D4: no verdict is reused. test.yml still runs every test on every interpreter on
  every merge. `test_test_workflow_runs_the_whole_suite_on_every_push_to_main` pins what the skip
  relies on: test.yml on every push to `main`, uncancelled and unfiltered by path; its shard and
  verdict jobs, and every shard step, not skipped by event; the whole collection with no filter;
  a 3.12 leg; collection from `tests`. If any of them changes, the step has to come back.
- Rollback: drop the step's `if`.

## 23. Merge gate: the full matrix once, at merge time (2026-12-18)

The required `test (3.x)` matrix ran on every push to a ready PR: on #1354 and #1355 three
times each before merge, then once more on `main`. Stage E5 of the owner's variant B
(2026-12-15: no merge queue, `strict`, squash, no auto-merge) makes the pre-merge run
happen once, when the owner asks for it. It ships **off**.

- **The switch.** Repository variable `MERGE_GATE_MODE`. Unset (or anything but `label`):
  the matrix runs on exactly the events it runs on today (a new `labeled` trigger and
  the `decide` job only carry, below). `label`: on a PR, the matrix runs only
  while the PR carries the `merge-gate` label, on the `labeled` event for that label, on a
  push while it is there, and on a retarget. Without the label the `test (3.x)` checks are
  absent (skipped before the matrix expands), never skipped under their own names, so a
  PR without the label cannot merge. Removing the label after a green run takes the result
  away: the `unlabeled` run carries nothing, and as the newest Test run on the head it hides
  the green one, and no later edit carries without the label. A push to `main` always runs
  the whole matrix.
- **Who adds the label.** The owner, when the PR is otherwise done (review, author round,
  fixes). Agents never add it. Once added, every later push to the PR runs the matrix
  again, because new code needs it.
- **Carry (`decide`, `scripts/ci/gate_mode.py`).** The ruleset reads the newest Test run
  on a head. A run that skips its matrix hides an older green one: on 2026-12-17 a PR body
  edit after a push left three green PRs BLOCKED (#1360), and in label mode every other
  label would do the same. So an event that does not ask for the matrix looks at the newest
  Test run on the same head and PR that ran its shards. Every shard passed and its evidence is
  still kept: `test (3.x)` downloads that evidence and runs `scripts/ci/suite_shards.py gate`
  over it again (every shard, one collection, the commit every shard tested, coverage on 3.12),
  and checks the PR head and base each shard recorded. The run itself must have concluded
  `success`. A newer run that is red, cancelled or still running, a retarget, a draft, a
  fork PR, label mode without the label, expired evidence, a run id GitHub returns unreadable
  (the order of the runs is then unknown) or an unreadable GitHub is no carry: nothing runs and the checks stay absent. A carry run has no shards of its own and
  is never carried. Runs on one PR head queue (`concurrency`, never cancelled), so an edit
  during a run decides after it. This also fixes #1360 in the default mode.
- **Measured on a sandbox repository** with the same ruleset shape (strict, squash only,
  no bypass, the same five required names; `merge-gate-sandbox`, 2026-12-18): a ready PR
  without the label, a red or cancelled matrix, a shard that left no report, a draft with
  the label, a label removed before a push and a `main` that moved were all refused at
  merge; a labelled green PR and a retargeted stacked PR merged; another label or a body
  edit after green kept the PR mergeable only with carry (BLOCKED without it); a body edit
  while the matrix ran waited for it and then carried it. Review of #1377: with the first
  design, removing the label after green and editing the body left the PR mergeable and it
  merged; with `unlabeled` and the label check it is BLOCKED and refused, and re-adding the
  label runs the matrix again. In the default mode a PR ran the matrix once, on opening;
  another label, its removal and a body edit carried it.
- **What is not covered.** A PR that edits `test.yml` runs its own version of it on
  `pull_request`, as today; the owner's review of `.github/` is the guard.
- **Switching on (E7, owner settings, in one sitting):** remove the bypass actor from the
  `main` ruleset, set `strict` and squash-only, create the `merge-gate` label, then set
  `MERGE_GATE_MODE=label`. Rollback: unset the variable; the label then means nothing.

## 24. The Codex lane's scope (E8, 2026-12-18)

The independent author's verdict lane ran the whole unit suite on every round (four shards
of about 7 to 10 minutes each on #1377), while fast-ci runs only what the change reaches and
the required `test (3.x)` matrix runs everything before merge. Stage E8 of variant B: the lane
runs the round's scope, computed by `scripts/ci/codex_targets.sh` with fast-ci's own rules over
the PR's diff plus the agent's applied tests. Anything the rules cannot narrow (shared
infrastructure, a conftest, fixtures, `.github/`, an unreadable diff) is the whole suite, as
before.

- On `main`'s last commit at the time (c7c0821c, 20 changed paths, a legal-time change) the
  scope was 297 of 908 unit test files.
- What can no longer be caught here: a test the change breaks without importing or naming
  what changed. fast-ci's scope has the same blind spot, and `test (3.x)` runs that test
  before merge.
- The verdict's rules are unchanged: a pre-existing test the PR broke blocks, a failure that
  also fails on the clean head is the head's (#1273), advisory proposals are rechecked.
- Rollback: drop the `codex_targets.sh` calls; the guards then fall back to `tests/unit/`.

## 25. Automatic merge gate: the matrix after `ready` (E9, 2026-12-20)

The owner rejected the manual label of §23 as a workflow (2026-12-20): nobody should start CI.
With `MERGE_GATE_MODE` = `auto` (or `label`, the name §23 used), the PR Pipeline runs the
required matrix itself.

- **How.** After `ready`, a `decide` job asks `scripts/ci/gate_mode.py --pipeline-ready`:
  - `run` when `ready` passed, the PR is open and not a draft, this run's head is still the
    PR's head, and its base is `main`;
  - `none` otherwise. The checks stay absent, not red.

  The `test-shard` and `test` jobs then run in the PR Pipeline; they are test.yml's byte for
  byte (pinned). If GitHub cannot be read, `decide` runs the matrix: running is never a
  false green, and a PR left waiting would be.
- **Why native jobs.** Measured on the sandbox (2026-12-20):
  - a label added by `GITHUB_TOKEN` starts no workflow;
  - `test (3.x)` from a `workflow_dispatch` run is green on the head, yet the PR stays BLOCKED;
  - an App with label rights would be a new permission;
  - jobs of the PR Pipeline after `ready` satisfy the ruleset with no label;
  - a newer Test run that skips its matrix does not hide them: hiding is per workflow (§23 saw
    Test hide Test);
  - a red `test (3.x)` from either workflow blocks the merge.
- **The lifecycle.**
  - A draft runs fast-ci only.
  - A ready PR runs fast-ci and the author round, then the matrix if `ready` passes.
  - A blocking author verdict skips `ready`, so no matrix runs; the fix's push runs it.
  - The run that hands the agent's commit to codex-push makes no `ready`, so the superseded
    head gets no matrix, and the agent's head gets it.
  - Rapid pushes: the PR Pipeline's concurrency group keeps one pending run, so queued ones
    coalesce, and a running one whose head moved on answers `none`.
  - A body edit or a label starts no PR Pipeline run (it listens to neither), so nothing hides
    its matrix.
  - A stacked PR runs its matrix when retargeted to `main`, in test.yml (`edited` with a base
    change).
  - A push to `main` runs test.yml's matrix, as before; the PR Pipeline's `decide` answers
    `none` there.
- **Fallback label.** `merge-gate` still asks test.yml for the matrix on a PR's merge, for a
  PR whose `ready` came before E9 (reconciliation) or a fork PR, which never reaches `ready`.
  It no longer gates anything: removing it takes nothing away.
- **Cost.** Per PR: fast-ci on each push, the scoped author round (E8), one matrix on the head
  that passed `ready` (one more per later push of new code), and one matrix on `main`.
- **Reconciliation of PRs open at the switch.** Their `ready` ran under the old pipeline. A new
  push runs the new one; without a push, the fallback label runs test.yml's matrix once.
- **Limits (independent review).**
  - A fork PR never reaches `ready`, so its matrix never starts by itself; `decide` says so in
    a warning and the job summary, and the owner adds the fallback label after review.
  - A same-head PR Pipeline run whose `ready` fails (a reopen, say) hides that workflow's older
    green matrix; re-running its failed jobs recovers it.
  - A ready PR's run holds the PR's concurrency group through fast-ci, the author round and the
    matrix, so a push made meanwhile waits (slower, never unsafe).
  - The mode is read case-insensitively in both workflows.
- **Rollback.** Unset `MERGE_GATE_MODE`: `decide` answers `none` in the pipeline and test.yml
  runs today's triggers. Or revert this change.

## 26. Merge train: one final validation per PR under `strict` (E10, 2026-12-20)

`strict` makes every merge invalidate every other open PR's validation. Measured over 122
merges from 2026-12-06 to 2026-12-20 (8.6 a day, median 52 minutes apart, 2 or more
finished PRs waiting at 44 % of merges): 302 full matrices before merge, a median of 2 per
PR, 28 041 runner-minutes; 144 refreshes in 44 PRs. The stacked chain #1382–#1385 alone ran
10 or 11 matrices per PR, about 4 100 runner-minutes for four.

| N approved at once | sessions refresh on their own | merge lock only | merge train |
|---|---|---|---|
| 2 | 3 | 3 | 2 |
| 4 | 10 | 10 | 4 |
| 6 | 21 | 21 | 6 |
| 10 | 55 | 55 | 10 |

Final matrices, worst case for the first two columns. A merge lock alone saves nothing: it
orders merges, not refreshes. Dependency-aware ordering adds nothing for independent PRs
under `strict`, and the train's `--chain` covers chains. Wall clock is serial in every
option (about 35 minutes per PR). What stays: the development matrix after `ready` (E9) plus
the final one whenever `main` moved in between. The train is docs/merge-train.md.

