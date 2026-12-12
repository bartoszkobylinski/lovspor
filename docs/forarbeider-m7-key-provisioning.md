# Forarbeider M7: owner key provisioning runbook

**For:** the project owner. **Status:** instructions. Following them grants nothing, and no step is production GO (owner decision 9, 2026-12-07).
**Plan:** roadmap [M7 and M7b](proposals/forarbeider-fc10-roadmap.md). **Checklist:** [`forarbeider-fc10-owner-checklist.md`](forarbeider-fc10-owner-checklist.md), Phases 2 and 3b. **App steps:** [`forarbeider-ar7-provisioning.md`](forarbeider-ar7-provisioning.md). **Witness:** [`forarbeider-m9-witness-provisioning.md`](forarbeider-m9-witness-provisioning.md), R4 and R7.

This runbook covers how the keys behind the forarbeider trust root are generated, stored, backed up, registered, rotated and revoked. The trust root is `src/lovspor/forarbeider/trust/policy-signers` (OpenSSH allowed_signers) and `revoked-keys`. Its digest is pinned in `ENGINE_TRUST_ROOT_SHA256`, and engineering changes it only in the M7b PR, which the owner merges.

## 0. Rules that hold for every step

- **You do all key handling yourself, by hand, offline.** No agent, script or CI job creates, holds, rotates or revokes a private key.
- **Agents see public keys only.** An agent sees a public key line (`ssh-ed25519 AAAA…`) and its fingerprint. It never sees a private key, PEM, passphrase or token, and none of them enters a repository, issue, PR, CI log or chat.
- **One key per identity.** A key is never shared between two roles, and a role never uses two keys at once, except during a planned rotation overlap (§6).
- **Ed25519 only.** The verifier refuses any other key type, so every key is `ssh-keygen -t ed25519`.
- **A signature proves one thing.** It shows only that a listed key signed exact bytes within its window. It is not legal clearance, and it is no authorization by itself.

## 1. Roles and namespaces

The verifier knows four roles, set by the namespaces an entry lists. One entry holds exactly one role; a key with two roles refuses the whole root.

