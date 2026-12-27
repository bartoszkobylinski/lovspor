# Forarbeider: roadmap to FC10 (first automatic production publication)

**Paused (2026-12-12, #1311):** the publication ceremony this document plans or provisions is paused by owner decision; forarbeider are published on the simple path ([decisions §22](../decisions.md#22-forarbeider-the-simple-publication-path-decided-2026-12-12-1311)). Kept for a later re-enable.

**Status:** PROPOSED plan. It is derived from the owner decisions of 2026-12-07 ([owner decisions §9](forarbeider-owner-decisions.md#9-owner-decisions-of-2026-12-07-binding), ADR-0025). It authorizes no code, credential, repository, ruleset or production GO.
**State read:** `main` at `5e5692e9` (2026-12-07).
**Tracking:** [#738](https://github.com/bartoszkobylinski/lovspor/issues/738).
**Owner actions:** [`../forarbeider-fc10-owner-checklist.md`](../forarbeider-fc10-owner-checklist.md).

**FC10** is the first automatic production publication of one complete Prop. L on path A. Under [architecture](forarbeider-full-corpus-architecture.md) lines 361–369 it either succeeds, `source_complete` and `publication_complete` with zero release gaps, or it reports NO-GO with every gap. FC10 is the first step, not the product's scope: §6 below continues to the full eligible corpus.

Kinds: **O** owner act, **E** engineering, **L** legal assessment. Size: **S** one PR, **M** 2–4 PRs, **L** more than 4 PRs or new infrastructure.

## 1. Why production is denied today (evidence)

- **Hard switch.** `decide()` always returns `production_execution_disabled`. `decision` is `Literal["denied", "simulation_only"]` and `production_authorized` is `Literal[False]` (`publication_execution_models.py`). `Production` is an empty adapter set (`publication_execute.py`).
- **Constant blockers.**
  - `ALWAYS_BLOCKING` lists `d6_signatures_not_accepted`, `d11_automated_publication_not_accepted`, `d10_legal_assessment_not_verifiable` and `release_integration_not_implemented` (`policy_authorization.py`).
  - `ar1_gate_verdict` is `_PENDING`, so it is never evaluated (`publication_authorize.py`). AR1's own status is `Literal["blocked", "refused"]`.
  - The `lineage_head_anchor` verifier is `not_implemented` (`release_contract_models.py`).
- **Empty trust material.**
  - `trust/policy-signers` and `trust/witness-logs` hold no entry.
  - `trust/github-reader` and `trust/runner-installation` are absent, and their pins are `None`.
- **Simulation-only components.**
  - No production path A transport: `GraphQLTransport` is a Protocol, and only `SimulatedGitHub` sends.
  - No production witness or pin: `OfflineAnchorWitness`, and AR7a on a local bare repository.
  - No production runner, CLI or workflow chains `execute → recover → attest`.

## 2. Requirements, in dependency order

| # | Requirement | Blocker (evidence) | Resolution | Kind | Size | Depends on |
|---|---|---|---|---|---|---|
| **M1** | Formalize the owner decisions | D1–D11 recorded as PROPOSED; code literals `proposed_not_accepted` | owner decisions §9, ADR-0025, record in #738 (**this PR**) | O + E | S | — |
| **M2** | D10 written legal assessment | `d10_legal_assessment_not_verifiable`; `release_gates.py` `d10_not_independently_accepted`; architecture line 730 | prepare now; owner-authored signed assessment allowed; independent review recommended, above all before mass publication; it answers owner decisions §5 Q1–Q7 for the FC10 candidate's family | L + O | (unknown) | — |
| **M2a** | Choose the FC10 candidate | FC10 acceptance rule | a Prop. L with no unresolved third-party quotations, privacy issues or problematic attachments (owner decision 2); confirm on staged evidence before policy signing | O + E | S | M2 (scope) |
| **M3** | Repository `lovverk-forarbeider` and its rulesets | `gh repo view` does not resolve it; architecture FC9b row | owner creates it **private**, with R-integrity, R-writers and the `forarbeider-attestation-*` tag ruleset; records the root commit; every required rule is confirmed supported and enforced (§2a) before M7b | O + E (probe) | S | M1 |
| **M4** | FC9b: per-repository trusted root | `release_checkout.py` `TRUSTED_ROOT_COMMITS` knows lovverk only | trusted-root table per repository; release commands take the target explicitly | E | S | M3 |
| **M5** | FC1b + FC2 (D4) | no `none_identified` in `src`. **Progress:** FC1b (normalized comparison of the terms page and of chapter pages against the proof run) and FC2 (`terms_basis: none_identified`, `policy terms-search`, `policy sign-none-identified`, faults `terms_search_expired`, `terms_search_invalid`, `terms_locus_changed`) are merged in PR #1210 | normalized digest comparison for HTML evidence; `terms_search_record`, locus, 30-day expiry | E | M | M1 |
| **M6** | FC9: withdrawal v2 | no tombstone code. **Progress:** slice 1 of 3 (owner-signed instruction, version, part, span and attachment tombstones, the exact withdrawal proposal, the `prepare:withdrawn_material` halt against reappearance, and a register checked against the withdrawal manifests in the base tree) is merged (PR #1224). Slice 2 (controlled withdrawal publication, simulation only, path A: withdrawal transaction, journal removals, owner remediation authorization, a `remediation` ledger entry, step 5 under the owner-decided STOP and halt rules, send, integrity, receipts and recovery) is in a draft PR. Slice 3 (independent verification, auditor, v2 carry-over, tombstone lifting) remains; architecture "FC9 status" | version, part, span and attachment tombstones, executed from an owner-signed withdrawal record | E | M | — |
| **M7** | Key generation (owner, offline) | `trust/policy-signers` empty | the owner generates every key on its own host (owner; bot; anchor and checkpoint witnesses; observer; runner identity). **Nothing is registered yet**: the observer and runner keys are bound to App ids that exist only after M8 | O | S | M1 |
| **M8** | GitHub App registration | `docs/forarbeider-ar7-provisioning.md` (`reader_unconfigured`, `runner_approval_absent`) | the owner creates and installs three Apps, never shared (provisioning doc, "Three identities"): the reader (Administration: read), the protection observer (Administration: write, used GET-only) and the runner, which is the path-A publisher (Contents: write, this repository only). The owner records each App's id, slug and installation id. The provisioning doc has steps for the reader and the runner; the checklist adds the observer's. **M9 adds a fourth App, the witness** (Contents: write on `lovspor-witness-pins` only, no Administration), gives the reader Contents: read, installs the reader and observer also on the pin repository, and adds the pin repository's writer ruleset ([M9 runbook](../forarbeider-m9-witness-provisioning.md) R5–R6) | O | S | M3 |
| **M7b** | Trust-root finalization | `ENGINE_TRUST_ROOT_SHA256` pins the empty root; `ENGINE_READER_CONFIG_SHA256` and `ENGINE_RUNNER_APPROVAL_SHA256` are `None` | one engineering PR, which the owner merges. It adds the public key lines, including the identity-bound principals `observer-app-<id>`, `runner-app-<id>` and `witness-app-<id>` built from the M8 App ids, and sets the new `ENGINE_TRUST_ROOT_SHA256`. It writes `trust/github-reader` and `trust/runner-installation` with their pins. Identity-bound lines are never registered before their App exists | E + O (merge) | S | M7, M8 |
| **M9** | Production witness and independent pin (AR5 + AR7) | `publication_authorize.py`: `ar5_*`, `ar7_quarantine_source` unavailable; `stop_latch` and `budget` deny-only in production; `witness_checkpoint.py` "no production authority" | pin authority on a protected ref in a **separate private owner repository** with no publisher write (owner decision 5); witness process under the owner's authority; AR5 families moved onto AR7a; witness signer; owner-signed log bootstraps; `trust/witness-logs` entries and `ENGINE_LOG_REGISTRY_SHA256`. **Design accepted (M9-0, [M9 design](forarbeider-m9-witness.md)):** pin repository `lovspor-witness-pins` with an integrity and a writer ruleset, a fourth (witness) App, the witness on the Mac mini under a dedicated account, slices M9-1 to M9-7 ([owner runbook](../forarbeider-m9-witness-provisioning.md)) | E + O | L | code M9-1…M9-4: none; M9-5 and the log registry: M3, M7, M8, M7b |
| **M10** | AR1 integration | `_PENDING`; `lineage_head_anchor` `not_implemented`; stale `EXECUTION_PREREQUISITES`; FC7b's `release_integration_not_implemented` | wire `evaluate_release` into `authorize`; lineage-anchor verifier on the AR6 reader plus the M9 pin; drop stale prerequisites; a passing status that only evidence reaches. **Only this slice removes `release_integration_not_implemented`**, in the same change that makes the integration real | E | M | M11, M9, M2 |
| **M10b** | Minimum independent read-only auditor (owner decision 8) | architecture §9.7 "Independent auditor (read-only)"; AR6c is simulation-only, with no schedule, credential or alert; the reader cannot verify the owner's policy signature because the policy record is not available to it (architecture, AR6b limitations) | a job under the **owner's** account, with no write credential, alerting on any violation. For each new `main` commit it verifies the publication (integrity, manifest, attestation) **and its historical authorization from independently verifiable evidence**: the owner-signed policy record, checked against the engine trust root, and its binding to the manifest's policy reference (id, version, digest), plus the signed approval that enables automated publication under it. How that record reaches the auditor is an M10b design point for review. It is anchored on the M9 pin. A detective control, not an approval: it adds no per-release step (D11). **Only broader historical coverage** (history before the auditor's start, wider families and scope) may follow FC10 as full AR8 | E + O | M | M7b, M9, M12; final acceptance on the M15 records before M16 |
| **M11** | FC7b blockers driven by evidence, not constants | `ALWAYS_BLOCKING`; `publication_authorize.py` `fc7b_pending_blockers` always `_unavailable` | **First**, before AR1 integration: D6 and D11 pass only on the signed trust root and records, and D10 only on a signed assessment binding (`release_contract_models.py` "signed assessment binding"); `fc7b_pending_blockers` becomes a real `_check`. `release_integration_not_implemented` **stays** in place, so FC7b still blocks, until M10 lands. M11 is complete without M10 | E | M | M1, M2 (format), M7b |
| **M12** | Production adapters, path A | `publication_path_a.py` Protocol only; recovery `event_at` reader absent; #1046 Git Data API items open | two distinct transports: the **publication** commit through GraphQL `createCommitOnBranch` with `expectedHeadOid` (`publication_path_a.py`), and **attestation storage** through the Git Data API: blobs, a tree, a commit signed as the App, then a create-only tag ref (`publication_attestation_store.py`). Also: a remote reader with the publication event time; an in-process bot signer (as `RunnerKeySigner`). The live probe that settles #1046's open items (GitHub signs App-made commits as the App; actor id; 25 MB) uses **synthetic material only**, in an isolated test repository the owner explicitly authorizes for it. **No real corpus content is published before production GO** | E + O (authorize the probe) | M–L | M7b, M8 |
| **M13** | Runner, observer process and alerts | architecture §9.1 and §9.5; no CLI or workflow (`ops_cli.py` covers only B1b) | launchd job under a dedicated macOS runner user (Q8); one CLI command for `execute → recover → attest`; STOP file; alert sink; the observer runs separately, under the owner's authority | E + O | M–L | M12 |
| **M14** | Ledger v2 (owner decision 4) | the architecture's AR5d-3 status ("Bounded proposal (ledger schema v2)"); `release_ledger.py` binds the limits digest | `consume`, `account_withheld`, immutable classification, RESUME separate, succession; no automatic clearance of unauthorized publications. **Slice 1 (`consume`, `account_withheld`) merged (#1216); slice 2 (succession: seal, genesis, lineage) merged (#1226, `fcbc52cf9b8e8eeaefbb76c48ddfd566a8c5aaf8`). M14 complete.** ([ledger v2](forarbeider-ledger-v2.md)) | E | M | M1 |
| **M15a** | Daily budgets and measurable anomaly thresholds (owner decision 3) | owner decisions §2 D11 left them open | engineering proposes values with measured baselines from simulation; the owner fixes them; per §9.4 they distinguish document-local quarantine from global halt | O + E | S | M13 (measurement) |
| **M15** | Owner-signed records | `policy`, `limits`, `stop_control`, `ar7_quarantine_source` | policy v2 (`automated_publication: true`, pilot limits, reference to the M2 assessment); `AutomatedPublicationApproval`; limits; RESUME of `initial_stop`; `PublicationSourceBinding v1` (#1037); runner approval (at most 90 days) | O | S | M2, M2a, M7b, M9, M15a |
| **M16** | Production GO (owner decision 9) | `decide()`; `Production` | a reviewed change: `Production` gets the M12 adapters; `decide` lets path A through only when every check passes; path B stays denied. Merged only on the owner's separate, explicit GO. GO does **not** change the repository's visibility (M16a) | E + O | S–M | M1–M15, M10b |
| **M16a** | Repository visibility: private → public | D3: private during preparation, public only by a later owner act | a **separate owner action**, required before any public release and implied neither by GO (M16) nor by an FC10 run. Before it, the AR7 settings verifier must read the rulesets as enforced, and must read them again after the change, because it checks visibility on every run | O | S | M16, M10b; the D10 conditions for public release |
| **M17** | FC10 run | acceptance rule (architecture lines 361–369) | one automatic run on the M2a candidate: success, or NO-GO with every gap | system | — | M16 |

### Acceptance criteria

- **M1:** owner decisions §9 and ADR-0025 are merged by the owner; the decision is recorded in #738.
- **M2:**
  - a dated, signed assessment names its scope (family, candidate) and answers each [L] question it relies on;
  - an unanswered question stays a release gap.
- **M3/M4:**
  - a clone with the pinned root passes, and lovverk's root is refused for forarbeider writes and vice versa;
  - every rule in §2a is confirmed supported and enforced on the account and plan in use;
  - the AR7 verifier reads the rulesets as `verified`.
- **M5:**
  - HTML evidence that differs only by a CSP nonce has the same normalized digest;
  - a `none_identified` terms record expires after 30 days and then refuses.
- **M6:** a signed withdrawal removes the version or span in the next batch, and leaves a tombstone in history.
- **M7:** every key exists on its own host only; no agent created a key; no public line is registered yet.
- **M8:** each App exists and is installed on `lovverk-forarbeider` only, with the stated permissions; its id, slug and installation id are recorded.
- **M7b:**
  - the trust-root, reader and runner-approval pins match their files, and the pin tests pass;
  - the `observer-app-<id>` and `runner-app-<id>` principals name the M8 App ids;
  - `send_recheck` against the real repository is `verified` for every §9.7 rule, including `deploy_keys` on path A, from owner-signed observer evidence.
- **M9:**
  - in production, `ar5_*` and `ar7_quarantine_source` pass on the real pin;
  - rollback, substitution and fork of a log are refused;
  - the publisher App cannot write the pin repository (checked from its token's permissions);
  - each slice M9-1 to M9-7 meets its acceptance in the [M9 design](forarbeider-m9-witness.md) §10;
  - progress: M9-0 merged (#1233); M9-1 merged (#1240: the `PinAuthority` seam, the local bare authority behind it, the `github_ref` locator, fail-closed); M9-2 merged (#1285, `495fc55e`: the GitHub pin authority, its monotonic proof from the reader's rules and the observer's pinned evidence, the bounded protection bootstrap, renewal without a circular dependency; stub and synthetic keys only); owner accepted the 24 h evidence validity and the transport boundary, future observer target 6 h renewal, 12 h alert, fail closed on expiry. M9-3 (the pinned AR5 witness: service, Unix-socket transport outside the trust package, correspondence, digest-indexed recovery, store modes) in a draft PR. Carried to M9-4: log replacement that resets neither accounting nor inherited halts (design §10).
- **M11:**
  - D6, D10 and D11 are judged from evidence: each missing trust-root entry, signed approval or signed assessment fails with its own reason (RED tests);
  - `release_integration_not_implemented` is still present, so FC7b still blocks.
- **M10:**
  - `authorize` evaluates AR1 for real;
  - `release_integration_not_implemented` is removed in the same change;
  - production `authorize` then has no constant `unavailable` and no constant blocker;
  - a missing anchor turns `passed` into `failed` or `unavailable` (RED tests).
- **M10b:**
  - a forged, unsigned, out-of-manifest or wrongly bound commit, a commit by another App, and a valid commit whose authorization is `unknown` or `unauthorized` each alert;
  - a commit whose policy record is missing, is not signed by a trust-root owner key, or does not match the manifest's policy reference alerts;
  - a valid, authorized one passes;
  - the auditor has no write credential.
- **M12:**
  - in the authorized isolated test repository, with synthetic material only:
    - one GraphQL publication passes A7 integrity (path A `signature_class`, manifest bot signature);
    - its Git Data API attestation tag verifies in the reader;
  - no real corpus content is published.
- **M13:**
  - the STOP file stops a run before the send;
  - a document-local failure quarantines only that document;
  - a trust, policy or source failure halts and alerts;
  - the normal run has no manual step.
- **M14:**
  - an `authorization_unknown` publication can be closed by one signed `account_withheld` instruction, which `verify_ledger` reports apart from settled usage. The ledger stays halted for every workspace until a separate owner decision resolves it (slice 1: merged, #1216);
  - new limits continue by succession, not by a broken replay: the predecessor is sealed and never spends again, and the successor's genesis carries open reservations, per-day usage, closed releases and unresolved halts exactly, proved against the predecessor on its witness (slice 2: merged, #1226, `fcbc52cf`; M14 complete; [ledger v2](forarbeider-ledger-v2.md) §4);
  - production prerequisite, owned by M9/M15 and not an M14 slice: the active ledger identity is bound, independently of the runner, to authorized lineage, so a runner-selected fresh ledger can neither reset budgets nor bypass inherited halts ([ledger v2](forarbeider-ledger-v2.md) §7).
- **M15a:** every threshold is a number with a unit and a measurement source.
- **M16:**
  - path B is still `denied`;
  - path A with any missing piece is `denied` with a named reason;
  - nothing merges without the owner's GO.
- **M16a:** the owner's separate decision is recorded, and the AR7 verifier reads the public repository's rulesets and visibility as expected.

### 2a. Required GitHub rulesets: supported and enforceable?

The rules come from architecture §9.7. The live probe of 2026-11-30 (`docs/evidence/ar7c4b/README.md`) ran on disposable **private** repositories, on the owner's account. It is not proof for another repository or plan, as the evidence states.

| Ruleset | Rule | Live-verified on 2026-11-30 | Still to verify (at M3, synthetic probe) |
|---|---|---|---|
| R-integrity | block force pushes (`non_fast_forward`) | yes | — |
| R-integrity | restrict deletions | yes (branches) | — |
| R-integrity | require linear history | no | yes |
| R-integrity | require signed commits | no | yes, together with GitHub signing App-made commits (#1046) |
| R-writers | restrict updates, bypass: the runner App by id and the owner | no (only "no bypass actor" was probed) | yes, including that the App bypasses R-writers and **not** R-integrity |
| Tags `forarbeider-attestation-*` | restrict update and deletion, no bypass actor; creation allowed | yes | — |

If a required rule cannot be enforced on the account and plan, M3 stops and the owner is told. No workaround is designed without review.

## 3. Critical path

```
M1 ─┬─> M5 ────────────────────────────────────────────────────────────────────┐
    ├─> M3 (+§2a) ─┬─> M4                                                       │
    │              └─> M8 ─┐                                                    │
    ├─> M7 ────────────────┴─> M7b ─┬─> M12 ─> M13 ─> M15a ─────────┐           │
    │                               ├─> M9 (L) ─> M10 <─ M11        │           │
    │                               ├─> M11 <── M2 (format)         │           │
    │                               └─> M10b <─ M9, M12             │           │
    ├─> M14 ────────────────────────────────────────────────────────┤           │
    └── M2 (legal, unknown length) ─> M2a ─────────────────────────> M15 ─> M16 ─> M17 (FC10)
M6 ─────────────────────────────────────────────────────────────────────────────┘
                                                               M16 ─> M16a (visibility, owner)
```

M11 comes before M10, and M10 does not gate M11's completion. There is no cycle.

The critical path is whichever of two chains is longer:
1. **Legal:** M2 → M2a → M15 (its length is unknown);
2. **Engineering:** M1 → M3 → M8 → M7b → M9 → M10 (and M10b) → M16. M9 is the largest single item. M7 runs in parallel with M3 and M8, and M7b waits for both.

Start M2 immediately. It is the only item whose duration cannot be estimated.

## 4. Parallel workstreams

| Workstream | Items | Can start |
|---|---|---|
| Legal | M2, M2a | now |
| Owner provisioning | M3 and M7 in parallel; then M8; then merging M7b; then M9's owner parts | after M1 merges |
| Engineering, trust and witness | M7b PR (after M7, M8); M9 design now, implementation after M7b | design now |
| Engineering, source and corpus | M5 (after M1), M6 (now), M4 (after M3) | now / after M1 |
| Engineering, runtime | M12 design now; implementation after M7b; synthetic live probe once the owner authorizes the isolated repository; then M13 | design now |
| Engineering, accounting | M14 | after M1 |
| Engineering, gates | M11 first; then M10; M10b in parallel with M10 | after M7b (design now) |

## 5. Not required for FC10

Owner decision 6 places #1057 and AR5d-2 after FC10. The rest of this list does not block FC10:
- timed key revocations (#1040 left them to AR8);
- an `authorization_unknown` vocabulary in the reader and auditor;
- AR7a read cost and the 1024-commit traversal limit;
- the code label "D7", which means discovery (owner decisions D5).

**Stale or out of scope:**
- #1071 is resolved in code; only provisioning remains (M8).
- #1051, #1052 and #1013 are fixed in code (PR #1050, AR7b-1, AR5d-1).
- #1046 is reduced to M12's live probe.
- #1037 is closed (2026-11-26). The architecture's AR6a–AR7a status notes say "stays open", which was true when they were written.
- #956, #923 and #898 concern the lovverk sync, not forarbeider.

## 6. After FC10: towards the full eligible corpus

1. **Full AR8.** Before budgets rise: broader historical coverage and wider scope. The minimum auditor (M10b) already verifies each new publication's authorization from the signed policy record and its binding.
2. **Raise the pilot limits** by signed limit changes. Ledger v2 succession makes this routine.
3. **FC11 discovery.** Needs D5 and the § 24 volume question.
4. **FC12 more families.** Each needs its own policy and § 14 assessment (D9; Stortinget per architecture §7 item 10).
5. **FC13 growth controls.** Sharding and size budgets; AR7a read cost.
6. **Owner renewals:**
   - runner approval at most every 90 days;
   - terms search every 30 days;
   - limits on expiry;
   - key rotation every 12 months.

None of these needs approval of individual documents, batches, releases, PRs or merges. They need signed policies, legal assessments and trust-root changes only (D11).
