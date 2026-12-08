# Forarbeider: budget ledger schema v2 (M14)

**Status:** owner decision 4 of 2026-12-07 approves the bounded proposal in the architecture's AR5d-3 status ([owner decisions §9](forarbeider-owner-decisions.md#9-owner-decisions-of-2026-12-07-binding), ADR-0025). This document fixes the minimum schema, its replay and migration semantics and the contract the witness sees. **Slice 1** (`consume` and `account_withheld`) is implemented. **Slice 2** (succession) is specified here and is not implemented yet. Simulation only: production stays denied, and nothing here grants a GO.
**State read:** `main` at `f9a5f1f5` (2026-12-08).
**Tracking:** [#738](https://github.com/bartoszkobylinski/lovspor/issues/738), roadmap [M14](forarbeider-fc10-roadmap.md).

## 1. The v1 contract this extends (as read in code)

- **Entries** (`release_ledger_models.LedgerEntry`, `schema_version: 1`): `reserve`, `commit`, `cancel` and `reconcile`. Each entry is the exact canonical bytes (sorted keys) that its successor's `previous_sha256` covers. Each entry binds its ledger id, sequence, day, release, batch, amounts, `recorded_at` and `limits_sha256`. A `commit` also names the remote commit and `receipt_sha256`.
- **Replay** (`release_ledger.verify_ledger`, `plan_entry`): one release is reserved once and then settled or cancelled, never reserved again. Every entry's `limits_sha256` must equal the limits verified now (`ledger_limits_mismatch`).
- **Durable ledger** (`publication_ledger`): `<root>/<ledger_id>/NNNNNN.json`, anchored as the `budget_ledger` family in scope `<ledger_id>`. Every write runs under the ledger lock: verify against the witness, plan, create with `O_EXCL`, read back, anchor. A crash leaves `pending_anchor`, which only the same operation completes. The ledger holds at most one open reservation.
- **Settlement** (`settle`): runs only from AR4b-2 recovery, only for a `published_authorized` receipt of the anchored receipt chain. Any other classification is `withheld`: the reservation stays open and the latch stops the workspace.
- **Cancellation** (`publication_cancel`): needs an owner-signed `ReservationCancellation` and proof that no send began. `record` refuses a `cancel`.
- **RESUME** (`publication_stop_resume.resume`): reads receipts and attempts, never the ledger. It refuses while any receipt of the latched transaction is not `published_authorized`.

**v1 gap.** A withheld reservation can never close. A `commit` would read as an authorized settlement. A v1 entry cannot name the owner's instruction, because a new field would change every entry's canonical bytes. New limits make every old entry fail replay.

## 2. Schema decisions

| # | Decision | Why |
|---|---|---|
| S1 | v1 entries are never rewritten, re-encoded or migrated. `LedgerEntry` keeps `schema_version: 1` and exactly its four operations. | Preserves the historical evidence. A digest over v1 bytes stays valid. |
| S2 | v2 operations get v2 entries (`schema_version: 2`, the same `record_type`). Each v2 model fixes its own `operation` literal. A v1 entry cannot carry a v2 operation, and a v2 entry cannot carry a v1 operation. | The schema version is part of the canonical bytes, so the kind of every entry is self-evident and checked by its model. |
| S3 | A chain may mix v1 and v2 entries. Each entry is parsed by its own `schema_version` and must still be canonical, linked, of this ledger and in time order. Reserve, commit, cancel and reconcile keep writing v1 entries. | No migration step and no flag day. An existing ledger can close a withheld reservation in place. |
| S4 | `consume` (v2) names `commit`, `receipt_sha256`, `receipt_classification` (as recorded on the receipt, either `published_authorization_unknown` or `published_unauthorized`), `instruction_sha256` and `basis: "owner_exception"`. | These are the four facts of AR5d-3, kept apart. The basis makes the exception readable from the ledger alone. |
| S5 | A `consume` closes only an **open** reservation: the same batch and day, at **exactly** the reservation's amounts. The release's state becomes `consumed`, which is terminal. | An exception never gives budget back and never charges less than was reserved. |
| S6 | `verify_ledger` reports consumed usage as `LedgerEvidence.consumed`, apart from `committed`. Every budget sum counts `committed + consumed + reserved`: the planner's daily caps, `release_gates._ledger`. | The exact budget usage is preserved across the exception. |
| S7 | Replay refuses a duplicate `consume` (`ledger_duplicate_consumption`), a consume without an open reservation, a consume after a settlement, a settlement after a consumption, and a reservation after a consumption. | Exactly-once accounting, as for `commit` and `cancel`. |
| S8 | `publication_ledger.record` refuses `consume` (`ledger:consume_needs_owner_instruction`). Only `publication_withheld.account_withheld` writes one. | Like `cancel`: no path consumes without the owner. |

### 2.1 The owner instruction `account_withheld`

`WithheldAccounting` (`publication_withheld_models.py`) uses the namespace `lovspor-forarbeider-control`, which only owner-role keys hold. It has its own record type and its own domain `lovspor.forarbeider.withheld-accounting.v1`, so its signature verifies as no other record, and no other record verifies as it. There is no wildcard. It binds:

- `operation: "account_withheld"`, `instruction_id`;
- `repository`, `ledger_id`, `transaction_id`, `batch_id`, `path`, `base_commit`;
- `reservation_sha256` (the reservation entry's bytes), `ledger_head_sha256`;
- `receipt_sha256` (the receipt's canonical bytes in the anchored chain), `receipt_classification`, `commit`;
- `workspace_scope` (the anchored identity whose receipt chain holds the receipt);
- `reason`, `signer_principal`, `signed_at`, `valid_until` (at most 24 hours later).

### 2.2 The proof (`account_withheld`)

It runs under the workspace lock, then the ledger lock, then the witness (a leaf), and holds them to the last write:

1. the workspace identity is the anchored one;
2. the instruction verifies (owner role, control namespace, signer, key valid, signed before now, not expired) and binds this repository, ledger, transaction, batch, path, base and identity scope;
3. the receipt is the anchored chain's receipt whose digest is the signed one. It is this transaction's only published receipt and is bound to its manifest, path, base, parent and pipeline commit (the same binding as `settle`). Its `classification` and `commit` are the signed ones, and the classification is one of S4's;
4. the ledger verifies against its witness. Its head and the reservation's bytes are the signed ones, and the reservation is open and names this batch;
5. limits are verified now, and the chain replays under them.

**Writes:** one v2 `consume` entry, appended and anchored through the ledger's own write path. No attempt or receipt record is written. The latch, the STOP state, the receipt and its classification are untouched.

**Retry and crash (review fix P1-1):**
- An **anchored** `consume` naming this instruction's digest is `already_consumed`. The instruction is verified as of the entry's `recorded_at`, which the witness holds.
- A **pending** `consume` (`pending_anchor`) is local bytes. Anyone who can write the ledger folder can put one there, with any `recorded_at`, so it proves neither that the checks ran nor when. It is completed only after the whole proof runs again **now**: the instruction verified now (expiry included), the receipt proved again, and the signed head and reservation checked against the **witnessed** chain before the pending entry. The pending bytes must equal exactly what that proof appends, and their `recorded_at` must lie between the instruction's `signed_at` (and the reservation's time) and now, before `valid_until` (`pending_consume_time_unproved`).
- **Recovery limit:** after the instruction expires, a pending `consume` cannot be completed. It stays pending and blocks the ledger, which fails closed. A new instruction cannot replace it, because it names another digest. Slice 1 has no operation that discards an unanchored entry, so the owner must complete the retry within the instruction's validity (at most 24 hours).
- A different instruction for a consumed reservation, anchored or pending, is refused (`already_consumed_by_another_instruction`).

### 2.3 What accounting never does

- It never relabels authorization: the receipt stays `published_authorization_unknown` or `published_unauthorized`, and the ledger copies that label.
- It never clears a latch or a STOP: RESUME still refuses on the receipt (`unresolved:<classification>`), whatever the ledger says.
- It never authorizes publication on its own, in any workspace (review fix P1-2). The latch is workspace-scoped, but the ledger is shared. The open withheld reservation used to halt every workspace of the ledger (`ledger_reservation_open`). A `consume` closes it, so the ledger now carries the halt itself: while it holds any `consume`, no release from any workspace is reserved (`ledger:ledger_withheld_unresolved:<release>`) or authorized (`ledger_withheld_unresolved:<release>` in the budget check). This keeps architecture §9.3a: unknown authorization halts every subsequent release until a separate owner decision resolves it.
- **Open owner decision:** that resolving record (acknowledge, or withdraw forward-only) is not designed. Until it is, a ledger that holds a `consume` stays halted. Lifting the halt is that decision's to make. Neither accounting nor RESUME lifts it. Slice 2's genesis must carry the halted releases over with the closed ones.

## 3. Migration and replay semantics

- **No migration.** A v1-only ledger replays exactly as before. A mixed ledger replays each entry by its own schema. A reader that knows only v1 refuses a v2 entry as malformed and does not misread it. That reader is the v1 code in older engines, which fails closed.
- **Historical replay.** `verify_ledger` never needs anything outside the chain to classify an entry. An owner exception is told apart from a settlement by its operation and `basis`. The instruction is named by its digest. Proving the signature again needs the signed record, which the owner keeps; the ledger does not store it.
- **Limits.** Slice 1 keeps v1's rule: every entry of one ledger binds the same limits. New limits continue only by succession (slice 2, below), never by rewriting `limits_sha256`.

## 4. Slice 2: succession under new signed limits (specified, not implemented)

- **Seal (v2, predecessor):** a terminal entry in the predecessor. It names the successor's ledger id and the successor limits' digest, and it binds the predecessor's own `limits_sha256`. It spends nothing and is judged without the current limits (its own limits digest must equal the chain's). After a seal, the predecessor refuses every operation.
- **Genesis (v2, successor, sequence 1):** names the predecessor's id, its head (the seal's digest) and its limits digest. It carries over, exactly:
  - the open reservations, as their entries' digests and fields;
  - per-day `committed` and `consumed` totals;
  - the set of closed releases, which can never be reserved again;
  - the consumed (withheld) releases, which keep the successor halted (`ledger_withheld_unresolved`).

  It binds the new limits.
