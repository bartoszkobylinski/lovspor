# Forarbeider M9: production witness and independent pin (design)

**Status:** design, accepted in principle by the owner on 2026-12-09 (M9-0). Nothing here is implemented; M9-1 to M9-7 implement it (§10). Revision 2 resolved an independent review (CHANGES REQUIRED: 2 × P1, 5 × P2, 5 × P3; §13) under the owner decisions in §0. Simulation only: production stays denied, and nothing here grants a GO.
**Owner runbook:** [`../forarbeider-m9-witness-provisioning.md`](../forarbeider-m9-witness-provisioning.md). **Tracking:** [#738](https://github.com/bartoszkobylinski/lovspor/issues/738), roadmap [M9](forarbeider-fc10-roadmap.md).
**State read:** lovspor `main` at `ed1b79cb` (after #1224, M6 slice 1; M14 complete at `fcbc52cf`, #1226). ADR-0025 Accepted 2026-12-08 (lovspor-notebook `origin/main`, `docs/adr/ADR-0025-forarbeider-full-corpus-policy-driven-publication.md:71`). Owner decisions 5, 6 (`docs/proposals/forarbeider-owner-decisions.md:337-338`). Roadmap M9 row and acceptance (`docs/proposals/forarbeider-fc10-roadmap.md:41`, `:74-77`). Ledger v2 §5–§6 (`docs/proposals/forarbeider-ledger-v2.md:125-139`).
**Paths:** `A` = `docs/proposals/forarbeider-full-corpus-architecture.md`, `L2` = `docs/proposals/forarbeider-ledger-v2.md`, `CK` = `docs/forarbeider-fc10-owner-checklist.md`, `src` = `src/lovspor/forarbeider/`, `git_checkpoint` = `src/lovspor/git_checkpoint.py`.
**Fixed (not re-decided):** private owner pin repository, no publisher write (D5); witness process under owner authority (D5); #1029 default witness and `observer-app-<id>` binding (D6); path A only (D7); no per-release approval (D11); #1057 and AR5d-2 after FC10 (D6).
**Out of scope, unchanged:** incident resolution / acknowledge / separate owner-authorized RESUME (L2:145); pending-consume expiry recovery (L2:57, L2:146); production GO (D9). M14 contracts (L2:133-139) are preserved, §7.

## 0. Owner decisions of 2026-12-09

1. GitHub Pro on a personal account supports branch rulesets in private repositories; GitHub Team is not required. Actual enforcement is confirmed during provisioning (runbook R3 and R6).
2. Pin protection is split: an **integrity ruleset** (no deletion, non-fast-forward updates forbidden, linear history, **no bypass actors**) and a **writer ruleset** (restricted updates and creations, the witness App as the **sole** bypass actor). The witness App never holds Administration: write.
3. Exact CAS on the pin is required (P2); `force=false` is not described as CAS.
4. The pin repository is **`bartoszkobylinski/lovspor-witness-pins`**, private, owner-controlled.
5. For FC10 the witness runs on the existing Mac mini under a **dedicated OS account**, isolated from the publisher runner. The publisher has no administrative privileges and no access to the witness keys, storage or process configuration. The shared-host risk is accepted and documented (§3).
6. The M10b auditor uses **separate, repository-scoped, read-only credentials** under the owner's control. It shares no private key with the publisher or the engine Apps.

## 1. Principle

No new trust framework. Production = the existing AR5 anchor contract (`control-plane-anchor/1`) made non-rollbackable by the existing AR7a pinned checkpoint log, with the pin on a GitHub ref in the owner's private repository instead of a local bare repository. Every AR5 anchor the witness signs is one entry of one AR7a log. An AR5 verdict is usable only when the pinned log and the witness anchor store **correspond completely** (§5); a missing entry, an equivocation or a rolled-back head refuses. AR5 statuses, operations and the M14 witness contract do not change.

## 2. Reuse inventory and concrete missing adapters

| Component | Reference | Use in M9 |
|---|---|---|
| AR5 verify / initialize / anchor_pending / durable_append, `Status` | `src/control_plane_anchor.py:274,306,340,432`; `src/control_plane_anchor_models.py:61-73` | as-is (M14 relies on them, L2:133-139) |
| `AnchorWitness` Protocol (`location`, `history`, `submit`) | `src/control_plane_witness.py:64-72` | seam for the production witness client |
| `OfflineAnchorWitness` (CAS on sequence/previous/count, create-only write, flock) | `src/control_plane_witness.py:87-191` | reused as the witness-side anchor store, inside the owner-authority process |
| AR7a logic: `current`, `require_current`, `bootstrap`, `advance` (+`pending_advance`), `_compare`, `_chain`, `_lineage`, `consistent`, `known` | `src/witness_checkpoint.py:449,472,536,562,419-427,299,378-389,312`; `Witnessing(known=…)` `:131-143` | as-is above a new pin-authority seam |
| Bootstrap v1/v2, `AuthorityLocator(kind="git_ref")`, `log_id_of` | `src/witness_checkpoint_models.py:69-134,172` | add locator `kind="github_ref"` (new logs only) |
| Registry `trust/witness-logs`, `ENGINE_LOG_REGISTRY_SHA256`, `select`, `require_selected` | `src/witness_log_registry.py:73-76,228,263` | as-is; populated by the owner (§9) |
| Owner-signed identity binding `owner_ledger` | `src/publication_source.py:178-195` | template for the budget-ledger designation (§8) |
| Trust roles/namespaces (`anchor_witness`, `WITNESS_NAMESPACES`), `check_signature` | `src/policy_trust.py:107,88,332` | as-is; add the `witness-app-<id>` principal convention |
| Path A `createCommitOnBranch` with `expectedHeadOid` (request builder over a transport Protocol) | `src/publication_path_a.py:1-94` | reused for the exact-CAS pin advance (§4) |
| `GitHubReader` (TLS, App token), GET-only `Get` | `src/github_transport.py:208`; `src/github_protection_reader.py:44` | pin and ruleset **rule** reads |
| Observer protection evidence and its log | `src/github_observer.py:54-100`; bypass lists need write access, `src/github_protection.py:26-29` | extended to the pin repository: the **bypass lists** come only from observer evidence (P2-1) |
| Limits models and verification | `src/release_limits_models.py:55-61`; `src/publication_ledger.py:370-372` | extended with `ledger_id`, `sequence` (§8) |

**Missing (concrete):**
1. `PinAuthority` Protocol (tip, lineage, monotonic proof, exact-CAS advance, create-once). `_authority`, `_pin`, `_move` are hard-wired to `git_checkpoint` (`src/witness_checkpoint.py:328,355,515`; `git_checkpoint:57,264`).
2. `GitHubPinAuthority`: tip and first-parent lineage via Git Data API (reader App, Contents: read); bootstrap via Git Data API root commit + GraphQL `createRef` (fails if the ref exists); advance via GraphQL `createCommitOnBranch` with `expectedHeadOid` = the verified pin commit (exact CAS), under the witness App. Monotonicity: integrity-ruleset rules from the reader, bypass lists of both rulesets from observer evidence. Gap already named: `witness_authority_refs_not_on_github_ar7a_local` (`src/github_protection_models.py:108`).
3. **Correspondence verifier** (§5): maps every pinned entry to a stored anchor; replaces the head-only inclusion of revision 1.
4. `PinnedAnchorWitness` client (runner side): `submit` → witness service; `history` → read-only store view; verdict = AR5 verify + correspondence. `AnchorPin` (`src/control_plane_anchor.py:88-92`) is unused and superseded.
5. Witness service (owner user): Unix-socket server around `OfflineAnchorWitness` + `advance`, with digest-indexed idempotency (§6).
6. Budget-ledger designation and limits selection (§8). No field exists today (`src/publication_execute.py:110`; `src/publication_execution_models.py:126-142`).
7. Production arms of `stop_latch`, `budget`, `ar5_control_anchor`, `ar5_ledger_anchor`, `ar5_quarantine_anchor`, `ar7_quarantine_source` (`src/publication_authorize.py:505,422,517,528,540,575`), still under `decide`'s `production_execution_disabled` (`src/publication_execution_models.py:212`) until M16.
8. Auditor known-pin continuity (M9-7, §10), consumed by M10b.

## 3. Repository, App, process and key boundaries

**Repositories**
- `lovverk-forarbeider` (M3): publication target.
- **Pin repository** `bartoszkobylinski/lovspor-witness-pins` (private, owner's personal account with GitHub Pro): only `refs/heads/witness/<log>` refs, one commit per checkpoint, the single file `checkpoint.json` (`src/witness_checkpoint_models.py:41`).
  - **Integrity ruleset** `witness-integrity`, target `refs/heads/witness/*`, active: restrict deletions; block force pushes (non-fast-forward); require linear history; **bypass list empty**.
  - **Writer ruleset** `witness-writer`, target `refs/heads/witness/*`, active: restrict creations; restrict updates; **bypass list = the witness App only**. Rules aggregate across rulesets and the most restrictive applies, so the witness App bypasses only the writer rules, never deletion or force-push (P1-2).
- `lovspor` (engine): `trust/policy-signers`, `trust/witness-logs`, reader/runner configs and their pins; no witness data.

**Four Apps (never shared; CK, "Rules that hold for every step").** Before M9-0, CK Phase 3 spoke of three Apps installed on `lovverk-forarbeider` only; M9-0 corrects it to this table.

| App | Permissions | Installed on | Key/PEM location |
|---|---|---|---|
| runner (path-A publisher) | Contents: write, Metadata: read | `lovverk-forarbeider` **only** | runner user |
| reader | Administration: read, Metadata: read, **Contents: read** | `lovverk-forarbeider`, pin repo | engine host (read-only use) |
| observer | Administration: write (used GET-only), Metadata: read | `lovverk-forarbeider`, pin repo | observer host only |
| **witness** | Contents: write, Metadata: read (**no Administration**) | pin repo **only** | witness user only |

**Processes**
- Runner user (M13, Q8): runner PEM, bot key, runner-identity key, reader PEM. May connect to the witness socket and read the store (group r-x). Holds no witness key, witness PEM, observer key or observer PEM; cannot write the store or any pin.
- **Witness user** (owner authority, D5): dedicated, non-admin macOS account on the existing Mac mini, run by a LaunchDaemon the owner installs; witness key, witness PEM, anchor store (group read for the runner), checkpoint store, Unix socket (group rw). Its key, PEM and configuration are readable only by that account and root. Paths: runbook step R8.
- Observer (owner authority): observer key + PEM on the observer host (CK Phases 2 and 4).
- Auditor (M10b, owner account): its own repository-scoped read-only credential (decision §0.6), no write credential, no engine or publisher key; reads the pin repo and stores its own known pins (M9-7).

**Owner-side trust risks (documented, accepted):**
- The observer App's Administration: write on both repositories can change rulesets; "GET-only" is a code contract, not a permission (as already accepted for the publication repo, A:1823). Its PEM never leaves the observer host and is never exposed to the publisher.
- The owner, as repository admin, can disable rulesets or rewrite a ref; detected, not prevented, by observer evidence and auditor known pins (M9-7); A:1567-1568.
- **What the auditor's known pins guarantee, and what they do not.** Known pins detect a pin that moves backwards or whose history is rewritten (`pin_behind_known`, a lineage that no longer extends the known commit). They do **not** detect a validly signed malicious extension: whoever holds the witness key and the witness App credential (for example after a compromise of the witness account, or of root on the shared host) can append correctly signed, consistent anchors and checkpoints, and every verifier, the auditor included, accepts them. The auditor's independent checks of each publication's authorization (M10b: owner-signed policy, manifest binding) still apply, but forged ledger, STOP or attempt state is not detected by pin continuity. Residual accepted for FC10; cosigning or a separate witness host is later hardening (§11).
- **Store permissions.** `OfflineAnchorWitness` and `CheckpointStore` create private directories (`0700`) and files (`0600`) (`src/control_plane_witness.py:168-170`; `src/witness_checkpoint.py:202-204`). The production witness instance creates the anchor and checkpoint directories `0750` and their record files `0640`, group `lovspor-witness-read`, through an explicit mode parameter; lock files stay `0600`, keys and PEM stay `0600` in a `0700` directory. Runner-side reads are lock-free and read-only (create-only files never change once linked). Acceptance in M9-3.
- **Shared host (FC10).** The witness and the publisher run on one Mac mini under separate accounts. Account separation protects against a publisher process that stays within its own account. It does not protect against a compromise that reaches root or an administrator account on that host (a local privilege escalation from the runner account, a stolen admin password, malware installed by any admin account, or physical access to an unlocked or unencrypted disk): such an attacker can read the witness key and PEM, sign anchors and advance pins, and so forge consistent witness history. Mitigations for FC10: the runner account and every other non-owner account (including any CI account on the host) are standard, non-admin users with no sudo; FileVault on; the witness key and PEM readable only by the witness account; the LaunchDaemon plist owned by root; the M10b auditor runs **off the Mac mini's non-owner accounts** with its own credential and known pins, so a rewound pin is still reported. Residual accepted for FC10; a separate witness host is later hardening (§11).

**Keys (M7):** one witness key on the witness user, role `anchor_witness`, namespaces `lovspor-forarbeider-anchor` and `lovspor-forarbeider-checkpoint` (`WITNESS_NAMESPACES`, `src/policy_trust.py:88`), principal `witness-app-<App id>` (same binding rule as `observer-app-<id>`, A:1789-1794), never together with the owner or bot role (A:949). The owner key signs every log bootstrap (namespace `lovspor-forarbeider-log`, CK Phase 2).

## 4. Bootstrap, checkpoint verification and advancement

**Logs (pin repo, one ref each):** `anchors` (purpose `control_plane_anchors`, new literal: every AR5 anchor of every family); `quarantine` (`publication_quarantine`, `LogBootstrapV2` with `quarantine_ledger_id`, AR7b-3); `github-protection` (observer evidence, AR7c).

**Bootstrap (once per log, no TOFU, A:1558-1564):** the owner signs the bootstrap with authority `github_ref(<owner>/<pin repo>, refs/heads/witness/<log>)` and the witness key → the witness creates the genesis root commit and the ref with `createRef` (refused if the ref exists) → engine PR adds the registry line and `ENGINE_LOG_REGISTRY_SHA256` (owner merges) (A:1600-1605).

**Bootstrap order and the observer's own log (M9-0 review P1).** Normal verification proves a pin's monotonicity from the observer's signed evidence, and that evidence is itself anchored in the `github-protection` log on the same pin repository. The circle is broken once, by a bounded owner-authorized bootstrap; there is no permanent bypass:
1. **Declaration.** The `github-protection` log's owner-signed bootstrap carries the **expected pin protection**: the pin repository, the two ruleset names, the integrity ruleset's empty bypass list, the witness App id as the writer ruleset's sole bypass, and a `bootstrap_valid_until` at most 7 days after signing. This is a purpose-specific bootstrap field, the same pattern as `quarantine_ledger_id` for `publication_quarantine` (`src/witness_checkpoint_models.py:96-120`).
2. **Bootstrap state.** From pin creation until the first observation is pinned, `github-protection` is the only log that may exist, and its monotonicity is judged against the declaration plus the reader's view of the rules. In this state the log can record observations and nothing else: every production gate (M9-5) and every other log's verification reports `authority_bootstrapping` (deny); simulation is unchanged.
3. **First observation.** The observer reads both rulesets of the pin repository (it alone sees bypass lists, `src/github_protection.py:26-29`), signs the evidence and advances `github-protection` to sequence 1. Verification accepts it only if the observed protection equals the declaration exactly.
4. **Transition.** From sequence 1 on, monotonicity of **every** log, including `github-protection` itself, is judged from the latest pinned observation, never again from the declaration. Only then are the `anchors` and `quarantine` logs bootstrapped (runbook R9) and verified normally.
5. **Bound.** If no matching observation is pinned by `bootstrap_valid_until`, the log is `bootstrap_expired` for good; recovery is a new owner-signed bootstrap of a new log, with a registry PR. A declaration never authorizes a publication.
Residual: between the declaration and the first observation, protection rests on the owner's own provisioning (R3, R6) and the reader's rules view; the window is short, records no publication, and the first observation must confirm it.

**Advance (witness, under its store lock):** AR7a `advance` with `_move` implemented as `createCommitOnBranch(expectedHeadOid = verified pin commit, fileChanges = checkpoint.json)`. GitHub refuses the mutation if the branch head is not exactly `expectedHeadOid`: this is the **exact CAS**. A `PATCH /git/refs` with `force=false` is not used and is not a CAS (it checks only ancestry).

**Verification (runner and auditor):** `require_selected` (registry, owner-approved, authoritative, pinned-consistent) → `GitHubPinAuthority` reads tip + first-parent lineage → `_lineage`/`consistent` from genesis → AR7a `_compare` between the checkpoint store and the pin → **correspondence** (§5) → AR5 verify per family/scope. Monotonic proof (after the bootstrap above): the reader shows the integrity rules active on `refs/heads/witness/*`; the latest pinned observer evidence shows the integrity ruleset's bypass list empty and the writer ruleset's bypass list = exactly the witness App. Without that evidence: `authority_not_monotonic` (P2-1).

## 5. Correspondence between the pinned log and the anchor store (P1-1)

Let `E[1..n]` be the pinned `anchors` log entries (digests) and `S` the witness anchor store, keyed by (family, repository, scope).

**Refuse (existing AR5 statuses, no new ones):**
1. an entry `E[i]` with no stored anchor of that digest → `anchor_rolled_back` (store missing or restored);
2. two pinned entries for one key with the same anchor sequence and different digests, or a key whose pinned sequences are not exactly 1..k in log order → `diverged` (equivocation);
3. a key whose store head is below its highest pinned anchor → `anchor_rolled_back`;
4. a stored anchor whose digest is not pinned, unless it is an allowed pending state below → `diverged`;
5. a checkpoint store not `verified`/`pending_advance` against the pin (AR7a `_compare`) → that AR7a status, mapped to `store_unavailable` for AR5 callers.

**Allowed pending states (only these):**
- **P-A:** per key, at most one stored anchor not yet pinned, with sequence = highest pinned + 1 and `previous` = the highest pinned anchor's digest; it counts as **not anchored** for every AR5 verdict until pinned.
- **P-B:** the checkpoint store holds exactly one checkpoint beyond the pin (`pending_advance`), whose entry is the digest of a P-A anchor.

Everything an AR5 caller sees is computed from pinned anchors only. The five rollback-gap cases (A:1531-1536; strict xfail in `tests/unit/test_forarbeider_ar5_rollback_gap.py:58,83` and siblings) become passes: a store restored with the workspace fails rule 1 or 3, a second store fails rule 2 or 4. The verifier reads the full log each time; a verified-prefix cache is later hardening (§11).

## 6. Witness submission, retry and concurrency (P2-2)

The witness keeps an index `digest → (key, sequence, log position)` rebuilt from the verified pinned log and the store at start and after every write, never from the log head. `submit(anchor)`:
1. digest already pinned → return the stored `WitnessedAnchor` (`already_applied`), whatever the current head is and whichever families advanced since;
2. digest stored but not pinned (P-A, or P-B pending) → complete: finish `pending_advance` if present, else `advance` with this digest; return it;
3. otherwise CAS against the key's highest stored anchor (sequence, previous, count, existing `OfflineAnchorWitness` rules) → sign → create-only store write → `advance` → return.

| Crash window | State left | Recovery |
|---|---|---|
| W1: after store write, before checkpoint write | P-A | retry of the same anchor (or the witness's own start-up sweep) takes step 2 → `advance` |
| W2: after checkpoint write, before pin move | P-A + P-B | step 2 completes `pending_advance` (`src/witness_checkpoint.py:562-606`) |
| W3: after pin move, before reply | pinned | step 1 returns the existing anchor |
| Interleaving: another family's anchor pinned between crash and retry | unchanged for this key | steps 1–2 look up the digest, not the head: no duplicate entry |
A different anchor for a key in P-A is refused (`anchor_head_moved`) until the pending one is pinned, so a key never has two unpinned anchors. Concurrency: runner-side lock order unchanged, witness lock a leaf (A:972); one witness process with a store flock; the pin moves only by exact CAS; unavailability fails closed with no fallback or grace period (A:1379-1383), STOP latch still set locally (A:1008, A:1017).

## 7. AR5 family migration and M14 compatibility

- Families (9): `publication_attempts`, `recovery_receipts`, `stop_latch`, `budget_ledger`, `control_history`, `quarantine_ledger`, `quarantine_succession`, `workspace_identity`, `workspace_writer` (`src/control_plane_anchor_models.py:29-39,47-58`). All move to the one production witness and its `anchors` log; #1029 routing (control and attempts on the ledger's witness, `src/publication_anchors.py:83-102`) is unchanged because there is one witness.
- No data migration: production starts empty; every scope is created by the explicit `initialize` (no adoption, A:1328-1335).
- M14 (L2:133-139) preserved: (1) per family/scope append-only digest sequence, byte-exact head, same statuses (correspondence adds refusals only through existing statuses); (2) `initialize` refuses an anchored scope, now non-rollbackable; (3) entries opaque; (4) predecessor scopes retained read-only forever (append-only store and log), so recursive lineage (`src/publication_lineage.py`), `anchor_pending` and `awaiting_genesis` are unchanged.

## 8. Ledger identity, limits selection and fresh scopes (P2-3)

**Limits v2 schema (delivered in M9-4, independent of final values):** `ReleaseLimits` (`src/release_limits_models.py:55-61`) gains `ledger_id` and `sequence` (integer ≥ 1). M9-4 ships the schema and its checks with synthetic test values; M15 only signs the production record (sequence 1, the chosen root `ledger_id`, the M15a budgets). M9-4 therefore does not wait for production limits.

**Independent root designation (M9-0 review P2).** The root is fixed by the owner-signed `anchors` log bootstrap, which the engine-pinned registry selects; nothing the runner presents can replace it. For purpose `control_plane_anchors` the bootstrap carries two mandatory fields, the same pattern as `quarantine_ledger_id`: `root_ledger_id` and `root_limits_sha256`, the digest of the exact sequence-1 limits record. So:
- the root ledger is `root_ledger_id`, also while it is empty: it is valid as an anchored empty scope (explicit `initialize`), and its first entry must bind `root_limits_sha256` (`ledger_root_limits_not_designated` otherwise);
- a sequence-1 limits record whose digest is not `root_limits_sha256` is refused wherever it is presented (`root_limits_not_designated`), however valid its signature; a second root ledger id is never the root (`ledger_not_designated`);
- the root limits record must name `ledger_id == root_ledger_id` and `sequence == 1`;
- changing the root means a new `anchors` log (new owner bootstrap, registry PR); it is not a runtime choice.
The root limits are signed before the `anchors` bootstrap (runbook R9); they may carry the pilot values, and later limits arrive by succession.

**Deterministic selection of the current limits:** the runner does not choose. The current limits are the ones whose digest the head of the designated lineage's active ledger binds (every entry binds the chain's limits, M14 `ledger_limits_inconsistent`). Rules:
1. sequence 1 is exactly the designated root record above, naming the root ledger, whose first entry is not a genesis;
2. a succession to new limits requires `new.sequence == chain limits.sequence + 1` and `seal.successor_ledger_id == new.ledger_id` (`succession_limits_not_next`, `succession_ledger_not_designated`), so limits never roll back to an older or equal sequence;
3. a presented limits record whose digest is not the active chain's is refused (`limits_not_current`); an older record names a sealed ledger, which M14 already refuses (`ledger_sealed`).

**Designated lineage:** the active ledger is the one reached from `root_ledger_id` by proved M14 lineage, M14 succession and its sequence rules unchanged. A runner-selected fresh ledger has no designation (`ledger_not_designated`) and cannot spend; inherited halts and usage travel only by genesis. **Unrelated scopes** (any `budget_ledger` scope in the pinned log not on the designated lineage) are ignored for budgets and halts and raise an alert; they never fail the check, so a junk `initialize` cannot brick production. Check points: `_held` (`src/publication_ledger.py:361-367`), `_ledger_entries`/`_ledger_anchor` (`src/publication_authorize.py:370-379,525-531`), `succeed` (`src/publication_succession.py`).

**Fresh workspace (P3):** STOP is the owner's `control_history`, keyed by policy and read on the ledger's witness (#1029), not a workspace family; halts live in the ledger. A new workspace identity therefore cannot escape either; acceptance test in M9-5.

## 9. Owner provisioning (final order)

The step-by-step settings, key locations and verification are in the runbook ([`../forarbeider-m9-witness-provisioning.md`](../forarbeider-m9-witness-provisioning.md)); the FC10 checklist ([`../forarbeider-fc10-owner-checklist.md`](../forarbeider-fc10-owner-checklist.md)) carries the same order. Each step is the owner's; engineering only prepares public-key and pin PRs and runs read-only checks.

1. **R1** plan: GitHub Pro on the personal account (§0.1).
2. **R2** M3a: private `lovverk-forarbeider` with its rulesets (CK Phase 1).
3. **R3** M3b: private `lovspor-witness-pins` with the **integrity ruleset** only.
4. **R4** M7: create the dedicated standard `lovspor-witness` account first; then keys, including the witness key on that account (never the runner account).
5. **R5** M8: the four Apps (§3) and their installations; record ids.
6. **R6** M8: the **writer ruleset** (witness App sole bypass); enforcement and installation checks. **R6b** (after M9-2 and M9-6 merge, each run separately authorized): live witness-App probes on disposable synthetic refs.
7. **R7** M7b: the trust-root PR (incl. `witness-app-<id>`) and the reader config incl. the pin repo (owner merges).
8. **R8** M9: the witness service's paths, permissions and LaunchDaemon on the Mac mini; installed and started only after M9-3 merges.
9. **R9** M9, in this order: `github-protection` bootstrap with its expected-protection declaration; the observer's first observation pinned; root limits signed (sequence 1, `root_ledger_id`); `anchors` bootstrap naming `root_ledger_id` and `root_limits_sha256`; `quarantine` bootstrap; registry PR (owner merges).
10. **R10** M15: the remaining signed records; later limits only by succession (sequence 2, …).
11. **R11** M10b: the auditor's own read-only credential and first known pins (after M9-7 merges).

## 10. Implementation slices and acceptance

| Slice | Content | Acceptance (tests) |
|---|---|---|
| **M9-0 docs** | this design; the owner runbook; CK corrected to four Apps and the pin-repo steps; roadmap M8, M7b and M9 rows; architecture AR7a pointer; §12 M14 correction | owner accepts the design; links resolve; no code changes |
| **M9-1 pin seam** | `PinAuthority` Protocol; local-bare implementation = today's `git_checkpoint` path; locator `kind="github_ref"` | all AR7a/AR7b/AR7c tests unchanged green; one contract suite run against both implementations |
| **M9-2 GitHub pin authority** | reads via reader App; `createRef` bootstrap; `createCommitOnBranch` + `expectedHeadOid` advance (reusing `src/publication_path_a.py`); monotonic proof from reader rules + observer bypass evidence; observer targets the pin repo | on the stub HTTPS GitHub: stale `expectedHeadOid` refused (exact CAS); deletion, force push and sibling refused; reader-only read without observer evidence → `authority_not_monotonic`; integrity bypass list non-empty or writer bypass ≠ witness App → `authority_not_monotonic`; lineage fork → `pin_invalid`; runner token's installation excludes the pin repo; bootstrap state: a declaration-only log gates nothing (`authority_bootstrapping`), an expired declaration is `bootstrap_expired`, a first observation that differs from the declaration is refused. **Live probes** (runbook R6b, only on separately authorized disposable synthetic refs): the witness App's fast-forward is permitted; its deletion, its non-fast-forward update and a stale `expectedHeadOid` are refused |
| **M9-3 pinned AR5 witness** | witness service (§6), `PinnedAnchorWitness`, correspondence verifier (§5) | the five rollback-gap xfails pass (strict); missing entry, equivocation, rolled-back head each refuse with the §5 status; only P-A/P-B accepted; W1, W2, W3 each recover to identical bytes, each also with another family's anchor pinned in between (no duplicate entry); all M14 succession suites green against the pinned witness; **store permissions:** the production witness creates directories `0750` and records `0640` with the configured group, lock files `0600`; the runner-side verifier opens every file read-only and completes without the witness lock; a store or checkpoint directory that is group- or world-writable, or a key file that is not `0600`, refuses to start the service; on the Mac mini (owner-run, runbook R8) the runner account reads records and cannot create, write, rename or delete in either store, and cannot list the key directory |
| **M9-4 ledger designation and limits** | limits v2 `ledger_id`, `sequence` (synthetic values); §8 rules | RED/GREEN: another validly signed sequence-1 limits record refused (`root_limits_not_designated`); an empty designated root accepted and its first entry bound to `root_limits_sha256`; runner-selected fresh ledger refused; older or equal limits sequence refused on succession and on presentation; unrelated `budget_ledger` scope ignored with an alert, production not blocked; halts and usage inherited |
| **M9-5 production gates** | production arms of the six checks on the real pin (still denied by `decide` until M16) | roadmap acceptance (:74-77); a **fresh workspace** under an owner STOP is denied, and under an inherited ledger halt cannot reserve |
| **M9-6 provisioning probe** | read-only probe command: rulesets, bypass evidence, App installations, registry selection; plus the live witness-App probe mode run by the owner under the witness account (runbook R6b) | probe on a test repo reports each R3 and R6 condition, fails on each deliberately missing one |
| **M9-7 auditor pin continuity** | known-pin store and comparison for M10b (`Witnessing(known=…)`, `pin_behind_known`), using the auditor's own read-only credential | a rewound or rewritten pin between two auditor passes is reported; the auditor holds no write credential and no engine or publisher key; the documented residual (a validly signed malicious extension is not detected by known pins) is stated in the auditor's report |

Order: M9-0 → M9-1 → M9-2 → M9-3 → M9-4 → M9-5 → M9-6 → M9-7. M9-4 needs only the schema, not M15's values. Owner steps interleave per §9.

**Progress.** M9-0: merged (#1233). M9-1: `src/lovspor/forarbeider/pin_authority.py` (the `PinAuthority` Protocol, `LocalBareAuthority` over the unchanged `git_checkpoint`, `resolve`); `GitHubRefLocator` (`kind="github_ref"`) in `src/lovspor/forarbeider/witness_checkpoint_models.py`; a log that names it is `authority_unsupported` (fail-closed) until M9-2. Contract suite: `tests/unit/test_forarbeider_pin_authority_contract.py`, run against the local bare authority and a synthetic in-memory reference; M9-2 adds the GitHub authority to its parameters. M9-1 merged (#1240, `c41b518b`).

**M9-2 (merged, #1285, `495fc55e`).** `src/lovspor/forarbeider/github_pin_authority.py` (`GitHubPinAuthority`, `PinAccess`, `authorities` for `Witnessing.github`): reads through `github_pin_git.py` (Git Data API; blob and tree ids recomputed), bootstrap by a root commit plus GraphQL `createRef`, advance by path A's `commit_on_branch` (`createCommitOnBranch`, `expectedHeadOid` = the verified pin) judged by path A's `judged`; transports `github_pin_transport.py` (reader GET-only, witness POST-only to Git objects and GraphQL, each token down-scoped to the pin repository). Monotonic proof `pin_protection.py`: the reader's rules now plus every observation pinned in the pin repository's `github-protection` log, judged from the owner's `PinProtectionDeclaration` (bootstrap v3, `witness-log-bootstrap/3`, at most 7 days) for the first observation and from the previous observation for each renewal; new statuses `authority_bootstrapping` and `bootstrap_expired`. Observer: `github_pin_observer.py` (`capture_pin`, `announce_pin`, which refuses an observation a verifier would refuse before the log moves). AR7a now checks every authority's lineage answer itself: a root first, each parent the commit before, the tip read last. Owner decisions (2026-12-11): one observation proves the bypass lists for `EVIDENCE_VALID_SECONDS` = 86400 (24 h), accepted; `github_pin_transport.py` is accepted as the reviewed network boundary of the pin authority. Future operational target, not implemented in M9-2 (no scheduler in this slice): the observer renews every 6 h, an alert fires after 12 h without a renewal, and the authority fails closed when the last observation expires. Stub and synthetic-key tests only; live enforcement stays R6b/M9-6.

**M9-3 (merged, #1298, `3efeec3c`).** Witness side: `src/lovspor/forarbeider/anchor_witness_service.py` (`AnchorWitnessService`, `ServiceConfig`) wraps the existing `OfflineAnchorWitness` (now with explicit modes) and AR7a `advance` under one service lock; `submit` looks the anchor's digest up in the whole store and log, never in the head (pinned: the stored anchor again; stored but unpinned: complete the pending checkpoint or append the digest; otherwise CAS, sign, store, pin), so W1, W2 and W3 each recover to the stored bytes without a second entry, also with another family's anchor pinned in between; `start` refuses unsafe store or key permissions and completes what a crash left pending. Runner side: `pinned_anchor_witness.py` (`PinnedAnchorWitness`, `WitnessChannel`): `submit` goes to the service, `history` returns only pinned anchors. Correspondence (§5): `anchor_correspondence.py` reads the store and the log lock-free and read-only on every call and refuses with the existing AR5 statuses (`anchor_rolled_back`, `diverged`, `store_unavailable`, `anchor_invalid`), accepting only P-A and P-B; a refusal reaches AR5 through `WitnessRefusedError`, whose status `verify` reports as is. The `anchors` log's purpose is `control_plane_anchors`. Store permissions: `store_modes.py` (`StoreModes`; `production(group)` = directories `0750`, records `0640` with the group, set explicitly whatever the umask; locks `0600`; the offline default stays `0700`/`0600`); `CheckpointStore` takes the same modes. The five rollback-gap strict xfails pass against the pinned witness (`tests/unit/test_forarbeider_ar5_rollback_gap.py`); the rig-based M14 suites run against it with `LOVSPOR_TEST_PINNED_WITNESS=1` (a synthetic stub pin shared between the processes a test spawns); where a suite tampers with the store outside the witness, the pinned expectation is the §5 status (a lost or truncated anchor is `anchor_rolled_back` and is never completed again; a planted record is `anchor_invalid`). Transport: `src/lovspor/witness_socket.py` is the Unix-socket server and client (length-framed, at most 64 KiB, socket file `0660` with the runner's group, one request per connection), outside the trust package, which imports no socket and never imports it; `witness_wire.py` (`RemoteChannel`, `answer`, `WitnessReply`) is the codec inside it: canonical anchor bytes in, the stored witnessed anchor or the refusal with its AR5 status out, and an unreachable socket or a non-canonical reply refuses as `anchor_store_unavailable`. Neither boundary test changed (#1299). Time: the service and the runner's view take each operation's verification time once from an injected clock (`ServiceConfig.clock`, `PinnedAnchorWitness(..., clock)`), never `Witnessing.at` from start-up, so a key or evidence that expires while the service runs refuses from then on (`tests/unit/test_forarbeider_witness_clock.py`). The owner accepted the transport (#1299) at the M9-3 review. Owner-run (runbook R8): account isolation and the LaunchDaemon on the Mac mini.

**M9-4 (draft PR).** Limits v2: `ReleaseLimits` (`schema_version` 2, domain `release-limits.v2`) names `ledger_id` and `sequence`, and `LimitsEvidence` carries both. Designation: the `anchors` log's bootstrap v4 (`LogBootstrapV4`, `witness-log-bootstrap/4`, purpose `control_plane_anchors` only) carries the owner's `LedgerDesignation` (`root_ledger_id`, `root_limits_sha256`, `root_limits_sequence`, `replaces_ledger_id`); the registry's `SelectedCheckpoint` exposes it as `designation`, which M9-5 hands to the production `BudgetLedger`. Enforcement: `src/lovspor/forarbeider/ledger_designation.py`, applied to a `BudgetLedger` that carries `designation`, through the existing choke points (`publication_ledger.checked`, `_record`'s plan, `publication_succession.succeed`):
- a ledger not reached by genesis from the root is `ledger_not_designated`;
- a root whose first entry does not bind the designated limits is `ledger_root_limits_not_designated`, and an empty root is valid;
- a record at the root's sequence that is not the designated one is `root_limits_not_designated`, and presented limits other than the active chain's are `limits_not_current`;
- a succession must take the next sequence and name its successor (`succession_limits_not_next`, `succession_ledger_not_designated`);
- budget-ledger scopes of the pinned log off the lineage (`PinnedAnchorWitness.scopes`) are returned as `ledger_scope_unrelated:<id>` alerts by `ledger_designation.unrelated` and never fail a check.

The active ledger's limits sequence is the root's plus its depth in the M14-proved lineage, because every succession changes the limits by exactly one; the chain therefore needs no stored sequence. **Implementation choice for owner review:** a replacement log (the carried requirement below) names `replaces_ledger_id` and its root limits' `root_limits_sequence`; its root must open with a genesis from the replaced ledger (`ledger_replacement_not_inherited` otherwise), so usage and halts carry over by M14 genesis. A first log has `root_limits_sequence` 1 and no `replaces_ledger_id`. A ledger without a designation is judged by M14 alone, as before. The designation reads no clock; the per-operation clock (M9-3) and trust-root isolation are unchanged.

**Requirements carried forward (accepted at the M9-0 review; not implemented by M9-1):**
- **M9-2 (implemented in PR #1285, `tests/unit/test_forarbeider_github_pin_renewal.py`):** renewal of the protection observation is proved without a circular dependency: a renewed observation is judged against the previous pinned observation and the reader's rules, never against evidence that only the renewed observation itself would supply; tested RED/GREEN on the stub.
- **M9-5 (recorded at the M9-3 review, 2026-12-12):** production integration selects the `anchors` log only as the designated `control_plane_anchors` log of the trusted registry (`witness_log_registry.require_selected`: owner-approved, engine-selected, pinned-consistent) and hands the service and every `PinnedAnchorWitness` that selection, never a log a caller offers. M9-3 verifies against the log it is given and does not select one; ledger designation stays M9-4.
- **M9-4 (implemented in the M9-4 draft PR, `tests/unit/test_forarbeider_ledger_designation.py`):** replacing a log (a new owner bootstrap and registry entry, §4 bound and §8 root change) never resets accounting or inherited halts: usage and halts of the designated lineage carry over to the replacement, and a replacement that would start from an empty budget or without an inherited halt is refused.

## 11. FC10 prerequisites vs. later hardening

**FC10 prerequisites:** M9-0…M9-7; §9 R1–R11; the `github-protection` bootstrap transitioned (first matching observation pinned); integrity/writer ruleset split; observer bypass evidence for the pin repo; auditor known pins (M9-7 + R11).
**Later hardening (not FC10):** #1057 and AR5d-2 (D6); witness on a separate host; verified-prefix cache for the full-log scan; witness replication or cosigning; automated key rotation; adoption of pre-existing unanchored records (A:980).

## 12. M14 status correction (applied by the M9-0 PR; line numbers at `ed1b79cb`)

- `docs/proposals/forarbeider-fc10-roadmap.md:47`: replace the bold span `**Slice 1 (`consume`, `account_withheld`) merged (#1216); slice 2 (succession: seal, genesis, lineage) implemented, in review**` with `**Slice 1 (`consume`, `account_withheld`) merged (#1216); slice 2 (succession: seal, genesis, lineage) merged (#1226, `fcbc52cf9b8e8eeaefbb76c48ddfd566a8c5aaf8`). M14 complete.**`
- `docs/proposals/forarbeider-fc10-roadmap.md:103`: `(slice 2: implemented, in review;` → `(slice 2: merged, #1226, `fcbc52cf`; M14 complete;`
- `docs/proposals/forarbeider-full-corpus-architecture.md:1228`: `slice 2 (in review) implements ledger succession.` → `slice 2 (merged, #1226, `fcbc52cf`) implements ledger succession. M14 is complete.`
- `docs/proposals/forarbeider-ledger-v2.md:3`: `is implemented (§4) and in review.` → `is merged (#1226, `fcbc52cf9b8e8eeaefbb76c48ddfd566a8c5aaf8`). M14 is complete.`
Production prerequisites stay listed unchanged (L2:144-149; A:1292): ledger identity (designed §8), incident resolution and owner RESUME, pending-consume expiry, production witness (this design).

## 13. Finding-by-finding resolution

| Finding | Resolution | Where |
|---|---|---|
| P1-1 head-only inclusion misses rollback/fork | full correspondence; missing, equivocation, rolled-back head refused; only P-A/P-B pending | §5, M9-3 |
| P1-2 bypass covers every rule | integrity ruleset (no bypass) + writer ruleset (witness App sole bypass); witness App without Administration | §0.2, §3, M9-2, R3/R6 |
| P2-1 reader cannot see bypass lists | bypass lists from observer evidence; reader proves rules only; missing evidence → `authority_not_monotonic` | §4, M9-2 |
| P2-2 head-dependent idempotency | digest index; W1/W2/W3 + interleaving defined | §6, M9-3 |
| P2-3 junk scope bricks ledger; limits selection unstated | designated lineage; unrelated scopes ignored + alert; limits `sequence`, deterministic selection, no rollback | §8, M9-4 |
| P2-4 checklist order, three vs four Apps | writer ruleset after M8; four-App table; CK corrected in M9-0; witness account owned by R8 | §3, §9, M9-0 |
| P2-5 auditor pins unowned | slice M9-7 + step R11 | §10, §9 |
| P3 `force=false` not CAS | exact CAS via `createCommitOnBranch` + `expectedHeadOid` | §0.3, §4, M9-2 |
| P3 observer Administration: write | documented owner-side trust risk; PEM never on the runner | §3 |
| P3 M9-4 depends on M15 | schema in M9-4 with synthetic values; M15 signs values only | §8, §10 |
| P3 §11 `****` formatting | whole bold span replaced | §12 |
| P3 fresh workspace and STOP | reasoning + acceptance test | §8, M9-5 |
| M9-0 review P1 observer bootstrap circularity | bounded owner-signed expected-protection declaration in the `github-protection` bootstrap; bootstrap state gates nothing; transition at the first matching observation; expiry | §4, M9-2, R9 |
| M9-0 review P2 initial ledger designation | `root_ledger_id` and `root_limits_sha256` in the `anchors` bootstrap; empty root valid; other sequence-1 records refused | §8, M9-4, R9 |
| M9-0 review P2 provisioning | witness account before R4/R5, service only after M9-3; live witness-App probes on authorized synthetic refs | §9, M9-2, R4, R6b, R8 |
| M9-0 review P3 store permissions | production modes `0750`/`0640` by parameter; lock-free read-only verifier; owner-run isolation checks | §3, M9-3, R8 |
| M9-0 review P3 auditor guarantees | known pins detect rollback and rewrite, not a validly signed malicious extension after witness compromise | §3, M9-7 |
| Wrong references (6) | decisions :337-338; `WITNESS_NAMESPACES` :88; `git_checkpoint` full path :57,264; L2:145; A:1292; A:949 | header, §2, §3, §12 |

## 14. Implementation dependencies

| Slice | Needs (code) | Needs (owner provisioning, runbook) |
|---|---|---|
| M9-0 | — | — |
| M9-1 | M9-0 | — |
| M9-2 | M9-1 | none for the stub tests; R1–R6 and a separately authorized R6b for the live probes |
| M9-3 | M9-1 (tests on the local-bare authority); M9-2 for the GitHub authority | — |
| M9-4 | M14 (complete); M9-3 (unrelated scopes come from the correspondence verifier) | — |
| M9-5 | M9-2, M9-3, M9-4 | **M7b** (R7: trust root with `witness-app-<id>`, reader config incl. the pin repo), R8–R9 (witness account, logs, registry) for the production pass |
| M9-6 | M9-2 | R1–R6 to run it |
| M9-7 | M9-2 | R11 (auditor credential and first known pins) |

M7b stays the prerequisite for anything that verifies against the engine-pinned trust root in production: the witness key's principal, the log bootstraps' signatures and the registry entries all need it. M9-1 to M9-4 run on synthetic keys and need no provisioning.

## 15. Owner decisions still open

None for M9's design. Every step that creates a repository, an App, a key or a credential stays a separate owner action (runbook), as does production GO (D9).
