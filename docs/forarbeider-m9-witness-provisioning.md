# Forarbeider M9: owner runbook for the production witness

**Paused (2026-12-12, #1311):** the publication ceremony this document plans or provisions is paused by owner decision; forarbeider are published on the simple path ([decisions §22](decisions.md#22-forarbeider-the-simple-publication-path-decided-2026-12-12-1311)). Kept for a later re-enable.

**For:** the project owner. **Status:** a runbook. Doing a step grants nothing and is not production GO (owner decision 9). **Design:** [`proposals/forarbeider-m9-witness.md`](proposals/forarbeider-m9-witness.md). **Order within FC10:** [`forarbeider-fc10-owner-checklist.md`](forarbeider-fc10-owner-checklist.md).

**Who does what.** Every step is marked:
- **OWNER**: only you do it, by hand. No agent, tool or script creates, installs, rotates or revokes a repository, App, key or credential.
- **ENGINEERING PR**: engineering prepares a PR holding public keys, ids and pins only; you review and merge it.
- **AUTOMATED CHECK**: a read-only check engineering runs once its slice exists (M9-6, M9-7); it holds no write credential.

**Never expose a secret to an agent.** No private key, App PEM, passphrase, token or ntfy topic is pasted into a chat, an issue, a PR, CI or a repository, and no agent is asked to read one. What you may share with engineering: public key lines (`.pub`), App ids, slugs, installation ids, repository names, and the outputs of the verification commands below, which print no secrets. A PEM is downloaded by your browser and moved straight to the account that uses it.

## R1. Plan (OWNER)

- Keep **GitHub Pro** on the personal account `bartoszkobylinski` (owner decision 2026-12-09: Pro supports branch rulesets on private repositories; Team is not required).
- Verify: Settings → Billing and plans shows Pro. Enforcement itself is verified in R3 and R6.

## R2. M3a: publication repository (OWNER)

As in the FC10 checklist, Phase 1: private `bartoszkobylinski/lovverk-forarbeider`, `main` only, rulesets R-integrity, R-writers and the attestation tag ruleset with no bypass actor; record the root commit SHA.

## R3. M3b: pin repository and its integrity ruleset (OWNER)

1. Create **`bartoszkobylinski/lovspor-witness-pins`**: Private; description "lovspor witness pins (M9)"; a README on `main` is allowed, nothing else. Do not install the runner App on it, now or later.
2. Settings → Rules → Rulesets → New ruleset → New branch ruleset:
   - Name: `witness-integrity`; Enforcement status: **Active**.
   - Bypass list: **empty**.
   - Target branches: Add target → Include by pattern → `witness/*`.
   - Rules: **Restrict deletions** ✓, **Require linear history** ✓, **Block force pushes** ✓. Nothing else.
   - Equivalent API body (if you prefer `gh api -X POST repos/bartoszkobylinski/lovspor-witness-pins/rulesets --input integrity.json`):
     ```json
     {"name": "witness-integrity", "target": "branch", "enforcement": "active",
      "bypass_actors": [],
      "conditions": {"ref_name": {"include": ["refs/heads/witness/*"], "exclude": []}},
      "rules": [{"type": "deletion"}, {"type": "non_fast_forward"}, {"type": "required_linear_history"}]}
     ```
3. Verify (output is shareable):
   ```bash
   gh repo view bartoszkobylinski/lovspor-witness-pins --json visibility -q .visibility   # PRIVATE
   gh api repos/bartoszkobylinski/lovspor-witness-pins/rules/branches/witness/probe -q '.[].type'
   # expect: deletion, non_fast_forward, required_linear_history
   ```

## R4. M7: witness account, then keys (OWNER)

1. **Create the witness account first** (before any witness key or PEM exists): System Settings → Users & Groups → Add User: **Standard** account, short name `lovspor-witness`, not an administrator. Create its key directory: `sudo -u lovspor-witness -H mkdir -m 0700 /Users/lovspor-witness/keys`. Install no service yet (R8, after M9-3).
2. Verify: `dseditgroup -o checkmember -m lovspor-witness admin` prints that it is **not** a member.
3. Generate every key as in the FC10 checklist, Phase 2. The witness key is new:

| Key | Account and path | Namespaces / principal | Notes |
|---|---|---|---|
| Witness key | macOS account `lovspor-witness` (step 1): `/Users/lovspor-witness/keys/witness_ed25519`, mode `0600`, directory `0700` | `lovspor-forarbeider-anchor`, `lovspor-forarbeider-checkpoint`; principal `witness-app-<witness App id>` (registered in R7) | no passphrase: the LaunchDaemon uses it unattended; protected by the account, FileVault and root-only configuration. Never on the runner account, never together with the owner or bot role |

Command, run by you in a Terminal on the Mac mini:
```bash
sudo -u lovspor-witness -H ssh-keygen -t ed25519 -N '' -f /Users/lovspor-witness/keys/witness_ed25519 -C witness-key
```
Hand engineering only `/Users/lovspor-witness/keys/witness_ed25519.pub` (one public line). Register nothing yet.

## R5. M8: the four Apps (OWNER)

Create each at github.com/settings/apps/new: Webhook **Active unchecked**; "Where can this GitHub App be installed?" **Only on this account**; repository permissions exactly as listed, every other permission **No access**. After creating: generate a private key; the browser downloads it; move it at once to the listed account and path, mode `0600`, and delete the download. Install via "Install App" → **Only select repositories**.

| App | Repository permissions | Installed on (only) | PEM location |
|---|---|---|---|
| runner (path-A publisher) | Contents: Read and write; Metadata: Read-only | `lovverk-forarbeider` | runner account (provisioning doc) |
| reader | Administration: Read-only; Contents: **Read-only**; Metadata: Read-only | `lovverk-forarbeider`, `lovspor-witness-pins` | engine host, outside any repository |
| observer | Administration: Read and write (used GET-only); Metadata: Read-only | `lovverk-forarbeider`, `lovspor-witness-pins` | observer host only |
| **witness** (new, name e.g. `lovspor-witness`) | Contents: Read and write; Metadata: Read-only; **no Administration** | `lovspor-witness-pins` | `/Users/lovspor-witness/keys/witness-app.pem`, `0600` |

- An existing reader App gains Contents: Read-only: change it under the App's permissions, then accept the new permission on its installation.
- Record for each App: App ID (App settings page), slug, installation id (the number in `github.com/settings/installations/<id>`). These are not secrets.
- **Risk you accept (design §3):** the observer's Administration: write lets it change rulesets on both repositories. Its PEM stays on the observer host and is never given to the publisher.

## R6. M8: writer ruleset and enforcement checks (OWNER, after R5)

1. On `lovspor-witness-pins`: New branch ruleset `witness-writer`, Enforcement **Active**, target pattern `witness/*`, rules **Restrict creations** ✓ and **Restrict updates** ✓, Bypass list: add the **witness App** only, mode **Always**. API body:
   ```json
   {"name": "witness-writer", "target": "branch", "enforcement": "active",
    "bypass_actors": [{"actor_id": WITNESS_APP_ID, "actor_type": "Integration", "bypass_mode": "always"}],
    "conditions": {"ref_name": {"include": ["refs/heads/witness/*"], "exclude": []}},
    "rules": [{"type": "creation"}, {"type": "update", "parameters": {"update_allows_fetch_and_merge": false}}]}
   ```
2. Verify (shareable output):
   ```bash
   gh api repos/bartoszkobylinski/lovspor-witness-pins/rules/branches/witness/probe -q '.[].type'
   # expect: deletion, non_fast_forward, required_linear_history, creation, update
   gh api repos/bartoszkobylinski/lovspor-witness-pins/rulesets -q '.[].name'          # witness-integrity, witness-writer
   ```
   Probe with your own account in a scratch clone: `git push origin HEAD:refs/heads/witness/probe` must be **refused** (creation restricted). Delete the scratch clone afterwards.
3. Installation check: open the runner App's installation and confirm "Selected repositories" lists only `lovverk-forarbeider`. The AUTOMATED CHECK (M9-6) repeats this from the runner token (`GET /installation/repositories`) and verifies both bypass lists from the observer's evidence.

## R6b. Live witness-App probes (OWNER runs; after M9-2 and M9-6 merge; each run separately authorized)

Not now. Each run needs your separate written authorization naming the probe ref. Probes use only **disposable synthetic refs** `refs/heads/witness/probe-<YYYYMMDD>` that are never registry-selected and carry synthetic content only. Because deletion is denied by design, a probe ref stays in the repository afterwards; it is inert (no registry line names it).

You run the M9-6 probe command under the witness account, which holds the witness App PEM (no agent ever does): `sudo -u lovspor-witness -H <M9-6 probe command> --live --ref witness/probe-<YYYYMMDD>`. It reports, with shareable output and no secrets:

| Probe (as the witness App) | Expected |
|---|---|
| create the probe ref, then `createCommitOnBranch` with the correct `expectedHeadOid` (fast-forward) | **permitted** |
| delete the probe ref | **refused** (integrity ruleset, no bypass) |
| non-fast-forward update of the probe ref to its parent or a sibling commit | **refused** (integrity ruleset, no bypass) |
| `createCommitOnBranch` with a stale `expectedHeadOid` | **refused** (exact CAS) |

Any other outcome stops provisioning: fix the rulesets (R3, R6) and re-run under a new authorization and a new probe ref.

## R7. M7b: trust root and reader config (ENGINEERING PR, OWNER merges)

You hand engineering: the public lines of every key (R4 and the FC10 checklist Phase 2) and the App ids, slugs and installation ids (R5). Engineering's PR adds `trust/policy-signers` lines including `witness-app-<witness App id>` (anchor and checkpoint namespaces only), `observer-app-<id>`, `runner-app-<id>`; sets `ENGINE_TRUST_ROOT_SHA256`; writes `trust/github-reader` (reader scope including `lovspor-witness-pins`, Contents: read) and `trust/runner-installation` with their pins. You review and merge.

## R8. Witness service on the Mac mini (OWNER; install and start only after M9-3 merges)

The account exists since R4. Now:
1. Confirm it is still a standard account (R4 step 2).
2. Group for read access: `sudo dseditgroup -o create lovspor-witness-read`, then add the runner account: `sudo dseditgroup -o edit -a <runner account> -t user lovspor-witness-read`.
3. Directories (owner `lovspor-witness`):
   - `/Users/lovspor-witness/keys/` `0700`: witness key and `witness-app.pem`;
   - `/Users/lovspor-witness/engine/`: the witness's own engine checkout, updated only by you; never the runner's checkout;
   - `/Library/Application Support/lovspor-witness/` group `lovspor-witness-read`, `0750`, holding `store/` and `checkpoints/` (`0750`; the service writes record files `0640` and lock files `0600`) and `run/` (`0750`, socket `0660`).
4. LaunchDaemon `/Library/LaunchDaemons/no.lovspor.witness.plist`, owner `root:wheel`, mode `0644`, `UserName` = `lovspor-witness`, running the witness command M9-3 delivers from `/Users/lovspor-witness/engine`.
5. Verify (shareable output), replacing `<runner>`:
   ```bash
   dseditgroup -o checkmember -m <runner> admin                       # "no <runner> is NOT a member of admin"
   sudo -u <runner> sudo -n true 2>&1 | head -1                       # a password or permission error
   sudo -u <runner> ls /Users/lovspor-witness/keys 2>&1 | head -1     # Permission denied
   sudo -u <runner> test -w "/Library/Application Support/lovspor-witness/store" && echo WRITABLE || echo not-writable
   sudo -u <runner> test -w "/Library/Application Support/lovspor-witness/checkpoints" && echo WRITABLE || echo not-writable
   sudo -u <runner> find "/Library/Application Support/lovspor-witness/store" -type f -name '*.json' -print -quit | xargs -I{} sudo -u <runner> test -r {} && echo readable
   sudo -u <runner> touch "/Library/Application Support/lovspor-witness/store/probe" 2>&1 | head -1   # Permission denied
   ls -l /Library/LaunchDaemons/no.lovspor.witness.plist              # root wheel -rw-r--r--
   fdesetup status                                                    # FileVault is On.
   ```
   Repeat the first three for every other non-owner account on the host, including any CI account.
6. **Risk you accept (design §3, shared host):** root or any administrator account on the Mac mini can read the witness key and forge witness history. Keep every non-owner account standard, FileVault on, and the auditor (R11) off the non-owner accounts.

## R9. Witness logs, root limits and registry (OWNER signs; ENGINEERING PR, OWNER merges), in this order

Each bootstrap names `github_ref(bartoszkobylinski/lovspor-witness-pins, refs/heads/witness/<log>)` and the witness key. You sign with the owner key, namespace `lovspor-forarbeider-log`, on your own account; signatures are public. Engineering prepares unsigned files only.
1. **`github-protection` bootstrap** with its expected-protection declaration (the two ruleset names, empty integrity bypass, the witness App id as sole writer bypass, `bootstrap_valid_until` at most 7 days ahead) (design §4). Engineering's PR adds its registry line; you merge. The witness creates its ref.
2. **First observation.** The observer reads the pin repository's rulesets and pins its first evidence. AUTOMATED CHECK (M9-6): it equals the declaration; the log leaves the bootstrap state. If this does not happen before `bootstrap_valid_until`, start again with a new bootstrap.
3. **Root limits.** Sign the sequence-1 limits record (`sequence: 1`, `ledger_id` = the root ledger id you choose; pilot values allowed) (design §8). Hand engineering its digest (public).
4. **`anchors` bootstrap** naming `root_ledger_id` and `root_limits_sha256` (step 3). **`quarantine` bootstrap** (v2 with `quarantine_ledger_id`). The witness creates both refs.
5. Engineering's PR adds both registry lines and the new `ENGINE_LOG_REGISTRY_SHA256`; you merge.
6. AUTOMATED CHECK (M9-6): every log selected, authoritative and pinned-consistent; monotonicity judged from the pinned observation; the root designation matches the signed record.

## R10. M15: remaining signed records (OWNER)

The root limits were signed in R9 step 3. Production values that differ from them (M15a) arrive by ledger succession under a sequence-2 limits record naming the successor ledger (design §8); the other M15 records follow the FC10 checklist, Phase 5.

## R11. Auditor read credential and first known pins (OWNER, after M9-7 merges)

1. Create a **fine-grained personal access token** on your account: Resource owner `bartoszkobylinski`; Repository access **Only select repositories**: `lovspor-witness-pins`, `lovverk-forarbeider`; Repository permissions: Contents: Read-only, Metadata: Read-only (M10b adds any further read permission it needs, read-only); Expiration 90 days. It is separate from every App and never shares a key with the engine or the publisher.
2. Store it in the Keychain of the account the auditor runs under (your own account, preferably on a machine other than the Mac mini; never a non-owner account of the Mac mini).
3. Run the auditor's first pass (M9-7/M10b command) under that account; it records the first known pins in its own store. Renew the token before expiry.
4. **What this does not guarantee:** known pins catch a pin moved backwards or a rewritten history. They do not catch a validly signed malicious extension appended by whoever holds the witness key and witness App credential (for example after a compromise of the witness account or of root on the Mac mini). The auditor's own authorization checks of each publication still apply (M10b). This residual is accepted for FC10 (design §3).

## Recurring

| What | When |
|---|---|
| Auditor token | before its 90-day expiry |
| Witness key | rotate with a new bootstrap and registry PR (design §5); at once on suspicion |
| Witness App PEM | on suspicion: revoke in the App settings, generate a new one into the same path |
| Rulesets | the observer and the auditor report any change; any change you did not make is an incident |
