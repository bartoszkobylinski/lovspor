# Forarbeider: budget ledger schema v2 (M14)

**Paused (2026-12-12, #1311):** the publication ceremony this document plans or provisions is paused by owner decision; forarbeider are published on the simple path ([decisions §22](../decisions.md#22-forarbeider-the-simple-publication-path-decided-2026-12-12-1311)). Kept for a later re-enable.

**Status:** owner decision 4 of 2026-12-07 approves the bounded proposal in the architecture's AR5d-3 status ([owner decisions §9](forarbeider-owner-decisions.md#9-owner-decisions-of-2026-12-07-binding), ADR-0025). This document fixes the minimum schema, its replay and migration semantics and the contract the witness sees. **Slice 1** (`consume` and `account_withheld`) is merged (#1216). **Slice 2** (succession: `seal`, `genesis`, lineage) is merged (#1226, `fcbc52cf9b8e8eeaefbb76c48ddfd566a8c5aaf8`). M14 is complete. Simulation only: production stays denied, and nothing here grants a GO.
**State read:** `main` at `f9a5f1f5` (2026-12-08) for slice 1; `a6863c0e` (2026-12-08, after #1216) for slice 2.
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
- **Recovery limit (open, documented, not changed by slice 2):** after the instruction expires, a pending `consume` cannot be completed. It stays pending and blocks the ledger, which fails closed. A new instruction cannot replace it, because it names another digest. No operation discards an unanchored entry, so the owner must complete the retry within the instruction's validity (at most 24 hours). Succession does not lift this either: a predecessor with any pending entry other than its own seal is refused (`succession:predecessor_pending`), so such a ledger can be neither extended nor sealed. Slice 2 deliberately adds no reset or discard mechanism; resolving a stranded pending entry is a separate owner decision.
- A different instruction for a consumed reservation, anchored or pending, is refused (`already_consumed_by_another_instruction`).

### 2.3 What accounting never does

- It never relabels authorization: the receipt stays `published_authorization_unknown` or `published_unauthorized`, and the ledger copies that label.
- It never clears a latch or a STOP: RESUME still refuses on the receipt (`unresolved:<classification>`), whatever the ledger says.
- It never authorizes publication on its own, in any workspace (review fix P1-2). The latch is workspace-scoped, but the ledger is shared. The open withheld reservation used to halt every workspace of the ledger (`ledger_reservation_open`). A `consume` closes it, so the ledger now carries the halt itself: while it holds any `consume`, no release from any workspace is reserved (`ledger:ledger_withheld_unresolved:<release>`) or authorized (`ledger_withheld_unresolved:<release>` in the budget check). This keeps architecture §9.3a: unknown authorization halts every subsequent release until a separate owner decision resolves it.
- **Open owner decision:** that resolving record (acknowledge, or withdraw forward-only) is not designed. Until it is, a ledger that holds a `consume` stays halted. Lifting the halt is that decision's to make. Neither accounting nor RESUME lifts it. Slice 2's genesis must carry the halted releases over with the closed ones.

## 3. Migration and replay semantics

- **No migration.** A v1-only ledger replays exactly as before. A mixed ledger replays each entry by its own schema. A reader that knows only v1 refuses a v2 entry as malformed and does not misread it. That reader is the v1 code in older engines, which fails closed.
- **Historical replay.** `verify_ledger` never needs anything outside the chain to classify an entry. An owner exception is told apart from a settlement by its operation and `basis`. The instruction is named by its digest. Proving the signature again needs the signed record, which the owner keeps; the ledger does not store it.
- **Limits.** Every entry of one ledger binds the same limits: under verified limits each entry must bind them (`ledger_limits_mismatch`), and replayed as history (no limits verified now) every entry must bind the chain's own (`ledger_limits_inconsistent`). New limits continue only by succession (§4), never by rewriting `limits_sha256`.

## 4. Slice 2: succession under new signed limits (implemented)

**Code:** `release_ledger_models.py` (`SealEntry`, `GenesisEntry`, `ClosedRelease`, `DayUsage`), `release_ledger.py` (replay), `release_ledger_succession.py` (pure: `plan_seal`, `genesis_of`, `lineage_reasons`, chain readers), `publication_lineage.py` (lineage against the witness), `publication_succession.py` (`succeed`, the only writer), `publication_ledger_store.py` (storage, split out of `publication_ledger.py`).

- **Seal (v2, predecessor):** the terminal entry. It names `successor_ledger_id` and `successor_limits_sha256`, binds the chain's own `limits_sha256` (never the limits verified now) and spends nothing. It never opens a ledger (`sequence >= 2`), never names its own ledger and never keeps the limits (`successor_limits_sha256 != limits_sha256`). After it:
  - replay refuses any entry (`ledger_entry_after_seal`);
  - `plan_entry` plans nothing (`ledger_sealed`);
  - `verify_ledger` is `invalid` (`ledger_sealed`), so the gates, authorization and the pre-send recheck all deny. A sealed predecessor never authorizes spending again, even under its old limits.
- **Genesis (v2, successor, sequence 1, no previous entry):** names `predecessor_ledger_id`, `predecessor_head_sha256` (the seal's digest) and `predecessor_limits_sha256`, and binds the new `limits_sha256`. It carries over exactly, as `genesis_of` computes it from the predecessor's replayed books:
  - `reservations`: every open reservation as its **original v1 entry**, with the predecessor's ledger id, sequence, link and limits. Its bytes and digest stay those that owner instructions (`WithheldAccounting`, `ReservationCancellation`) sign;
  - `usage`: per day, `committed` and `consumed`;
  - `closed`: every settled, cancelled or consumed release, which can never be reserved again;
  - `withheld_unresolved`: every consumed (withheld) release. Each keeps the successor halted (`ledger_withheld_unresolved`) exactly as it kept the predecessor.

  Its `day` and `recorded_at` are the seal's, so `genesis_of` is a pure function of the sealed chain. The model refuses an unsorted or duplicated carry, a release both open and closed, a halt that is not a consumed release, and anything carried open that is not a reservation.
- **Replay of a successor:** the genesis becomes the books before the successor's first own entry. Carried reservations are slots in state `reserved`, closed releases keep their state, and per-day usage seeds `committed` and `consumed`. Every cap therefore counts what the predecessor spent. A genesis anywhere but first is refused (`ledger_genesis_not_first`).
- **Operable carried reservations:** a reservation carried open settles (`settle` from AR4b-2 recovery), is cancelled (`cancel_reservation`) or is consumed (`account_withheld`) in the successor. Each closing entry is written under the successor's ledger id, against the original reservation's batch, day and amounts. An exact retry of its `reserve` is `already_applied` and returns the original entry. A carried reservation is not published under new limits with its old plan: authorization binds the plan's limits digest (`publication_authorize`), so new limits need a new plan.
- **Authority:** the new owner-signed limits, verified now by `verify_limits` for the request's policy (owner role, limits namespace, scope, validity, revocations), whose digest differs from the chain's. Bot-, stranger- or expired-signed limits are refused (`succession:limits_unverified`), as are unchanged limits (`succession_limits_unchanged`). The seal and the genesis spend nothing and the carry-over preserves every count, so no further instruction is needed.
- **Lineage** (`publication_lineage.lineage`), checked by every reader of a ledger whose first entry is a genesis (`publication_ledger.checked`: `record`, `anchored_entries`, `anchor_reasons` and so authorization and the pre-send recheck, `cancel_reservation`, `account_withheld`). It requires:
  1. the predecessor (same root, same witness) is `verified` against the witness;
  2. the predecessor's own lineage holds, recursively, without cycles;
  3. the predecessor ends in a seal naming this ledger;
  4. this ledger's genesis is byte for byte `genesis_of(predecessor)`.

  Refusals:
  - a second successor is `ledger_lineage_fork`;
  - a tampered genesis summary is `ledger_lineage_genesis_mismatch`;
  - a rolled-back, truncated, removed or substituted predecessor is `ledger_lineage_predecessor:<status>` (`local_rolled_back`, `diverged`, …);
  - an unsealed predecessor is `ledger_lineage_predecessor:ledger_not_sealed`.
- **Writer and crash order** (`succeed`, under the predecessor's ledger lock, then the successor's, then the witness):
  1. seal, anchored. The successor must be unused (no anchor, no entry) before the seal is written (`succession:successor_not_fresh:<status>`);
  2. initialize the successor's scope, through the witness's `initialize`;
  3. genesis, anchored. The successor is then read once as every reader reads it, lineage included.

  Every crash boundary is completed by retrying the same succession (same successor, same limits digest), to the same bytes:
  - a pending seal is anchored only if its bytes are exactly the planned seal replanned at its own `recorded_at` and that time's UTC day, not after now and not before the chain's last entry. A seal written before midnight UTC therefore completes after it, and a pending seal whose day or time is inconsistent is refused (tested);
  - a sealed predecessor proceeds to the successor;
  - an anchored empty successor gets its genesis;
  - a pending genesis is anchored only if it is exactly the recomputed one;
  - an opened successor is `already_succeeded`.

  Refused, writing nothing:
  - another successor or other limits after a seal (`ledger_sealed_for_another_successor`, `ledger_sealed_for_other_limits`);
  - a pending entry that is not this seal (`predecessor_pending`);
  - an altered pending genesis (`successor_genesis_mismatch`).

  While a seal names the successor, a successor whose first entry is not its genesis is refused (`succession_incomplete:<predecessor>`, `publication_lineage.awaiting_genesis`), whether it is still empty or already holds another first entry, pending or anchored: a pending first entry written after a crash is never anchored (review of #1226).

  Completing any pending reservation runs the same open-reservation and withheld-halt checks as recording it fresh, on the chain before it, a genesis's carried reservations and halts included (`ledger_reservation_open`, `ledger_withheld_unresolved`).
- **STOP is not bypassed.** The owner's control history is keyed by policy and read on the ledger's witness (#1029). Lineage requires the successor to be read on the predecessor's witness: a successor read on another witness finds no anchored predecessor and is refused. A STOP recorded before a succession therefore denies execution on the successor (tested). Succession itself neither reads nor writes the control history, the latch or any receipt, and adds no RESUME semantics.
- **Not in this slice:** acknowledge, incident resolution, withdrawal and new RESUME semantics. Unresolved halts are carried forward unchanged.

## 5. Witness-facing contract

- **No new family in M14.** v2 entries (`consume`, `seal`, `genesis`) are anchored as `budget_ledger`, scope `<ledger_id>`, exactly as v1 entries are. The witness sees only the digest sequence and the head bytes (`LocalChain`) and needs no schema knowledge. A successor is another scope (its own ledger id) in the same family on the same witness; the predecessor's scope keeps its anchors and is only read after the seal.
- **`control_plane_chains.ledger_chain`** accepts both schemas. Each entry must be canonical for its own model, of this ledger and linked. Anything else is `ledger_entry_unreadable` or `ledger_entry_not_canonical_or_foreign`.
- **The write path uses exactly three witness operations:** `initialize` (bootstrap of an empty scope; refused if the scope is already anchored), `verify` (statuses `verified`, `pending_anchor`, `local_rolled_back`, `diverged`, `unanchored` and `unavailable`) and `anchor_pending`. Succession uses the same three: `anchor_pending` for the seal, `initialize` for the successor's scope, `anchor_pending` for the genesis; lineage uses `verify` on the predecessor's scope.

## 6. Interface required by M9 (production witness)

M9 moves the AR5 families onto the AR7a production witness. For the ledger it must keep, unchanged:
1. per family and scope, an append-only digest sequence whose head is compared byte-exactly with the local chain, with the statuses above;
2. `initialize` refusing a scope that already holds an anchor. Slice 2 relies on this to keep a successor id from being reused or reset;
3. anchoring that is independent of entry schemas, so v1 and v2 entries are opaque digests;
4. availability of the predecessor's scope after succession, read-only, for lineage verification.

Slice 2 relies on 2 and 4 and adds nothing to the list. M14 changes none of the witness, the transport, the trust model or the release mechanisms.

## 7. Remaining scope and limitations

- **Integrity failures** (`halted_integrity_failed`) stay withheld. S4 admits no consume for them, because the receipt does not prove what landed. Closing them is an owner decision (withdrawal, M6) and is outside the bounded proposal.
- **Revoked limits** with a withheld reservation are resolved by succession first, then a consume in the successor (tested).
- **The resolving owner decision** (acknowledge, or withdraw forward-only) is not designed (§2.3). Until it is, a ledger that holds or carries an unresolved withheld release stays halted, across any number of successions.
- **A stranded pending entry** (§2.2, recovery limit) blocks both extension and succession of its ledger; no discard mechanism exists.
- **Ledger identity is configuration, not owner-signed** (pre-existing, unchanged by M14): the ledger id is the runner's `BudgetLedger`, and the limits do not name it. A runner configured with a brand-new ledger id starts a fresh ledger with fresh budgets; succession neither closes nor widens that. **Production prerequisite (an M9/M15 dependency, not an M14 slice):** before production GO, the active ledger identity must be bound, independently of the runner, to authorized lineage, so that a runner-selected fresh ledger can neither reset budgets nor bypass inherited halts. `awaiting_genesis` reads local storage, so it guards the crash window between a successor's empty anchor and its genesis, not a writer who also deletes the predecessor's folder (that writer could equally start any new ledger). Binding the ledger id to an owner-signed record is outside M14.
- **The witness is trusted, not proved** (AR5a): one that forks or drops anchors could hide a seal or a predecessor; a production witness is M9 (AR7).
- **Policy change:** succession keeps the request's policy (the new limits must verify for it). A STOP is keyed by policy; a change of policy is not a succession and is outside M14.
