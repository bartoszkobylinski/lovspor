# Project Decisions Log — lovspor + lovverk

Single source of truth for why this project looks the way it does. Every non-obvious choice is captured here with rationale, so that a future Claude session (or human contributor) can pick up cold without context loss.

Update this file whenever a new decision lands.

Last updated: 2026-08-05

---

## 1. Project identity

- **`lovspor`** — the **engine**. Python package. This repo.
- **`lovverk`** — the **corpus**. Markdown-only data repo. Separate repo.
- Both public on GitHub under `bartoszkobylinski/`.

Two repos because two audiences: engine repo is for contributors and portfolio, corpus repo is for consumers (AI/RAG, researchers) who want clean data without code noise.

> **Current state (2026-08-02).** "Both public" is the original, undated
> founding statement and no longer describes reality: the July 2026
> commercial pivot took `lovspor` private (see the Sprint 12 note and the
> `uvx` supersession in §Operational gotchas), and visibility was measured
> asymmetric on 2026-07-30 — `lovspor` **PRIVATE**, `lovverk` **PUBLIC**
> (ADR-0004 evidence, fact 10). The closed commercial-product direction was
> itself **superseded on 2026-07-30** by the accepted ADR-0004 ruling: the
> project is **open infrastructure** — engine public under MIT, corpus
> public under the existing NLOD 2.0 + CC0 boundary, the core independently
> runnable; a hosted endpoint may use auth/quotas, and optional paid
> hosting/support/integration may exist without crippling the open version.
> Re-publishing the engine is tracked in `docs/publication-plan.md`; until
> that lands, the two-audience rationale above holds but the "both public"
> claim is direction, not state.
>
> **Superseded in part (2026-08-12):** the engine is no longer MIT — see §18. The rest of
> this note stands.

## 2. Purpose

Build a versioned Markdown corpus of current Norwegian law, auto-updated from Lovdata's public-data API, with every change landing as an individual Git commit. Primary use case: AI/RAG ingestion with auditable provenance.

**Out of scope (deliberately):**
- Point-in-time reconstruction from *before* the corpus's git history began (the Sprint 10 time-machine tools — `get_law_at`, `diff_law_versions` — cover dates within the tracked window; pre-corpus reconstruction stays out of scope, see `historiske-lover` in the roadmap)
- Local/regional regulations (only `sentrale forskrifter`)
- Full parliamentary enrichment from Stortinget
- Interpretation or legal advice

