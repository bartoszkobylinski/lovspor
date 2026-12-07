# Forarbeider FC10: the owner's operational checklist

**For:** the project owner. **Status:** a checklist. It grants nothing, and doing a step is not production GO (owner decision 9, 2026-12-07).
**Plan:** [`proposals/forarbeider-fc10-roadmap.md`](proposals/forarbeider-fc10-roadmap.md) (M-numbers below). **Decisions:** [owner decisions §9](proposals/forarbeider-owner-decisions.md#9-owner-decisions-of-2026-12-07-binding). **Detailed App steps:** [`forarbeider-ar7-provisioning.md`](forarbeider-ar7-provisioning.md).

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
  - Making the repository public is a later owner act. It is not part of FC10's preparation.
- [ ] **M9, witness pin repository** (owner decision 5).
  - Create a **separate private** repository under the owner's account for the witness pins.
  - The publisher (runner) App is **not** installed on it and gets no access.
  - Its protected ref and ruleset follow M9's design, which engineering delivers before this step is final.

**Done when:** both repositories exist and are private. The publisher App has no access to the pin repository. The root commit of `lovverk-forarbeider` is recorded.

## Phase 2: key ceremony (M7, after M1)

Generate each key offline as Ed25519, on the host where it will be used. Give engineering only the public key line, with its principal and namespaces.

| Key | Purpose (namespaces) | Holder and host | Storage |
|---|---|---|---|
| Owner key | policy, limits, control (STOP/RESUME), inventory, quarantine, source binding, witness-log bootstraps | the owner, on the owner's Mac | passphrase, system Keychain; rotate every 12 months and at once on suspicion (D6) |
| Bot key | `lovspor-forarbeider-release`, `lovspor-forarbeider-publication` (manifest and attestation signatures) | the dedicated runner user (Q8) | readable by that user only (`0600`, regular file) |
| Runner-identity key | `lovspor-forarbeider-runner-identity` **only**, principal `runner-app-<id>` | the runner | a separate file, never the bot key (#1129) |
| Anchor and checkpoint witness key(s) | anchor and checkpoint namespaces | the witness process, under the owner's authority (owner decision 5) | not on the runner user |
| Observer signing key | the observation namespace, principal `observer-app-<id>` (owner decision 6) | the observer host | not on the runner user |

- [ ] Generate the keys above, each with `ssh-keygen -t ed25519` on its own host.
- [ ] Hand engineering the public lines. Engineering opens a PR that adds them to `trust/policy-signers` and updates `ENGINE_TRUST_ROOT_SHA256`; the owner reviews and merges it.

**Done when:** the trust-root pin test passes on `main`, and every private key is on its own host only.

## Phase 3: GitHub Apps (M8, after M3 and M7)

Follow [`forarbeider-ar7-provisioning.md`](forarbeider-ar7-provisioning.md) steps 1–5 for the **reader** and the **runner**. The runner App is the path-A publisher: Contents: write and Metadata: read, on `lovverk-forarbeider` only. Then:

- [ ] **Observer App** (protection observer, AR7c-2).
  - Administration: write and Metadata: read, used GET-only.
  - Installed on `lovverk-forarbeider` only.
  - Its PEM lives on the observer host, never the runner's.
- [ ] Record each App's id, slug and installation id. Engineering writes `trust/github-reader` and `trust/runner-installation` with their pins; the owner merges.
- [ ] **#1046 probe (M12).** Once, on the private repository, let engineering run the Git Data API publish probe with the runner App token, and record the result.

**Done when:** `send_recheck` reads every §9.7 rule as `verified` from the observer's signed evidence. The runner installation approval is pinned and valid for at most 90 days.

## Phase 4: hosts (M13)

- [ ] Create a **dedicated macOS user** for the runner on the owner's Mac (Q8). It holds the runner App PEM, the bot key and the runner-identity key, and nothing of the owner's.
- [ ] Decide the observer host and the witness host. Both run under the owner's authority, not the runner user.
- [ ] Choose the alert channel. Its address is a secret and never goes in a repository.

## Phase 5: limits and signed records (M15a, M15)

- [ ] **M15a.** Fix the remaining daily budgets and measurable anomaly thresholds, from engineering's proposal with measured baselines.
  - The pilot limits stay one document and one batch per day, at most 100 files or 25 MB per batch.
  - Document-local failures quarantine the document; trust, policy and source failures halt (architecture §9.4).
- [ ] **M15.** Sign with the owner key:
  - the source policy v2, with `automated_publication: true`, the pilot limits and a reference to the M2 assessment;
  - the `AutomatedPublicationApproval`;
  - the limits;
  - RESUME of `initial_stop`;
  - `PublicationSourceBinding v1` (#1037);
  - the runner approval.

## Phase 6: final decision (M16, not now)

- [ ] **Production GO**: a separate, written owner decision, given only when every M-item is done and every check passes on path A. Until then `production_execution_disabled` stays in force.

## Recurring after FC10

| What | When |
|---|---|
| Runner installation approval | at most every 90 days, and after any change to the installation |
| Terms search (`none_identified`) | every 30 days |
| Limits | on expiry, by ledger succession (ledger v2) |
| Owner key | every 12 months, at once on suspicion |
| Runner-identity key | rotate per the provisioning doc ("Rotation and revocation") |
