# Forarbeider: the owner's signing key (#1311)

One owner key signs the D10 legal assessment (`forarbeider_legal_assessment`, #1257 A3) and the owner's policy records. The multi-host key ceremony is paused ([#1311](https://github.com/bartoszkobylinski/lovspor/issues/1311)). A verified signature proves only that this key signed these exact bytes inside its window. It authorizes nothing by itself.

## The key

The owner made it on their own Mac. No agent or CI job holds it.

```sh
ssh-keygen -t ed25519 -C lovspor-owner -f ~/.ssh/lovspor_owner
```

It is registered in `src/lovspor/forarbeider/trust/policy-signers` as principal `owner`, namespace `lovspor-forarbeider-policy`, valid 2026-12-12 to 2027-12-12, fingerprint `SHA256:l3AAjkI1h81F3hZBzn7XVRqvxpNJ3HnBtAQpKv4keIk`. `ENGINE_TRUST_ROOT_SHA256` pins the file.

Check the key against the merged root, from the repository root:

```sh
check_dir=$(mktemp -d)
printf 'key check\n' > "$check_dir/check"
ssh-keygen -Y sign -f ~/.ssh/lovspor_owner -n lovspor-forarbeider-policy "$check_dir/check"
ssh-keygen -Y verify -f src/lovspor/forarbeider/trust/policy-signers -I owner \
  -n lovspor-forarbeider-policy -s "$check_dir/check.sig" < "$check_dir/check"
rm -r "$check_dir"
```

Expect `Good "lovspor-forarbeider-policy" signature for owner`.

## Sign the D10 assessment

On the signing date, first repeat the D10 commencement, sanction and evidence-binding checks. Then:

```sh
uv run lovspor ops forarbeider-release --workspace <ws> --ledger <ledger> policy \
  legal-assessment-prepare --request <private request.json> --text <D10 text .md>
ssh-keygen -Y sign -f ~/.ssh/lovspor_owner -n lovspor-forarbeider-policy \
  <ws>/legal_assessments/<digest>.json
uv run lovspor ops forarbeider-release --workspace <ws> --ledger <ledger> policy \
  legal-assessment-verify --record <digest> --at <signing time, UTC>
```

## Clear a privacy false positive

A privacy detector hit refuses the publication (owner decision 2026-12-19, #1373). When you have read every hit and judged each one a false alarm, clear exactly those hits of exactly that version. The record lists each hit by entry, detector, matched terms and text digest. A new version, or a changed or new hit, needs a new clearance.

```sh
uv run lovspor ops forarbeider-release --workspace <ws> --ledger <ledger> policy \
  privacy-clearance-prepare --document <staged dir> --reason "<why each hit is a false alarm>"
less <ws>/privacy_clearances/<digest>.json
ssh-keygen -Y sign -f ~/.ssh/lovspor_owner -n lovspor-forarbeider-policy \
  <ws>/privacy_clearances/<digest>.json
uv run lovspor ops forarbeider-release --workspace <ws> --ledger <ledger> policy \
  privacy-clearance-verify --record <digest> --at <now, UTC>
install -m 600 <ws>/privacy_clearances/<digest>.json <staged dir>/privacy-clearance.json
install -m 600 <ws>/privacy_clearances/<digest>.json.sig <staged dir>/privacy-clearance.json.sig
```

Then run `forarbeider-publish` as usual; the file's front matter names `privacy_clearance_sha256`. `--signed-at` (UTC) sets the time the record states; the default is now.

## Lost, leaked or expired

Make a new key. Register its public line in a small PR that also updates the pin and its test, then re-sign the D10 assessment. A re-signed assessment is new bytes with a new digest, so anything that names the old digest fails closed until it is updated. A leaked key also goes into `trust/revoked-keys`, which fails every signature it made.
