# Docs-only PRs: what they cost the gate, and whether a cheaper path can be safe

Analysis only, written 2026-12-07 against `main` @ 78360774. Nothing was changed in the repo,
its workflows or its rulesets.

## 1. Method

- **Window**: GitHub Actions runs with `event=pull_request` created 2026-11-16 to 2026-12-07
  (21 days, the last one partial). The API caps a search at 1000 results, so the window was fetched in six date chunks: 1,641 runs,
  every one mapped to a PR (from `pull_requests[]` where set, otherwise by `head_branch`
  against `gh pr list` with the PR whose `createdAt` precedes the run). 0 runs unmapped.
  146 PRs had runs in the window. 143 PRs were *created* in it.
- **Minutes**: `gh api repos/bartoszkobylinski/lovspor/actions/runs/<id>/jobs?filter=all`
  (every attempt), sum of `completed_at - started_at` per job. That gives 7,427 jobs, 3 of them fetched
  again after HTTP 500s. Runner labels kept apart: `ubuntu-latest`, `macos-latest`,
  `self-hosted+macOS+codex-lovspor`. Push-to-main and scheduled runs are excluded, so these are PR
  runner-minutes only.
- **Docs-only classification**: the repo's own rule (`scripts/quality/unit_scope.py:262-265`
  `docs_only()`: every path ends `.md` or starts `docs/`), applied to each PR's file list
  (`gh pr view --json files`). Then every non-merge commit of each candidate was checked
  (`git show --stat`). PRs with one or two non-doc files were listed and inspected by hand. None
  were near misses: each non-doc file was code, a test, `pyproject.toml` or `ops/`.
- **Contract inventory**: grep of `tests/ scripts/ src/ .github/` for repo-root reads of
  `docs/`, `README`, `AGENTS.md`, `CLAUDE.md`, `.md`. Each hit was then read to tell real repo-doc reads from
  synthetic `tmp_path` READMEs, which are the majority.
- **Selector check**: `unit_scope.compute_scope` → `unit_targets.ci_scope` →
  `unit_targets.with_always_run` were called in-process, exactly as fast-ci composes them, for single-path diffs
  (`.venv/bin/python`, no tests run).

## 2. Frequency and cost

**6 docs-only PRs out of 146 PRs with runs (4.1%), in 21 days.** All checks on all six were
green. No docs-only PR had a red check.

| PR | state | files | Test | PR Pipeline (ubuntu + self-hosted) | Publish det. | Security audit | total |
|---|---|---|---|---|---|---|---|
| #1186 | merged | `docs/ci-performance.md`, `docs/evidence/…/README.md`, `docs/evidence/…/after-integration-2026-12-07.txt` | 89.5 (sharded: shards 88.8) | 36.9 + 0.5 = 37.4 (fast-ci 5.4, codex-tests shards 30.8, author 0.5 self-hosted) | 1.0 | 0.5 | **128.4** |
| #1177 | merged | `docs/ci-performance.md`, `docs/evidence/…/lifecycle.json`, `…/lifecycle.py.txt` (+2 merge commits from main) | 86.6 (sharded) | 16.2 + 0.7 = 16.9 (fast-ci 3.3, codex-tests 12.5) | 1.9 | 1.3 | **106.6** |
| #1144 | merged | `docs/crosswalk-producer.md` (**a contract doc**, §3) | 343.8 (2 full runs × 3 interpreters, pre-shard) | 92.5 + 0.8 = 93.3 (fast-ci 68.4 = pre-scoping full suite, codex-tests 23.7) | 2.5 | 0.8 | **440.4** |
| #997 | merged | `.claude/skills/mutant-killing/SKILL.md` | 81.5 | 40.5 + 0.5 = 41.0 (fast-ci 13.7, codex-tests 26.4) | 1.0 | 0.4 | **123.8** |
| #960 | open, draft | `docs/proposals/add-only-gates-implementation.md` | 70.4 | 7.2 (fast-ci) | 1.2 | 0.4 | **79.2** |
| #959 | open, draft | `docs/proposals/sync-production-boundary-s1.md` | 76.2 | 10.8 (fast-ci) | 1.1 | 0.3 | **88.5** |
| **sum** | | | **748.0** | **206.5** | **8.7** | **3.7** | **967.0** |

