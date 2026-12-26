# Crosswalk release governance (proposal, not in force)

Status: **proposal for an owner decision.** Nothing here changes the signing policy in force.
Until the owner accepts this document in a separate decision, every crosswalk release candidate
follows the existing procedure in `docs/crosswalk-producer.md` ("Release candidate", "Manifest"):

- the owner writes one `approval.json` for one input's SHA-256;
- the owner signs it with the key in `src/lovspor/crosswalk/approval-signers`;
- the gate is replayed when the manifest is written.

This document does not add a signer, a key or a namespace, and no code reads it.

## Problem

The P6 candidate (2026-11-08) carried 51 links. The first larger candidate (E18.95) carries
1516 Lovvedtak links. The owner wants later releases to be automatic as long as the rules are
unchanged, without giving up the rule that each release is cryptographically authentic.
Today two things stand in the way.

- **Every release needs a signature over its input.** Each release therefore needs the owner at
  the keyboard. This is the authenticity guarantee, and it must not be weakened.
- **A1.5 interim variant B blocks a second promotion of a file.** A file that already holds a
  candidate cannot be promoted again, and a superseded candidate gets no manifest.
  - Successive releases therefore cannot be revisions of one file until #818 is designed.
  - Today each release is a fresh file built from a fresh capture, as P6 and E18.95 are.

## Proposed policy

### G1. One-time acceptance of the rules

The owner signs, once, a **release policy**: a canonical JSON document. It sits beside
the approval key, under a namespace of its own (proposed `lovspor-crosswalk-policy`; adding it
is part of the GO this proposal asks for). It fixes:

| Field | Meaning |
|---|---|
| `schema_versions` | Exactly `["1.0.0-rc"]`. A research schema is never eligible. |
| `decision_kinds` | Exactly `["lovvedtak"]`. Besl. O. needs its own policy (see below). |
| `parser_versions` | The discovery and identity parser versions the candidates may carry, as the manifest lists them. |
| `producer` | The lovspor repository. A producer commit must be on `main` and have passed CI. This is the rule the nightly sync already applies (#1355, E2). |
| `sources` | Archive URLs and their licence bases (`stated_for_file`, `stated_for_dataset` with its year binding), plus the Stortinget endpoints. These are the rulings R1, R2 (rejected) and R4 (blocked), word for word. |
| `checks` | `check --strict` against the release's own capture, the manifest's `verified` and `fully_reproduced` both true, and an empty `not_reproduced` and `raw_bytes_not_in_capture`. |
| `delta_limits` | What may change against the previous release without the owner (see G5). |
| `release_key` | The public key and principal of the release key (G2). The proposal is `lovspor-crosswalk-release` with `valid-before` set. |
| `valid_until` | The policy expires on that date. Renewal is a new owner signature. |

The owner's signature over the policy is the single act of acceptance. A consumer stores the
policy's SHA-256 next to its pins.

### G2. Automatic later releases under unchanged rules

A release produced under the policy is signed by a separate **release key**. It never uses the
owner key.

- The release key signs an `approval.json` that names:
  - the input SHA-256;
  - the policy SHA-256;
  - the previous release's manifest SHA-256.
- The release key is allowed only in the release namespace. Its `valid-before` is no later than
  the policy's `valid_until`.
- A consumer accepts a release only through this chain:
  1. the owner key signed the policy;
  2. the policy names the release key;
  3. the release key signed the approval;
  4. the approval names this input;
  5. the gate replay reproduces the file.
- The owner key stays the root. It signs only policies and revocations, never routine releases.

Consumers need code changes before this works, in lovspor (`approval-signers` and the manifest
`approval` block) and in Politik (`lovspor_crosswalk_proof`). Each change needs its own GO.

### G3. Cryptographic authenticity of every release

- No release path has no signature.
- Every manifest names:
  - the approval, its signature and the policy, each by SHA-256;
  - the signer's principal;
  - the trusted-signers file by SHA-256.
- Politik pins the owner public key in code, as it does today (`_OWNER`). Politik never takes a
  key from the artifact itself.

### G4. Provenance, schema, source and parser controls

Before signing, the release job re-runs every gate a human runs today:

- `check --strict` and the `manifest --approval-proof` replay;
- two independent engine checkouts with byte-identical output, as in P6 and E18.95;
- a capture tree digest that is the same before and after the build.

Any field of the manifest outside the policy fails the release. That covers:

- a schema version, parser version, archive URL, licence basis or Stortinget host the policy does
  not list;
- a producer commit that is not CI-green on main.

### G5. Fail closed on changed rules or missing evidence

The release job signs nothing, and routes the release to the per-release owner procedure that is
in force today, when any of these hold:

- the policy has expired, or any G4 control fails;
- a link released before changes `sak_id`, decision, session or `edge_status`. A changed link is
  never automatic.
- more links than `delta_limits` allows disappear or are withdrawn. The proposed limit is 0
  automatic withdrawals.
- the count of links falls;
- an act leaves the scope;
- the Lovverk scope pin moves outside the corpus the consumer serves (see "Corpus order" below);
- a manifest the policy requires is missing, or the previous release's manifest cannot be read.

Missing evidence is never a warning: no signature is made.

### G6. Revocation

- The owner signs a **revocation statement** in the policy namespace. It names the revoked
  policy SHA-256 and the revoked release-key fingerprint.
- Consumers keep a pinned revocation list, as code plus configuration. A revoked policy or key
  refuses every release signed under it, including releases already deployed.
- Immediate effect, before any deploy, comes from Politik's existing kill switch,
  `POLITIK_LAW_CROSSWALK_ENABLED=false` and a restart. The law page then renders exactly as with
  the crosswalk off, which the test suite already covers.
- Key expiry (`valid-before`) is a second, passive revocation.

### G7. Rollback of data and of a release

- **Data.** Every release lives in its own immutable directory, holding:
  - `release-candidate.jsonl`;
  - its manifest;
  - its `proof/`.

  A consumer switches releases by changing its pins (paths, producer commits, Lovverk commit,
  manifest SHA-256). Rollback restores the previous pins. P6's directory stays in place on
  ruth106 for this reason.
- **Release.** While A1.5 variant B is in force, there is no in-file withdrawal with a manifest.
  - A bad release is rolled back by moving consumers back to the previous release.
  - A corrected fresh release follows.
  - In-file withdrawal and supersession wait for #818.

## Corpus order (Politik #221)

A release's `lovverk_commit` is its scope pin: the commit whose "Endret ved" notes listed the
acts. Politik discloses a different served corpus (`corpus_differs`) but does not refuse it. The
proposed order, every step owner-run:

1. Politik moves its served corpus with the staged refresh (#221): validate, promote, keep the
   old tree for rollback. The target is the release's scope pin.
2. Politik sets `POLITIK_LAW_CROSSWALK_LOVVERK_COMMIT` to the same commit, together with the new
   release's pins, in one `.env` change with a backup.
3. Politik restarts once. It verifies the release on the first law page (or at warm-up) and logs
   `law_crosswalk_loaded` with `corpus_differs=false`.
4. Rollback reverses steps 3 to 1: the previous pins first, then the previous corpus.

The crosswalk never moves ahead of the corpus Politik serves without the disclosure.

## Besl. O.

The 611 Besl. O. links are outside this policy. They use the research schema `2.0.0-research`,
which `require_release_schema` refuses. Their production path needs:

- a release schema version that admits Besl. O. The `1.0.0-rc` enum is frozen since 2026-11-09
  (ADR-0021), so this is a version bump;
- a promotion rule for their evidence chain (Innst. O. and listing hint);
- a Politik reader for it;
- an owner ruling.

## Decisions asked of the owner

1. Accept or reject G1–G7 as the governance model.
2. If accepted, give a GO for:
   - the policy namespace;
   - the release key, generated and held by the owner;
   - the consumer changes.

   Each of these is a separate PR.
3. Until then, the per-release owner signature in force stays the only path.