- **Authority:** the new owner-signed limits, verified now, whose digest differs from the predecessor's. The seal and the genesis spend nothing, and the carry-over preserves every count, so no further instruction is needed. An open reservation keeps counting against its day in the successor, and it settles, cancels or is consumed there.
- **Lineage:** a verifier recomputes the genesis summary from the verified predecessor and checks both directions of the seal-to-genesis binding. A tampered summary, a second successor (a fork), a rolled-back predecessor or a substituted predecessor is refused.
- **Crash order:** seal (anchored), initialize the successor scope, then genesis (anchored). Each step is completed by retrying the same succession.

## 5. Witness-facing contract

- **No new family in slice 1.** v2 entries are anchored as `budget_ledger`, scope `<ledger_id>`, exactly as v1 entries are. The witness sees only the digest sequence and the head bytes (`LocalChain`) and needs no schema knowledge.
- **`control_plane_chains.ledger_chain`** accepts both schemas. Each entry must be canonical for its own model, of this ledger and linked. Anything else is `ledger_entry_unreadable` or `ledger_entry_not_canonical_or_foreign`.
- **The write path uses exactly three witness operations:** `initialize` (bootstrap of an empty scope; refused if the scope is already anchored), `verify` (statuses `verified`, `pending_anchor`, `local_rolled_back`, `diverged`, `unanchored` and `unavailable`) and `anchor_pending`.

## 6. Interface required by M9 (production witness)

M9 moves the AR5 families onto the AR7a production witness. For the ledger it must keep, unchanged:
1. per family and scope, an append-only digest sequence whose head is compared byte-exactly with the local chain, with the statuses above;
2. `initialize` refusing a scope that already holds an anchor. Slice 2 relies on this to keep a successor id from being reused or reset;
3. anchoring that is independent of entry schemas, so v1 and v2 entries are opaque digests;
4. availability of the predecessor's scope after succession, read-only, for lineage verification.

M14 changes none of the witness, the transport, the trust model or the release mechanisms.

## 7. Remaining scope

- **Slice 2:** seal, genesis, lineage verification, the crash matrix and these adversarial tests: new limits with open reservations, a tampered lineage, rollback and substitution of the predecessor, and a fork.
- **Integrity failures** (`halted_integrity_failed`) stay withheld. S4 admits no consume for them, because the receipt does not prove what landed. Closing them is an owner decision (withdrawal, M6) and is outside the bounded proposal.
- **Revoked limits** with a withheld reservation are resolved by succession first, then a consume in the successor (slice 2).
