# ADR-0031 (draft): Amendment of an Amending Law, Read One Level Deep, Only on Proven Chronology

* **Status:** Proposed (2026-12-02). Not accepted. Needs a separate owner review before any merge.
* **Home:** ADRs live in lovspor-notebook `docs/adr/` (highest number there on 2026-12-02: ADR-0030).
  This draft sits in the lovspor experiment PR so that the rule and its code are reviewed together.
  On acceptance it moves to lovspor-notebook and keeps this number unless that number is taken by then.
* **Refines (if accepted):** ADR-0020 D7 (operation kinds are a closed set): adds one reading of an
  existing instruction, not a new kind. Builds on ADR-0024 R1 (an amendment dated before its target
  commences is part of the enacted text from the target's commencement) and ADR-0024 R4 (a date is
  never borrowed from another instrument).
* **Issues:** lovspor #1106 (amendment of an amendment, fail-open on utlendingsloven § 9 a), #1107
  (fail-closed debt, the base of this experiment), #1109 (later act listing only the intermediate act,
  still unscanned), notebook #173 (per-operation reach sets, gated, untouched here).
* **Owner GO (2026-12-02), verbatim:** "ograniczony eksperyment i testy dla zmian ustaw zmieniających,
  jeden poziom w głąb, tylko gdy źródła dowodzą odpowiedniej chronologii. Zachowaj fail-closed. Nie
  przypisuj dat wejścia w życie na podstawie samego powiązania aktów. Nowa semantyka wymaga osobnej
  recenzji przed merge."

## Context

Law L amends act A. A later law M changes the wording of L's instruction for A before L's
instruction takes effect. The verified case is utlendingsloven § 9 a:

* L = lov 2022-04-29-26 part I: "Ny § 9 a skal lyde: …" (2018/1240 wording).
* M = lov 2024-06-21-47 part V: "I lov 29. april 2022 nr. 26 om endringer i grenseloven,
  utlendingsloven og politiregisterloven (…) skal utlendingsloven ny § 9 a i del I lyde: …".
* forskrift/2025-09-19-1876 puts M part V in force "straks" (2025-09-19) and L's § 9 a on
  2025-10-12.

Under #1107 such an instruction is owed to A as an act-level problem and L's instruction is
replayed with L's own wording. Lovdata's notes ("endring endret ved lov …") read the case as: L's
instruction takes effect at its own date, carrying M's wording. That note is never an input
(ADR-0020 D6).

## Decision (proposed)

An instruction of M that amends L's instruction for A is read only when **all** of these hold.
Each one is read from the pinned sources.

1. **Address.** The address is the text up to `lyde:`/`lyda:`, or the governing intro plus the node
   when the node cites no act. It must:
   * cite L by date and number, and cite no act other than L and A;
   * name exactly one part of L (`del I`);
   * after its last `skal`, name A (by citation or short title) and exactly one section, with no
     unit below the section (ledd, punktum, bokstav, nr., overskrift).

   M's operation must carry a whole provision of that same section.
2. **Target.** Exactly one operation of L read for A touches that section. It must be in the named
   part, and it must insert or replace the whole section. Only one instruction of M may change it.
3. **Chronology.** M's operation and L's operation are both `dated` by the commencement grammar the
   engine already has. M's operation is not retroactive, and it takes effect **strictly before**
   L's. An equal, unordered, pending or unresolved date refuses.
4. **Depth.** One level only. No member read for A amends M or lists M as amended. The source node
   states nothing but this one instruction, so no second instruction hides after an inline payload.

When every guard holds, L's operation is replayed with M's wording **at L's own date**. Its timing
cites L's proofs and M's proofs. `known_from` is the later of the two, and `retroactive` is
recomputed from it. Only the #1106 debt of that M node is dropped (AMENDMENT or CHAINED wording).
Every other debt stays.

When any guard fails, nothing changes: #1107's act-level problem stays.

**Never** is a commencement date derived from the relation between the acts. M's date comes only
from M's commencement evidence, and L's date only from L's.

## Out of scope (refused, stays owed)

* Cancellations of L's instruction (`oppheves endringen …`), whole or partial.
* Changes below the section inside L's payload ("§ 2-6 første ledd"), and changes to L's
  commencement or sunset clauses.
* An instruction nested in A's own "Endringer i andre lover" section (`lov/2022-06-17-45#2:II:22.0`):
  that is an amendment of A's own section, handled by #1091 / ADR-0024 R4.
* Any M taking effect on or after L. Reading (b) is not decided.
* Any extension of the commencement grammar. If M's date is not already `dated`, the candidate is
  refused.

## Mode

The rule runs only with `LOVSPOR_LEGALTIME_AMENDED_AMENDMENTS=1`, and it is off by default. When
it is off, the replay and its report are byte-identical to #1107 (`legaltime-replay-11`). When it
is on, the report carries `replay_version = legaltime-replay-11+amended-amendments-1` and an
`amended_amendments` record listing each accepted and each refused candidate with its reason.

## Consequences

* Accepted candidates move a section from "blanketed and possibly wrong" to "replayed with the
  wording the legislature enacted before commencement". The "falsely applied" count can only go
  down.
* Refused candidates are listed with a reason, so the next grammar gap is visible and is not
  silently dropped.
* D8 is unchanged: an intermediate state that agrees with the oracle is not certified, and no
  public claim follows.

## Evidence

See the experiment PR body for the pinned run (`/Volumes/T7/lovspor-legaltime-pins/2026-12-01`,
`SHA256SUMS` OK): the per-act deltas between mode OFF and mode ON, and the refusal reason for each
candidate.
