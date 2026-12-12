# Forarbeider: the owner's signing key (single-key path, #1311)

**For:** the project owner. **Status:** instructions. Following them grants nothing and publishes nothing.

**Decision.** On 2026-12-12 ([#1311](https://github.com/bartoszkobylinski/lovspor/issues/1311)) the owner paused the multi-host key ceremony: M7 offline keys for bot, runner, witness and observer, the M7b trust-root ceremony, and M8 Apps. What stays is **one owner key**. It signs the D10 legal assessment (`forarbeider_legal_assessment`, #1257 A3) and the owner's policy records. One small PR registers its public line.

## 0. Rules

- **You generate and hold the key, by hand, on your own Mac.** No agent, script or CI job creates, holds or uses it.
- **Agents see only the public line and its fingerprint.** No private key or passphrase enters a repository, issue, PR, CI log or chat.
- **Ed25519 only**, the only type the verifier accepts.
- **A verified signature is not an authorization.** It proves only that the listed key signed exact bytes inside its window. It is not a legal clearance.

## 1. Generate

On your own Mac, with a passphrase:

```sh
ssh-keygen -t ed25519 -a 100 -C lovspor-owner-policy -f ~/.ssh/lovspor_owner_policy_ed25519
ssh-add --apple-use-keychain ~/.ssh/lovspor_owner_policy_ed25519
chmod 600 ~/.ssh/lovspor_owner_policy_ed25519
ssh-keygen -lf ~/.ssh/lovspor_owner_policy_ed25519.pub    # record this fingerprint privately
```

## 2. Back up

Keep two offline copies of the **passphrase-protected** private key file, for example on two encrypted USB drives stored apart, and keep the passphrase separate from both. Without the key, every record it signed must be re-signed once a new key is registered.

## 3. Register (one small PR)

Give engineering only the public line (`ssh-ed25519 AAAA…`). The PR does two things:
- it adds one line to `src/lovspor/forarbeider/trust/policy-signers`;
- it updates `ENGINE_TRUST_ROOT_SHA256` and its test.

The line has this form:

```text
owner namespaces="lovspor-forarbeider-policy",valid-after="20261212000000Z",valid-before="20271212000000Z" ssh-ed25519 AAAA…
```

- Use exactly the options `namespaces`, `valid-after` and `valid-before`, with UTC instants written `YYYYMMDDhhmmssZ`. No wildcard principal.
- Keep the window to **12 months or less**. This is a review rule, not enforced by the parser, so check it in the PR.
- Add further owner namespaces (limits, control, inventory, quarantine, log) only if a later decision needs them.

You review the PR, compare the fingerprint with your note and merge it. Then prove the key against the merged root:

```sh
check_dir=$(mktemp -d)
printf 'key check\n' > "$check_dir/check"
ssh-keygen -Y sign -f ~/.ssh/lovspor_owner_policy_ed25519 -n lovspor-forarbeider-policy "$check_dir/check"
ssh-keygen -Y verify -f src/lovspor/forarbeider/trust/policy-signers -I owner \
  -n lovspor-forarbeider-policy -s "$check_dir/check.sig" < "$check_dir/check"
rm -r "$check_dir"
```

Expect `Good "lovspor-forarbeider-policy" signature for owner`.

## 4. Sign the D10 assessment

On the signing date, first repeat the D10 commencement, sanction and evidence-binding checks. Then:

```sh
uv run lovspor ops forarbeider-release --workspace <ws> --ledger <ledger> policy \
  legal-assessment-prepare --request <private request.json> --text <D10 text .md>
ssh-keygen -Y sign -f ~/.ssh/lovspor_owner_policy_ed25519 -n lovspor-forarbeider-policy \
  <ws>/legal_assessments/<digest>.json
uv run lovspor ops forarbeider-release --workspace <ws> --ledger <ledger> policy \
  legal-assessment-verify --record <digest> --at <signing time, UTC>
```

## 5. Rotate or replace

**Rotate** at least yearly:
1. Generate a new key (§1).
2. Register it in a PR whose window overlaps the old one.
3. Re-sign the records that must stay valid.
4. Let the old window lapse. Verification checks a key at the record's stated `signed_at`, so records signed inside the old window stay verifiable.

A re-signed D10 assessment is new bytes with a new digest. Anything that names its digest must follow it, or it fails closed with a mismatch.

**Compromise:**
1. A PR adds the old public line to `trust/revoked-keys`. A revoked key fails every live verification, past signatures included.
2. Register a new key.
3. Re-sign the records you still need.
4. Record the event in an issue, with fingerprints only.