> **Scope clarification adopted 2026-10-14 (ADR-0017):** The above is the
> original corpus-only boundary, not a prohibition on every independently
> sourced legislative reference. [ADR-0017](https://github.com/bartoszkobylinski/lovspor-notebook/blob/main/docs/adr/ADR-0017-source-backed-legislative-crosswalk.md)
> accepts **a narrow, source-backed, derived legislative crosswalk**
> `LOV ↔ (Storting session, Lovvedtak) ↔ sak_id`, produced by Lovspor and
> consumed by Politik. Official Lovdata, Stortinget and regjeringen.no
> documents remain authoritative for their respective facts; Lovspor does
> not become a parliamentary speech/vote corpus. General parliamentary
> enrichment remains out of scope for the core `lovverk` legal corpus.
> Placement, licensing, schema and migration are subject to separate
> evidence and implementation gates ([Lovspor #610](https://github.com/bartoszkobylinski/lovspor/issues/610)).
> This note preserves the original decision and records its limited later
> exception; it does not rewrite the historical policy.

> **Roadmap reconciliation, ADR-0017 gate 5 (proposed 2026-11-02; approved by
> the owner on 2026-11-06 as ruling D10, recorded in
> [lovspor-notebook #162](https://github.com/bartoszkobylinski/lovspor-notebook/pull/162) and in
> lovspor-notebook ADR-0019, Accepted 2026-11-06, which refines ADR-0017):**
> `docs/roadmap.md` D-DIRECT-4 ("which parties voted how on a given act") is not a
> Lovspor deliverable: ADR-0017 assigns divisions, votes and speeches to Politik,
> and Lovspor publishes only the source-backed crosswalk
> `LOV ↔ (session, decision kind, number) ↔ sak_id`. D-DIRECT-3 (forarbeider) is
> governed by ADR-0018 as a separate opt-in dataset; any forarbeid → act link follows
> ADR-0017's evidence rules. "Full parliamentary enrichment" above remains out of
> scope. This note records the reconciliation; it does not rewrite the original entry.

## 3. Data sources

Single ingestion channel: **Lovdata public-data API** (`https://api.lovdata.no/v1/publicData/`), announced 2025-11-03 under NLOD 2.0.

| Endpoint | Purpose |
|---|---|
| `GET /v1/publicData/list` | Catalogue of available archives (JSON) |
| `GET /v1/publicData/get/{filename}` | Download archive (tar.bz2) |

Tracked archives:
- `gjeldende-lover.tar.bz2` — current Norwegian laws (~5.8 MB)
- `gjeldende-sentrale-forskrifter.tar.bz2` — current central regulations (~21 MB)

Optional later:
- `lovtidend-avd1-{year}.tar.bz2` — change announcements (if we want a per-act changelog)

**Stortinget open data** (`data.stortinget.no`) — **NOT used as a primary source**. It publishes parliamentary metadata (saker, voteringer, publikasjoner), not consolidated law text. Possible enrichment in a later phase. Rate limit: 100 req/min.

> **Crosswalk evidence sources (proposed 2026-11-02; approved by the owner on
> 2026-11-06 as ruling D10, recorded in [lovspor-notebook #162](https://github.com/bartoszkobylinski/lovspor-notebook/pull/162)
> and lovspor-notebook ADR-0019):** For the ADR-0017 crosswalk only,
> `lovtidend-avd1-{2001-2025,2026}.tar.bz2` from the same publicData API is read as
> **evidence** for the law → decision edge. It is not ingested into `lovverk` and raw
> XML stays out of every repository. Stortinget `eksport/sak` (and
> `eksport/publikasjoner`/`eksport/saker` for discovery) is read as evidence for the
> decision → case edge, under Stortinget's NLOD terms, naming Stortinget as source,
> at ≤100 calls per minute. Neither is a primary source of law text. Rights status
> per archive is recorded in each release (see
> `docs/proposals/legislative-crosswalk-decisions-proposal-2026-11-02.md`, items a
> and k). The "Optional later" and "NOT used as a primary source" lines above stand
> as written. Licence basis for `lovtidend-avd1-2026.tar.bz2`: the owner rejected
> ruling R2 for now (2026-11-06). A licence statement made for the endpoint is not
> yet accepted as confirmation for that specific archive, so crosswalk records
> resting on it stay `research_only` until further evidence is obtained. R3
> (attribution wording) and R4 (regjeringen.no) remained blocked on that date.
> Successor (2026-11-07, lovspor-notebook ADR-0021, on the owner's direction; the
> ADR holds its own status): the R2 ruling stands, and `stated_for_endpoint` stays
> unaccepted. The archive gets a separate dataset-level basis,
> `stated_for_dataset`, as the current-year part of the NLOD 2.0 dataset "Norsk
> Lovtidend, Avdeling I" (data.norge.no, stated by Lovdata on
> `api.lovdata.no/om-api-tjenesten/`). R3 is resolved for that dataset's data in
> the crosswalk manifest, by NLOD 2.0 §5 attribution with Lovdata brukervilkår 2.3
> ("oppgir Lovdata som kilde"). R4 stays blocked; publication is not granted. The
> schema stays `1.0.0-rc` (a widening of an unpublished pre-release; ADR-0021,
> "Contract version").

## 4. Legal posture — Option A (conservative)

Decided 2026-04-22.

**Raw XML from Lovdata is never committed to any repo** (not `lovspor`, not `lovverk`). Only the rendered Markdown derivative and a manifest of XML hashes are published.

Rationale: NLOD 2.0 literally permits redistribution, but Stiftelsen Lovdata has historically asserted rights over their editorial consolidation/markup. The prior-art project `cloveras/lovdata2` took this same conservative stance in its `LEGAL.md`. By publishing only our derivative (Markdown), we:
- sidestep any argument about editorial markup
- still allow anyone to verify by re-running the engine against the same tarball
- remain in the spirit of NLOD 2.0 while minimizing legal surface

Implementation:
- `data/cache/` in `lovspor` is gitignored (holds downloaded tarballs + extracted XML)
- every rendered Markdown carries NLOD 2.0 attribution in YAML front matter
- `lovverk/LICENSE` and README state attribution + CC0 on structure
- `docs/legal-and-sources.md` documents the stance

**Forbidden:**
- Scraping `lovdata.no` HTML (Lovdata's regular brukervilkår forbid this for AI; NLOD does not cover it)
- Redistributing Lovdata's raw XML from this project

## 5. Architecture

### High-level flow

```
Lovdata public API
        ↓
download tar.bz2  →  data/cache/  (gitignored)
        ↓
extract + normalize XML
        ↓
SHA256 per document (on normalized XML)
        ↓
diff against manifest.json
        ↓
render changed docs → Markdown
        ↓
write to lovverk repo (sibling clone)
        ↓
git commit (per-document by default since Sprint 4; see §12a for all three modes)
```

### Key invariants

- **Hash on normalized XML, never on rendered Markdown or HTML.** Rendering is deterministic, but changes in the renderer would otherwise trigger false-positive commits.
- **Renderer must be byte-identical deterministic.** Tested. Same XML in → same MD out, every time.
- **Sync is idempotent.** Running twice on same upstream state = 0 file changes = 0 commits.
- **Commit granularity:** as of Sprint 4 PR #17, the default is `per-document` — one commit per add / update / rename / remove with conventional-commit messages, plus a final `sync: update manifest, index, and history` commit (the "and history" suffix added in Sprint 5 PR-B; `single` and Sprint 4 migration modes split history into a follow-up commit because of the chicken-and-egg with `git log --follow`). See §12a for commit modes and §12d for the history flow. `git log lovverk/<dataset>/<slug>.md` now shows the amendment history per act, and `lovverk/<dataset>/history/<slug>.json` provides the structured per-act event list (§12d).

### Update cadence

Lovdata updates tarballs nightly around **01:30 UTC**. Polling more often is wasted work. Target: GitHub Actions cron daily at ~06:00 CET (≈04:00 UTC), 2–3 hours after Lovdata's drop.

## 6. Two-repo layout

```
github.com/bartoszkobylinski/lovspor/   ← engine (Python)
  src/lovspor/
  tests/
  docs/
  CLAUDE.md, AGENTS.md, pyproject.toml, ...

github.com/bartoszkobylinski/lovverk/   ← corpus (data)
  lover/
    <slug>.md      ← Sprint 4: human-readable slug, e.g. skatteloven.md
    INDEX.md       ← Sprint 4: alphabetical discovery list
  forskrifter/
    <slug>.md
    INDEX.md
  manifest.json
  README.md, LICENSE
```

The engine pushes to the corpus via the `LOVVERK_DEPLOY_KEY` deploy key (configured Sprint 3 PR #16; runbook in `docs/operations.md` §Deploy key setup).

Local layout:
- `~/Programming/Python/lovspor/` — engine repo + `.venv/` in project
- `~/Programming/Python/lovverk/` — corpus repo (no venv, pure data)

## 7. Toolchain

| Area | Choice | Why |
|---|---|---|
| Runtime | Python 3.12 | Stable, PEP 695 available, `typing.Self` available |
| Env/deps | `uv` | Fast, lockfile, dev groups. `.venv/` in project |
| Lint + format | `ruff` | Single tool replaces black + flake8 + isort |
| Security lint | ruff `S` rules + `bandit` | Overlap is fine; bandit runs via `uvx` |
| Types | `mypy` strict mode | Wired into CI + the fast gate (pre-commit stage); see §9d |
| Tests | `pytest` + `pytest-httpx` + `pytest-cov` | Transport mocked only; logic never mocked |
| Mutation | `mutmut == 3.10.0` | Function-scoped per-PR runs; see §9 and §9c |
| Hooks | `pre-commit` | Transport only (§9d): pre-commit stage runs `scripts/quality/verify-fast.sh` (gitleaks, conflict markers, ruff, format, mypy, equivalents register, ratchets, boundaries, release contracts); pre-push stage runs `scripts/quality/verify-deep.sh` (fast gate + fail-closed security scan + the push's unit tests, #864) |
| Build | `hatchling` | Default modern backend |
| HTTP | `httpx` (sync) | Simple and enough for sequential downloads |
| XML | `lxml` with `resolve_entities=False, huge_tree=False` (when added) | XXE / billion-laughs mitigation |
| Models | `pydantic` 2.x | Frozen, `extra='forbid'`, alias support |
| CLI | `typer` | Multi-command app |
| Env vars | `python-dotenv` | Loads `.env` |
| Secrets scan | `gitleaks` (brew install) | Pre-commit + skill |

## 8. Security posture

Global Claude skill at `~/.claude/skills/security-check/SKILL.md`, invokable as `/security-check`. Runs 6 checks:

1. `bandit -r src/` (static analysis)
2. `pip-audit` against resolved deps (vulnerability scan)
3. `gitleaks detect` (secret scan)
4. `tarfile.extractall` / `extract` must use `filter='data'` (CVE-2007-4559)
5. `lxml` parsers must set `resolve_entities=False`, `huge_tree=False`
6. No `subprocess.*(..., shell=True)`

Baseline on scaffold (2026-04-22): all six clean.

Since 2026-09-16 check 1 also has an executable counterpart in this repository, `scripts/quality/check_security_scan.py`, which cannot report clean when the scan silently narrowed and which runs in the deep gate and in CI. See §9f.

Check 3 runs in two shapes, on purpose (issue #329). The fast gate (§9d) scans the **staged index** (`gitleaks git --pre-commit --staged`): it is what a commit can introduce, and it is cheap enough to run on every commit. The skill's whole-tree scan (`gitleaks detect --no-git --source .`) stays where it is — in the manual `/security-check` before a commit — and is not a hook: it covers what earlier commits already carry, which no staged scan can see, and it is the one that was red for months on a test literal (`probe_credential_rejected`, a probe refusal reason the `generic-api-key` rule reads as a credential). That finding is allowed inline on its one line (`# gitleaks:allow`), never by file or by rule, and `tests/unit/test_quality_gitleaks.py` runs the real scanner on that file so the allow cannot drift off the line it was written for.

## 9. mutmut 3.7 and PEP 695

Migrated from mutmut 2.5.1 to 3.7.0 on 2026-08-17 (issue #91). The migration was
verified with a real PR-scoped mutation run: 14 mutants processed and killed at
30.14 mutations/second. The former 2.x blockers (#480, #485, #486, #490) no longer
justify holding the project on the legacy runner.

PEP 695 generic syntax is enabled again. Ruff rule `UP047` is no longer disabled, and
`retry_with_backoff` uses the Python 3.12 type-parameter syntax.

Bumped to 3.8.0 on 2026-09-22 (dependabot #355). 3.8 moved the config singleton
out of `mutmut.__main__.Config.get()` / `.reset()` into
`mutmut.configuration.config()` / `reset_config()`, and loads it at import time
(`mutmut/utils/safe_setproctitle.py`); `tests/unit/test_agentic_ci_scripts.py`
follows. The names `scripts/ci/mutation_survivors.py` imports from
`mutmut.__main__` are still re-exported there.

Bumped to 3.10.0 on 2026-12-14 (replacing dependabot #758). Every internal this
repo imports (`mutmut.__main__`, `mutmut.configuration`, `mutmut.stats`,
`mutmut.utils.file_utils`, `mutmut.mutation.*`) still resolves, and the
mutmut-dependent unit tests pass unchanged. 3.9/3.10 stop generating some
equivalent mutants (case changes inside `\x`/`\u`/`\N{}` escapes, a number
mutant of an infinite float literal), so the first nightly run after the bump may
drop register entries without a test change: that is the new mutator set, not a
kill.

## 9a. Mutation testing baseline expectations

Decided 2026-04-23 after Sprint 3 PR #11; baseline numbers updated 2026-04-26 after PR #16. Codex runs mutmut on every PR review (see CLAUDE.md, §Testing strategy). Current state at Sprint 3 close: **~70% kill rate** with **~200 surviving mutants** (specifically 465/663 killed, 198 survived as of PR #16 review). The number grew through Sprint 3 as the codebase grew (orchestrator, settings, document_io, git_commit added ~140 mutants of which a meaningful fraction is equivalent per the categorization below). This remains the expected baseline, **not a quality emergency**.

**Why so many survivors?** Categorization based on Codex reports across PR #5 → #11:

| Category | Approx share | Why it survives | Action |
|---|---|---|---|
| String content (`"GET {url}"` → `"XXGET {url}XX"` etc.) | ~50% | Tests check structural behavior (exception type, response shape), not exact text. Mutations are semantically equivalent. | Accept. Killing requires brittle exact-text assertions. |
| Default arg values (`timeout=120.0` → `121.0`) | ~15% | Tests pass explicit values; defaults often unexercised. | Accept unless the default is load-bearing. |
| CLI metadata (Typer `help="..."`) | ~10% | Pure documentation strings. | Accept — these are not behavior. |
| TypeVar names (`TypeVar("T")` → `TypeVar("XXT")`) | ~2% | Name is a label only. | Accept — equivalent. |
| **lxml `no_network` flag** | ~1% | lxml does not expose this flag; `resolve_entities=False` already short-circuits any code path that would attempt network access, making it dead-code from a testability standpoint. | Accept — register, document, move on. |
| **lxml `huge_tree` flag** | ~1% | **Killable.** `huge_tree=False` enforces a 256-level nesting cap that `huge_tree=True` removes. Test `test_canonicalize_rejects_excessively_deep_xml` (PR #13) parses a 300-level payload and asserts ParseError, killing the mutation. Don't lump this with `no_network`. | **Fix** — added in PR #13 after Codex reviewer caught the misclassification. |
| **Real critical-path gaps** | ~5–10% | Genuine missing test coverage that lets a real bug pass. | **Fix promptly** — Codex flags these per PR. |

**Policy:**

- Codex flags critical-path survivors per PR; we fix those on the same branch.
- Equivalent survivors are **registered, not chased**. We do not configure mutmut to filter them out — we want the raw signal so a future regression that adds new equivalent mutants is visible.
- Since issue #122 "registered" is literal: `mutation-equivalents/` holds one entry per proven equivalent (one TOML file each since #516, so parallel PRs no longer conflict on it), keyed by file plus the mutation's `-`/`+` lines — never by mutant id, which renumbers whenever the file changes upstream of the mutant — each with a written justification. A registered survivor stops failing the gate and nothing else: still counted, still scored against, still listed, now carrying the justification that excused it. The register exists because the gate had become unpassable for `ensure_ascii=False` and `rstrip(".")` code, and a required check that cannot go green teaches people to ignore it; it also burned `needs-human:mutation`, which could no longer distinguish "a human must judge these survivors" from "this is arithmetically impossible". Reviewing a diff to that file is reviewing a test deletion.
- A justification has a scope: four of the five entries argue from Python's own semantics and cannot rot, but the `fetch.py` `"GET"`/`"get"` entry argues from httpx normalising the method, and `pyproject.toml` pins httpx by a floor. Nothing re-reads a justification, so since issue #132 an entry arguing from a dependency names the test that pins that behaviour in `assumption_test`, and `tests/unit/test_mutation_equivalents_assumptions.py` both holds those tests and fails if such an entry does not name one. This does not version-check anything: it converts a silent expiry into a red test on the bump that causes it.
- Survivor count and kill rate are tracked in PR descriptions (Codex always reports them).

**Revisit triggers** (when this decision should be reopened):

1. Survivor count exceeds **250** (originally 150; bumped 2026-04-26 once we observed end-of-Sprint-3 baseline of ~200).
2. Kill rate drops below **65%** (originally 70%; bumped 2026-04-26 to leave headroom over current ~70% baseline).
3. A real bug ships that mutation testing should have caught (signals our equivalence-class judgment is wrong).
4. mutmut 3 ships a stable filter API that lets us suppress equivalents cleanly without configuration drift.

## 9b. Property-based testing with Hypothesis

Added 2026-04-27 after the first scheduled migration sync crashed in production with `OSError: File name too long`. Root cause was a 290-character forskrift title slugifying past POSIX NAME_MAX (see §12b). Codex's PR #17 review missed it; mutation testing missed it; both because every unit + integration test used synthetic titles ≤ 50 characters.

**Lesson:** synthetic test data does not exercise the long-tail distribution of real Lovdata content. Hand-coded edge cases (`""`, `"x" * 1000`) catch some of this but not all — they presuppose the writer thought of the failure mode. Property testing flips it: declare an invariant, let Hypothesis search for counterexamples.

**Where:** `tests/property/test_slug_properties.py`. Five invariants on `derive_slug` and `resolve_collisions`:

- slug ≤ 200 UTF-8 bytes (the production guard)
- slug is non-empty (filename usability)
- slug is a pure function of inputs (change-detection contract)
- `resolve_collisions` is a bijection (no document silently dropped)
- `resolve_collisions` is input-order independent (determinism)

**Strategies:** Latin + Latin-1 Supplement + Latin Extended-A (`0x20`–`0x017F`), titles up to 500 characters, dictionaries up to 20 entries. Lovdata never emits scripts outside that range for legal text, so this gives realistic coverage without generating CJK or emoji that the slugify rules would just collapse to hyphens.

**Where to add property tests next** (when motivation strikes, not as urgent work):
- `extraction/tarball.py` — member-name validation invariants (no path traversal escapes for any input).
- `parsing/xml_normalizer.py` — canonicalization round-trip (parse + canonicalize + parse should be a fixed point).
- `storage/manifest.py` — JSON round-trip determinism for arbitrary valid manifests.

**Cost:** `hypothesis` added to dev dependencies (`pyproject.toml`). Default 100 examples per test × 5 tests ≈ < 1 s in local CI. Negligible.

## 9c. Per-PR mutation runs are scoped to changed functions

Decided 2026-08-05, closing issue #4. Codex review of PR #3 showed full-repo `mutmut run` is not operationally usable as a per-PR gate: 9 of 4338 mutants processed in over a minute on a fresh clone, no terminating run ever observed (reconfirmed across PR #3/#5/#7/#8 reviews). Release/packaging PRs additionally have zero mutation surface, so a full run there yields nothing by construction.

**Mechanism:** `scripts/mutmut-pr.sh`. It diffs `base_ref...HEAD` (default `origin/main`, `--diff-filter=ACMR`) for `src/lovspor/**/*.py`. `scripts/ci/mutation_scope.py` maps changed post-image lines to enclosing functions and emits mutmut 3 name patterns, then:

- changed functions exist → rebuilds mutmut's shadow tree and runs only those function patterns, with mutmut 3's warm baseline and parallel workers;
- changed source no mutant can reach (module-level and class-body statements, decorated functions, decorated class headers) → not run, but named in an `unmeasured changed lines: ...` notice that the gate artifact carries as `unmeasured_changed_lines` (#289, #292, #419, #420), so it is reported rather than silently exempted; only a file that does not parse falls back to its whole-module pattern;
- one wall-clock budget bounds the whole run: `MUTMUT_PR_SETUP_BUDGET_SECONDS` (default 2400 s) for mutmut's setup over the whole unit suite, plus `MUTMUT_PR_FILE_BUDGET_SECONDS` (default 1200 s) × the number of changed files (issues #102, #622: setup alone took ~1650 s on 2026-10-16 and left a one-file PR no mutant). Test selection is `tests/unit/` (`pytest_add_cli_args_test_selection`), narrowed per function by mutmut's stats pass;
- no changed files → prints `mutation not applicable: no src/lovspor logic changed relative to <base>` and exits 0. Codex reports that line verbatim — an explicit recorded exemption, not a skipped step and never a fabricated score.

**Legacy carve-out (issue #228, owner decisions 2026-09-29 and 2026-09-30).** Function scope made the cost of touching a large function proportional to its size, not to the change: PR #227 changed three lines of `run_sync` and 179 of its final 188 survivors were mutants of untouched code. So a changed function that has a `rule = "function-lines"` entry in `scripts/quality/ratchet-baseline.toml` — no separate line threshold — runs only the mutants on its exact changed post-image lines (no context window). `mutation_scope.py --legacy-plan` writes those functions to a plan; `scripts/ci/mutation_legacy.py generate` creates the mutants without running them (mutmut 3.8.0 has no command for that, so it calls the steps `mutmut run` begins with); `select` reads each mutant's line from `mutmut show` — matched by the diff's pre-image content, since `mutmut show` numbers lines from the function, comments above it included — and `mutmut-pr.sh` passes the selected names to `mutmut run`. A mutant whose line cannot be resolved runs rather than being skipped. The unrun remainder is reported through the #420 `unmeasured_changed_lines` path as `(legacy remainder <function>: N of M mutants not run, #228)`; it is never counted killed and never enters the score, because a not-run mutant stays "not checked" and outside mutmut's `done` total. A function leaves the carve-out when its baseline entry does. Cost: one `mutmut show` per mutant of the function, measured at 84 s for `run_sync`'s 490 mutants with 4 workers, outside the mutation run's wall-clock budget.

**What this does NOT change:** §9a baseline expectations, survivor policy, and revisit triggers stand. Baseline numbers still come from explicitly requested full-repo runs, not from per-PR scoped runs — a scoped score is authoritative only for the PR's own surface and must not be compared against the §9a baseline.

## 9d. Local gates split by cost: fast gate at commit, unit suite at push

Decided 2026-09-15 by the owner, issue #323 (Phase A, decision 1). **No ADR:** development tooling and hooks are "local implementation details" / "reversible changes with no significant external consequences" under `lovspor-notebook/docs/adr/README.md` "When an ADR Is Not Required", and the agentic CI and mutation decisions already live here (§9a–9c) and in `docs/agentic-ci.md`, not in ADRs.

**Why.** The single pre-commit stage ran the full unit suite on every commit:

| check | owner, 2026-09-15, warm caches | re-measured 2026-09-15, fresh worktree at `684acf6` |
|---|---|---|
| `gitleaks git --pre-commit --redact --staged --verbose` | 0.1 s | 0.05–0.09 s |
| `uv run ruff check` | 0.1 s | 0.05 s warm, 0.48 s first run |
| `uv run ruff format --check` | 0.1 s | 0.05–0.09 s |
| `uv run mypy src/` | 0.2–0.4 s | 0.21–0.25 s warm; 4.86 s first run; 6.33 s with a fresh `--cache-dir` |
| `uv run pytest tests/unit/ -q` | 255.9 s (6789 passed) | 263.1–273.3 s (6804–6808 passed, on this change's branch) |

The suite was ~99% of the commit's cost, which defeats an agent's edit → gate → repair loop. mypy stays at commit time because even cold it costs seconds. `scripts/quality/verify-fast.sh` as a whole took 0.51 s warm. Wiring in the Phase B ratchet check on 2026-09-16 took the gate to 1.20–1.23 s warm, on a branch where the same gate without it measured 0.33–0.34 s and the ratchet alone 0.79–0.83 s (three runs each, one machine — the 0.51 s above is an earlier measurement, not the baseline for that delta). Wiring in the architecture boundary check (§9g) on 2026-09-25 took it to 1.36–1.41 s warm, against 1.06–1.17 s for the same gate without it and 0.30–0.31 s for the check alone (three to five runs each, one machine).

**Mechanism.**

- `.pre-commit-config.yaml` names no check. Its pre-commit stage runs `scripts/quality/verify-fast.sh` and its pre-push stage `scripts/quality/verify-deep.sh`. `default_install_hook_types: [pre-commit, pre-push]` makes a plain `pre-commit install` (which `scripts/bootstrap.sh` runs) install both; a clone with hooks installed before this change re-runs it to add pre-push.
- `verify-fast.sh` runs the gitleaks staged scan, the conflict-marker check (`scripts/quality/check_conflict_markers.sh`, the same script fast-ci runs), `ruff check`, `ruff format --check`, `mypy src/`, the mutation-equivalents register check (`scripts/ci/mutation_to_json.py --check-equivalents`, §9a), the size and complexity ratchets (`scripts/quality/check_ratchets.py`), the architecture boundaries (`scripts/quality/check_boundaries.py`, §9g) and the release contracts (§9h). It runs from any cwd without hooks installed, runs every check even after one fails, ends with one `FAIL <check>: <last output line> (exit N)` line per failure, and exits non-zero if any failed. A new fast check is one line in that script.
- `verify-deep.sh` runs `verify-fast.sh`, then `uv run pytest tests/unit/ -q -m "not network"` (since #864 the push's scope through `scripts/quality/run_suite.py`, next bullet; a test gated on a live third-party credential reports the operator's key, not the change — #359), and does not start the suite when the fast gate failed. Re-running the fast gate at push costs about a second and still catches a commit made before the hooks were installed.
- **Since 2026-11-10 (issue #864) the push stage runs the push's scope, not the whole suite.** Observed that day on the 8-core dev Mac that also hosts the self-hosted runners: load averages 11.86 12.98 15.59, three deep gates running at once (`pytest tests/unit/ -q -m "not network"`, ~19k tests, one process each) — one at 01:03:02 elapsed for 15:47 CPU (43% of a core), one at 28:29 for 10:35 (53%); a deep gate normally takes ~15–20 min. The suite re-ran what CI already runs on every PR on GitHub-hosted runners. The owner decided the same day: the unit step became `scripts/quality/run_suite.py`, which takes the changed paths (`git diff --name-only <base>...<head>`, base = pre-commit's from-ref, or `git merge-base HEAD origin/main` when it is absent or all zeros) and runs the unit test files they reach through the static import graph of `src/lovspor` and `tests/unit` (`scripts/quality/unit_scope.py`). The whole suite runs on a change to `pyproject.toml`, `uv.lock`, a conftest, a non-`test_*.py` file under `tests/`, `scripts/quality/` or `.pre-commit-config.yaml`, on an unparsable source file, on a Python change no unit test reaches, when git fails, and with `VERIFY_DEEP_FULL=1`. Every run takes one of two machine-wide slots (`flock` on `~/.cache/lovspor/suite-slots/`, `LOVSPOR_SUITE_SLOTS` overrides) and runs under `nice -n 10`, never `taskpolicy -b`: background QoS pins a process to the efficiency cores on Apple Silicon even when the performance cores are idle (measured the same day: a full run at 4:44 CPU in 30 min, `PRI 4`). CI is unchanged and authoritative.
- **Since 2026-12-06 (owner decision D8) a push that reaches everything leaves the whole suite to CI.** Measured that day on the dev Mac: whole-suite serial deep-gate runs of 75–110 min under contention. Pushes waited 63 min for a slot, and one hung run held a slot for 2 h 31 min (#1156). The same suite takes ~13 min in CI's shards, and CI runs it on every such change anyway: fast-ci runs the whole unit suite on shared-infrastructure and `.github/` changes, and the required `test (3.x)` before merge. Of the options put to the owner (A: keep, B: `-n 2` in the slot, C: hand the whole suite to CI), the owner chose C. `run_suite.py` now runs, for a whole-suite scope, the changed unit test files plus `scripts/quality/always_run.txt` (the repository-wide tests, D10) and says so. `VERIFY_DEEP_FULL=1` still runs the whole suite locally. A broken test is found in CI ~15–20 min after the push instead of before it, and merge is still blocked until the whole suite is green.
- **Since 2026-12-06 (issue #1156) a deep-gate run is bounded and its slot is visible.** Observed that day: one session's full-scope run had held a slot for 2 h 31 min at ~14 % CPU (likely a hung test), a second held the other slot, and a third push waited 63 min with nothing saying why. `run_suite.py` now runs pytest in its own session, so it can be stopped as a group, and passes its output on as it arrives. It stops the group when the run prints nothing for `LOVSPOR_SUITE_IDLE_SECONDS` (default 1200 s; the longest unit test takes ~30 s) or passes `LOVSPOR_SUITE_TIMEOUT_SECONDS` in all (default 14400 s, a backstop). The push then fails with a message saying so, and the slot is free. A plain 90-min wall-clock limit was tried first and rejected on evidence: on its own push it stopped a whole-suite serial run that was still printing. Each slot carries a holder record (pid, start, worktree, scope), removed on release. A waiting push prints the holders at once and every 60 s, and calls a record whose process is gone stale. The gate never stops a process it did not start.
- **Since 2026-12-11 (issue #1286) slots are granted in arrival order.** Observed that day: two `VERIFY_DEEP_FULL=1` runs waited about 1 h 50 min while two runs that started waiting after them took the freed slots. Every waiter polled the slot locks on its own every 5 s, so a freed slot went to whichever process looked first, and a run that had just started looks at once. `scripts/quality/slot_queue.py` gives each waiter a numbered ticket under `<slots>/queue/`, and only the earliest live ticket tries the slots. Liveness is the waiter's own `flock` on its ticket, never a pid, so a killed or crashed waiter, a reboot and a reused pid all leave a ticket that the next waiter removes. A ticket not refreshed for 120 s (a stopped process) is passed over until its owner resumes, and any failure to use the queue falls back to the old unordered polling with a message, so the queue cannot hold slots shut. SIGTERM now unwinds like Ctrl-C, and an interrupted run stops its pytest group instead of leaving it running after its slot is released. Measured: 20 waiters at the 5 s poll used at most 0.02 s CPU each over 60 s; one queue check over 20 tickets takes 0.6 ms. A worktree on an older `run_suite.py` still polls without a ticket and can take a slot out of order until it is rebased.
- Under the hook, pre-commit stashes unstaged changes, so the commit stage checks what is being committed; run by hand, the script checks the working tree.
- Hook and script cannot drift because the config holds no check to drift. Two test files pin that: `tests/unit/test_quality_hook_config.py` has pre-commit itself resolve which script each stage reaches, and `tests/unit/test_quality_fast_gate.py` runs both scripts against stub tools.
- **The fast gate mirrors fast-ci (issue #558).** `--check-equivalents` ran only in fast-ci, so PR #554 passed both local gates and then failed fast-ci on two stale register entries — a full CI cycle the local gate exists to save. `tests/unit/test_quality_fast_gate.py` (`TestFastCiParity`) reads the fast-ci job from `.github/workflows/pr-pipeline.yml` and fails on any `run:` step that `verify-fast.sh` does not run by the same command, unless the test lists it with a reason: `Sync dependencies` is CI-only (runner provisioning; `uv run` syncs locally), and the security scan (~2 s, §9f) and the unit suite (~260 s) are push-time, asserted to be checks in `verify-deep.sh`. A listed step that is renamed, removed or moved into the fast gate fails the test too. The conflict-marker step moved into `scripts/quality/check_conflict_markers.sh` so fast-ci and the fast gate run one script. Measured 2026-10-06 on one machine shared with other jobs: `--check-equivalents` alone 0.13 s warm (0.18 s first), the conflict-marker script 0.08 s; the whole gate 3.83–4.86 s warm before and 4.54–6.59 s after (five runs each — the spread is machine noise larger than the ~0.2 s the two checks add).

**CI stays authoritative.** No workflow changed (since then the conflict-marker step calls a shared script, #558). fast-ci (conflict markers, ruff, format, mypy, security scan, equivalents register, unit suite) and the Test matrix (full pytest with coverage) run on every PR, so a skipped or bypassed local hook cannot turn a PR green. No workflow installs git hooks. The `[agent:*]` marker commits are made and pushed on `ubuntu-latest` from a fresh checkout, and the self-hosted agent jobs check out with `persist-credentials: false`, so the pre-push stage never runs on a CI lane. Secret scanning has its CI counterpart outside `.github/workflows`: the `GitGuardian Security Checks` check run (GitHub App `gitguardian`) reports on every PR commit. The gitleaks scan itself runs only in this gate and in `/security-check`.

**Agent rules** live in `CLAUDE.md` "Gate rules for agents". A gate failure is repaired, not bypassed. `--no-verify` is forbidden for agent-authored work outside an owner emergency. The fast gate runs before work is reported complete. A gate, ignore or baseline is never loosened to pass one's own change.

## 9e. Size and complexity ratchets over production code

Decided 2026-09-15 by the owner, issue #323 (Phase B, decision 2). The `CLAUDE.md` code rules were prose: `PLR0913` sat in the ruff ignore list as "enforced manually via review" while 24 functions in `src/` carried more than four parameters. `scripts/quality/check_ratchets.py` makes them executable over `src/` — function-lines ≤ 20, function-params ≤ 4, function-complexity ≤ 10 (ruff's C901, run `--isolated --ignore-noqa` so no config, per-file ignore or `# noqa` can waive it), file-lines ≤ 700. The owner chose these limits over the looser 60–80 lines and complexity 10–12 the issue proposed: `CLAUDE.md` already asks for 20 and 4, and a gate that contradicts it teaches that the rule is decorative.

**A ratchet, not a cleanup.** Code already over a limit is recorded in `scripts/quality/ratchet-baseline.toml` (155 entries at `36362c2`), keyed by rule + path + qualified name — never by line number — with the measured value and a mandatory `reason`. An entry passes at its recorded value and fails when the code gets worse, and also when it gets better, so the baseline follows the code down; `--tighten` makes that edit and can only lower a value or remove a stale entry. Adding an entry or raising one is not expressible by the tool: it is a policy exception the owner approves, argued for in the PR description (`CLAUDE.md`, "Gate rules for agents"). An entry without a reason, with an unknown field or rule, at or under its limit, or duplicated is refused and waives nothing.

**Definitions** (chosen with the decision; counts in `src/` at `36362c2`, 142 files, 1870 functions): a function's lines are the lines carrying code from the first statement after the docstring to its last line — decorators, signature, docstring, blank lines and comment-only lines do not count, because `CLAUDE.md` asks for WHY comments and a count that charged for them would reward deleting them (118 functions over 20; counting physical body lines instead gives 138). Nested definitions count toward the enclosing function, so a grandfathered function cannot keep growing by gaining closures. Parameters exclude the receiver unless the function is a `@staticmethod`, and count `*args`/`**kwargs` one each (24 over 4). Complexity is ruff's value, not a reimplementation (4 over 10). File lines are physical lines (9 over 700, `mcp.py` 5017).

**Where it runs.** `tests/unit/test_quality_ratchets.py` runs the checker on the real tree, so the unit suite — and with it CI — enforces the ratchet wherever it runs; a local bypass cannot produce a green PR. Since 2026-09-16 it is also a check in the fast gate (§9d), which is where a violation is cheapest to repair.

## 9f. The security scan fails closed on narrowed coverage

Decided 2026-09-16, issue #323 (Phase E), closing issue #253. **No ADR**, for the reason given in §9d.

**Why.** bandit reports a file it could not read in a footer and still exits 0. In #253 three modules under `src/lovspor` — `retry.py`, `temporal.py` and `temporal_events.py` — were skipped with "syntax error while parsing AST from file" because the interpreter running bandit predated the PEP 695 syntax in them, and every run still reported a clean scan. The skip list grew from two files to three across sessions without the gate ever changing colour.

Reproduced on this tree before the checker was written:

| run | `errors[]` | exit |
|---|---|---|
| `python -m bandit -r src` under 3.12 | empty; 142 files scanned | 0 |
| the same under 3.11 | `retry.py`, `temporal.py`, `temporal_events.py` — "syntax error while parsing AST from file" | 0 |
| a tree holding one unparseable file | that file | 0 |
| a tree holding one mode-000 file | that file — "Permission denied" | 0 |
| a path that does not exist | that path — "No such file or directory" | 0 |

Every one of those is a clean exit status over a scan that read less than it was asked to.

**Mechanism.** `scripts/quality/check_security_scan.py` treats the JSON report, not the exit status, as the verdict. It fails on a MEDIUM or HIGH finding, on any entry in `errors[]`, on any `.py` file present on disk and absent from the report, and exits 2 — never a pass — when bandit itself could not run. Exit 1 alone cannot be read as "findings": a missing module exits 1 too, so the report's existence is what establishes that a scan happened at all.

The file census is the part `errors[]` cannot give. A file dropped by an exclusion produces no error and no result; it is simply absent. Comparing the report against the `.py` files on disk is what turns that silence into a failure.

The interpreter is pinned mechanically: the run is refused below Python 3.12 rather than trusting a caller to remember `--python 3.12`. bandit is a `dev` dependency, so `uv.lock` pins its version and `uv run` selects the project interpreter — #253's cause removed rather than its symptom suppressed.

**Scope is `src/`**, the posture already declared in §8 and where #253 happened. `tests/` and `scripts/` are covered by ruff's flake8-bandit (`S`) rules, which run repo-wide in the fast gate on every commit. Their four MEDIUM bandit findings — three `B108` in `tests/unit/test_sources_lovdata.py`, one `B314` in `scripts/ci/codex_convergence.py` — already carry reviewed `# noqa` waivers, and bandit does not read `# noqa`. Scanning those trees here would re-raise four already-adjudicated findings under a second waiver vocabulary.

**Where it runs.** Measured 1.8 s over 142 files, so it belongs to the push-time deep gate rather than the commit loop. CI runs it as a step inside `fast-ci`, which is criterion 12: a bypassed or uninstalled local hook must not produce a false-green PR. A step and not a new job, because the `main-branch-protection` ruleset requires `fast-ci`, `mutation` and the three `test` legs **by name** — a new job would not block a merge until the owner edited that required set, which is the very false-green the gate exists to prevent. `tests/unit/test_quality_fast_gate.py` and `tests/unit/test_agentic_ci_workflows.py` pin both placements, so a refactor cannot quietly drop the gate.

## 9g. Architecture boundaries: the attestation registry has one door

Decided 2026-09-25 under issue #323 (Phases C/D3, split item 5: "one import boundary at the temporal seam"). **No ADR**, for the reason given in §9d — and within the owner's caveat that such a guard may only encode a contract an accepted ADR or an established code seam already draws.

**The contract.** ADR-0012 point 2c (Accepted 2026-09-02) makes the temporal attestation registry contracted state: entries are immutable and append-only, and a registry that cannot be read is a typed operational failure, never a silent `unattested`, because `reconciliation` is a public response field. `src/lovspor/temporal_attestation.py` is where both promises are kept: `record_attestation` refuses to rewrite an entry, and `_read_entries` proves the commit resolves before it may answer "absent". Both guarantees live in that module's code paths, not in the registry itself, so a second caller of `git notes` — say, a convenience read in `mcp.py` that returns `[]` on any non-zero exit — would serve `unattested` for a broken channel while every test of the module still passed. That is the shape D3 names: an unknown state becoming a positive fact at the serving edge.

**Why an argv rule, not an import rule.** The registry is reached through a `git` subprocess, not through a Python import: nothing outside the module imports a notes client, so an import-graph rule here would guard nothing. `scripts/quality/check_boundaries.py` reads argument vectors instead — a list or tuple display holding both literals `"git"` and `"notes"`, or starting with `"notes"` (the shape handed to a helper that prepends `git`) — anywhere under `src/` except the registry module. Sets are not read, so `frozenset({"notes", …})` field lists in `llhb/` pass; so do the ref name as a string and other `git` subcommands. An argv built entirely at runtime is not seen — the rule catches the literal shape every current call uses, not every conceivable one. It is one rule on purpose: Phase C asks for one or two contracts that are important and mechanically enforceable, not a layer model.

**Where it runs.** In the fast gate (§9d), because a call reaching across the seam is one line to move back while it is still the only one. `tests/unit/test_quality_boundaries.py` runs the real checker on built trees — the registry module passes, a read lifted into another module fails naming path, line, the module to use and ADR-0012 point 2c, four argv shapes are caught, four look-alikes pass, an unparseable file exits 2 rather than passing — and on the real repository, so the unit suite and with it CI enforce the boundary wherever it runs. Breaking either branch of the detector turns those tests red (verified before commit).

**Second rule: `local-dataset-unpublished` (2026-10-07, ADR-0016 slice S11, guard half).** ADR-0016 (Accepted) publishes `lokale-forskrifter/` through `lovverk` and MCP only, under åndsverkloven § 14, and guards its publication on the static site off. The site enumerates documents from the root `manifest.json` alone (`publish/inventory.py` `build_inventory`, fed by `CorpusSnapshot.manifest`), so the guarantee holds only while nothing under `src/lovspor/publish/` or `src/lovspor/site/` reaches the local dataset. The rule fails such a file on an import (absolute or relative, resolved) of `lovspor.local_corpus`, `lovspor.mcp_local`, `lovspor.observation_history` or `lovspor.promotion[.*]`, on any non-docstring string literal containing `lokale-forskrifter`, and on a literal naming one of those modules (an `importlib` route). Like the first rule it reads the literal shape, so `tests/unit/test_publish_local_guard.py` is its behavioural twin: it emits the whole site from an operator-built corpus holding a backfilled local regulation beside a central forskrift and asserts that no local id, slug, title, path, content hash, source URL or body line appears in any emitted path or byte. Wiring a local-manifest read into `publish/emit.py` turned both red (verified before commit, not committed). `mcp.py` and `cli.py` are outside the rule's scope: serving local regulations is their job.

## 9h. Release contracts in the fast gate

Decided 2026-09-25, issue #323 (Phase D1/D2, step 4 of the owner's 2026-09-15 split). **No ADR**, for the reason given in §9d. The contracts encode no new rule: D1 is the fix already shipped for #316/#317, D2 is the crash table of ADR-0014 Decision 6 as `release/control.py` implements it. (§9g is left to the Phase C/D3 boundary check, PR #398.)

**What runs.** One named module, `tests/unit/test_release_contracts.py`, as the fast gate's `release-contracts` check. Decision 1 moved the *unit suite* out of the commit loop; the issue's fast layer names "selected tiny contract tests", and this is the one selection. The pin in `tests/unit/test_quality_fast_gate.py` says so: the only pytest run the fast gate may make is that module, never `tests/unit/`.

- **D1, path identity.** The fake Caddy hides every imported file by the path it was imported from, and the first test proves it does (a pair adapted at `.next` differs from the one at the active path), so the rest cannot pass vacuously. Commit, the revert after a failed reload, and reconcile's complete and abandon must each end with R equal to the release's pair *at the active fragment's path*.
- **D2, fail closed.** `situation()` is swept over its whole 108-triple domain (three release ids × two hashes for R and D, three markers): every row other than foreign must show its own evidence, and the partition is pinned (reconciled 6, reloaded 8, staged 16, foreign 78). `live_release`, `commit_release`, `rollback`, `prune` and `reconcile` each refuse a hand-reloaded, a marked-but-not-running and an unobservable host, and leave its files and reload count untouched; `--complete` refuses a disk naming no release.

**Proved against regressions**, each by breaking `src/` and restoring it: the commit, the revert and the abandon comparing R with a pair adapted at `.next` or in the release (1 failure each); an R = D naming nothing beside a marker read as reconciled (10); staged without R naming M's release (33); commit skipping its reconciled check (2); complete accepting a disk naming no release (1).

**Cost.** 131 tests, 1.7–1.9 s inside pytest, 2.2–2.3 s wall. About 1.1 s of it is building the two real envelopes D1 needs, once per module; D2 needs no build. `verify-fast.sh` measured 1.11–1.15 s warm without the check and 3.40–3.63 s with it, on one machine.

**CI stays authoritative.** The module lives in `tests/unit/`, so fast-ci and the Test matrix run it on every PR like any other unit test; the deeper suites (`test_release_control.py`, `test_release_migrate.py`, the real-Caddy rehearsal) are unchanged.

## 9j. Dependency and tool policy: two concrete rules in the fast gate

Decided 2026-10-28 under issue #465 (#323 Phase F, split item 6 of the owner's 2026-09-15 decision). **No ADR**, for the reason given in §9d, and within the same caveat as §9g: each rule encodes a contract the tree already draws, and the issue's own bar — concrete policies with a repository reason, never a generic allowlist of every package Lovspor may ever use.

**Rule `undeclared-import`.** Every third-party package `src/lovspor/` imports is declared in `pyproject.toml` under `[project] dependencies` or an `[project.optional-dependencies]` extra. The contract is already written in `pyproject.toml`'s own comments: pyyaml sits in the dev group *because* nothing under `src/lovspor` imports it; anyio and jsonschema are declared *because* the engine imports them directly "rather than lean on a transitive pin". A transitive dependency vanishes with its parent's next release and a dev-only one is absent from every `pip install lovspor`, so an undeclared direct import is a latent `ImportError` on a clean host that every test on a developer machine passes. `scripts/quality/check_dependency_policy.py` reads the top-level package of every absolute import under `src/lovspor/` (AST, not regex), drops the standard library (`sys.stdlib_module_names`) and `lovspor` itself, maps the rest to distributions through the environment's own metadata (`importlib.metadata.packages_distributions`, so the mapping is never hand-kept) and fails each importing file whose distribution `[project]` does not declare — naming the distribution that provides it, or saying that none does. Names compare PEP 503-normalised. The first run found three: `click` (typer's), `pydantic_core` (pydantic's) and `markupsafe` (jinja2's), imported directly in four files and declared nowhere; they are declared now with that reason.

**Rule `committable-artefact`.** No tracked or staged path is a generated or backup artefact: mutmut's `mutants/`, `*-mutants/` and `.mutmut-cache`, editor and patch leftovers (`*.bak`, `*.orig`, `*.rej`), `__pycache__/` and `*.pyc`. `.gitignore` already draws the line at `mutants/`; the agent memory records mutmut leaving `XX-mutants/` and `.bak` files behind, which the ignore does not cover. The rule reads `git ls-files` and the staged index, so a path that slipped past the ignore — staged with `-f`, or under a name the ignore misses — fails before it is committed, naming the pattern. Outside a repository it gives no verdict rather than a pass.

**Not adopted.** "Direct use of an external client outside its selected adapter boundary": no module under `src/` imports `openai` (the embedder speaks to the API over httpx), and httpx is imported by twenty modules, so there is no seam to encode; a rule there would be a new contract, which needs its ADR first. "Dependency on developer-global configuration": ruff, mypy and pytest read the checked-in `pyproject.toml` sections, and no mechanical reading distinguishes a global file that happens to agree; nothing to guard yet.

**Where it runs.** In the fast gate (§9d) as the `dependency-policy` check, after `boundaries`, and in fast-ci through the same script, so CI stays authoritative. Measured: about 0.5 s warm (one AST pass over 264 files and two `git` reads). `tests/unit/test_quality_dependency_policy.py` runs the real checker on built trees — a declared, stdlib, local and extra import passes; a transitive-only import fails naming the file and its distribution; an import nothing provides says so; eight artefact shapes fail naming their pattern and a staged `.bak` is found in a real repository — and on the real repository, so the unit suite enforces both rules wherever it runs.

## 9i. Typer commands: a thin `@app.command` wrapper over an undecorated `_impl`

Decided 2026-09-29 by the owner, closing issue #292. Owner's words: *"(b) a convention: thin `@app.command` wrappers that call undecorated `_impl` functions, for new commands and applied as files are touched."*

**Why.** A decorated function is outside the mutation gate. mutmut 3.8.0 skips every decorated function except a lone `@staticmethod`/`@classmethod` (`_skip_node_and_children`), and `scripts/ci/mutation_scope.py` (`is_mutatable`) mirrors that. Every CLI entry point is `@app.command(...)` or `@release_app.command(...)`, so, in the issue's words, *"none of them has ever been mutated"* — and that is *"the whole operator-facing surface: argument handling, the exclusivity rules between flags, exit codes, and the refusal messages an operator reads on a half-migrated box at 3am."* Scoped runs over `commands.py` changes that reported clean were *"measuring the module's non-command helpers and saying nothing about the commands themselves"* — the gate reporting green about code it did not measure, the same failure as #283 and #289. Since PR #420 the scope output names such lines (`unmeasured changed lines: … (decorated function …)`) instead of hiding them. Naming the gap does not measure it; moving the logic out of the decorated function does.

**The convention.** The decorated function is a wrapper: it declares the Typer signature (options, arguments, help, defaults) and makes one call. Everything that branches — validation, flag exclusivity, the refusal context, which message is printed, the exit code — lives in an undecorated function named `<command>_impl`, which mutmut can mutate and a test can call without `CliRunner`:

```python
@release_app.command(name="commit")
def commit_command(
    content_id: Annotated[str, typer.Argument(help="A finalized release_content_id.")],
    releases: _ReleasesOption = DEFAULT_RELEASES,
    caddyfile: _CaddyfileOption = DEFAULT_CADDYFILE,
    fragment: _FragmentOption = DEFAULT_FRAGMENT,
    admin: _AdminOption = DEFAULT_ADMIN,
) -> None:
    """Make a finalized envelope live: stage, validate, commit the fragment, reload, mark."""
    commit_impl(content_id, _plane(releases, caddyfile, fragment, admin))


def commit_impl(content_id: str, plane: ControlPlane) -> None:
    if not is_release_id(content_id):
        raise typer.BadParameter(f"not a release_content_id: {content_id}")
    with _refusals():
        report = commit_release(plane, content_id)
    if report.already_live:
        typer.echo(f"release {content_id[:12]} is already live; nothing to commit")
    else:
        previous = report.previous[:12] if report.previous else NOTHING_LIVE
        typer.echo(f"live: {report.active} (previous {previous})")
```

The example is illustrative: `commit_command` in `src/lovspor/release/commands.py` still carries its logic in the decorated body and is not changed by this decision. The `_impl` is held to the `CLAUDE.md` code rules like any other function (max 4 params, max 20 lines, both enforced by §9e) — bundle options into one value (as `_plane` builds a `ControlPlane`, a frozen dataclass) rather than passing them one by one; a value that crosses a module boundary is a Pydantic model per `CLAUDE.md`. The wrapper is counted by the §9e ratchet too; this decision grants it no exemption.

**Scope.** New commands follow it from now on. Existing commands are converted as their files are touched (the owner's wording), not in a dedicated sweep. No mass refactor: converting the 47 `.command(` decorators under `src/lovspor/` (counted at `816bd90`) at once would be a large diff with no behaviour change, and every converted body would enter the mutation scope on the same PR, which is the budget risk (§9c, `MUTMUT_PR_FILE_BUDGET_SECONDS`, #102) the issue asked to measure before switching commands on. Converted bodies will show survivors that were always there; the issue expects that (*"if they mostly assert exit codes, the first honest run will produce a large survivor list"*), and those survivors are real findings, not a regression of the PR that exposed them.

**What this does NOT change:** `mutation_scope.is_mutatable` still rejects decorated functions, because mutmut does; allowing them there would select mutants mutmut never generates. The wrapper's own lines stay unmeasured and are reported as such, which is correct: after the split they hold declarations, not branches.

## 10. Workflow — how Claude works here

Full contract in `CLAUDE.md`. Key points:

1. **Small chunks** — 1 commit = 1 logical change. Every commit independently green and bisectable.
2. **TDD per chunk** — failing unit test first, then minimal code to green.
3. **Local gates mandatory** — commit: the fast gate (`scripts/quality/verify-fast.sh`: gitleaks + conflict markers + ruff + format + mypy + equivalents register + ratchets + boundaries + release contracts) + `/security-check`; push: the deep gate (`scripts/quality/verify-deep.sh`: fast gate + fail-closed security scan + the push's unit tests, #864). See §9d, §9e, §9f and §9g.
4. **Feature branches only** — `feat/`, `fix/`, `refactor/`, `test/`, `docs/`. Never commit to `main` except the single bootstrap commit.
5. **PR → Codex → merge** — Claude opens PR with prepared Codex prompt, STOPS, user runs Codex, Claude fixes any bugs on the same branch, **only the user merges**.
6. **No AI attribution** in commit messages, PR descriptions, or code comments.

## 11. AGENTS (Codex) contract

`AGENTS.md` in repo root. Codex **writes tests and finds bugs only** — never refactors, never changes features. Each PR description carries a standardized Codex prompt (see `.github/PULL_REQUEST_TEMPLATE.md`).

Codex focus areas for lovspor:
- Determinism of rendering
- Hash stability
- Change detection correctness (new / removed / changed / unchanged)
- XML parser safety
- Tar extraction safety
- Manifest round-trip
- Edge cases (empty tarball, malformed UTF-8, large files, timeouts)

## 12. Sprint log

### Sprint 0 — Scaffold (PR #1, MERGED 2026-04-22)

Squashed to single commit on `main`. Established: pyproject.toml, ruff/mypy/pytest config, pre-commit, GitHub Actions test workflow, dependabot, CLAUDE.md, AGENTS.md, docs/, minimal Typer CLI.

Codex found: broken entry point (fixed), docs/operations.md showing unimplemented commands (fixed).

### Sprint 1 — Lovdata client: list endpoint (PR #5, open)

Branch: `feat/lovdata-source-client`

Landed on branch:
- `feat(errors)`: `LovsporError`, `NetworkError`, `ParseError`, `ExtractionError`
- `feat(retry)`: `retry_with_backoff` with exponential backoff (TypeVar, not PEP 695)
- `feat(sources)`: `LovdataClient.list_datasets()` + `LovdataArchive` Pydantic model
- `test(sources)`: cover `httpx.RequestError` retry path

Codex round 1 found: PEP 695 syntax crashed mutmut 2.x. User fixed before Claude could (commits `70d3c0f`, `39069dc`, `99d1457`). Claude session had a crash, came back and made a near-duplicate revert commit `2def5a6` — cosmetic noise, will be squashed on merge.

### Dependabot PRs #2 / #3 / #4

Auto-opened after PR #1 merge (dependabot config kicked in). Ignored until after Sprint 2; will review together:
- `actions/checkout` → v6
- `astral-sh/setup-uv` → v7
- pip dev dependencies group

### Sprint 2 Part A — Lovdata download (PR #6, MERGED 2026-04-22)

Squashed to `feat: LovdataClient.download with streaming, integrity, and path traversal defense`. Added:

- `DownloadResult` Pydantic model (frozen)
- `LovdataClient.download(archive, dest_dir)` — streaming 64KB chunks, `.part` + atomic rename, sha256 + size verification, retry on transient failures
- Two-layer path-traversal defense: `LovdataArchive.filename` Pydantic field_validator at the model boundary, `dest.parent == dest_dir` check at download

Codex rounds: 2 (first found HIGH severity path traversal via `archive.filename`; fixed with two-layer defense).

### Sprint 2 Part B — Safe tarball iteration (PR #7, in review)

Branch `feat/safe-tarball-extraction`. Adds:

- `src/lovspor/extraction/tarball.py` with `iter_tarball_xml(path) -> Iterator[TarballMember]`
- **Memory posture:** members read fully into memory via `fh.read()`. Lovdata XML files are KB to a few MB each; streaming per-member would add complexity without benefit at this scale. Revisit if members ever grow to hundreds of MB.
- Never calls `TarFile.extractall()` or `extract()` — uses read-only `extractfile()` so CVE-2007-4559 class is sidestepped entirely. No filesystem writes occur from member-provided paths.
- Member-name validation rejects null bytes, absolute paths, parent references (POSIX + Windows separators).

### Sprint 3 — Sync pipeline (PR #8 → #16, MERGED 2026-04-23 → 2026-04-26)

Closed Sprint 3. End-to-end working pipeline.

- **PR #8** `feat(parsing): canonicalize_xml + hash_normalized_xml` — C14N normalization with safe XML parser (XXE / billion-laughs / huge_tree).
- **PR #9** `feat(rendering): renderer + frontmatter` — deterministic XML→MD with YAML frontmatter.
- **PR #10** `feat(storage): manifest read/write` — Pydantic frozen models, deterministic JSON.
- **PR #11** `feat(sync): change_detector` — pure function classifying upstream against prior manifest.
- **PR #12** `docs(claude): clarify mutmut is Codex's job` — small docs alignment.
- **PR #13** `test+docs: harden tar Windows path + xml deep-nesting + mutation policy` — mutation policy doc + 2 real-gap fixes.
- **PR #14** `feat(sync): git command wrappers` — subprocess+git CLI primitives, no GitPython.
- **PR #15** `feat: sync orchestrator + CLI` — full pipeline end-to-end. seed and sync commands.
- **PR #16** `feat(workflow): scheduled daily sync to lovverk` — production runner with deploy key.

End-of-sprint state:
- 23 production source files, ~1500 LOC, 100% coverage.
- ~273 tests across unit + integration.
- Mutation kill rate ~75–80% with most survivors equivalent (per §9a).
- Daily cron at 04:00 UTC pushes corpus updates to `lovverk` automatically.
- Idempotency contract enforced by tests: no upstream changes ⇒ no commits.
- Conservative legal posture preserved: only NLOD 2.0 tarballs, never raw XML in git.

### Sprint 4 — Corpus UX polish (PR #17 → #18, MERGED 2026-04-26 → 2026-04-27)

Closed Sprint 4. Filenames are now human-readable, the corpus is browsable via INDEX, per-document commit history is wired, and a slug length cap protects against NAME_MAX overflow on EU implementation forskrifter.

- **PR #17** `feat(corpus): slug-based filenames, INDEX.md, per-document commits` — slug derivation (§12b) + collision resolution + rename detection + three commit policies (§12a) + per-dataset INDEX generation (§12c). Codex round 2 found cross-dataset slug collision scoping bug and tombstone slug/title loss; both fixed.
- **PR #18** `fix(rendering): cap slug at 200 UTF-8 bytes (production hotfix)` — slug length cap after the first scheduled migration sync crashed with `OSError: File name too long` on a 290-character EU forskrift title. Adds `tests/property/` with 5 Hypothesis invariants on slug derivation (§9b). Codex round 2 found a docs/behavior mismatch on the no-hyphen edge case; fixed by narrowing the documented contract instead of changing runtime behavior.

End-of-sprint state:
- 23 production source files, ~2200 LOC, 99% coverage.
- 321 tests across unit + integration + property.
- First scheduled cron ran 2026-04-27 and executed an atomic migration commit (4522 renames + manifest + INDEX in one commit) producing the human-readable corpus on `lovverk/main`.
- Property-testing infrastructure in place; see §9b for next-target modules.

### Sprint 5 — Per-act change history layer (PR #23 → #24, MERGED 2026-04-27)

Closed Sprint 5. Per-act history is now generated for every changed doc on every sync, with JSON as source of truth and Markdown as derived view (see §12d for the design and §12b for the directory rationale). The Sprint 4 slug + INDEX work supplied the discovery layer; Sprint 5 supplies the history layer.

- **PR #23** `feat(history): per-act change history extractor + writers` — pure module `lovspor.history` with `HistoryEvent` / `HistoryRecord` Pydantic models, `extract_history()` (walks `git log --follow --numstat`), `render_history_markdown()` (deterministic MD view), `write_history()` (writes `<dataset>/history/<slug>.{json,md}` deterministically). Slug carries a path-traversal validator. 39 unit tests + 4 Hypothesis property invariants. Three Codex passes; first found bulk-sync delete misclassification + slug path-traversal + docs/code mismatch on output location, second found bulk-sync rename misclassification, third clean.
- **PR #24** `feat(sync): generate per-act history during sync + Sprint 5 migration` — wires PR-A into the orchestrator. ManifestRecord gains `total_changes` + `last_changed`. `_commit_with_history` is mode-aware (per-doc bundles into final commit; single + Sprint 4 migration emit a history follow-up). Sprint 5 standalone migration: triggers once on the first sync after PR-B, when the corpus has prior current docs but no `<dataset>/history/` dirs. Three Codex passes; only finding addressed was a mixed-bulk-commit delete-vs-update ambiguity in the bulk-sync heuristic (numstat-only is fundamentally limited; documented trade-off, all post-Sprint-4 commits are per-doc and unambiguous).

End-of-sprint state:
- 24 production source files, ~2700 LOC, 99 % coverage.
- 388 tests across unit + integration + property.
- First production sync after PR #24 ran 2026-04-27 and executed the Sprint 5 migration commit `0c40d0bf` on `lovverk/main` — one atomic commit producing 1562 lover/history files (781 docs × 2 formats) + 7480 forskrifter/history files (3740 × 2) + manifest with `total_changes` / `last_changed` populated for all current docs.
- MCP-ready: `history/<slug>.json` is queryable structured data; future Sprint 6 MCP server can answer `get_law_history(slug)`, `list_recent_changes()`, and similar tools with a plain JSON read.

### Sprint 6 — MCP server stdio (PR #26 → #27, MERGED 2026-04-27)

Closed Sprint 6. Stdio MCP server exposing the `lovverk` corpus to AI consumers (Claude Desktop, Claude Code) is live, plus full adoption documentation. Distribution mode is **stdio + good README** (each user runs their own copy locally) rather than VPS-hosted — dominant MCP-ecosystem pattern, avoids public-API maintenance commitment.

- **PR #26** `feat(mcp): stdio MCP server for the lovverk corpus` — new `src/lovspor/mcp.py` with four read-only tools, FastMCP via Anthropic's `mcp` SDK, stdio transport, `CorpusReader` with path-traversal defense (`_safe_join`), CLI entry `lovspor mcp --corpus-path PATH`. Three Codex passes; first found 1 HIGH (path traversal in `markdown_path`/`slug` joins), 1 MEDIUM (since-date validation didn't normalize alternate ISO forms), 2 LOW (negative limit slicing, stale `docs/mcp.md` reference); all fixed.
- **PR #27** `docs(mcp): README + full docs/mcp.md adoption guide` — new `docs/mcp.md` (317 lines), README MCP section with copy-paste Claude Desktop / Claude Code config, four-tool reference with samples, troubleshooting, NLOD 2.0 attribution. Replaced the outdated "Early scaffold" Status block with the production reality. One Codex pass found a §12 Sprint 6 status drift; fixed.

Tools shipped:

- `get_law(slug)` — returns the rendered Markdown body + frontmatter for a doc.
- `get_law_history(slug)` — returns the structured event list from `history/<slug>.json` (Sprint 5 deliverable directly enables this).
- `list_recent_changes(dataset?, since?, limit?)` — sorts manifest by `last_changed` (Sprint 5 metadata field directly enables this).
- `search_laws(query, dataset?)` — substring match on slug + title from manifest; body-text search deferred to a future sprint.

Other Sprint-6 candidates not committed (still open for later sprints if user demand surfaces):
- **Section / § addressing** (`get_section(slug, "5-12")`) — needs a Markdown-section parser; high value for AI but bigger scope.
- **JSONL chunked export for RAG** — explicit chunking format for embedding pipelines; complementary to MCP rather than blocking.
- **Status badge + workflow runtime stats** — quick wins, do alongside if scope permits.
- **Lovtidend feed integration** — second data source giving "why a law changed"; deserves its own sprint.

### Sprint 7 — Corpus freshness signal for MCP consumers (PR #28 → #29, MERGED 2026-04-27 → 2026-04-28)

Closed Sprint 7. Validated end-to-end with real Claude Code: a stale or schema-incompatible corpus now produces a clear AI-driven "run this command to refresh" diagnosis in one tool call instead of 5+ minutes of guessing.

Trigger: the Sprint 6 manual integration test surfaced a silent-empty-results failure mode — a stale local `lovverk` clone makes every MCP search/get return `[]`, indistinguishable from a missing law. The Sprint 7 fix gives the AI a fifth tool to diagnose this without manifest spelunking.

- **PR #28** `feat(mcp): corpus_status() tool for proactive freshness signal` — new `corpus_status()` returning manifest age + git HEAD info + `is_stale` (date-based, 7-day threshold) + `refresh_command` (shlex-quoted) + `notice` (human-readable). Tool docstring nudges proactive use. Three Codex passes; first found 1 MEDIUM (refresh_command shell-unsafe for paths with spaces) + 1 LOW (negative `manifest_age_days` on clock skew); fixed.
- **PR #29** `fix(mcp): schema-staleness detection in corpus_status (recovery)` — second-half of Sprint 7 that **almost shipped invisible**. After the manual integration test in Claude Code revealed that the date-based `is_stale` signal misses pre-Sprint-4 manifests (records have `slug=None` so every search returns empty even with a "fresh" manifest), `corpus_status` was extended with `schema_compatible` boolean and a dedicated notice variant. The follow-up commits were Codex-reviewed clean **but never merged** — PR #28's squash had captured the pre-extension state, and the post-merge push for the schema commits created a new orphan branch with the same name that nobody re-merged. Discovered when the second manual test still hit the original failure mode; cherry-picked onto a fresh branch as PR #29 plus a notice-priority fix Codex caught (schema-stale must win over clock-skew in the notice slot to avoid the "is_stale=true but notice says 'Treating as fresh'" contradiction).

**Architecture decision: tell, do not do.** Server stays read-only and no-network. `refresh_command` is a suggestion the AI relays; user runs `git pull` manually. Rejected `refresh_corpus()` tool that would shell out to `git pull` (would invalidate read-only contract; merge-conflict / local-commit edge cases on user repos; mismatches the inert-read-only MCP-ecosystem norm).

End-of-sprint validation in Claude Code (2026-04-28): user prompt *"Use the lovverk MCP to find a Norwegian law about boligkjøp"* on a pre-Sprint-4 checkout produces a single `search_laws` → empty → single `corpus_status` → AI quotes the schema-stale notice and gives the exact `git -C <path> pull` command. Same prompt on a fresh checkout produces a single `search_laws` → hit → structured answer with no `corpus_status` overhead. AI uses the diagnostic tool only when the data path looks broken — exactly the design intent.

**Lesson recorded for §14:** PRs that get follow-up commits after Codex's "No findings" need a verification that the follow-up actually went to the same branch ref on origin. After a squash-merge, GitHub deletes the source branch; subsequent pushes silently create a new branch with the same name and re-trigger Codex without ever connecting back to a PR. See PR #29 origin story.

### Sprint 8 — Tool surface deepening (PR #31 → #34, MERGED 2026-04-28 → 2026-04-29)

User decision 2026-04-28, after surveying the polish-law-mcp ecosystem (Ansvar Systems' polish-law-mcp + numikel's law-scrapper-mcp + janisz's sejm-mcp). Those projects offer ~13 tools each vs. our six; concrete gaps worth closing:

1. **Full-text body search** — `search_laws` matches manifest only (slug + title). Polish equivalents do BM25 / FTS5 across full body text; users searching for "kryptovaluta" or "kunstig intelligens" hit nothing in our search even though the term appears in body text.
2. **Section / § addressing** — `get_law` returns the entire act. Polish equivalents support `get_provision(act_id, "Art. 5")` for surgical access. Norwegian `§` numbering is structurally equivalent.
3. **Citation validation** — Ansvar's "zero-hallucination" feature: confirm a cited reference (e.g. "§ 5-12 skatteloven") actually exists before letting the AI use it.
4. **EU cross-references** — Lovdata XML carries EU directive references (`<dd class="ref-eu">`) for laws implementing EU acts (GDPR, NIS2, eIDAS, AI Act). We currently extract the doc's own metadata but not these outbound EU links.

**Sprint 8 PR breakdown** (decided 2026-04-28; ordered low-risk-first):

- **PR-A** `feat(mcp): search_body for full-text body search` (MERGED 2026-04-28 as PR #31) — MCP-only, lazy in-memory index of all current Markdown bodies on first call (~45 MB resident, ~3-5 s cold load — **both numbers were estimates and both are wrong; measured 2026-07-29 the index is ~270 MB peak RSS and ~1-2 s. Left in place as the claim made on 2026-04-28; see § *In-memory body index* below for the correction**), substring case-insensitive scan, returns slug / doc_id / title / dataset / `match_count` / `snippet` (~100-char window around first match). Sorted by match_count descending. Two Codex passes; first found 1 MEDIUM (frontmatter / H1 leaking into body search — body-only contract violated) + 1 LOW (docs drift); both fixed.
- **PR-B** `feat(mcp): get_section for §-level addressing` (MERGED 2026-04-28 as PR #32, with follow-up recovery PR for round 2 Codex fixes — see §14 'PR-merge follow-up branch detection') — MCP-only, parses Markdown body for `### § N-M.` headings, returns `{section_id, heading, parent_chapter, body}`. Reuses the cached frontmatter / H1 stripped body index from PR-A. Five tactical decisions (per chat 2026-04-28): strict section_id format (Q1=A, no `§` prefix), result includes `parent_chapter` for context (Q2), parse-on-each-call without per-slug section cache (Q3=A), `CorpusNotFoundError` lists available sections in natural order on miss (Q4=A), tool name `get_section(slug, section_id)` (Q5). Two Codex passes; first found 1 MEDIUM (untitled `### § N` headings invisible) + 1 MEDIUM (natural-sort `TypeError` on mixed `5-12` / `5-12a` siblings) + 1 LOW (docs drift); fixes shipped in the recovery PR after PR #32's squash-merge orphaned the round 2 commits — same failure mode as PR #29.
- **PR-C** (this PR, in flight 2026-04-29) `feat(mcp): validate_citation for zero-hallucination references` — MCP-only, parses citation strings (e.g. "§ 5-12 skatteloven-sktl"), checks slug exists + section exists. Reuses PR-B parser via delegation to `get_section`. Five tactical decisions (per chat 2026-04-29): permissive parser accepting Norwegian variants like reverse order or filler "i" (Q1=A), strict slug match (no fuzzy fallback, Q2=A), structured result `{valid, slug, section_id, heading, reason}` (Q3), edge cases handled (slug-only valid, §-only ambiguous, unparseable invalid; Q4), tool name `validate_citation(citation: str) -> dict` (Q5).
- **PR-D** (this PR, in flight 2026-04-29) `feat(sync): extract EU cross-references` — **engine + corpus migration**. `LegalDocumentFrontMatter.eu_basis: list[str]` captures CELEX identifiers from Lovdata's `<dd class="eeaReferences">` block; `ManifestRecord.eu_basis: list[str] | None = None` so pre-Sprint-8 manifests still load. Sprint 8 backfill migration in `run_sync` fires once on the first sync after PR-D ships when any current record has `eu_basis is None` AND `slug is not None` — re-renders every current doc and emits one `migration: backfill eu_basis for N documents` commit BEFORE the regular sync flow. Slug-less records (legacy Sprint-3 manifest) are deferred to the Sprint 4 rename migration in the normal sync flow because Sprint 8 can't safely rename and would orphan the legacy file. Two new MCP tools: `get_eu_basis(slug) -> {slug, doc_id, title, dataset, eu_basis}` and `search_eu_implementations(eu_doc_id) -> [{slug, doc_id, title, dataset}, ...]`. Five tactical decisions (per chat 2026-04-29): CELEX uppercase normalization (Q1=A, EU canonical form); flat list of strings, not objects (Q2=A — small list, type letter is recoverable from CELEX position 5); empty list when no EEA references or only the EØS-avtalen annex link (Q3=A); auto-detect bulk migration like Sprint 4/5 (Q4=A); two MCP tools only — no third `validate_eu_implementation` (Q5=A — `get_eu_basis` + `search_eu_implementations` already cover both directions; AI consumers can compose them).

**Architecture decisions for Sprint 8:**
- **In-memory body index for search_body** (Q1=A 2026-04-28). Rejected: SQLite FTS5 index committed to lovverk (would add ~50 MB git blob per sync; complex pipeline change); SQLite at MCP startup (extra deps, marginal speedup). 4500 docs × ~10 KB each = 45 MB RAM is acceptable for a long-lived stdio process. **The 45 MB was never measured — superseded 2026-07-29.** That arithmetic counts raw text bytes and ignores the overhead of the Python string objects the index holds; measured on 5,913 docs the index is ~270 MB peak RSS. The decision itself still stands (see `roadmap.md`); only the number was wrong, and it stayed wrong for three months because nobody re-ran it.
- **Substring case-insensitive matching** (Q2=substring) for the MVP. No tokenization, no stemming. Word-based / stemmed indexing is a follow-up if real use shows it matters; documented as a limitation in `docs/mcp.md`.
- **Two separate tools** (`search_laws` vs `search_body`, Q4=dwa-toole) rather than one with a `body: bool` flag. AI tool selection is clearer when names encode intent.
- **Limit-only, no offset** (Q5=limit-only). AI consumers rarely paginate; they refine queries instead.

### Sprint 9 — Semantic search + anti-hallucination stack (PR #41 → #50, MERGED 2026-04-30 → 2026-05-06)

User decision 2026-04-29, after Sprint 8 closed the keyword-search gap: substring matching cannot relate semantically equivalent phrasings (*"renter rights"* ↔ *manglende vedlikehold*). Sprint 9 adds embeddings plus the matching anti-hallucination grounding layer that makes the new fuzzy retrieval safe for AI consumers.

**Model pivot (PR #41 benchmark → PR #42 implementation).** Empirical benchmark (`benchmarks/embedding_comparison/results-2026-04-30.md`) over 8 personas × 47 realistic queries compared `text-embedding-3-large`, `text-embedding-3-small`, `nb-sbert-v2-large`, and `nb-sbert-v2-base`. `text-embedding-3-large` won by **+24% Recall@5** over the best Norwegian-tuned alternative. Counter-intuitive — generalist beating domain-tuned — but the benchmark was strict and queries were realistic AI-consumer phrasings. Trade-off accepted: paid API + network dependency vs ~$5-15/year cost on a hobby project where Norwegian law text is publicly available under NLOD 2.0 (no privacy concern), in exchange for the Recall@5 gain.

**Sprint 9 PR breakdown:**

- **PR-A** (PR #42, MERGED 2026-04-30) — embeddings model layer: `OpenAIEmbedder` with `tiktoken`-aware truncation, retry on `TransportError`/429/5xx, and index-aligned response extraction (the API can return embeddings in different order than input; aligning by the `index` field prevents silent section-vector misalignment at storage time).
- **PR-B1 / PR-B2** (PR #44, MERGED 2026-04-30) — orchestrator wire-in via `_write_one`. Sprint 9 backfill migration that re-renders every current doc to populate `.bin` files on first sync after PR-B1, similar in shape to the Sprint 4 slug rename and Sprint 5 history backfills.
- **Path-cascade hotfix train** (PR #43, PR #44 rounds 2-3, PR #45, PR #46) — production CI sync crashed three times during the embedding migration with `pathspec did not match any files`. Class of bugs progressively closed: rename + rename collision → atomic rename phase (#43); changed + rename and cross-loop interleaving (#44 rounds); universal within-sync collision detector (#45); cross-sync manifest-vs-tree drift orphan-path filter so a stale manifest entry no longer crashes `git add` (#46). The class is now structurally closed across both within-sync (any action-type combo) and cross-sync (orphan paths from prior crashes) failure modes.
- **PR-B3** (PR #48, MERGED 2026-05-05) — `semantic_search` and `verify_quote` MCP tools (10 → 12). Eager OpenAIEmbedder construction at server start when `OPENAI_API_KEY` is set so a malformed key fails fast; missing key warns to stderr and disables only `semantic_search`, keeping the other 11 tools alive (graceful degradation — original eager fail-fast plan reverted because crashing the whole server over one optional dependency is user-hostile). Codex round-1 caught a real correctness bug: `_load_embedding_index` accepted `.bin` files of any dim, then `top_k_cosine` raised `shapes not aligned` when a stale-dim file met the current-dim query vector. Fix added per-file dim filtering with operator-visible stderr log; round-2 added a distinct error message for the all-stale-corpus state (post-migration) vs the no-bin-files state (cold bootstrap).
- **PR-B3.5** (PR #50, MERGED 2026-05-06) — `cross_references` field on `get_section` response. Every `§ N-M` reference in the body is parsed once, validated against the manifest, deduplicated by target. Closes the cross-citation hallucination vector PR-B3 left open: AI sees broken internal refs inline rather than needing a follow-up `validate_citation` call. Codex round-1 caught a slug-leak bug in the bounded-window resolution where the next `§`'s slug-before-`§` owner could bleed backward into the current `§`'s window; fix added `_compute_match_owner_starts` to detect known-slug tokens immediately preceding the next match (whitespace-only between token and `§`) and trim the previous match's AFTER-window at the token's start. Restricted to known slugs so non-slug fillers like *samt* / *også* don't over-trim.

**Anti-hallucination layered story** (the design intent across Sprint 9 PR-B3 and PR-B3.5):

1. `semantic_search` returns candidates with `score` and `citation_hint`.
2. `get_section` returns verbatim text plus `cross_references` so the AI sees broken internal refs inline.
3. `verify_quote` confirms verbatim text matches the cited section before the AI quotes anything.
4. `validate_citation` is the off-ramp for ambiguous citations the other three can't resolve.

None of the four prevent paraphrase hallucination — that requires the AI client itself to ground in `get_section` and quote the original Norwegian. The stack covers what the tooling layer can cover.

**Architecture decisions for Sprint 9:**
- **Per-doc binary sharding** (Q1=A 2026-04-29). Rejected: monolithic `embeddings.parquet` or `lovverk/embeddings.sqlite` (would rewrite end-to-end on any sync, producing 200+ MB git blobs and burying real legal-text changes under embedding churn). Per-doc `.bin` files preserve git diff per-section semantics; ~200 MB total at 3072-dim int8 across 4500 docs is acceptable for a long-lived stdio process.
- **int8 quantization with per-batch scale** (Q2=int8). ~99% similarity preserved at 1/4 storage cost vs float32. Per-file scale (not corpus-wide) because section vectors within one act share a tighter magnitude distribution.
- **Brute-force `top_k_cosine`** (Q3=brute-force). Rejected: ANN index (faiss, hnswlib). At corpus scale a brute-force scan is ~50 ms per query — well within an interactive budget — and avoids the determinism risk plus extra ops complexity ANN indexes introduce.
- **Graceful key-missing degradation** (Q4=warn-and-degrade). Rejected: original eager fail-fast at server start. Only 1 of 12 tools needs the key; refusing to start the whole server over one optional dependency is user-hostile.
- **B-tier scope for `cross_references`** (Q5=B). Canonical slugs only. Descriptive name resolution (*"i lov om X"* → looking up `skatteloven-sktl` from a free-text title) deferred as a possible C-tier follow-up; `validate_citation` remains the off-ramp.
- **Bounded-window slug resolution with owner-trim** (Q6=bounded+owner-trim, decided 2026-05-06 after Codex round-1 on PR #50). Each `§` match's slug-resolution window is bounded by surrounding `§` matches AND further trimmed when the next `§` has a slug-before-`§` owner. Without owner-trim, a body like *"Se § 5-13. Etter annen-lov § 9-3."* resolves § 5-13 to `annen-lov` because that slug falls inside § 5-13's AFTER-window even though it clearly attaches to the next § 9-3.

**Sprint 9 eval retrofit closeout (PR #55 → #57, MERGED 2026-05-07 → 2026-05-08).** A three-PR sequence covered the eval-suite side of the Sprint 9 work:

- **Phase 1** (PR #55) added `semantic_search` and `verify_quote` dispatch to the deterministic eval runner, retrofitted 7 of the 8 `reveals_gap: no semantic search` scenarios to call `semantic_search` (one — `kari_009` — kept a different gap, retargeted to "no local-regulation or cadastral coverage"), and routed the synthetic corpus through the real `OpenAIEmbedder` so per-doc `.bin` files are written byte-identical to production.
- **Phase 2 lite** (PR #56) added an opt-in `--llm-driven` runner that spawns `claude -p` per scenario, reads the `stream-json` event stream, and translates `tool_use` / `tool_result` events back into `ToolCallResult` so existing success criteria apply unchanged. Codex round-1 caught two correctness bugs (nonzero claude exit silently passing once a tool call was parsed, and unexpected MCP `is_error: true` not failing the scenario like the deterministic runner does) — both closed before merge.
- **Phase 3** (PR #57) added the **Frida** persona — a senior legal-affairs journalist whose editor refuses AI citations — with 10 anti-hallucination scenarios that exercise `verify_quote`, `cross_references`, and `validate_citation` end-to-end. `EXPECTED_PERSONAS` bumped 8 → 9. Synthetic skatteloven § 6-1 body extended to reference one valid (§ 5-1) and one deliberately broken (§ 999-99) cross-reference so `frida_009` has a real fixture target.

**First real LLM-driven Opus baseline (2026-05-08, ~$8 of subscription quota).** The first manual `--llm-driven --llm-model opus` run on the Frida suite produced **5 pass / 3 partial / 2 fail / 0 gap-revealed** (full report at `evals/results/2026-05-08-frida-opus-baseline.md`). Two findings worth keeping:

1. **The anti-hallucination stack caught a real Opus hallucination.** On `frida_010` Opus tried to read husleieloven `§ 9-6`, which does not exist in the synthetic act — and would have silently pasted that section id into the final answer. `get_section` raised `section '9-6' not found in 'husleieloven'; available: § 9-5, § 9-7, § 9-8`, the runner reported `unexpected get_section error` and the scenario failed the way it should. Without Sprint 9's tooling layer the user would have received a confidently fabricated citation. This is the production-fidelity signal the LLM-driven path was built for.
2. **Several scenarios over-specify the tool chain.** `frida_001` and `frida_007` went partial because Opus skipped `get_section` when it already knew the slug + section_id and went straight to `verify_quote`; the scenarios required `tool_called: get_section` mechanically. `frida_004` failed because Opus refused to call `validate_citation` on a slug-less `"§ 5-12"` and instead pushed back to the user for clarification — desirable production behaviour, undesirable test design.

The scenario-specs-too-rigid issue is **deferred to a separate "eval refinement" sprint** rather than bundled into Sprint 9. Sprint 9 is closed; eval refinement defines what "tool-chain tolerance" means before changing the success criteria so the next refinement does not just chase the current Opus snapshot.


Originally decided 2026-04-26 to keep `Settings.git_commit_mode` as a forward declaration. Implemented 2026-04-26 in Sprint 4 PR #17 (three modes wired); Sprint 5 PR #24 added per-act history bundling on top — see §12d for the chicken-and-egg with `git log --follow` that drives the post-Sprint-5 commit topology.

- **`per-document` (default)**: one commit per add / update / rename / remove with conventional-commit messages (`add(lov): skatteloven`, `update(forskrift): trafikkforskriften`, etc.), then a final commit bundling manifest + INDEX + per-act history (`sync: update manifest, index, and history`). Sprint 5 added the `, and history` suffix; the per-doc commits land first so history extraction can see them.
- **`single`**: one bulk docs+meta commit (`sync: N new, M changed, K renamed, L removed`) followed by a `sync: update history for N documents` follow-up commit. Two commits required because history extraction can only run after the docs commit lands (chicken-and-egg). Sprint 5 added the follow-up; pre-Sprint-5 single mode was a single commit only.
- **Migration override**: when any rename has `prior.slug is None` (Sprint 3 manifest with no slug field), the orchestrator forces a single bulk commit (`migration: rename N documents to slug-based filenames`) regardless of `git_commit_mode`, plus a `sync: update history for N documents` follow-up (same chicken-and-egg as `single` mode). This keeps the Sprint 3 → Sprint 4 transition as one auditable event in history rather than thousands of individual renames. User decision documented in conversation 2026-04-26 (option A — bulk migration commit); Sprint 5 added the history follow-up.

Sprint 5 also introduced a separate **Sprint 5 history migration** branch in `run_sync` that fires once on the first sync after PR #24 ships and emits a standalone `migration: generate history for N documents` commit before any regular sync work. Triggered when the corpus has prior current docs but no `<dataset>/history/` dirs. See §12d.

### Sprint 10 — Time-machine tools + PyPI distribution (2026-06 → 2026-07)

Three threads: git-history time-travel tools, consumer distribution, and maintenance tooling.

**Time-machine MCP tools (git-history "as of date").** `timetravel.py` (`git log --follow` + `git show <sha>:<path>`) backs three read-only tools no other corpus-MCP can match, since none version their corpus through git:
- `get_law_at(slug, date)` — an act's full Markdown as of a past date (B1).
- `list_law_versions(slug)` — dates of distinct content versions, oldest-first (B1).
- `diff_law_versions(slug, date_a, date_b)` — section-by-section diff between two dates (B2).
Tool count rose to **16**.

**Maintenance: `repair-embeddings` (PR #109, MERGED).** Flags docs whose stored vector count under-counts their current sections (flat acts rendering `§` at H2 produced zero vectors before a parser fix) by clearing `embedding_hash`; the next keyed `sync` re-embeds them via the Sprint 9 backfill. A one-time backfill of ~2,336 docs ran 2026-07-07.

**Consumer distribution — PyPI (PRs #110–#114).** lovspor became a PyPI-published tool:
- `lovspor fetch-corpus` (PR #112) — one command shallow-clones the corpus to `~/.cache/lovverk`; `lovspor mcp` auto-discovers that cache, so `--corpus-path` is now optional.
- PyPI-publishable packaging + OIDC Trusted-Publishing release workflow (PR #111); refreshed README consumer quickstart (PR #110).
- Released 0.2.0, then **0.2.1** (PR #114) after 0.2.0 shipped reporting itself as 0.1.0 — `__version__` now derives from `importlib.metadata` (single source of truth), guarded by a drift test.

**MCP tool-surface batch (PRs #62–#67, MERGED 2026-06-10 → 2026-06-11).** Logged retroactively during the 2026-07-12 currency pass; it shipped inside the Sprint 10 window but was never written down. Vectorized semantic search + O(1) point lookups (#62); grounded `semantic_search` results with a `min_score` floor (#63); input tolerance + error recovery for AI consumers (#64); the `list_sections` TOC tool (#65, tool count 14 → 15); >8k-token sections chunked instead of silently truncated (#66); production-dead delete/push helpers removed (#67).

### Sprint 11 — Code-review remediation wave (PRs #71 → #133, MERGED 2026-07-03 → 2026-07-12)

A four-part code review (pipeline, rendering, ops, embeddings/MCP) was run over the whole engine on 2026-07-03; its findings were tracked in an internal fix backlog and closed over ~60 PRs in ten days. This was a **hardening sprint, not a feature sprint** — no new MCP tools, tool count still 16. This entry records the decisions, not every fix; the PR list is the changelog.

**Renderer version stamp + self-healing re-renders (PRs #121, #122, #123, #125).** `RENDERER_VERSION` (currently 3) is stamped into every manifest record. A document whose stored `renderer_version` is older than the current one is re-rendered on sync **even when its XML hash is unchanged**, so a renderer bug fix heals the corpus without anyone hand-writing a migration. Three constraints fell out of §4's conservative-churn posture:
- The backfill is **self-limiting** (PR #121) — a version bump does not rewrite ~5,900 documents in one commit.
- Re-render migrations are **exempt from legal history** (PR #122). A re-render is an engine event, not a change in the law; letting it emit history events would pollute `history/<slug>.json` with non-legal churn.
- The manifest reader **tolerates unknown fields** (PR #125), so a corpus written by a newer engine never breaks an older MCP reader. The `renderer_version` rollout itself broke every older reader before this landed — the lesson is that additive manifest keys are only safe if readers are permissive first.

**Renderer correctness (PRs #72, #79, #82, #103, #104, #107, #108, #120, #126).** The block walk now fails loudly when it drops text (#72) rather than silently emitting a short document. Words no longer fuse across inline element boundaries (#79); Markdown-significant characters in law text are escaped (#82); tables render as GFM instead of flattening to mush (#103); footnotes and mixed articles render (#104); `§` headings at H2 in flat, chapterless laws are parsed and embedded (#107, #108); not-in-force markup (`futuretitle`, `futureLegalArticle`) is elided rather than published as if it were in force (#120); heading-div and bare-`<p>` blocks render, healing 34 previously-skipped forskrifter (#126).

**Pipeline durability (PR #128).** Manifest, document and history writes are atomic, so a crashed sync can no longer leave a half-written corpus. A per-member size cap on tarball extraction closes the decompression-bomb gap that the CVE-2007-4559 path-traversal guard did not cover.

**Upstream drift — tolerate and notify, not fail-loud (PRs #129, #130).** Decided 2026-07-11, user is the solo dev and there is no on-call.
- The `LovdataArchive` model used `extra="forbid"`, so **any additive field Lovdata shipped would take the nightly sync fully offline until a code deploy**. Switched to `extra="allow"`: unknown fields are kept in `model_extra`, surfaced through the parse path, and the nightly sync auto-opens (or updates) a GitHub issue — "Lovdata schema drift: unknown field X" — using the built-in `GITHUB_TOKEN`. Idempotent, so it cannot spam nightly. The pre-existing test that locked in reject-behaviour was **inverted deliberately**: this is a design reversal, not a bug fix.
- Documents Lovdata serves as an **error notice** rather than legal text are withheld from the corpus (PR #130) and tombstoned with a `removed_reason`, instead of being published as placeholder prose. Detection keys on the structural signal (a `class="errorMessage"` block in `<main>`), never on the notice's wording. Filtering happens at the top of the sync, before change detection, so every downstream mechanism behaves correctly without special-casing. Self-healing: if Lovdata later publishes the real text, the document re-enters the normal flow as `new`.

**Supply chain and CI (PRs #80, #91, #97, #99, #101, #105, #119, #132, #133).** Actions pinned to commit SHAs (#80); transitive deps bumped to clear 7 CVEs (#91); gitleaks wired into pre-commit (#97); CI matrix across Python 3.12 / 3.13 / 3.14 (#99); a keepalive workflow so GitHub stops auto-disabling the sync cron on repo inactivity (#101). The sync job holds two live secrets (`LOVVERK_DEPLOY_KEY`, `OPENAI_API_KEY`), so it now pins github.com's host key instead of harvesting it with `ssh-keyscan` — a scan trusts whatever answers — warns if GitHub rotates that key out of its published set (#132, #133), and installs **runtime deps only**: `--no-dev` on *both* `uv sync` and `uv run`, because `uv run` re-syncs and would otherwise put the dev group straight back (44 packages instead of 76). mutmut, ruff, pytest and pre-commit have no business sitting next to live secrets.

**Packaging (PRs #81, #124, #131, #132).** `pyyaml` declared as a runtime dependency (#81); `evals` no longer ships as a top-level wheel package (#131) — it collided with OpenAI's `evals` on PyPI and is repo-only tooling anyway, run via `python -m evals.runner`; the embeddings benchmark extra declared so the documented benchmark is reproducible (#132); released **0.3.0** (#124).

### Sprint 12 — Hosted MCP foundation: Streamable HTTP transport (2026-07-16)

First item of the [commercial pivot](roadmap.md): expose the existing sixteen read-only tools over the MCP Streamable HTTP transport. No tool logic changed. stdio stays the development path.

> **Direction superseded 2026-07-30 (ADR-0004).** The commercial pivot this
> sprint opened — a closed, paid Legal-AI product on a private engine — was
> rejected by the accepted ADR-0004 open-infrastructure ruling. The work
> itself stands unchanged: the HTTP transport now serves the hosted MCP
> endpoint under the open model, where auth/quotas are operational
> controls, not a business boundary. Historical record below is intact.

**The SDK dispatch finding that shaped everything.** mcp 1.27.0 calls a **synchronous** tool handler *inline on its single event-loop thread* (`func_metadata.call_fn_with_arg_validation` → `fn(**args)`; the only `anyio.to_thread` in the fastmcp package is in the resource path, never tools). The lowlevel server does start each request as its own task, but a blocking sync body never yields, so concurrent tool calls **serialize**. Consequences, both counter-intuitive:
- On stdio this is harmless and the reader needed no locking, which is why `CorpusReader` was correct as written despite documenting itself as single-session.
- On HTTP it means one slow call (cold `search_body`, a `semantic_search` embedding round-trip, a `git` subprocess) stalls *every* client. Verified before writing any lock — a lock alone would have guarded a race that could not yet occur.

**Offload tool bodies to worker threads.** In hosted mode each tool is registered as an async wrapper that runs the sync body via `asyncio.to_thread`. `functools.wraps` preserves `__wrapped__`, and FastMCP derives the argument schema through `inspect.signature` (which follows it) while deciding await-vs-inline from the callable itself — so the wrapper keeps the exact tool schema while becoming awaitable. Confirmed empirically against the SDK before adopting it; a bare `**kwargs` wrapper would have silently produced empty schemas for all sixteen tools.

**Thread-safety became necessary only because of the offload.** Once bodies run on threads (and once item 2 refreshes the corpus on a background thread), two callers can tear `_refresh_if_stale`'s cache reset — it stamps the new mtime *before* nulling the six caches, so a second thread sees the fresh mtime, skips the refresh, and reads a half-reset set — or each pay to build the same ~270 MB / ~200 MB index. Added a **reentrant** lock (the loaders re-enter it via `self.manifest`) guarding invalidation and every lazy build with double-checked locking. stdio behaviour is unchanged: one uncontended acquire per call.

**Locking the four index caches was not enough — the per-doc caches needed an epoch guard (Codex, PR #139).** `_doc_bodies` and `_section_ids_cache` were left lock-free on the argument that their races were benign: single dict ops are atomic under the GIL and nothing iterates them. That reasoning was wrong, because the hazard is not corruption but **staleness across a refresh**. A reader that starts `_read_stripped_body` before a refresh, and finishes after it, writes pre-refresh text into the *post*-refresh cache; every later caller is then served the superseded legal text until the next refresh. Reproduced deterministically (pause the read, refresh, resume → `_doc_bodies["skatteloven"] == "OLD"`), and pinned by a regression test.

The fix is a monotonic `_epoch`, bumped inside the same locked block that drops the caches. Anything computed off-lock snapshots the epoch first and writes back only if it has not moved; a mismatch discards the value and costs one re-read. The alternative — holding the lock across the read — was rejected: an act can be ~1 MB, so stripping it under the lock would stall every other tool call and undo the offload the transport exists for. The lesson generalises: for a cache behind an invalidation boundary, "is this write atomic?" is the wrong question; the question is "does this value still describe the corpus the cache now represents?"

**The epoch must be bound to the record, not snapshotted separately (Codex, PR #139 round 2).** The first epoch fix still resolved the record and *then* read the epoch:

```
record = self._find_current_by_slug(slug)   # record from generation N
epoch  = self._current_epoch()              # a refresh here => generation N+1
```

A refresh landing between those two lines yields a pre-refresh record stamped with the post-refresh epoch, so data derived from the old record — notably its `markdown_path`, which a refresh can repoint at a different file — passes the write-back guard and poisons the fresh cache. Guarding the *value* against the epoch is worthless if the *record* is not bound to it too. Resolution is now atomic (`_resolve_current` / `_lookup_current` return `(record, epoch)` under one lock), `_body_for_record` takes the epoch from its caller instead of reading it, and the free-floating `_current_epoch()` accessor was **deleted** — an epoch detached from a record is the footgun that produced this bug, so the API no longer offers one. Both rounds are pinned by regression tests that fail on the previous code.

**Warm the indices at startup — the lock created a new stall.** Holding the cache lock for the whole cold build means a trivial call racing a first `search_body` waits for the entire build. Measured against the production corpus: `corpus_status` took **1.60 s** (vs ~0.27 s warm) while a cold `search_body` held the lock. Hosted mode therefore builds the indices *before* accepting traffic; the same call then took **0.27 s** on a freshly booted server. Trade-off accepted: slower start, higher memory floor. Embeddings warm only when an embedder is configured (`semantic_search` is disabled without one, so ~200 MB would be dead weight). **stdio stays lazy** — a metadata-only client should not pay a 3-5 s startup for an index it may never touch.

**`HttpConfig` selects hosted mode.** Passing it to `build_server` implies offload + warm and carries the bind address (FastMCP configures its transport-security allowlist from the constructor host, so it cannot be set after the fact). Bundling them also keeps `build_server` within the four-parameter limit (§ code rules).

**Security posture — improving, not complete.** Bearer-token authentication (revocable per-credential tokens), per-credential rate limiting, and quotas are enforced. **TLS is deployed** (`deploy/digitalocean/` — Caddy terminates TLS upstream, automatic Let's Encrypt), live since 2026-07-18, so an HTTPS endpoint now exists. **Self-service OAuth shipped 2026-07-21** (WorkOS AuthKit as the authorization server, lovspor as resource server) but is **not enabled on the hosted instance**, which stays in opaque-token mode; **usage metering remains absent**. *(Update 2026-08-02, verified against production: the AuthKit pair IS configured on the hosted instance — `/.well-known/oauth-protected-resource/mcp` serves RFC 9728 discovery and both credential modes (opaque tokens + WorkOS OAuth) are active; the opaque-token-only statement is superseded. Anonymous requests still return 401; metering still absent. See `docs/mcp.md` §Streamable HTTP transport.)* *(**Superseded 2026-09-26 — owner decision, #343:** the 2026-08-02 update above no longer describes production. The hosted instance runs **opaque-token mode only**; the AuthKit environment variables there are **intentionally empty** (observed 2026-09-17 in #343: `/.well-known/oauth-protected-resource/mcp` returns 404, and `LOVSPOR_AUTHKIT_DOMAIN` / `LOVSPOR_PUBLIC_URL` are present with empty values, which counts as unset, `docs/mcp.md` §Authentication). This is intended, not a lost configuration, and AuthKit is not to be restored. Self-service OAuth remains a supported feature of the code for anyone who sets the AuthKit pair on their own instance.)* *(**Superseded 2026-09-30 — owner decision, reverses #343:** hosted OAuth is enabled again, alongside opaque tokens. Observed 2026-09-30: `GET https://lovspor.no/.well-known/oauth-protected-resource/mcp` returns 200 with `resource` = `https://lovspor.no/mcp` and the AuthKit domain as authorization server; a Claude.ai custom connector (OAuth, Dynamic Client Registration) connected and called `search_laws`, and a ChatGPT developer-mode connector (OAuth) connected and returned arbeidsmiljøloven § 1-1. Two WorkOS-side requirements surfaced on the way back: DCR must be enabled, and the MCP resource `https://lovspor.no/mcp` must be defined and set as default, because lovspor refuses a JWT whose audience is not `LOVSPOR_PUBLIC_URL` (`src/lovspor/workos_auth.py`) — a stale default resource naming the retired personal domain made Claude.ai fail with "Authorization failed". The 2026-09-26 paragraph above is kept as history. Metering is still absent.)* Because the app transport is plaintext HTTP, a bearer token on an exposed port is cleartext on the wire and replayable — so `mcp-http` binds `127.0.0.1` by default and must stay behind a TLS-terminating reverse proxy (Sprint 12 item 3). `/healthz` and `/readyz` are unauthenticated by design (FastMCP `custom_route` bypasses auth) and deliberately cheap — readiness stats `manifest.json` rather than parsing it or shelling out to git, so a probe loop cannot stall the loop. Richer freshness stays behind `corpus_status`.

**Hosted deploy shape (decided 2026-07-18).** The first hosted target is a **$12 DigitalOcean droplet** (2 GB / 1 vCPU), sized from measurement: the warmed reader is **~672 MB steady / ~1.24 GB peak** on the real corpus (85,426 sections × 3072-dim int8), so 1 GB OOMs on the startup warm while 2 GB fits with headroom — the unit caps `MemoryHigh=1400M` / `MemoryMax=1700M`. **TLS terminates in Caddy** (automatic Let's Encrypt) in front of the localhost-bound app, chosen over nginx+certbot because auto-HTTPS on a clean public box is one file and zero cron; the recipe documents the nginx variant for parity with the existing izabela213 stack. The app checkout is private, so provisioning uses a **read-only deploy key** and pins GitHub's published host key (never `ssh-keyscan`), mirroring the sync job's posture. **Not chosen:** AWS (Lightsail ties on price but adds no benefit at this scale; EC2 costs more and adds ops surface) and the shared izabela213 box (4 GB, zero swap, recurring OOM — the wrong home for a product endpoint). Full recipe + runbook in `deploy/digitalocean/`.

**Packaging.** `starlette` and `uvicorn` were already unconditional `mcp` requirements; declared explicitly since the HTTP entry point imports starlette and runs uvicorn directly — same "declare what you import" reasoning as `pyyaml` in PR #81.

## 12b. Slug-based filenames (Sprint 4)

Decided 2026-04-26. Markdown filenames in `lovverk/lover/` and `lovverk/forskrifter/` use a human-readable slug derived from the law's `short_title` (Lovdata's official kortform), not the opaque `nl-YYYYMMDD-NNN` doc_id from the source XML.

Slug derivation: `short_title` → strip-bracketed `title` → `doc_id` (last-resort fallback). Lowercase, hyphenated, Norwegian Unicode (`æøå`) preserved. Collisions resolved deterministically by `resolve_collisions` (sort by doc_id, append `-2`, `-3`, …).

Collision resolution runs per dataset, so a lov and a forskrift can still share one slug (`bergverksordning-for-svalbard`, issue #243, 2026-09-23): the MCP slug index reports such a slug as ambiguous and names both candidates rather than picking a winner.

The Lovdata stable id stays in the manifest as the dict key and in the rendered file's frontmatter as the `id` field. Cross-reference is preserved.

Why slug not full title:
- Length: full titles are 60–90 chars; slugs are 10–25 chars.
- Norwegian convention: laws are referred to by their kortform (`Skatteloven`, `Opplæringslova`) not the full descriptive title.
- Filesystem and URL ergonomics: shorter is better in directory listings, terminal prompts, and URL bars.

Why preserve Norwegian Unicode (`æøå`) instead of ASCII transliteration:
- Native Norwegian readers expect the real letters; `opplæringslova` is the law's name, not `opplaeringslova`.
- GitHub UI renders Unicode correctly; modern URL handling supports it.
- AI ingestion (RAG) handles Unicode without issue.

Length cap (added 2026-04-27 after first scheduled migration sync crashed):
- Slugs are capped at **200 UTF-8 bytes**. POSIX NAME_MAX is 255 bytes; we reserve 55 bytes of headroom for `.md` (3) + collision suffix `-99` (3) + future filename conventions.
- ~1009 of 4522 documents (22%) have `short_title: null` and fall through to the `title`. ~96 of those titles exceed 200 bytes (longest 428 chars), mostly EU implementation forskrifter with names like `Forskrift om gjennomføring av kommisjonsforordning (EU) …`. Without the cap, slug+`.md` overflows NAME_MAX and `pathlib.write_text` raises `OSError: File name too long`.
- Truncation prefers a hyphen boundary when one exists in the byte-truncated prefix. For the theoretical case of a single token longer than 200 bytes with no internal hyphen (not observed in real Lovdata data — every legal title has spaces that become hyphens during slugify), the raw byte-truncated form is returned. Behavior is well-defined and tested.
- Collisions induced by truncation are resolved by the existing `resolve_collisions` (`-2`, `-3`, …).
- Codex did not catch this in PR #17 review because all unit + integration tests used synthetic titles ≤50 chars. Lesson captured in §9b (property-based testing now in place).

## 12c. INDEX.md per dataset (Sprint 4)

Decided 2026-04-26. Each dataset subdirectory in `lovverk` now has an auto-generated `INDEX.md` listing every `current` (non-tombstoned) document sorted alphabetically by slug:

```
# Lover

_4521 current documents_

- [polititjenestepliktloven](polititjenestepliktloven.md) — Lov om tjenesteplikt i politiet [polititjenestepliktloven]
- [skatteloven](skatteloven.md) — Lov om skatt av formue og inntekt (skatteloven)
- ...
```

The INDEX adds discovery on top of the slug-based filenames: a human or AI can browse one file to see the entire corpus rather than scrolling 4500 entries in the GitHub directory listing. Updated on every non-noop sync (committed alongside the manifest in per-document mode, or bundled in the bulk commit in single/migration mode).

## 12d. History generation in sync (Sprint 5)

Implemented in PR-B 2026-04-27. The orchestrator generates per-act history (`history/<slug>.json` source-of-truth + `history/<slug>.md` derived view, see §12b for the directory rationale) for every doc that changed in the current sync. Manifest records gain `total_changes` and `last_changed` so future MCP-style queries can sort and filter without loading every history.json.

**Commit topology** (chicken-and-egg constraint: history reads `git log --follow`, which can only see commits that already exist):

- `per-document` mode (default): per-doc commits land first, then history is generated, then one final commit bundles manifest + INDEX + history (`sync: update manifest, index, and history`). Single final commit, matching user decision Q1 = same-commit (2026-04-27 chat).
- `single` mode: docs+meta commit first (the "single" semantic, unchanged), then a follow-up commit `sync: update history for N documents`. Two commits required.
- Sprint 4 migration override: rename + meta commit first, then history follow-up. Same two-commit pattern as single mode.
- Sprint 5 standalone migration: when the corpus has prior current docs but no `<dataset>/history/` dir, `run_sync` first emits `migration: generate history for N documents` BEFORE any regular sync work. Triggers once on the first sync after PR-B; subsequent syncs see populated dirs and skip.

**Frontmatter is intentionally untouched.** Sprint 5 metadata lives only in the manifest and in `history/`, never in `<slug>.md`. Adding `last_change_commit:` to per-doc frontmatter would force a one-time re-render of all 4522 docs (false-positive change). User decision Q2 = 2b (2026-04-27 chat).

**Tombstones are skipped.** Docs with `status: removed` are not given a `history/` file in this sprint — `git log --follow` on a deleted file returns empty without `--all`, and reconstructing via `--all` would expand scope. User decision Q3 = A (2026-04-27 chat). Documented gap; revisit when researchers ask for "what happened to this law before it was deleted".

**Performance.** Sprint 5 migration is sequential: one `git log` subprocess per current doc (~50 ms each × 4522 docs ≈ 4 minutes). Within the GitHub Actions 30-minute workflow timeout. User decision Q4 = sequential (2026-04-27 chat). If this becomes a bottleneck, a follow-up PR can batch via `git log --all --name-only` over the whole repo and bucket by file.

**Partial-failure risk on Sprint 5 migration.** If the migration crashes mid-bulk-write, the dir exists but only some docs have history.json. The detector (`_needs_sprint5_history_migration`) only checks dir presence, so the migration will not auto-retry on the next sync. Acceptable for a one-time event; if it ever fires in production and fails midway, manual rerun or a strengthened detector that checks per-doc presence is the recovery path.

## 13. Naming

Norwegian, deliberately:
- `lovspor` = "law trail" (track of changes in law)
- `lovverk` = "body of laws" (existing Norwegian legal term)

Both 7 letters, both start with `lov`, ship visibly as siblings.

## 14. Known open items

Open items (current):

- **Embeddings-backfill partial-failure recovery** — `_run_sprint9_embeddings_migration` writes every `.bin` sidecar in a loop and commits once at the end. A crash mid-loop leaves written-but-uncommitted sidecars in the corpus worktree, and the sync aborts on a dirty corpus tree by design (PR #73), so recovery is manual cleanup. Same shape as the Sprint 5 partial-failure item below. Note the *detection* side is sound: `_embedding_is_stale` compares the recorded `embedding_hash` against the doc's `xml_hash` rather than merely testing that the `.bin` exists (PR #75), so once the tree is clean the re-embed is correctly re-queued.
- **The `eu_basis` migration would absorb a same-day upstream content change** — `_run_sprint8_eu_basis_migration` re-renders each current doc from the *upstream* document unconditionally (that is the point: the frontmatter gains a field even when `xml_hash` is unchanged). If a doc's upstream XML *also* changed on the day the migration fires, that real legal change is written inside the bulk `migration: backfill eu_basis for N documents` commit instead of surfacing as its own `update(...)` commit — and re-render migrations are exempt from legal history (PR #122), so the change could go unrecorded in `history/<slug>.json`. **Latent, not live**: the migration is gated on `eu_basis is None` and has already fired in production. It matters only as a design constraint on the *next* migration of this shape — a hash compare against the prior record would let a same-day content change fall through to the normal flow.
- **Mutation baseline still pending an authoritative full rerun.** Codex's PR #23–#29 reviews ran fresh mutmut snapshots but stopped them mid-flight to keep the working tree clean (mutmut mutates files in-place). Latest non-final snapshot from PR #29: 851 / 1299 killed, 357 survived, 91 untested. The §9a revisit trigger of 250 survivors is still exceeded but the count remains non-authoritative until a clean full run completes. Next Codex pass on a Sprint 8+ PR should include a cache reset and a fresh authoritative score before any §9a re-evaluation.
- **Bracket-stripping in `short_title`** — `derive_slug` strips bracketed content from `title` (e.g. `(skatteloven)`) but not from `short_title`. Lovdata's short_title for some acts includes parenthesized abbreviations like `Skatteloven (sktl)`, so the slug becomes `skatteloven-sktl` rather than `skatteloven`. Acceptable but slightly verbose. Changing this would force another slug migration on the corpus, so only worth doing if researchers ask.
- **Sprint 5 partial-failure recovery** — `_needs_sprint5_history_migration` only checks for the presence of `<dataset>/history/`, not that every current doc has a populated history file. A migration that crashes mid-bulk-write would not auto-retry on the next sync. Acceptable for a one-time event; recovery is manual rerun or a strengthened detector. See §12d.
- **Sprint-5 mixed-bulk-commit ambiguity** — `_classify_bulk_sync` cannot distinguish a deleted file from an in-place shrunken update inside the same bulk commit using `--numstat` alone. Deletes mixed with updates are classified as updates. Bounded to legacy bulk-mode commits (post-Sprint-4 default is per-doc, never goes through this branch). Full fix needs `--name-status` parsing; deferred unless real lovverk history shows the misclassification mattering.
- **Orchestrator branch coverage at 97%** — Sprint 5 PR-B added several new branches (commit-mode dispatch, history follow-up, Sprint 5 migration trigger) without proportional integration coverage. Codex flagged but did not classify as a bug.
- **Stale `uvx` cache after lovspor pushes (operational gotcha)** — **Superseded 2026-07-14:** the commercial pivot withdrew the PyPI releases and took the engine private, so the *prefer `uvx lovspor` / `pip install lovspor`* advice no longer holds — there is no PyPI package to prefer. The current path is a local checkout run via `uv run --project /path/to/lovspor lovspor …` (see [`roadmap.md`](roadmap.md)), so the git-source cache gotcha is again the relevant failure mode. *(Direction note 2026-08-02: the private-engine state this supersession describes is itself historical in direction — ADR-0004's accepted open-infrastructure ruling re-opens the engine; the local-checkout advice stays current until that publication lands, see `docs/publication-plan.md`. (Closed 2026-08-03: publication landed — the engine is public and `0.4.0` is on PyPI, so the versioned-install advice in the original note is current again: prefer `uvx lovspor` / `pip install lovspor`; the git-source cache gotcha below is once more the legacy-install case only.)* *Original note (historical): Largely obsolete since the 0.2.0 PyPI release: prefer `uvx lovspor` / `pip install lovspor`, which are versioned and immutable. The gotcha below applies only to legacy `--from git+...` installs.* Adopters who configured the MCP server via `uvx --from "git+https://github.com/.../lovspor.git" lovspor mcp ...` may continue to see an older lovspor build after the upstream main moves, because `uvx`'s git-source cache does not refresh aggressively. Diagnosis: call `corpus_status()` and check whether the `schema_compatible` field is present. If absent → cached pre-PR-#29 build is in play. Fix: `uvx --refresh --from "git+..." ...` once (or `uv cache clean lovspor`) and restart the MCP client. Worth a one-line note in `docs/mcp.md` Troubleshooting if a real adopter reports it.
- **PR-merge follow-up branch detection** — discovered during PR #29: when a PR has Codex-reviewed follow-up commits after the initial "No findings", a squash-merge of the PR deletes the source branch on origin; any subsequent push to the same branch name silently creates a new orphan branch and re-triggers Codex without ever connecting back to a PR. We almost shipped Sprint 7 with the schema-detection invisible because of this. Mitigation: after a squash-merge, **always** verify a follow-up branch's existence via `git ls-remote origin <branch>` before assuming a re-Codex-pass means the work is on main. Worth automating into the PR-merge skill flow.
- **Change-detection is blind to inter-element whitespace the renderer treats as significant** — `hash_normalized_xml` parses with `remove_blank_text=True`, so an upstream change that alters ONLY whitespace-only nodes between elements (`<strong>a</strong><em>b</em>` → `<strong>a</strong> <em>b</em>`) yields the same hash and triggers no re-render. The renderer parses with `remove_blank_text=False` (PR #79) and DOES treat that inline space as significant, so the rendered corpus can drift from upstream for such a change. **Deliberately not fixed** (decided 2026-07-05): making the hash whitespace-sensitive flips it on every block-level indentation reflow Lovdata emits (`<root><a>` vs `<root>\n  <a>`), forcing a corpus-wide re-render — a direct violation of the conservative-churn posture (§4). A precise fix would have to replicate the renderer's inline-vs-block whitespace model inside the hash path (fragile, could still churn). The gap is bounded and rare — real legal amendments change text or structure, never inline spacing alone — and it heals forward on the doc's next content change. Verified empirically: strip=True collapses both the inline-space diff and the indentation reflow; strip=False separates them but re-hashes on indentation. Revisit only if a real upstream diff shows a whitespace-only rendering change being dropped.

Resolved during Sprint 11:
- ~~Dependabot PRs #2 / #3 / #4 followups~~ — every workflow action is now pinned to a commit SHA (PR #80); `sync.yml` carries `actions/checkout` v7.0.0 and `astral-sh/setup-uv` v8.3.2 (PRs #105, #119).
- ~~Not-in-force markup published as if it were in force~~ — `futuretitle` / `futureLegalArticle` blocks are elided rather than skipped or published (PR #120).
- ~~An additive Lovdata API field takes the nightly sync offline~~ — `extra="allow"` + auto-filed GitHub issue on drift (PR #129). See the Sprint 11 entry.

Resolved during Sprint 7:
- ~~Stale-corpus failure surfaces as silent empty results~~ — `corpus_status()` now flags both age-staleness and schema-staleness with a copy-pasteable refresh command. Validated end-to-end in Claude Code 2026-04-28.

Resolved during Sprint 6:
- ~~MCP server planned but not implemented~~ — shipped in PR #26 + #27. Validated in Claude Code with all four (later five) tools.
- ~~README "Early scaffold. Not functional yet."~~ — Status block rewritten to production reality in PR #27.

Resolved during Sprint 5:
- ~~Sprint 5 history layer planned but not implemented~~ — shipped in PR #23 + #24 (§12d). Production migration commit `0c40d0bf` populated history for all 4522 current docs.
- ~~Stale mutmut cache from Sprint 4~~ — Codex re-ran fresh snapshots in PR #23 / #24 reviews; current numbers reflect Sprint 5 surface.
- ~~Dependabot mutmut major bump~~ — `chore(dependabot)` in PR #20 added an `ignore` rule for `mutmut` semver-major updates (decisions.md §9 reasoning).

Resolved during Sprint 4:
- ~~Per-document commit mode deferred~~ — implemented in PR #17 (§12a).
- ~~First real production sync has not yet run~~ — ran 2026-04-26 (manual seed, 4522 docs) and 2026-04-27 (scheduled migration commit, atomic 4522 renames + manifest + INDEX).
- ~~`norsk_loven/` stale directory~~ — deleted from local disk 2026-04-27.
- ~~Slug NAME_MAX overflow on monster forskrift titles~~ — fixed in PR #18 (§12b, §9b).

Resolved during Sprint 3:
- ~~Duplicate commit `2def5a6`~~ — squashed away by PR #5 merge.
- ~~Deploy key not configured~~ — operator runbook in `docs/operations.md` §Deploy key setup; user confirmed the key is in place 2026-04-26.
- ~~`sync.yml` not added~~ — added in PR #16.

## 15. Open infrastructure — supersedes the commercial pivot (decided 2026-07-30)

Project-owner decision, reversing the closed-product direction of 2026-07-14 (per this file's convention: the pivot entries in §12 Sprint 12, §14 and `roadmap.md` stay as history; this entry supersedes their strategy content).

The accepted direction is **open infrastructure**:

- `lovspor` — engine **public under MIT**; independently runnable end to end (sync, render, MCP) without any hosted service.
  **Licence superseded 2026-08-12 — the engine is AGPL-3.0, see §18.** "Public and independently
  runnable" is unchanged; only the licence is.
- `lovverk` — corpus **public** under its existing NLOD 2.0 + CC0 boundary (unchanged).
- The hosted MCP endpoint is an **optional operated access layer**. Its authentication, quotas and rate limits are operational controls on one deployment, not a business boundary around the engine.
- Optional paid operational services (managed hosting, support, integration) are permitted, but they must not make the open core artificially incomplete or impractical.

Current state vs direction (2026-08-02): GitHub visibility of `lovspor` is still **PRIVATE** — a temporary implementation-state mismatch while publication-readiness work completes, tracked in `docs/publication-plan.md`. The withdrawn PyPI releases (`0.2.0`–`0.3.0`) have not returned; whether PyPI publishing resumes is an open decision (`docs/releasing.md`).

**Closed 2026-08-03 — the paragraph above is history, not current state.** The repository is **PUBLIC** and PyPI publishing **resumed**: `0.4.0` shipped via Trusted Publishing, so the open question is answered and the implementation-state mismatch is gone. The withdrawn `0.2.0`–`0.3.0` stay permanently burned — PyPI never reuses a filename ([`releasing.md`](releasing.md)). Recorded here in 2026-08-06 after a review found this entry still describing the closed state.

---

## 16. LLHB — deterministic hallucination benchmark (decided 2026-08-05)

Project-owner decision. **LLHB v1 (Lovspor Legal Hallucination Benchmark)** is a new
self-contained study under `benchmarks/llhb/`: 250 frozen Norwegian-law cases
(bokmål), run against one flagship model per provider (Anthropic, OpenAI, Google) in
two conditions — control (no tools) vs treatment (Lovspor tools over a local pinned
corpus) — measuring hallucinated statutory citations, fabricated quotes,
false-premise acceptance and post-retrieval hallucination.

Key rulings:

- **100% deterministic scoring.** No LLM-as-judge, no rubric, no jurist — consistent
  with the Phase 3 doctrine in `docs/publication-plan.md`. Semantic/interpretive
  metrics (unsupported-claim grounding, misrepresentation of retrieved text) are
  future work, not part of any v1 score.
- **Quote-free dataset.** Statutory text never enters this repo; quotes are stored as
  corpus coordinates (slug, section_id, occurrence, char span, hash) and materialized
  from the pinned lovverk commit at evaluation time. Fabricated trap quotes are stored
  verbatim (not statutory text).
- **Freeze before first model call**: lovverk SHA + manifest `generated_at` + lovspor
  SHA + canonical-JSONL SHA-256 + tag `llhb-v1-freeze`; errata-only changes after;
  dataset published only together with results (contamination control).
- **Distinct from `evals/`** (which asks "if the correct tools are invoked, do they
  behave correctly?"; LLHB asks "does a real model hallucinate less with Lovspor?")
  and **distinct from the Phase 3 staleness benchmark** (temporal anchoring; not
  replaced, not consumed).
- Methodology ADR: notebook `ADR-0007` (Accepted 2026-08-05; authorizes the
  deterministic methodology only — explicitly no LLM-judge, no jurist, no
  legal-correctness benchmark). Specs: `benchmarks/llhb/`
  (`METHODOLOGY.md`, `SCORING.md`, `FREEZE.md`, `DECISIONS.md`, `schema/`).

---

## 17. Planned commercial layer dropped (decided 2026-08-06)

Project-owner decision, closing the last forward-looking remnant of the 2026-07-14
commercial pivot: **the planned commercial layer (billing, subscriptions, paid
self-service accounts) is dropped.** The hosted MCP endpoint stays a **free,
operator-provisioned convenience** on top of the open engine — its auth and quotas
remain operational controls on one deployment, exactly as §15 framed them, not a
paywall. `roadmap.md` Sprint 12 item 8 is struck accordingly; the historical pivot
records stay as history.

## 18. Engine relicensed MIT -> AGPL-3.0 (decided 2026-08-12)

Project-owner decision, superseding the licence clause of §15 (and the MIT mention in the
2026-08-02 "Current state" note in §1). Everything else in §15 stands: the project is still
open infrastructure, the corpus boundary is unchanged, the hosted endpoint is still an
optional operated access layer.

**The engine is licensed AGPL-3.0.** `LICENSE`, `pyproject.toml` and `README.md` were
updated together in `29178b640`. Versions up to and including commit `632dae8` were
published under MIT; everything after is AGPL-3.0. The `lovverk` corpus is unaffected — the
legal text stays NLOD 2.0 and the corpus structure CC0.

Rationale, from the relicense commit itself: *"the MIT choice at the public flip was an
unexamined default, not a decision."*

Per this file's convention the MIT sentences in §1 and §15 stay as history; this entry is
what supersedes them.

## 19. An extractor bump carries a standing approval on byte-identical rendering (decided 2026-10-08)

Project-owner decision, given in chat on 2026-10-08 (*"jeśli jest identyczny to tak"*),
amending the approval rule of `lovspor promote migrate` (ADR-0016 4e, PR #594). Until
then a migration refused every promoted local regulation without an approval pinned to the
running `EXTRACTOR_VERSION`, so each bump asked the owner to re-approve every published
document even when nothing in it changed.

**The rule.** When an extractor bump leaves a promoted version's published rendering
byte-identical — same id, same `content_hash`, same Markdown bytes — the owner's standing
`approve` of that text, given at any earlier extractor, carries to the running extractor
with no new review. For the current version the bytes are the checkout's Markdown; for an
earlier version they are the Markdown its own commit published (git history). Any byte
difference still needs a fresh `promote approve` at the running extractor; a standing
`reject` or `hold`, a withdrawal, or no prior `approve` is refused as before. A fresh
approval at the running extractor wins over an older one: nothing is carried.

**Provenance stays honest.** A carry is not a review and is never recorded as one:

- `promotions.jsonl` gets a `carried` record per version (`approval`: the original
  `decided_at`, `extractor_version`, `reviewer_role` — no `decided_by`; `carried_at`,
  from/to extractor, `content_hash`, `basis: "byte-identical rendering"`).
- The published `promotion` block keeps the human approval's fields. Its `extractor_version`
  is the extractor the published bytes are current for — what it has meant since PR #594
  moved it on migration — and the new `approval_carried` block (`approved_at_extractor`,
  `carried_to_extractor`, `carried_at`, `basis`) says the review happened at another one.
  Absent, the approval was given at `extractor_version`. Keeping `extractor_version` at the
  running extractor is what lets `observe`, `backfill`, `local` and `batch` accept a carried
  approval exactly where they accept a fresh one; they read the carry from the log
  (`DecisionLog.carried`), never from the corpus, and every writer that promotes on a carried
  approval stamps `approval_carried` from that carry (PR #601 fix: backfill first wrote such a
  version as if reviewed at the running extractor).

**Extractor 16 (2026-12-14): pypdf 6.21.4 -> 7.3.1, fontTools 4.67.0 -> 4.69.1.**
Measured before the bump with `promote migrate --dry-run` against the lovverk checkout:
28 of the 29 published local documents read byte-identically under 16; the dry run
refuses none of them. One reads another text: `lk-5059-4d485d1816b3` (Orkland, feie-
og tilsynsgebyr, an observed PDF), where pypdf 7 joins words pypdf 6 split
(`sannsyn ligheten`, `op pstå`, `el ler`) and drops the space before commas. The note
first said it was a new version for the owner's approval and `promote backfill`; that was
wrong. `backfill` refuses a version not extracted at the running extractor, and `local`
refuses a version first observed no later than the current one, so no command could
write it (#1349).

**Re-reading the same source bytes (owner decision 2026-12-15, #1349).** When the
running extractor reads a promoted document's archived bytes as another text, that is
neither a new version (nothing was amended; the bytes were observed once) nor a
migration of the same text. The owner reads the new text with `promote preview`, approves
it at the running extractor, and `promote migrate --authority … --slug …` re-reads the
document in place: same version number, provenance and observations; new text,
`content_hash`, Markdown, evidence sidecar, manifest record and audit. This narrows ADR-0016
4e ("a migration never rewrites a document") for this one case. It is allowed only for one
named document (never inside a run over every document), only on a fresh approval of
exactly the new text, and only for a document with one promoted version. The commit,
`migration(lokal-forskrift): re-read …`, is no history event. Rejected: a version 2 first
observed at version 1's instant, which would show an amendment that never happened, and
leaving the document at the old extractor, which freezes it, since `observe` and
`backfill` refuse it from then on.

## 20. A received Lovdata print is split by its own structure (decided 2026-10-28)

**Context.** Checking PR #635 against Røros's answer (43 documents at the time, 45
now), 22 were held by the anchor rules of `promotion/anchors.py`: 16 `no_body` — older
verneforskrifter and kgl.res. decisions set in sections `I`, `II` or points `1.`, with no
`§ 1` or `Kapittel 1` at all — and 6 `no_title` — a title that does not open with
"… forskrift om/for …" (`Renovasjonsforskrift, …`, `Verneplan for … Vedlegg 1. Forskrift
om …`). About half of a typical answer could not be promoted (issue #636).

**Decision.** The anchor rules are a filter for the observed channel, where a website page
vouches for nothing: most captured pages hold no regulation (#332), and `§ 1` plus a
`forskrift` title are what tells one from a listing. A Lovdata print or Lovtidend PDF the
authority sent in answer to an innsynskrav is a regulation by provenance, and the print's
own structure says where it starts: its first published line is the title Lovdata states,
and the body opens at `§ 1` / `Kapittel 1`, else at the first bare roman numeral or `1.`
point, else right after the enactment lines. So the received channel gets its own splitter
(`fields.read_received_regulation`) for `lovdata_print` and `lovtidend` forms, and nothing
changes for an `authority_original` file or the observed channel. The title is kept
verbatim, `Verneplan … Vedlegg 1.` prefix included: observed, not normalised.
`EXTRACTOR_VERSION` moves to 13; the 23 Røros texts already extracted are byte-identical
under it, so their approvals carry (§19). Two stubs that name a phone number move from
`no_body` to `personal_data`, which is the right hold for them.

**Rejected.** Relaxing the shared anchors for both channels: that is a new decision about
what the observatory accepts at all, with a corpus-wide re-render behind it, for texts
whose provenance the website cannot vouch for.

## 21. Legal-time replay pilot from Norsk Lovtidend avd. I (proposed 2026-11-06, #744)

**Status:** pilot complete; ADR-0020 **accepted** by the owner on 2026-11-08 (lovspor-notebook PR #165,
merge `1f857f22`) as architectural direction only — phase 3 merged 2026-11-09/10 (#847 `fe93dca5`,
#848 `97f5f7fe`), closeout note `docs/research/legal-time-replay-phase3-closeout-2026-11-10.md`;
nothing is served, published or written into `lovverk`; serving, materialisation and publication each
need their own decision (ADR-0020 Decision 13). Phase 4 is tracked in #861 and waits for the owner's
rulings in lovspor-notebook #169–#173.

A bounded package `src/lovspor/legaltime/` reconstructs an act's provisions at a legal date by
applying the announced amendments from the `lovtidend-avd1` archives in legal-effective order:
`document.py` (one parser for both the announcement and the consolidated dialect), `instructions.py`
(a closed grammar of operation kinds; everything else is `unsupported` with its target named),
`commencement.py` (dates only from the amending law's `dateInForce` header, its own commencement
clause and the decisions citing it; `pending` for an undecided delegation, `unresolved` for
evidence outside the grammar), `replay.py` (future and pending events listed, never applied; an
inapplicable or undated operation marks its targets `unresolved`), `verify.py` (per-section verdicts
against the consolidated member and a two-way check of Lovdata's amendment notes against the
replay's events), `archive.py` and `run.py` (digest-pinned inputs, deterministic JSON report).

What it does not do, by design (#744, ADR-0002/0003/0009/0011/0012): no `lovverk` write, no commit
keyed on a legal date, no change to `get_law_at`, `recorded_at` or `valid_at`, no MCP tool, no
public JSON. The evidence (`docs/research/legal-time-replay-pilot-2026-11-06.md`, data under
`docs/research/data/legal-time-replay-2026-11-06-*.json`) is regenerated by
`lovspor ops legal-time replay` from the pinned archives; `tests/integration/test_legaltime_pilot.py`
reproduces it byte for byte wherever the archives are cached.

Hardening round (2026-11-07, same PR): commencement decisions are folded in publication order with
no precedence rule — agreement keeps `dated` and cites every source, disagreement or narrowing by a
later `Delt` decision is `unresolved`, and an unreadable decision unsettles what it could reach
instead of leaving it `pending`; a renumbering statement is applied only when the operation before
it already caused exactly that shift (`absorbed_by`), otherwise `unresolved`; an act-level problem
makes every section of that state `unresolved` in verification; term substitution is atomic. The
four evidence files were regenerated and every difference traced: added `host_section`,
`absorbed_by` and `act_level_problems` fields, renumberings now addressed to their section, and
second proofs where a decision agrees with the law's own clause.

Phase 2 (2026-11-07, branch `feat/744-phase2-stress`, note
`docs/research/legal-time-replay-phase2-2026-11-07.md`, report
`docs/research/data/legal-time-coverage-2026-11-07.json` from `scripts/legal_time_coverage.py`):
eight harder acts chosen by measured amendment count (utlendingsloven, straffeloven,
arbeidsmiljøloven, friskolelova, tvisteloven, merverdiavgiftsloven, naturmangfoldloven,
barnevernsloven). The closed grammar grew by counted sentence shapes only (delegation header
spellings, staggering and transitional sentences, commencement references, multi-law resolutions
read block by block, part lists and remainders in `Delt` decisions, part-scoped clauses, numbered
list items, new chapters, `(1)` ledd, `§ 6A-4` keys); an independent review of the diff found four
fail-open paths, each closed with a test. Result: 4 of 8 acts have a readable own commencement,
477 of 2,432 operations apply, 1,199 are unresolved on commencement, 324 instruction sentences are
unsupported and 337 unattributed, and **0 sections are proven** because every replayed state
carries act-level problems. The four pilot evidence files are byte-identical at every commit. The
next limiting factor is commencement at section granularity (partial own commencement, `Delt`
decisions with exceptions) and commencement stated in another act — a model decision for ADR-0020,
not a grammar extension. Nothing served, published or written into `lovverk`.

Phase 3 (2026-11-08, after ADR-0020 was accepted; note
`docs/research/legal-time-replay-phase3-2026-11-08.md`, evidence
`docs/research/data/legal-time-replay-2026-11-08-barnevernsloven.json`, coverage
`docs/research/data/legal-time-coverage-2026-11-08.json`; two PRs, part 1 grammar and structure
`feat/744-phase3-commencement` = PR #847, merged `fe93dca5`; part 2 per-unit commencement and replay
`feat/744-phase3-replay` = PR #848, merged `97f5f7fe`; both merged by the owner): commencement is modelled per legal unit (`baseline.py`: a default
timing plus units dated apart — a section, a ledd, a chapter under a part — folded in publication
order with Decision 6's rules: same day cited, different days `conflicting commencement decisions`,
an excepted unit keeps the header's state, an unreadable scope unsettles every unit); a commencement
sentence another dated instrument writes into the act is a statement about the act with provenance
naming both (Decision 5(d): straffelovens ikraftsettingslov dates straffeloven 2015-10-01); the
replay gates every dated operation on its target unit's effectiveness at D (`withheld`, ledd-level
flags, restructurings under a flag refused); the unit grammar (`units.py`) and scopes with
exceptions (`scopes.py`) read the decisions' own shapes; `REPLAY_VERSION` is `legaltime-replay-3`.
Measured: barnevernsloven dated 2023-01-01 less § 2-6 (pending) and § 15-7 fjerde ledd (2023-07-01),
states proven before and after each day; straffeloven dated 2015-10-01 by the 2015 statute, chapter 16
(2008-03-07 by resolution) `unresolved` as a Decision-6 contradiction; on the phase-2 set 6 of 8 own
commencements readable (was 4), 1,990 of 2,783 events dated (was 1,196 of 2,432), 1,107 applied (was
477), **0 sections proven** under the act-level blanket of Decision 7 (818 of 1,540 agree with the
oracle behind it, reported as `counts_before_blanket`, never as a verdict). Section renumbering stays
`unresolved` (Decision 7, Decision 13), which is why straffeloven's text does not pass 2008.

Closeout (2026-11-10, note above): the phase-3 evidence was reproduced from the pinned archives on the
merged tree (integration rebuild byte-for-byte; phase-1 evidence structurally identical modulo
`replay_version` and the additive fields; the eight-act coverage content-identical to the committed
2026-11-08 file). Four engine defects found during the reproduction are filed, none changes a verdict:
#856 (operations after an unrecognised intro inherit the previous act — 71 militær-straffelov
operations of lov/2015-06-19-65 § 4 attributed to straffeloven, 11 applied, hidden only by the
blanket), #857 (`_INFORMATIONAL` drops dated `Fra samme tid` sentences), #858 (unresolved-timing
unknown-target operations never reach the blanket), #859 (Decision 7's unattributed leg not
implemented). They are prerequisites of any blanket refinement. The five owner decisions phase 3
left open are filed in lovspor-notebook: #169 kap. 16 as a staged reading (a reservation in the
act's own commencement section), #170 section label lineage across renumbering, #171 applicability
statements are not commencement (arbeidsmiljøloven, naturmangfoldloven), #172 a part unit, #173
reach sets under Decision 7 (stricter-only, report-only, gated on #856–#859).

Phase 4A (2026-11-10, #861; note `docs/research/legal-time-replay-phase4a-2026-11-10.md`, coverage
`docs/research/data/legal-time-coverage-2026-11-10.json`; `REPLAY_VERSION` `legaltime-replay-4`): the
four engine defects are fixed without narrowing the blanket. An amendment block's act is bound only by
an intro that names it inside its own article; anything after an intro the grammar cannot bind is
unattributed, never inherited (#856: lov/2015-06-19-65 §§ 4–5, 216 operations of militær straffelov
and straffeprosessloven, 41 applied into straffeloven at `51c5d702`, now 0; an audit of every changed
attribution found 56 more operations that had inherited the wrong *other* act). A commencement-shaped
sentence with a date, exception or reservation is never dropped as informational (#857). Unresolved-
timing unknown-target operations (#858) and unattributed operations in effect at D (#859) are act-level
problems. Proven stays 0 of 1,540 phase-2 sections; the four phase-1 acts are unchanged in content.

Phase 4B (2026-11-10, #861; note `docs/research/legal-time-replay-phase4b-2026-11-10.md`, coverage
`docs/research/data/legal-time-coverage-2026-11-10-phase4b.json`, per-operation audit
`docs/research/data/legal-time-attribution-audit-2026-11-10.json`; `REPLAY_VERSION`
`legaltime-replay-5`): an intro outside the two canonical shapes binds its act only on a reproducible
evidence chain: a closed sentence shape, exactly one act cited by day, month, year and number in
the slot that names the amended act (never in a clause about another text), no amendment of an
amendment, and the member's own `changesToDocuments` header listing that act. A short
title alone is never an identity. A numbered list item led by an act citation closes the open block,
so it no longer inherits the act before it. Every one of the 410 changed attributions is classified:
380 source-proven (9 replacing a false attribution), 23 false attributions removed, 7 intro sentences
no longer counted as operations, 0 incorrect. Unattributed 1,392 → 175 (451 → 96 distinct), act-level
1,788 → 570; proven stays 0 of 1,540, the blanket is not narrowed, and the four phase-1 acts are
unchanged in content.

#872 (2026-11-11; note `docs/research/legal-time-replay-872-date-only-2026-11-11.md`, coverage
`docs/research/data/legal-time-coverage-2026-11-11-872.json`, audit
`docs/research/data/legal-time-attribution-audit-2026-11-11-872.json`; `REPLAY_VERSION`
`legaltime-replay-6`): a canonical intro (`INTRO`, `INTRO_SLIK`) citing an act by date alone binds
only when the member's own `changesToDocuments` lists exactly that date-only refid and no numbered
act of the same date (`attribution.header_proves`, shared with Phase 4B; a term-substitution list
item naming its act by date alone follows the same rule). Otherwise it closes the block and what
follows is unattributed. Fully numbered canonical citations bind as before. Of the
128 date-only operations in the eight acts' amenders, 77 header-proven are retained and 51 are now
unattributed (none was ever a coverage-act event). Unattributed 175 → 326 (96 → 147 distinct),
act-level 570 → 720; events, applied operations and every verdict are unchanged; proven stays 0.

## 22. Forarbeider: the simple publication path (decided 2026-12-12, #1311)

**Status:** decided by the owner on 2026-12-12 ([#1311](https://github.com/bartoszkobylinski/lovspor/issues/1311)). Supersedes, for the publication path only, the integrity ceremony that ADR-0025 (lovspor-notebook) and the owner decisions of 2026-12-07 ([forarbeider owner decisions §9](proposals/forarbeider-owner-decisions.md#9-owner-decisions-of-2026-12-07-binding)) required before any forarbeid could be published. ADR-0025's content decisions stay. The ADR register lives in lovspor-notebook; this entry is the record in this repository until the owner files the notebook ADR.

**Context.** The FC10 plan made the first publication depend on a ceremony: owner-signed policies and trust root (D6), automatic publication under signed limits (D11), the budget ledger, witness and pins (AR5, AR7, M9, M14), path A/B execution, the bot's attestation and the independent auditor (AR6), GitHub App and runner identity (AR7c), and a 1/day limit. None of it changes what is published; it guards how. A year of work produced no published file.

**Decision.**

1. Forarbeider are published into a `forarbeider/` folder of the lovverk corpus repository, next to `lokale-forskrifter/`, on the same pattern as local regulations (ADR-0016): published on the basis of åndsverkloven § 14, never under NLOD; the engine writes the files and **the operator commits** them; the engine never commits or pushes.
2. The content depth stays, and every publication must pass it: the D10 legal assessment, signed by the owner and bound by digest to the FC7 v2 decision and, by scope, to the exact document version; per-span rights and authorship decisions (FC5 A1, FC7 v2 / A2); privacy minimisation (only spans are rendered, and every one with silent privacy detectors); provenance (source page digests, manifest, decision and D10 digests in the front matter); source completeness (FC6 source axis `source_complete`).
3. Paused, kept in code and tests, not deleted: D6 multi-key policy signing and the policy trust root; D11 automatic publication; the AR1–AR3 release contracts, inventory, plan, quarantine and limits; the AR4 publication proposal, preparation and path A/B execution; AR5 anchors and the budget ledger (incl. M14 ledger v2); AR6 manifest signatures, attestation and the auditor; AR7 pins, GitHub protection checks, GitHub App and runner identity; the M9 witness; FC9 withdrawal v2 authorization and execution; the 1/day limit.
4. **Re-enable trigger:** a new written owner decision. Nothing re-enables the ceremony automatically, and files published on this path are not retro-attested by it.

**Consequences.**

- `lovspor ops forarbeider-publish` (`src/lovspor/forarbeider/simple_publish*.py`, `simple_d10.py`) takes one staged document directory, the owner-signed D10 record (A3, #1257) with any revocation records, and a lovverk checkout; it rebuilds the manifest and the FC7 v2 decision from the raw evidence, refuses anything incomplete, out of the D10 scope, bound to another assessment, with a privacy hit or not allowed by FC7 v2, and writes `forarbeider/documents/<document_id>.md`. The D10 record is verified with A3's `check_legal_assessment` and the D10 parts of `authorization_gate_v2` (record revocations, policy binding, coverage), never its `authorized` flag, against the engine-pinned trust root, which holds the owner's key since #1318.
- lovverk `main` is sealed (`LOVVERK_SEAL_REQUIRED`), so the operator's commit reaches it through a pinned owner change ([owner-changes.md](owner-changes.md)), which admits `forarbeider/` since [#1315](https://github.com/bartoszkobylinski/lovspor/pull/1315) (closing [#1312](https://github.com/bartoszkobylinski/lovspor/issues/1312)).
- The sync never writes, stages or deletes `forarbeider/` (`tests/integration/test_sync_keeps_forarbeider.py`).
- Integrity rests on Git history and the owner's account, as for `lokale-forskrifter/`; no witness or auditor detects a rewritten file.
- **Historical label (owner decision 2026-12-13).** A forarbeid to an act later repealed carries the label "Historisk dokument: Forarbeid til endringer i en lov som senere er opphevet (<act>, opphevet <dd.mm.yyyy>).", rendered after the notices from the structured front matter fields `historical_repealed_act` and `historical_repealed_on`; `normative: false` and the notices are unchanged. The facts are staged as `historical.json` beside `historical-source` (`simple_historical.py`), and the publish refuses a marking for another version, a source with another digest or one that does not name the act and the repeal date, or a cited D10 condition in another D10 text than the one the signed record binds (`assessment_text_sha256`). The record has no structured field for the condition, so a D10 that requires the label cannot be enforced from the record: a document staged without a marking gets none. The front matter carries `d10_assessment_text_sha256` (the D10 text digest the record binds) in place of the former `d10_assessment_sha256`, which repeated `d10_record_sha256`.
- **Labels for a new act and for a proposal not adopted (owner decision 2026-12-17, #1363).** A forarbeid to a new act later repealed carries "Historisk dokument: Forarbeid til en lov som senere er opphevet (<act>, opphevet <dd.mm.yyyy>)." (`historical_proposal: "new_act"` beside the two repeal fields). One whose proposal was not adopted, or was withdrawn by the Government, carries "Forslaget ble ikke vedtatt" (`historical_outcome: "not_adopted"`). Both are staged as `historical.json` with their own `record_type` (`forarbeider_new_act_marking`, `forarbeider_not_adopted_marking`); the second is refused unless its source names the proposition and holds the marking's `statement` word for word. Whether that statement means what the label says is read by the person who stages it. One marking per document: a document that needs two labels, or names two repealed acts, cannot be staged yet. The MCP tools state the label in every answer, and refuse a file whose front matter marks it but whose text carries no known label. The texts live once, in `lovspor/status_labels.py`.
- **Attachments as references (owner decision B, 2026-12-14, [#1311](https://github.com/bartoszkobylinski/lovspor/issues/1311#issuecomment-7709440202)).** A forarbeid with attachments is no longer refused as a whole: the main text is published, and each attachment is listed as a reference only (number, title, link to regjeringen.no), never its content. FC7 v2 allows a captured attachment as `attachment:reference` (`reference_only`) whatever the policy's attachment rules, so a D10 never has to cover it (`legal_assessment._coverage`); an uncaptured, unsupported or conflicting capture, an embedded figure and every other allowed attachment are still refused. `simple_publish` reads the references from the raw pages (`attachment_references.py`: numbered in reading order, the title the first link's text, `Vedlegg <n>` when it has none) and `render_published` lists them in front matter `attachments` and in a `## Vedlegg` list after the main text; a link outside `https://www.regjeringen.no/` is refused. A document without attachments renders byte-identically to before. The rettebrev half of decision B (publish the corrected version, marked as corrected) is not implemented yet: an `edition` reference still blocks under policy rules.
- MCP read tools (owner decision 2026-12-13, [#1320](https://github.com/bartoszkobylinski/lovspor/pull/1320)): the owner approves `list_forarbeider`, `get_forarbeider` and `search_forarbeider` (`src/lovspor/mcp_forarbeider.py`) and the ADD-ONLY changes they need: the G2 tool-list golden gains the three tools, G5 admits exactly `FORARBEIDER_TOOLS` instead of banning every tool name with "forarbeid", and G4 still holds (the module imports nothing from `lovspor.forarbeider`). The LLHB apparatus surface moves from v10 to v11 (18 to 21 tools); every existing tool and every earlier surface file (`benchmarks/llhb/runner/tool-surface-v1.json` to `-v10.json`) is kept, and no benchmark run may span the change.
- **Ot.prp. (owner decision 2026-12-14, [#1311](https://github.com/bartoszkobylinski/lovspor/issues/1311#issuecomment-7711005366)).** The first family-scope D10 covers law proposals: `prop-l`, `prop-ls` and `otprp`, the pre-2009 Ot.prp. The engine reads it from the slug `otprp-nr-<n>-<yyyy>-<yyyy>-` and the reference `Ot.prp. nr. <n> (<yyyy>-<yyyy>)` with a hyphen, the only shapes seen (Ot.prp. nr. 28 (2002-2003), id171771). Two old-document differences are handled: the chapter list is read in chapter-number order, because the source lists the bill before the tilråding while its paging runs in number order; and a content owner that differs from `DC.Creator` (a later ministry) leaves `ministry` unstated instead of refusing the page. A Prop. L or LS is still refused for both. The bill chapter's lettered items (`p.K-LOVBOKST` holding `div.K-PKT-LOVBOKST`) are extracted as `unsupported_structure` and `malformed_markup` gaps, so such a document is not `source_complete` and the simple path refuses it until the extractor supports that markup.
- Open follow-up: [#1322](https://github.com/bartoszkobylinski/lovspor/issues/1322), enforcing the historical label before unattended publication; the owner accepted the limitation for the manually reviewed first Prop. 9 L publication only (2026-12-13), with no new D10 schema now.
- **Innst. L, the second family (owner decisions O1–O5, 2026-12-18, [#1373](https://github.com/bartoszkobylinski/lovspor/issues/1373)).** Stortinget committee recommendations on law matters, read from the official API data.stortinget.no, through the same pipeline (identity, FC5–FC7, D10, the simple path, MCP), never a parallel system:
  - åndsverkloven § 14 is the basis for the copyright status of the text. NLOD is recorded as the licence of the API source, and the two are kept distinct.
  - The owner reads the first 10 documents, chosen across committees, minority positions, vedlegg and vote outcomes.
  - "Innstillingen ble ikke fulgt av Stortinget" is used only on evidence that the whole recommendation was rejected. Partial adoption and an undetermined status are separate states, and the case status alone proves nothing.
  - Every file and answer carries the notice «Dette dokumentet er en innstilling fra en stortingskomité, ikke vedtatt lov. Merknader og forslag uttrykker standpunktene til komiteen eller de medlemmene som er angitt i teksten. Stortingets endelige standpunkt må fastslås på grunnlag av vedtakene.»
  - Phase 1 covers sessions from 2016–2017 on, where the id's `l` suffix states the family. Phase 2 extends to 2009–2010. Innst. O. from 1998–1999 is a later family in the same system.
  - Vedlegg stay links. Authorship of a position is never guessed, and the source's attribution is kept in search hits and partial answers too. No MP personal data beyond what is needed. Linking uses the ADR-0017 crosswalk. An Innst. L never waits for its Prop. L. Every existing gate stays.
  - The engine reads the identity from `src/lovspor/forarbeider/stortinget_identity.py`: the id `inns-YYYYZZ-NNNl` and the stated "Innst. N L (YYYY–YYYY)" must agree. The corpus id is `stortinget-<publication id>`.
  - **Implemented (2026-12-19, #1373), nothing published yet.** `lovspor ops forarbeider-publish` takes an Innst. L on the same simple path as a Prop. L, renderer `publication-render/2` (a Prop.'s bytes do not move). Gap-as-omission is live for both families: an unsupported structure is omitted with the marker "[innhold ikke gjengitt — se kilden]" linked to the source page, and counted in `completeness`. Each file states the API URL and, when the case's typed reference gives it, the stortinget.no page (`stortinget_page_url`, C2). The MCP tools state the notice as `status_notice` in every answer about an Innst. L, `adoption`, `source_terms` and the links as fields of their own, refuse a file without the notice or whose label does not match its adoption, and show a snippet inside a paragraph with that paragraph's opening (C4a, [mcp.md](mcp.md#forarbeider-1311)). Coverage is counted per `document_type`. Publishing the first 10 waits for the signed D10 record and the owner's reading (C8).
- **Privacy clearance of a specific hit (owner decision 2026-12-19, [#1373](https://github.com/bartoszkobylinski/lovspor/issues/1373)).** The privacy detectors (`span_privacy.py`) are unchanged and still refuse any hit; there is no word allowlist and no global switch. A hit the owner judges a false alarm (Innst. 4 L 2016–2017 «fagforening» in tax law, 257 L «genetiske» on wolves, 296 L biotechnology terms, 118 L «seksuell orientering») passes only under an owner-signed `forarbeider_privacy_clearance` record (`privacy_clearance.py`): one `document_id` and `version_id` (FC6), every hit listed by `entry_id`, `detector`, the exact matched `terms` and the entry's `text_sha256`, the owner's `reason`, `decided_on` and `signed_at`, signed in the policy namespace with the owner key and verified against the engine-pinned trust root (a listed, unrevoked key inside its window at signing and at the check). The publish takes it from the staged directory (`privacy-clearance.json` and its `.sig`) only when it lists the version's current hits exactly: another version, a missing, changed or extra hit, a bad signature or an expired or revoked key refuses as before. A span FC7 held back only for a cleared hit, with its rights rule matched and its class covered by D10 through an allowed entry, is then published unchanged; a clearance never removes or alters text, and a gap's text is never published. The front matter names `privacy_clearance_sha256`. Commands: `policy privacy-clearance-prepare` and `policy privacy-clearance-verify` ([forarbeider-owner-signing-key.md](forarbeider-owner-signing-key.md#clear-a-privacy-false-positive)). Unattended publication stays blocked by [#1322](https://github.com/bartoszkobylinski/lovspor/issues/1322) where it applies.
- **Verified official quotations, origin from Norsk Lovtidend (owner decisions 2026-12-22, [#1391](https://github.com/bartoszkobylinski/lovspor/issues/1391), variant D).**
  1. Publishing proofs of a quotation's **origin** from Norsk Lovtidend avd. I 2001–2025 in the front matter, with identifiers, digests and the source's attribution (Norsk Lovtidend avd. I, Lovdata, NLOD 2.0), is approved. To be recorded as ADR-0020 Addendum 4 in lovspor-notebook (proposed, not yet filed there): an origin proof is ADR-0020 Decision 3(a)'s text identity, never a legal-time state, date or count; the bans of Decisions 12 and 13 on publishing reconstruction output stay; the 2026 archive stays `research_only` (ADR-0019 R2) and is refused.
  2. Rule order: `verified-quotation/1` (lovverk, in force on the signature date) first; when it fails, `verified-quotation/2`: the same reference and match standard (one act, one provision, contiguous, at least 20 characters, the fixed normalisation) against exactly one provision of exactly one announcement (enacting, or an amending act amending that act alone with a whole provision), published on or before the signature date, never stitched from several. Proof kind `statute_announcement`, evidence `verified_quotation`, class `statute_text`; `valid_on: null`, `in_force_claim: false`. An origin proof is never a proof of being in force. v1 proofs keep their bytes.
  3. Label, next to each rule-2 quotation in the file and in every MCP answer holding it: «Sitatets ordlyd er verifisert mot lovteksten kunngjort i Norsk Lovtidend (<lov>). Det er ikke verifisert at denne ordlyden var gjeldende på tidspunktet for innstillingen.» `<lov>` is the citation of the announcement the wording was found in ("lov 19. juni 2009 nr. 100"). It is rendered as one italic line after the quotation's last span, outside the quotation, so it is never read as the Innst.'s text; source text cannot open such a line (every `*` it holds is escaped).
  - Implementation: `quotation_announcements.py` is the one forarbeider module that imports legal time (its archive index, member reader and parser; boundary test), with no change to legal-time semantics or `REPLAY_VERSION`; `lovspor ops forarbeider-innst-announcements` stages `announcements.json` from the archive pinned by sha256 through a private cache keyed by archive sha256, `INDEX_VERSION` and reader version. Measured on the 10 staged Innst. L (2026-12-22): 257 L recovers 1,065 omitted characters (nml § 18 first to third ledd, nml § 5), 296 L 373 (biotl § 1-1); nml § 18 quoted with another wording stays omitted, Grunnloven § 57 (229 L) stays rule 1; FC6 `version_id` and privacy hits unchanged on all ten.

## How to use this document

- **Before starting a session**: read this + `CLAUDE.md`. Those two together are the full context.
- **Making a new non-obvious decision**: add an entry here. Date-stamp it.
- **Reversing a previous decision**: don't delete the old entry — append a new one that supersedes it with rationale. History matters.
- **On Claude crash recovery**: this file + git log on both repos should let any new session resume without re-asking the user.
