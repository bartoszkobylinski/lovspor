# Forarbeider FC10: the owner's operational checklist

**Paused (2026-12-12, #1311):** the publication ceremony this document plans or provisions is paused by owner decision; forarbeider are published on the simple path ([decisions §22](decisions.md#22-forarbeider-the-simple-publication-path-decided-2026-12-12-1311)). Kept for a later re-enable.

**For:** the project owner. **Status:** a checklist. It grants nothing, and doing a step is not production GO (owner decision 9, 2026-12-07).
**Plan:** [`proposals/forarbeider-fc10-roadmap.md`](proposals/forarbeider-fc10-roadmap.md) (M-numbers below). **Decisions:** [owner decisions §9](proposals/forarbeider-owner-decisions.md#9-owner-decisions-of-2026-12-07-binding). **Detailed App steps:** [`forarbeider-ar7-provisioning.md`](forarbeider-ar7-provisioning.md). **Witness (M9) steps R1–R11:** [`forarbeider-m9-witness-provisioning.md`](forarbeider-m9-witness-provisioning.md).

**Rules that hold for every step:**

- Keys and Apps are made by the owner, by hand. No tool, agent or script creates, installs, rotates or revokes a credential.
- Agents can prepare only the files that hold public keys and pins, as a PR. They never receive a private key, a PEM or a passphrase.
- No private key, PEM, passphrase, token, installation secret or ntfy topic enters a repository, an issue, a PR, CI or a chat log.
- Each identity has its own key. A key is never shared between two identities, and an App never serves two roles.
- Path B stays disabled (owner decision 7). Nothing below provisions a path-B publisher.

The order follows the dependencies. Steps in the same phase can be done in any order.

## Phase 0: now (needs nothing else)

- [ ] **M2, legal assessment.** Start the written assessment. The owner may write and sign it; an independent review is recommended, above all before mass publication. It answers, for the FC10 candidate's family, the questions in owner decisions §5. A question it leaves open stays a release gap.
- [ ] **M2a, candidate.** Prefer a Prop. L with no unresolved third-party quotations, privacy issues or problematic attachments. Engineering checks the candidate on staged evidence before the policy is signed.
- [ ] **M1.** Merge the decision record (owner decisions §9 in lovspor) and ADR-0025 (lovspor-notebook).

## Phase 1: repositories (after M1)

- [ ] **M3, publication repository.**
  - Create `bartoszkobylinski/lovverk-forarbeider`, **private**, with `main` as its only long-lived branch.
  - Add the rulesets of architecture §9.7: R-integrity, R-writers, and the tag ruleset on `refs/tags/forarbeider-attestation-*` that blocks update and delete, with **no bypass actor**.
  - Record the initial commit's SHA. Engineering puts it in FC9b's per-repository trusted root (M4).
  - With engineering, confirm that every required rule is supported and enforced on your account and plan (roadmap §2a). Linear history, signed commits and R-writers with the App as bypass actor were not part of the 2026-11-30 live probe. If a rule cannot be enforced, stop here.
  - Making the repository public is a separate, later owner act (Phase 7). It is not part of FC10's preparation.
- [ ] **M9, witness pin repository** (owner decision 5; runbook R1, R3).
  - Keep GitHub Pro on the personal account; it supports branch rulesets on private repositories.
  - Create **`bartoszkobylinski/lovspor-witness-pins`**, **private**.
  - Add the **integrity ruleset** `witness-integrity` on `witness/*`: restrict deletions, require linear history, block force pushes, **no bypass actor**. The writer ruleset follows in Phase 3, once the witness App exists.
  - The publisher (runner) App is **not** installed on it and gets no access.

**Done when:** both repositories exist and are private. The publisher App has no access to the pin repository. The root commit of `lovverk-forarbeider` is recorded.

## Phase 2: key generation (M7, after M1, in parallel with Phase 1)

Generate each key offline as Ed25519, on the host where it will be used. **Register nothing yet.** The observer, runner and witness keys are bound to App ids (`observer-app-<id>`, `runner-app-<id>`, `witness-app-<id>`) that exist only after Phase 3.

| Key | Purpose (namespaces) | Holder and host | Storage |
|---|---|---|---|
| Owner key | policy, limits, control (STOP/RESUME), inventory, quarantine, source binding, witness-log bootstraps | the owner, on the owner's Mac | passphrase, system Keychain; rotate every 12 months and at once on suspicion (D6) |
| Bot key | `lovspor-forarbeider-release`, `lovspor-forarbeider-publication` (manifest and attestation signatures) | the dedicated runner user (Q8) | readable by that user only (`0600`, regular file) |
| Runner-identity key | `lovspor-forarbeider-runner-identity` **only**, principal `runner-app-<id>` | the runner | a separate file, never the bot key (#1129) |
| Witness key | `lovspor-forarbeider-anchor` and `lovspor-forarbeider-checkpoint`, principal `witness-app-<id>` | the dedicated `lovspor-witness` account on the Mac mini, under the owner's authority (owner decision 5; runbook R4) | `/Users/lovspor-witness/keys/witness_ed25519`, `0600`; never on the runner user |
| Observer signing key | the observation namespace, principal `observer-app-<id>` (owner decision 6) | the observer host | not on the runner user |

- [ ] First create the dedicated **standard** macOS account `lovspor-witness` on the Mac mini (no administrator rights, no service yet; runbook R4).
- [ ] Generate the keys above, each with `ssh-keygen -t ed25519` on its own host.

**Done when:** every private key exists on its own host only. No public line is registered yet.

## Phase 3: GitHub App registration (M8, after M3)

Create and install the Apps following [`forarbeider-ar7-provisioning.md`](forarbeider-ar7-provisioning.md) steps 1 and 3 (App creation, installation, private key) for the **reader** and the **runner**. The runner App is the path-A publisher: Contents: write and Metadata: read, on `lovverk-forarbeider` only. Then:

- [ ] **Observer App** (protection observer, AR7c-2).
  - Administration: write and Metadata: read, used GET-only.
  - Installed on `lovverk-forarbeider` and `lovspor-witness-pins`.
  - Its PEM lives on the observer host, never the runner's. Its Administration: write can change rulesets: an owner-side trust risk you accept (M9 design §3).
- [ ] **Reader App:** add Contents: Read-only and install it also on `lovspor-witness-pins` (runbook R5).
- [ ] **Witness App** (M9, new): Contents: Read and write, Metadata: Read-only, **no Administration**; installed on `lovspor-witness-pins` only; PEM at `/Users/lovspor-witness/keys/witness-app.pem` (runbook R5).
- [ ] **Writer ruleset** `witness-writer` on `lovspor-witness-pins` (`witness/*`): restrict creations and updates, the witness App as sole bypass actor; then the enforcement checks (runbook R6).
- [ ] Record each App's id, slug and installation id.

**Done when:** the four Apps exist with their stated permissions; the runner App is installed on `lovverk-forarbeider` only, the witness App on `lovspor-witness-pins` only, the reader and observer on both; both pin rulesets are active and verified (runbook R6); the ids are recorded.

## Phase 3b: trust-root finalization (M7b, after Phases 2 and 3)

- [ ] Hand engineering the public key lines, with the App ids for `observer-app-<id>`, `runner-app-<id>` and `witness-app-<id>`, and the App records (runbook R7).
- [ ] Engineering opens one PR. It adds the lines to `trust/policy-signers`, sets `ENGINE_TRUST_ROOT_SHA256`, and writes `trust/github-reader` (including `lovspor-witness-pins`) and `trust/runner-installation` with their pins (provisioning doc steps 2, 4 and 5). You review and merge it.
- [ ] **#1046 probe (M12).** Authorize, explicitly and in writing, one **isolated test repository** for the probe. Engineering runs it there with **synthetic material only**:
  - a GraphQL `createCommitOnBranch` publication;
  - a Git Data API attestation tag.

  No real corpus content is published before production GO.

**Done when:**
- the pin tests pass on `main`;
- `send_recheck` reads every §9.7 rule as `verified` from the observer's signed evidence;
- the runner installation approval is pinned and valid for at most 90 days.

## Phase 4: hosts (M13)

- [ ] Create a **dedicated macOS user** for the runner on the owner's Mac (Q8). It holds the runner App PEM, the bot key and the runner-identity key, and nothing of the owner's.
- [ ] Decide the observer host. It runs under the owner's authority, not the runner user.
- [ ] **Witness service** (decided 2026-12-09): on the `lovspor-witness` account created in Phase 2, its paths, permissions and LaunchDaemon, installed and started only after M9-3 merges (runbook R8). The shared-host risk is accepted (M9 design §3).
- [ ] **Live witness-App probes**, each separately authorized, on disposable synthetic refs only, after M9-2 and M9-6 merge (runbook R6b).
- [ ] **Witness logs and root limits**, in order: `github-protection` bootstrap and its first observation; root limits (sequence 1); `anchors` and `quarantine` bootstraps; registry PR (runbook R9).
- [ ] **Auditor credential** (M10b): a separate fine-grained read-only token for `lovspor-witness-pins` and `lovverk-forarbeider`, after M9-7 merges (runbook R11).
- [ ] Choose the alert channel. Its address is a secret and never goes in a repository.

## Phase 5: limits and signed records (M15a, M15)

- [ ] **M15a.** Fix the remaining daily budgets and measurable anomaly thresholds, from engineering's proposal with measured baselines.
  - The pilot limits stay one document and one batch per day, at most 100 files or 25 MB per batch.
  - Document-local failures quarantine the document; trust, policy and source failures halt (architecture §9.4).
- [ ] **M15.** Sign with the owner key:
  - the source policy v2, with `automated_publication: true`, the pilot limits and a reference to the M2 assessment;
  - the `AutomatedPublicationApproval`;
  - the limits: the sequence-1 root limits are signed in Phase 4 (runbook R9 step 3); other values arrive by ledger succession under the next sequence (M9 design §8);
  - RESUME of `initial_stop`;
  - `PublicationSourceBinding v1` (#1037);
  - the runner approval.

## Phase 6: final decision (M16, not now)

- [ ] **Production GO**: a separate, written owner decision, given only when every M-item is done and every check passes on path A. Until then `production_execution_disabled` stays in force. GO does not make the repository public.

## Phase 7: repository visibility (M16a, separate owner action)

- [ ] **Private → public**: a separate, written owner action, required before any public release. Neither GO nor an FC10 run implies it.
  - Before it, the D10 conditions for public release must hold and the AR7 verifier must read the rulesets as enforced.
  - After it, the verifier reads visibility and rulesets again on the next run.

## Recurring after FC10

| What | When |
|---|---|
| Runner installation approval | at most every 90 days, and after any change to the installation |
| Terms search (`none_identified`) | every 30 days |
| Limits | on expiry, by ledger succession (ledger v2) |
| Owner key | every 12 months, at once on suspicion |
| Runner-identity key | rotate per the provisioning doc ("Rotation and revocation") |
| Auditor token, witness key and PEM | per the M9 runbook, "Recurring" |