| Key | Role | Namespaces (`namespaces="…"`) | Principal (suggested) | Holder and host |
|---|---|---|---|---|
| **Owner key** | `owner_policy` | `lovspor-forarbeider-policy,lovspor-forarbeider-limits,lovspor-forarbeider-control,lovspor-forarbeider-inventory,lovspor-forarbeider-quarantine,lovspor-forarbeider-log` | `owner` | you, on your own Mac |
| **Bot key** | `bot_execution` | `lovspor-forarbeider-release,lovspor-forarbeider-publication` | `bot` | the dedicated runner user (Q8) |
| **Runner-identity key** | `bot_execution` | `lovspor-forarbeider-runner-identity` | `runner-app-<runner App id>` | the runner user; a separate file, never the bot key (#1129) |
| **Witness key** | `anchor_witness` | `lovspor-forarbeider-anchor,lovspor-forarbeider-checkpoint` | `witness-app-<witness App id>` | the `lovspor-witness` account on the Mac mini (M9 runbook R4) |
| **Observer key** | `protection_observer` | `lovspor-forarbeider-protection-observation` | `observer-app-<observer App id>` | the observer host, never the runner user |

What the owner key signs, all in the policy namespace unless noted:
- the standing policy and its approvals (`PolicyApproval`, `AutomatedPublicationApproval`, revocations);
- the **D10 legal assessment** (`forarbeider_legal_assessment`, #1257 A3), in the policy namespace, with no new namespace;
- limits and STOP/RESUME records (limits and control namespaces);
- the inventory (inventory namespace) and quarantine exceptions (quarantine namespace);
- witness-log bootstraps (log namespace).

The App-bound keys (runner identity, witness, observer) are registered only once their App exists (M8). Their principal contains the App id.

## 2. Offline generation

Generate each key on the host that will use it. Do this with the network off for the owner key. Use a passphrase on the owner key, and on any key whose process can prompt for one. The bot, runner-identity, witness and observer keys sign unattended, so they have no passphrase and are protected by account isolation and file permissions instead.

```sh
# Owner key: your own Mac, your own account, with a passphrase.
ssh-keygen -t ed25519 -a 100 -C lovspor-owner-policy -f ~/.ssh/lovspor_owner_policy_ed25519
ssh-add --apple-use-keychain ~/.ssh/lovspor_owner_policy_ed25519

# Bot key: as the dedicated runner user.
ssh-keygen -t ed25519 -N '' -C lovspor-bot -f ~/keys/lovspor_bot_ed25519

# Runner-identity key: as the runner user, a separate file.
ssh-keygen -t ed25519 -N '' -C lovspor-runner-identity -f ~/keys/lovspor_runner_identity_ed25519

# Witness key: as lovspor-witness on the Mac mini (M9 runbook R4).
sudo -u lovspor-witness -H ssh-keygen -t ed25519 -N '' -C witness-key -f /Users/lovspor-witness/keys/witness_ed25519

# Observer key: on the observer host, as the observer's own user.
ssh-keygen -t ed25519 -N '' -C lovspor-observer -f ~/keys/lovspor_observer_ed25519
```

After each generation:
- `chmod 600` the private file;
- `chmod 700` its directory;
- record the fingerprint with `ssh-keygen -lf <key>.pub` in your private notes.

## 3. Storage

| Key | Where it lives | Permissions | Never |
|---|---|---|---|
| Owner | `~/.ssh/` on your Mac; passphrase in the macOS Keychain | `0600`, owned by you | on the runner, the Mac mini service accounts, a server or any cloud drive |
| Bot | runner user's home | `0600`, runner user only | in any other account; in a repository |
| Runner identity | runner user's home, its own file | `0600` | the same file as the bot key |
| Witness | `/Users/lovspor-witness/keys/` | `0600`, `lovspor-witness` only | readable by the runner user |
| Observer | observer host | `0600` | on the runner user |

## 4. Backup

- **Owner key: back it up, encrypted.** It signs long-lived records (policy approvals, the D10 assessment), and losing it means re-signing everything after a new key is registered.
  - Keep two offline copies of the **passphrase-protected private key file**, for example two encrypted USB drives stored apart, or an encrypted vault entry.
  - Store the passphrase separately from both copies.
  - Never upload it to a sync service in plain form.
- **Machine keys** (bot, runner identity, witness, observer): **no backup.** A lost or suspect machine key is replaced: generate a new one, register it and retire the old one (§6). A backup would only add a place it can leak from.

## 5. Public-key registration (M7b)

1. **Hand over the public lines.** Give engineering only:
   - each key's public line, the contents of `<key>.pub` without the comment if you prefer;
   - the App ids for the App-bound principals, after M8;
   - the validity window you choose.
2. **Engineering opens one PR** (M7b). It adds one strict allowed_signers line per key to `trust/policy-signers` and updates `ENGINE_TRUST_ROOT_SHA256` and its test. Each line has this format:

   ```text
   owner namespaces="lovspor-forarbeider-policy,lovspor-forarbeider-limits,lovspor-forarbeider-control,lovspor-forarbeider-inventory,lovspor-forarbeider-quarantine,lovspor-forarbeider-log",valid-after="20261215000000Z",valid-before="20271215000000Z" ssh-ed25519 AAAA…
   ```

   - Exactly the options `namespaces`, `valid-after` and `valid-before`.
   - UTC instants written `YYYYMMDDhhmmssZ`.
   - No wildcard principal.
   - The owner key's window is **at most 12 months** (D6 rotation). This is a review rule: the parser does not enforce it, so check it in the PR.
3. **You review and merge it.** Before merging, compare every key's fingerprint with your private notes:

   ```sh
   ssh-keygen -lf <(printf '%s\n' 'ssh-ed25519 AAAA…')
   ```

4. **Prove each key against the merged root:**

   ```sh
   check_dir=$(mktemp -d)
   printf 'm7 check\n' > "$check_dir/m7-check"
   ssh-keygen -Y sign -f ~/.ssh/lovspor_owner_policy_ed25519 -n lovspor-forarbeider-policy "$check_dir/m7-check"
   ssh-keygen -Y verify -f src/lovspor/forarbeider/trust/policy-signers -I owner \
     -n lovspor-forarbeider-policy -s "$check_dir/m7-check.sig" < "$check_dir/m7-check"
   rm -r "$check_dir"
   ```

   Expect `Good "lovspor-forarbeider-policy" signature for owner`.

## 6. Rotation

- **Planned rotation, at least every 12 months for the owner key** (D6):
  1. Generate the new key as in §2.
  2. Register it in a PR whose window starts before the old key's `valid-before`. The overlap lets records be re-signed without a gap.
  3. Re-sign the records that must outlive the old window. Use the new key, with a new `signed_at` inside its window. A re-signed D10 assessment is new bytes with a new digest, and that sets off a chain, in this order:
   1. the assessment;
   2. a **new policy version** naming the new digest in `legal_assessment_sha256` (proposal §3.7);
   3. a new `PolicyApproval` for that policy's new digest;
   4. a new schema 2 `AutomatedPublicationApproval` naming both the new approval's bytes and the new assessment digest.

   Re-signing only some of them fails closed with `legal_assessment_policy_mismatch`, `policy_digest_mismatch` or `policy_approval_binding_mismatch`.
  4. Let the old key's window lapse. **Do not revoke a key that was retired normally.** Verification checks a signature against the key's window at the record's stated `signed_at`, so records signed during the old window stay verifiable.
- **Machine keys:** rotate on the same 12-month cadence, or whenever a host is rebuilt.

## 7. Compromise or loss

1. Assume every signature the key could make is hostile.
2. **STOP** publication with the owner-signed control record. If the owner key itself is compromised, a STOP it signs cannot be trusted: use the runner's STOP file once it exists (roadmap M13). Until then nothing publishes, because there is no production GO.
3. Engineering adds the key's public line to `trust/revoked-keys` in a PR, and you merge it. A revoked key fails every live verification (authorization, gates), past signatures included. Only the historical check that recovery uses for integrity (`check_historical_signature`, #1040) deliberately ignores revocation.
4. Generate and register a replacement (§2, §5).
5. Re-sign every record the revoked key had signed and that is still needed.
6. File an issue recording what happened. It contains fingerprints only, never key material.

## 8. Signing the D10 assessment after M7b

Once the owner key is registered and the A3 commands are on `main`:

```sh
uv run lovspor ops forarbeider-release --workspace <ws> --ledger <ledger> policy \
  legal-assessment-prepare --request <private request.json> --text <D10 text .md>
ssh-keygen -Y sign -f ~/.ssh/lovspor_owner_policy_ed25519 -n lovspor-forarbeider-policy \
  <ws>/legal_assessments/<digest>.json
uv run lovspor ops forarbeider-release --workspace <ws> --ledger <ledger> policy \
  legal-assessment-verify --record <digest> --at <signing time, UTC>
```

On the signing date, repeat the D10 commencement, sanction and evidence-binding checks first. A verified assessment is one input among many. It authorizes nothing on its own: D6 and D11 acceptance, release integration (M10) and production GO (M16) remain separate.