Shares of all PR runner-minutes in the window:

| workflow | all PRs | docs-only | share |
|---|---|---|---|
| Test | 43,758.8 | 748.0 | 1.71% |
| PR Pipeline (ubuntu 9,641.5 + self-hosted 197.3) | 9,838.8 | 206.5 | 2.10% |
| Publish determinism (ubuntu 247.2 + macos 132.5) | 379.7 | 8.7 | 2.29% |
| Security audit | 155.3 | 3.7 | 2.38% |
| **total** | **54,132.6** | **967.0** | **1.79%** |

Notes:
- The window spans three CI regimes: the full suite in fast-ci, then a scoped fast-ci, then the sharded Test matrix and
  sharded codex-tests (D6, #1165 merged before #1186). **#1186 is the only docs-only PR fully in the
  current regime.** #1177 is current except for unsharded codex-tests.
- #960 and #959 are drafts, yet `Test` ran on them (2026-11-16, 70–76 min). Draft gating of `test.yml` had evidently
  not landed yet. Under today's `test.yml:36-39` a draft skips the shards.
- **The Codex author did nothing on docs-only PRs, but its verdict lane still ran the whole suite.** On
  #1186 `codex-author` lasted 31 s (the Codex step itself took 15 s), produced no patch, and
  `codex-tests-shard` ×4 then ran the whole unit suite again (8.7 + 8.0 + 7.7 + 6.4 = 30.8 min). The
  `codex-tests-shard` `if:` (`pr-pipeline.yml:565`) checks `codex-author.result == 'success'` and
  `skip != 'true'`, **not** `outputs.patch == 'true'`. So any PR whose author round writes no test
  repeats the suite the Test matrix already ran on that SHA. This is not docs-specific. In the window `codex-tests` + shards
  totalled 1,936.5 min over 517 runs. How much of that had no patch was **not measured** (the
  job outputs are not in the jobs API). Worth an issue (see §7).
- Hosted minutes cost no money here: the repo is public, as the comment at `pr-pipeline.yml:550-553` says. The real costs are
  hosted-runner concurrency, time to green, the one self-hosted Codex runner's queue, and the
  agent's quota (15 s of a Codex session per docs-only PR).

## 3. Docs read as data or contracts (inventory)

### 3a. Repo docs read by tests (real reads, not `tmp_path` fixtures)

| test (file:line) | doc(s) read | what it asserts |
|---|---|---|
| `tests/unit/test_docs_canonical_host.py:14-17,25-56` | `README.md`, `docs/mcp.md`, `docs/operations.md`, `docs/roadmap.md` | contains `https://lovspor.no/mcp`. Retired alias absent. **roadmap contains it exactly 3 times** |
| `tests/unit/test_release_workflow.py:22-25,43-45` and tests at :210, :232, :325, :342, :366, :382, :415, :446, :454 | `README.md`, `docs/mcp.md`, `docs/releasing.md`, `docs/roadmap.md`, `docs/decisions.md` (:246), `docs/embeddings.md` (:469), `docs/publication-plan.md` (:473) | README and pyproject agree on AGPL-3.0. No stale MIT claims. The release docs agree on version, workflow, environment and burned versions. The docs agree on PyPI state. Pre-release wordings denied. Every meta-discussion allowance still matches its doc. Post-Stage-1 closure state |
| `tests/unit/test_site_routes.py:119,128,134` | `docs/mcp.md` | exact sentences with walk dates (2026-09-30, 2026-10-30, #729) == the `routes.py` constants `CLAUDE_CODE_HOSTED_WALKED_ON` and `VSCODE_HOSTED_WALKED_ON` (**doc pinned to code values**) |
| `tests/unit/test_crosswalk_identity_docs.py:33-34,48-77` | `docs/crosswalk-producer.md` | parses the table between `<!-- parsed-identities:start/end -->`. The parser versions listed == `BUILDERS`. The field list per version == the fields the builder hashes. The roles == those the builds emit. **PR #1144 was a docs-only PR that edited exactly this file.** |
| `tests/unit/test_deploy_release.py:18,20` and tests at :224–:422 | `deploy/digitalocean/README.md`, `docs/operations.md` | runbook sections and phrases present: commands, Caddy fragment, first-migration runbook, offline last resort, retire-step order, health check, probe credential rotation, ADR pointer |
| `tests/unit/test_deploy_rehearsal.py:29-31` and tests at :270–:333 | `deploy/digitalocean/README.md`, `docs/operations.md`, `docs/mcp.md` | rehearsal and migration authorisation wording. Says what cannot run in CI. Drift check's first action and its exit |
| `tests/unit/test_deploy_sync_units.py:29,184` | `deploy/digitalocean/README.md` | the documented deploy syncs units before restart |
| `tests/unit/test_agentic_ci_workflows.py:28-38` | `AGENTS.md` | the CLI output contract phrases (`COLUMNS=20`, `said(...)`, `option_help`, …) |
| `tests/unit/test_legislative_crosswalk_audit.py:7-8,12,81` | `docs/research/legislative-crosswalk-20-act-audit-2026-10-14.md` + `docs/research/data/legislative-crosswalk-20-case-audit-2026-10-14.csv` | the CSV denominators. **The Markdown table, row by row, == the CSV** |
| `tests/unit/test_lovverk_first_audit_data.py:11,15` | `docs/research/data/lovverk-first-*-2026-10-14.csv` | internal consistency of the audit CSVs |
| `tests/unit/test_legaltime_2026_12_01_baseline.py:7,10-24` | `docs/research/data/legal-time-coverage-2026-12-01-baseline*.json`, `…-2026-11-14-918.json` | **sha256 pinned** to the documented digests. Old vs new comparison |
| `tests/unit/test_crosswalk_contract.py:33,36`; `test_legislative_chain.py:44,47`; `test_legislative_crosswalk_contract_v0.py:13`; `test_legislative_crosswalk_v0_2_proposal.py:12,15` | `docs/research/schemas/*.schema.json`, `docs/research/data/pilot-e4-evidence-2026-11-01.json` | JSON-schema contracts and evidence validated against them |
| `tests/unit/test_study_52_script.py:67-74` | `docs/research/data/study-52-2026-11-02.{json,csv}` | `render_csv(results)` byte-equals the committed CSV |
| `tests/unit/test_ar7c4b_probes.py:29,193`; `tests/unit/test_ar7c4b_installation_evidence.py:6,14` | `docs/evidence/ar7c4b/{rulesets,installation-scope,suspension}-live.json` | the live-evidence content checks |
| `tests/integration/test_pilot_e4_replay.py:24`; `test_crosswalk_build_study_52.py:20`; `test_crosswalk_release_study_52.py:21`; `test_study_52_replay.py:17-18`; `test_legaltime_pilot.py:22,69` (glob `legal-time-replay-2026-11-06-*.json`); `test_legaltime_phase3.py:22` | `docs/research/data/*.json`, `*.csv` | replays reproduce the committed evidence. **Integration: never in fast-ci, only in `test (3.x)`** |
| `tests/unit/test_mutation_equivalents_assumptions.py:70,77`; `test_mutation_unverdicted.py:280` | `mutation-equivalents/**/*.toml` | the register entries. `mutation-equivalents/README.md` is **not** read (`rglob("*.toml")`) |

Not real repo-doc reads (synthetic `tmp_path` READMEs or docstring mentions only):
`test_promotion_readme.py` (writes the corpus README in `tmp_path`, :53, :77, :153), `test_sync_document_io.py`,
`test_forarbeider_*`, `test_owner_changes_apply.py`, `test_identity_*`, `test_agentic_ci_scripts.py:90`,
`test_quality_fast_gate.py:1,157` (docstring and comment), `test_quality_always_run.py:53`, `test_codex_tests_timeout.py:280`,
`test_codex_convergence.py`, `test_nightly_mutation.py` (docstrings citing `docs/agentic-ci.md`).
`test_agentic_ci_scripts.py:1966,2249` asserts that `AGENTS.md` is in pyproject's mutmut `also_copy` (pyproject
`:303-319`), not its content.

### 3b. Docs consumed by workflows or packaging (not tests)

- `.github/codex/pr-tests.md` is `cat`-ed into the Codex prompt (`pr-pipeline.yml:431,442`).
  `.github/codex/mutation-remediation.md` is used the same way (`mutation-remediation.yml:335,347`). **These are executable prompts with an
  `.md` suffix.** `docs_only()` calls them docs, but `unit_targets.ci_scope` makes any
  `.github/` path run the full suite (`scripts/ci/unit_targets.py:59-71`). Verified: `.github/codex/pr-tests.md`
  → `full=… is CI configuration`.
- `AGENTS.md`, `CLAUDE.md`, `.claude/skills/*/SKILL.md` are agent instructions. They change agent behaviour,
  and no test reads them apart from the `AGENTS.md` test above. PR #997 was such a PR.
- `pyproject.toml:5` `readme = "README.md"` makes the README the wheel's long description. The sdist `include` ships `/docs` and
  `/README.md` (`pyproject.toml:152-157`). So a docs-only change changes the release artifact. That only matters at release.
- `src/` **does not read `docs/` or any repo `.md` at runtime.** Every `docs/` hit in `src/` is a
  comment, docstring or template comment (`site/routes.py:374-399`, `site/templates/pages/connect*.html:4-11`).
  `src/lovspor/corpus_readme.py:42` (`README.md`) and `forarbeider/corpus_tree.py:47` are the
  **lovverk corpus's** README, not this repo's. The site's `/docs/` is a Jinja template under `src/`.
- `publish-determinism.yml` builds a synthetic fixture inside `scripts/ci/publish_tree_digest.py`
  (`:90-95`). **No repo doc feeds it.**
- **No link checker exists** in the repo or its workflows (no lychee or markdown-link-check, no test of links).

### 3c. The selectors: `unit_scope.py` and `unit_targets.py`

- `docs_only()` (`scripts/quality/unit_scope.py:262-265`) works on suffix and prefix only. It is used only by
  `unit_targets.with_always_run` (`scripts/ci/unit_targets.py:46-56`): a docs-only diff skips
  `always_run.txt`. The `_named_by` basename match (`unit_scope.py:191-193`) still selects the tests naming
  the file. Over-selection is filed as #1187 and not refiled here.
- **Under-selection, measured.** `_named_by` matches the basename as a literal string, so a test that **builds the
  filename** (f-string, glob, directory read) is never selected. Single-path scopes as fast-ci computes them:

  | changed path | tests fast-ci selects | the test that actually reads it |
  |---|---|---|
  | `docs/research/legislative-crosswalk-20-act-audit-2026-10-14.md` | **0** | `test_legislative_crosswalk_audit.py:81` (f-string `_STEM`) |
  | `docs/research/data/legislative-crosswalk-20-case-audit-2026-10-14.csv` | **0** | same, :12 |
  | `docs/research/data/lovverk-first-100-audit-outcomes-2026-10-14.csv` | **0** | `test_lovverk_first_audit_data.py:15` (f-string) |
  | `docs/evidence/ar7c4b/installation-scope-live.json`, `suspension-live.json` | **0** | `test_ar7c4b_installation_evidence.py:14` (f-string) |
  | `docs/research/data/legal-time-replay-2026-11-06-arveloven.json` | **0** | integration `test_legaltime_pilot.py:22` (glob); integration never runs in fast-ci |
  | `docs/crosswalk-producer.md` | 3 (incl. `test_crosswalk_identity_docs.py`) | correct |
  | `docs/mcp.md` | 16 (incl. `test_site_routes`, `test_release_workflow`, `test_docs_canonical_host`) | correct, over-selected |
  | `.claude/skills/mutation-testing/SKILL.md` | 0 | nothing reads it: correct |

  Today `test (3.x)` runs the whole suite and covers these misses. **A docs-only path that relies on name
  selection would break those contracts silently.**

## 4. What a docs-only diff can and cannot break

**Can break:**
1. The contract tests in §3a, for the doc they read. About 16 unit files read `*.md` in this repo. More unit files
   and 6 integration files read non-Markdown data under `docs/`.
2. Secret leakage: docs are prose, and prose is where a URL or token gets pasted. In CI it is covered by
   `security-audit.yml` (reusable workflow: `gitleaks dir .` blocking, history report-only) and the
   GitGuardian app check. Locally it is covered by `verify-fast.sh:23` (gitleaks on staged files). Neither is a required check. Both
   already run on every PR and cost about 0.4 min. A docs-only path must keep them (and could make one required).
   No secret value is reproduced in this report.
3. Conflict markers: fast-ci runs `scripts/quality/check_conflict_markers.sh` (`pr-pipeline.yml:56-60`).
   `docs/architecture.md` once carried a merge block for a week (#196).
4. Links: nothing checks them today, so a docs-only path loses nothing here (and could gain a check).
5. Agent behaviour (`AGENTS.md`, `CLAUDE.md`, `.claude/skills/**`, `.github/codex/*.md`): no test catches that
   either way.

**Cannot break** (when the diff really is `*.md` outside `tests/`, `.github/`, `src/`, `benchmarks/`, `evals/`):
- any unit or integration test that reads no doc. That is everything outside §3a. Coverage of `src/` is unchanged.
- 3.13- or 3.14-specific behaviour: Markdown is not executed. The doc-contract tests read text with `read_text`,
  which behaves the same on every interpreter.
- `publish-determinism` (synthetic fixture), mypy and ruff (no Python changed).

## 5. Design sketch: a fail-closed docs-only path (not implemented)

Constraints: the ruleset `main-branch-protection` (read 2026-12-07) requires `test (3.12)`, `test (3.13)`,
`test (3.14)`, `fast-ci` and `mutation` (app 15368). A skipped matrix job is not expanded: it reports
`test (${{ matrix.python-version }})`, so the three required contexts never appear and the PR stays BLOCKED.
**So the `test` aggregator must run on every PR. The only thing that changes is what it checks.**

1. **One classifier, in one place.** Extend `scripts/ci/pr_diff_scope.py`, which is already rename-aware (counts
   `previous_filename`), fail-closed on a file-count mismatch, and runs in `diff-scope`. Add a
   `docs_only=true|false` output. True only when **every** name of every file:
   - ends in `.md`, **and** is not under `.github/`, `.claude/`, `tests/`, `src/`, `benchmarks/`, `evals/`,
     `deploy/`, `ops/`, `mutation-equivalents/`, and is not `AGENTS.md` or `CLAUDE.md` (agent instructions: allowed only
     if the owner rules so);
   - is **not** `docs/**` with any other suffix: `docs/` holds 29 json, 6 csv, 5 gz, 1 jsonl, 1 log and 5 txt
     files, and tests read many of them (§3a);
   - has git mode `100644` at head (no symlink, no executable). Check with `git ls-tree` on the head SHA,
     because the files API does not give modes.
   Every doubt means `false`: unlisted files, an API error, a missing helper (the existing `[ -x ]` pattern),
   a base change (`edited` with `changes.base`). Computed on the three-dot diff from the merge base, per head SHA.
   That makes merge commits from main harmless (PR #1177 had two).
   Do not reuse `unit_scope.docs_only()` as it stands: it says `true` for `.github/codex/pr-tests.md`,
   `tests/fixtures/**/*.md` and `docs/**/*.json`. Either tighten it to the same rule, or keep it as the local
   selector and make the CI classifier the authority. Two rules that disagree is the failure to avoid.
2. **`test.yml`**: add a `scope` job (same helper, read-only token). `test-shard` gets
   `needs: scope` and `if: … && needs.scope.outputs.docs_only != 'true'`. The `test` matrix job
   keeps `if: !cancelled() && …` (it always runs, so the names expand) and branches:
   - shards ran → today's `suite_shards.py gate` + coverage, unchanged;
   - docs-only → the job **re-derives the classification itself** from its own checkout
     (`git diff --no-renames --name-only <merge-base>...HEAD` plus a mode check). It does not trust the output alone, and on any
     disagreement it fails. It then runs the **docs-contract set** on its own interpreter and writes a job summary that says
     "docs-only diff: whole suite not run; docs-contract set ran on 3.x; coverage not measured
     (no src change)". The check is then green because that set passed on that interpreter. It is not a
     relabelled skip. Whether `test (3.13)` may honestly mean that is **the owner's call**. If not, run
     the contract set on 3.12 only and let 3.13 and 3.14 pass on the re-derived classification, with a summary saying so.
   - If `scope` failed or said nothing → `needs.scope.outputs.docs_only != 'true'` → the shards run (fail-closed).
3. **The docs-contract set** = the tests `_named_by` selects for the changed paths **plus** a committed list
   (`scripts/quality/docs_contract.txt`, the §3a unit files that read `*.md`). A guard test must
   fail when a test under `tests/` reads a repo `.md` path (a `parents[N] / "docs"` or root `*.md` pattern) and is
   not listed: the `test_quality_always_run.py` pattern. That closes the f-string misses of §3c for `.md`. The non-`.md`
   `docs/` data never takes this path.
4. **`pr-pipeline.yml`**: `codex-author` adds `needs.diff-scope.outputs.docs_only != 'true'` (as
   `tests_only` did for #986). Then `codex-tests-shard` and `codex-tests` are skipped and `ready` already accepts a
   skipped author. `fast-ci` is unchanged and stays required: lint and mypy, conflict markers, and the scoped tests, which
   for docs-only already drop `always_run`.
   **A flip guard is needed.** The author runs only on `ready_for_review` or `opened`. A PR that is docs-only at ready and
   gets code pushed later would never get an author round, and nothing would notice. `ready` (or a
   `synchronize`-time `diff-scope`) must refuse when the author was skipped as docs-only and the head is
   no longer docs-only. The same latent gap exists for `tests_only` today.
5. **Kept as is**: `security-audit.yml` (gitleaks), GitGuardian, `publish-determinism`, `mutation` (a trivial
   pass), and the post-merge `test.yml` on `push: main`, which runs the whole suite on every interpreter and remains the
   net for any misclassification. Adding a relative-link check to the docs-only path is optional and would add a new
   tool.

## 6. Risks: ways "docs-only" could be wrong

| risk | present in this repo? | evidence | mitigation in §5 |
|---|---|---|---|
| `.md` read as data or contract by tests | **yes** | §3a. PR #1144 edited the parsed table in `docs/crosswalk-producer.md` | docs-contract set + guard test |
| doc pinned to code constants (a doc edit breaks a test against `src`) | **yes** | `test_site_routes.py:119-136` vs `routes.py:374-375`. `test_docs_canonical_host.py:44` exact count | same |
| non-`.md` data under `docs/` | **yes**: 29 json, 6 csv, 5 gz, jsonl, log, 5 txt | sha256-pinned `legal-time-coverage-2026-12-01-baseline*.json`. Schemas. Integration replays | `docs/**` non-`.md` never classified docs-only |
| name-based selection misses (f-string or glob) | **yes**, measured | §3c, 0 tests selected for 5 paths | committed list, never name match alone |
| `.md` as executable prompt | **yes** | `.github/codex/*.md` cat-ed into Codex | `.github/` excluded (already full-suite in fast-ci) |
| `.md` as agent instructions | **yes** | `AGENTS.md` (tested), `CLAUDE.md`, `.claude/skills/**` (#997) | owner ruling. No test can judge it |
| `.md` test fixtures | **yes** | `tests/fixtures/forarbeider/corpus/*.md`, `tests/fixtures/stortinget/README.md`, `tests/unit/fixtures/caddy_adapt/README.md` | `tests/` excluded |
| `.md` results and data in `benchmarks/`, `evals/` | present (≈40 files) | `git ls-files '*.md'` | excluded |
| rename `src/x.py` → `docs/x.md` | possible | files API gives `previous_filename`. `unit_scope.changed_paths` uses `--no-renames` (`:296`) | both names checked (pr_diff_scope already does) |
| executable or symlink under `docs/` | none today | `git ls-files docs` + `-x` test: 0. `docs/evidence/…/lifecycle.py.txt` is a script stored as text | mode check, `100644` only |
| `src/` reads `docs/` at runtime | **none** | §3b grep | none needed. Re-check via the guard |
| template under `docs/` | none | site templates live in `src/lovspor/site/templates/` | n/a |
| packaging (README is the wheel readme, sdist ships `/docs`) | yes, at release only | `pyproject.toml:5,152-157` | release workflow and contract tests (`test_release_workflow`) stay in the contract set |
| docs-only at ready, code pushed later | latent | author never runs on `synchronize` (`pr-pipeline.yml:268-270`) | flip guard in `ready` |
| secrets in prose | generic | `security-audit` + GitGuardian not required checks | keep. Optionally make one required |
| base retarget changes the diff | possible | `test.yml:23-28` already reruns on `changes.base` | recompute per event |

## 7. Estimated saving

Per docs-only PR in the current regime (#1186, #1177 measured):
- Test shards: 88.8 min (#1186), ≈86 min (#1177);
- codex verdict lane: 30.8 min of shards (#1186) or 12.5 min unsharded (#1177), plus about 0.5 min of the
  self-hosted author and one Codex session;
- minus the docs-contract set on 1–3 interpreters: **not measured** (unknown; it is about 16 unit files, of
  which `test_agentic_ci_workflows.py` (154 KB) and `test_release_workflow.py` are the large ones).

**≈ 100–120 runner-min saved per docs-only PR, minus the contract set's unknown cost.** At 6 docs-only PRs
per 21 days (≈ 8.6 per 30 days): **≈ 850–1,030 runner-min/month**. That is about 1.1–1.3% of PR runner-minutes
(window total 54,132.6 min in 21 d ≈ 77,300 per 30 d), almost all of it hosted (free for a public repo). The
tangible gains are one Codex queue slot per docs PR and time to green.

**Larger, separate lever (not docs-specific):** `codex-tests-shard` runs the whole suite even when the
author produced no patch (`pr-pipeline.yml:565`. On #1186: a 15 s author, then 30.8 min of shards). Gating
the shards (and codex-tests' own suite run) on `codex-author.outputs.patch == 'true'` would save that time on
**every** PR whose round writes nothing, not only on docs PRs. Its window-wide size is **unknown** (the job outputs are
not in the jobs API). Upper bound: codex-tests + shards = 1,936.5 min in the window.

Findings to file per the repo's "Finding = issue" rule. Not filed: this was an analysis-only task.
1. `codex-tests-shard` re-runs the suite when the author produced no patch (evidence: PR #1186, PR Pipeline
   run on head 8bf6e545, `codex-author` 14:57:36–14:58:07, shards 14:58–15:06).
2. Name-based selection misses tests that build doc and data filenames (f-string or glob): 5 paths select 0 tests
   (§3c). It is harmless while `test (3.x)` runs the whole suite on every ready PR. It becomes a defect the moment any
   reduced path relies on it. It is distinct from #1187 (over-selection).
