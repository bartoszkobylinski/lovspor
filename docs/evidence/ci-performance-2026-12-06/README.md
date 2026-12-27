# Evidence: CI performance and TIA study, 2026-12-06

Derived data behind `docs/ci-performance.md`. The raw junit and coverage files (~0.5 GB) stay
in the Actions artifacts of the runs named below, which keep them for 14 days. Everything
here was produced by the scripts in `scripts.tar.gz` and was not edited by hand.

| file | what | produced by |
|---|---|---|
| `actions-jobs-2026-12-02_06.json.gz` | every completed job, 2026-12-02 04:07Z → 2026-12-06 07:44Z (500 runs, 1 828 jobs): durations, queue, steps | `ci/collect.py` |
| `single-runner-results.txt` | wave 1 and 2 single-runner configurations: wall, CPU, memory, outcomes vs the reference, coverage | `ci/summarize.py` over the downloaded artifacts of runs 47625845364 and 47629223807 |
| `concurrency-simulation.txt` | 4 days of real arrivals replayed through 20 and 40 hosted slots, old vs sharded job shapes | `ci/simulate.py` |
| `transitions-monitor.jsonl`, `transitions-events.log` | experiment PR #1159: what the required checks showed every ~5 s across draft → ready, ready → draft → push → ready, injected shard failure + `rerun --failed`, cancel + rerun, and a base change | `trans/monitor.py` and the logged commands |
| `after-integration-2026-12-07.txt` | real PRs after every PR of the plan merged: Test and PR Pipeline runner-minutes and wall per SHA, the first D6 author round, local M1 push times (§19) | `gh api .../actions/runs/<id>/jobs` per run, jq sum of job durations; push times from `date` around `git push` |
| `d4-shadow-2026-12-07.md` | D4 in shadow: 66 merges, tested-tree identity, the #1150 divergence, image/toolchain/git-context checks, possible gain, fail-closed conditions (§20) | `gh api` over Test runs and job logs, `git rev-parse` of trees; analysis only |
| `docs-only-gate-2026-12-07.md` | docs-only PRs: frequency and cost over 21 days, inventory of docs read as contracts, selection misses, design sketch, risks (§21) | `gh api` over PR runs, repository grep; analysis only |
| `tia-ratio.json.gz` | 150 merged PRs: selection by v1 and v2, whole-suite fallbacks, test-minutes | `tia/ratio.py`, `tia/ratio2.py` |
| `tia-eval_failures.json.gz` | every failed Test / fast-ci / codex-tests job on a PR with logs still held (2026-08-09 → 2026-12-05): PR-level recall of v1 and v2 | `tia/collect_failures.py`, `tia/eval_failures.py` |
| `tia-eval_incremental.json.gz` | the same failures against their most recent green ancestor | `tia/green_runs.py`, `tia/eval_incremental.py` |
| `tia-pr-level-miss-details.txt` | for every PR-level miss: the diff, the failing job's `FAILED` and `E` lines | ad-hoc extraction in the session; cause classification in `docs/ci-performance.md` §8 |
| `tia-codex_commits.json.gz` | 378 `[agent:codex-tests]` commits since 2026-10-15: v3 selection | `tia/codex_commits.py` |
| `tia-always-run-v3.json` | the 65 always-run unit test files of v3 | listed in `docs/ci-performance.md` §8 |

Runs: wave 1 47625845364, wave 2 47629223807, wave 3 47631093655 (red: the experiment's own
workflow used a secret) and 47632606817 (green). Transitions: PR #1159, Test runs 47647376086,
47648461364 (attempt 1 red by design, attempt 2 green) and 47650853785 (attempt 1 cancelled,
attempt 2 green).

The scripts expect the session's scratch layout and the lovspor clone at a fixed path. They are
kept as a record of how each number was produced, not as reusable tooling.
