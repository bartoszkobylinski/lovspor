# Forarbeider AR7: owner provisioning of the GitHub reader and the runner identity

**Paused (2026-12-12, #1311):** the publication ceremony this document plans or provisions is paused by owner decision; forarbeider are published on the simple path ([decisions §22](decisions.md#22-forarbeider-the-simple-publication-path-decided-2026-12-12-1311)). Kept for a later re-enable.

This is the owner's checklist for the trust that AR7c-3 to AR7c-7 need before
`ar7_repository_settings` can ever pass outside a test. It covers:

- the engine's reader App;
- the path-A runner's report-signing key;
- the owner's approval of the runner installation;
- the three digests the engine pins.

Background: [architecture §9.9](proposals/forarbeider-full-corpus-architecture.md),
AR7c-3 to AR7c-7.

## Code readiness is not owner approval

| | State on `main` |
|---|---|
| Engine reads GitHub itself (AR7c-3) | code ready, **unconfigured** |
| Engine judges the runner report against the owner approval (AR7c-4A) | code ready, **no approval, no runner key** |
| Authorization and the pre-mutation recheck call it (AR7c-5, AR7c-6) | code ready |
| Runner produces its signed report (AR7c-7, `github_runner_report.produce_report`) | code ready |
| `execute` asks the runner for the attempt's report (AR7c-8, `publication_runner_report`) | code ready, **simulation only**: `Production` carries no runner credentials, and no workflow runs `execute` |
| `trust/github-reader` and `ENGINE_READER_CONFIG_SHA256` | **absent** (`reader_unconfigured`) |
| A `runner-app-<id>` key in `trust/policy-signers` | **absent** |
| `trust/runner-installation` and `ENGINE_RUNNER_APPROVAL_SHA256` | **absent** (`runner_approval_absent`) |
| `production_execution_disabled` | **in force**: production is denied whatever the checks say |

Every key, App id and digest in `tests/` is a throwaway fixture. None of them
counts as production trust, and none may be copied into `trust/`.

No tool, agent or script may create, install, rotate or revoke these
credentials or edit these files. Each step below is an owner act. Each file
change is an owner-authored, owner-merged change that updates the file and its
pin together, with the pin's test.

## Three identities, never shared

| Identity | Holds | GitHub permissions | Where its key lives |
|---|---|---|---|
| Protection observer (AR7c-2) | its App key, its `protection_observer` signing key | Administration: write, Metadata: read | the observer's host |
| Engine reader (AR7c-3) | its App key | **Administration: read, Metadata: read** | the engine host |
| Path-A runner (AR7c-4A, AR7c-7) | its App key, its runner-identity signing key | **Contents: write, Metadata: read** | the runner |

What the code enforces:

- `ReaderConfig` refuses a reader App that is the observer App or the runner
  App.
- Observer evidence is accepted only in the observation namespace.
- A runner report is accepted only:
  - in `lovspor-forarbeider-runner-identity`;
  - from a trust-root principal `runner-app-<runner app id>[.<label>]`;
  - from a key whose entry holds **only** that namespace (#1129). The runner
    key is never also the bot's release or publication key.

## Steps, in order

### 1. The engine's reader App

1. Create a GitHub App owned by the account that owns the publication
   repository. Give it the repository permissions **Administration: read** and
   **Metadata: read** and nothing else. It needs no webhook.
2. Install it on the publication repository only ("Only select
   repositories").
3. Generate one private key. Store the PEM on the engine host:
   - at an absolute path outside every repository;
   - owned by the engine user, mode `0600`, a regular file, not a symlink.

   `read_private_key` refuses anything else.
4. Record the App id, the App slug and the installation id.

### 2. `trust/github-reader` and `ENGINE_READER_CONFIG_SHA256`

1. Write `src/lovspor/forarbeider/trust/github-reader`. It is the canonical
   JSON of `github_reader_config.ReaderConfig`: sorted keys, two-space
   indent, one final newline. It holds:
   - `reader`: the step-1 App id, slug and installation id;
   - `private_key_file`: the step-1 absolute path (never the key);
   - `expectation`: the reviewed `ObservationExpectation`, with the
     publication repository and its numeric id, the refs, the writers, the
     observer App and, for path A, the runner App (step 3).

   `parse_reader_config` refuses non-canonical bytes.
2. Set `github_reader_config.ENGINE_READER_CONFIG_SHA256` to the SHA-256 of
   the file's exact bytes (`shasum -a 256`).

### 3. The runner App and its report-signing key

1. The runner App is the path-A publisher. Its installation holds exactly
   **Contents: write, Metadata: read**, on the publication repository only.
   Store its PEM private key where the runner process runs:
   - outside every repository;
   - mode `0600`.

   The runner passes the key's bytes to `produce_report` as
   `RunnerCredentials.app_key`. The producer takes the App id and
   installation id from step 5's approval, never from its caller.
2. Generate a separate Ed25519 SSH key for the runner's reports, offline:
   `ssh-keygen -t ed25519 -f <path outside the repository>`. It is not the
   bot's key, the observer's key or the owner's key. The runner signs with it
   through `RunnerCredentials.signer`. The producer always signs in the
   runner-identity namespace.

### 4. The trust root and `ENGINE_TRUST_ROOT_SHA256`

1. Add one line to `src/lovspor/forarbeider/trust/policy-signers`:

   ```
   runner-app-<runner app id> namespaces="lovspor-forarbeider-runner-identity",valid-after="YYYYMMDDHHMMSSZ",valid-before="YYYYMMDDHHMMSSZ" ssh-ed25519 <public key>
   ```

   That namespace and no other. A line that also lists
   `lovspor-forarbeider-release` or `lovspor-forarbeider-publication` makes
   every report it signs `unknown`.
2. Set `policy_trust.ENGINE_TRUST_ROOT_SHA256` to `TrustRoot.sha256` of the
   new `policy-signers` and `revoked-keys`, and update its test.

   This is the digest of the two files' digests under
   `lovspor-forarbeider-trust-root/1`, not of one file. Compute it with
   `load_trust_root().sha256`.

### 5. `trust/runner-installation` and `ENGINE_RUNNER_APPROVAL_SHA256`

1. Open the runner App's installation settings on GitHub. Write down what you
   see:
   - the account and its type;
   - the permissions;
   - "Only select repositories" with the publication repository alone;
   - that it is not suspended.
2. Write `src/lovspor/forarbeider/trust/runner-installation`. It is the
   canonical JSON of `RunnerInstallationApproval`:
   - `repository` and `repository_id`;
   - `runner`: App id, slug and installation id;
   - `account_type`;
   - `permissions`: exactly `{"contents": "write", "metadata": "read"}`;
   - `repository_selection`: `"selected"`;
   - `repository_ids`: `[repository_id]`;
   - `approved_at`: when you looked;
   - `valid_until`: at most 90 days later.
3. Set `github_runner_identity.ENGINE_RUNNER_APPROVAL_SHA256` to the SHA-256
   of the file's exact bytes.

The approval must name the same repository and runner as the reader
configuration's expectation, or `runner_identity` fails. A runner report made
before `approved_at` is never accepted.

## Rotation and revocation

- **Runner report-signing key:**
  - add a second line `runner-app-<id>.<label>` with the new key, then update
    `ENGINE_TRUST_ROOT_SHA256`;
  - once the runner signs with the new key, put the old public key in
    `trust/revoked-keys` and update the digest again.

  A revoked key's reports are refused at the runner and at the engine.
- **Runner or reader App private key:**
  - generate a new key in the App's settings and replace the file on its
    host;
  - delete the old key on GitHub.

  No engine file changes, because neither file holds a key.
- **Runner installation approval:** it expires after at most 90 days. Look
  again and write a new `trust/runner-installation` with its digest before
  `valid_until`. Any change to the installation (permissions, repositories,
  suspension) also needs a new approval. Until then, every report the runner
  makes of the changed installation is refused.
- **Reader configuration:** any change to the reader App, its installation,
  its key's path or the reviewed expectation is a new file and a new pin.

## What provisioning does not do

- It does not enable production. `production_execution_disabled` still denies
  every production attempt. The other gates (`ar1_gate_verdict`, FC7b, the
  AR5 anchors, `ar7_quarantine_source`) stay as §9.9 lists them.
- It does not make path B publishable. Its publisher is not a GitHub App, so
  `runner_identity` stays `unknown` until an independently approved identity
  contract exists.
- It does not create a production runner. Since AR7c-8, `execute` calls
  `produce_report` itself for the attempt it derives, when its environment
  carries the runner's credentials (`Simulation.runner`, loaded with
  `load_runner_credentials` on the runner's host). `Production` carries no
  credentials, and no workflow or command runs `execute`. A production runner
  is a reviewed change of its own, after `production_execution_disabled` is
  lifted by the owner.
- It does not close AR7c-3's stated limits:
  - no read is atomic with the push;
  - a bypass-list-only change is invisible to a read-only reader;
  - the installation's repository list is assumed complete.
