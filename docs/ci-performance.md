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
| **post-merge** | push to `main` | fast-ci over `before..after`, test (3.x) shards, determinism, audit | — |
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

## 4. Owner decisions requested

- **D1. Coverage on 3.12 only** (implemented, revert = one matrix flag). Evidence: §2 point 3.
- **D2. Drafts skip the Test matrix** (implemented). This follows the tiered-CI decision of
  2026-11-11. A draft cannot merge, so `test (3.x)` checks it never received block nothing.
  `ready_for_review` runs the matrix on the head SHA.
- **D3. fast-ci runs the change's unit scope** (implemented). `test (3.12)` stays the required
  whole-suite authority. The codex-tests verdict lane keeps the whole unit suite.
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
| a test falls between shards | `test (3.x)` requires every shard's `passed` marker and a junit holding each collected node id exactly once. Same collection hash on all shards. A missing or extra shard report is red |
| a skipped or failed shard leaves a skipped (= passing) required check | the gate job runs on `!cancelled()` and fails without the evidence. A cancelled run is a cancelled (not passing) check |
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
- The nightly mutation lane is dispatched by launchd on the Mac mini but runs on `ubuntu-latest`
  (`nightly-mutation.yml`). Unchanged.
