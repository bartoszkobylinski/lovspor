# Forarbeider: roadmap to FC10 (first automatic production publication)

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
| **M3** | Repository `lovverk-forarbeider` and its rulesets | `gh repo view` does not resolve it; architecture FC9b row | owner creates it (private), with R-integrity, R-writers and the `forarbeider-attestation-*` tag ruleset; records the root commit | O | S | M1 |
| **M4** | FC9b: per-repository trusted root | `release_checkout.py` `TRUSTED_ROOT_COMMITS` knows lovverk only | trusted-root table per repository; release commands take the target explicitly | E | S | M3 |
| **M5** | FC1b + FC2 (D4) | no `none_identified` in `src` | normalized digest comparison for HTML evidence; `terms_search_record`, locus, 30-day expiry | E | M | M1 |
| **M6** | FC9: withdrawal v2 | no tombstone code | version, part, span and attachment tombstones, executed from an owner-signed withdrawal record | E | M | — |
| **M7** | Key ceremony and engine trust root | `trust/policy-signers` empty; `ENGINE_TRUST_ROOT_SHA256` pins the empty root | owner generates the keys (owner; bot; anchor and checkpoint witnesses; observer `observer-app-<id>`; runner `runner-app-<id>`); an engineering PR adds the public lines and the new pin; the owner merges it | O + E | S | M1 |
| **M8** | GitHub Apps and AR7 provisioning | `docs/forarbeider-ar7-provisioning.md` (`reader_unconfigured`, `runner_approval_absent`) | three Apps, never shared (provisioning doc, "Three identities"): the reader (Administration: read), the protection observer (Administration: write, used GET-only) and the runner, which is the path-A publisher (Contents: write, this repository only); `trust/github-reader` and `trust/runner-installation` with their pins. The provisioning doc has steps for the reader and the runner; the checklist adds the observer's | O + E | M | M3, M7 |
| **M9** | Production witness and independent pin (AR5 + AR7) | `publication_authorize.py`: `ar5_*`, `ar7_quarantine_source` unavailable; `stop_latch` and `budget` deny-only in production; `witness_checkpoint.py` "no production authority" | pin authority on a protected ref in a **separate private owner repository** with no publisher write (owner decision 5); witness process under the owner's authority; AR5 families moved onto AR7a; witness signer; owner-signed log bootstraps; `trust/witness-logs` entries and `ENGINE_LOG_REGISTRY_SHA256` | E + O | L | M7, M3 (rulesets pattern) |
| **M10** | AR1 can pass | `_PENDING`; `lineage_head_anchor` `not_implemented`; stale `EXECUTION_PREREQUISITES` | wire `evaluate_release` into `authorize`; lineage-anchor verifier on the AR6 reader plus the M9 pin; drop stale prerequisites; add a passing status that only evidence reaches | E | M | M2, M9, M11 |
| **M10b** | Minimum independent read-only auditor (owner decision 8) | architecture §9.7 "Independent auditor (read-only)"; AR6c is simulation-only, with no schedule, credential or alert | a job under the **owner's** account, with no write credential, re-verifying every new `main` commit (integrity, manifest, attestation, and authorization from the published record) and alerting on any violation; anchored on the M9 pin. A detective control, not an approval, so it adds no per-release step (D11). Full AR8 (history, policy record, wider scope) may follow FC10 | E + O | M | M9, M12 |
| **M11** | FC7b blockers driven by evidence, not constants | `ALWAYS_BLOCKING`; `publication_authorize.py` `fc7b_pending_blockers` always `_unavailable` | D6 and D11 pass only on the signed trust root and records; D10 only on a signed assessment binding (`release_contract_models.py` "signed assessment binding"); `release_integration_not_implemented` removed by M10; a real `_check` | E | M | M1, M2 (format), M7 |
| **M12** | Production adapters, path A | `publication_path_a.py` Protocol only; recovery `event_at` reader absent; #1046 Git Data API items open | Git Data API or GraphQL transport with the App token; remote reader with the publication event time; attestation tag client; in-process bot signer (as `RunnerKeySigner`); one live probe on the private repository settles #1046's open items (App-made commits signed by GitHub as the App; actor id; 25 MB) | E + O (probe) | M–L | M8 |
| **M13** | Runner, observer process and alerts | architecture §9.1 and §9.5; no CLI or workflow (`ops_cli.py` covers only B1b) | launchd job under a dedicated macOS runner user (Q8); one CLI command for `execute → recover → attest`; STOP file; alert sink; the observer runs separately, under the owner's authority | E + O | M–L | M12 |
| **M14** | Ledger v2 (owner decision 4) | the architecture's AR5d-3 status ("Bounded proposal (ledger schema v2)"); `release_ledger.py` binds the limits digest | `consume`, `account_withheld`, immutable classification, RESUME separate, succession; no automatic clearance of unauthorized publications | E | M | M1 |
| **M15a** | Daily budgets and measurable anomaly thresholds (owner decision 3) | owner decisions §2 D11 left them open | engineering proposes values with measured baselines from simulation; the owner fixes them; per §9.4 they distinguish document-local quarantine from global halt | O + E | S | M13 (measurement) |
| **M15** | Owner-signed records | `policy`, `limits`, `stop_control`, `ar7_quarantine_source` | policy v2 (`automated_publication: true`, pilot limits, reference to the M2 assessment); `AutomatedPublicationApproval`; limits; RESUME of `initial_stop`; `PublicationSourceBinding v1` (#1037); runner approval (at most 90 days) | O | S | M2, M2a, M7, M9, M15a |
| **M16** | Production GO (owner decision 9) | `decide()`; `Production` | a reviewed change: `Production` gets the M12 adapters; `decide` lets path A through only when every check passes; path B stays denied. Merged only on the owner's separate, explicit GO | E + O | S–M | M1–M15, M10b |
| **M17** | FC10 run | acceptance rule (architecture lines 361–369) | one automatic run on the M2a candidate: success, or NO-GO with every gap | system | — | M16 |

### Acceptance criteria

- **M1:** owner decisions §9 and ADR-0025 are merged by the owner; the decision is recorded in #738.
- **M2:**
  - a dated, signed assessment names its scope (family, candidate) and answers each [L] question it relies on;
  - an unanswered question stays a release gap.
- **M3/M4:**
  - a clone with the pinned root passes, and lovverk's root is refused for forarbeider writes and vice versa;
  - the AR7 verifier reads the rulesets as `verified`.
- **M5:**
  - HTML evidence that differs only by a CSP nonce has the same normalized digest;
  - a `none_identified` terms record expires after 30 days and then refuses.
- **M6:** a signed withdrawal removes the version or span in the next batch, and leaves a tombstone in history.
- **M7:**
  - the trust-root pin matches the files and the pin tests pass;
  - no agent created or added a key.
- **M8:** `send_recheck` against the real repository is `verified` for every §9.7 rule, including `deploy_keys` on path A, from owner-signed observer evidence.
- **M9:**
  - in production, `ar5_*` and `ar7_quarantine_source` pass on the real pin;
  - rollback, substitution and fork of a log are refused;
  - the publisher App cannot write the pin repository (checked from its token's permissions).
- **M10/M11:**
  - production `authorize` has no constant `unavailable` and no constant blocker;
  - each missing signature, assessment or anchor turns `passed` into `failed` or `unavailable` (RED tests).
- **M10b:**
  - a forged, unsigned, out-of-manifest or wrongly bound commit, a commit by another App, and a valid commit whose authorization is `unknown` or `unauthorized` each alert;
  - a valid, authorized one passes;
  - the auditor has no write credential.
- **M12:**
  - one publication on the private production repository passes A7 integrity (path A `signature_class`, manifest bot signature);
  - its attestation tag verifies in the reader.
- **M13:**
  - the STOP file stops a run before the send;
  - a document-local failure quarantines only that document;
  - a trust, policy or source failure halts and alerts;
  - the normal run has no manual step.
- **M14:**
  - an `authorization_unknown` publication can be closed by one signed `account_withheld` instruction, which `verify_ledger` reports apart from settled usage;
  - new limits continue by succession, not by a broken replay.
- **M15a:** every threshold is a number with a unit and a measurement source.
- **M16:**
  - path B is still `denied`;
  - path A with any missing piece is `denied` with a named reason;
  - nothing merges without the owner's GO.

## 3. Critical path

```
M1 ──┬─> M5 ───────────────────────────────────────────────────────────────┐
     ├─> M3 ─> M4                                                          │
     │    └──> M8 ─> M12 ─> M13 ─> M15a ──────────────┐                    │
     ├─> M7 ─> M9 (L) ─┬─> M10 ───────────────────────┤                    │
     │                 └─> M10b <── M12               │                    │
     ├─> M14 ─────────────────────────────────────────┤                    │
     └─> M11 <── M2 (legal, unknown length) ─> M2a ───┴─> M15 ─> M16 ─> M17 (FC10)
M6 ─────────────────────────────────────────────────────────────────────────┘
```

The critical path is whichever of two chains is longer:
1. **Legal:** M2 → M11 → M15 (its length is unknown);
2. **Engineering:** M1 → M7 → M9 → M10 and M10b → M16. M9 is the largest single item.

Start M2 immediately. It is the only item whose duration cannot be estimated.

## 4. Parallel workstreams

| Workstream | Items | Can start |
|---|---|---|
| Legal | M2, M2a | now |
| Owner provisioning | M3, M7, then M8 and M9's owner parts | after M1 merges |
| Engineering, trust and witness | M9 design now; implementation after M7 | design now |
| Engineering, source and corpus | M5 (after M1), M6 (now), M4 (after M3) | now / after M1 |
| Engineering, runtime | M12 design now; implementation after M8; then M13 | design now |
| Engineering, accounting | M14 | after M1 |
| Engineering, gates | M10, M11, M10b | after M7 (design now) |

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

1. **Full AR8.** Before budgets rise: history, the published policy record, and wider scope.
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
