# Legal-time replay: the boundary of the renumbering guard (#1290), 2026-12-12

This document states what the guard merged in #1267 (legaltime-replay-36) does and does not
guarantee about **replayed text**, and the plan for closing the rest. The verdict side is not
in question: an unabsorbed or unread renumbering is an act-level problem, and ADR-0020 D7 then
keeps every provision of the act out of PROVEN. That keeps verdicts fail-closed. It does **not**
make the replayed text of a provision correct, and must not be read as evidence that it is.

## What is guaranteed

The guard lives in `src/lovspor/legaltime/renumbering.py`. For a punktum replacement
(`replace_punktum`), or an insertion a renumbering proved (`insert_punktum` with `renumbered`),
it reads **the run** of renumbering or unsupported operations of the same act that directly
follows it.

**A parsed renumbering in the run:**
- It converts the replacement to an insertion only when the renumbering moves exactly X..Y,
  contiguously, each by one.
- The replay then applies the insertion only when the ledd has exactly Y punktum (#1098).
- Any other pair whose old or new number is at or before the replaced range refuses the
  replacement.

**An unread sentence in the run:**
- It refuses the replacement when it moves something (blir, vert, flyttes, flyttast,
  nummereres, skal bli; not blir oppheva, endret or stående) and speaks of punktum.
- The one exception is a sentence that opens with exactly one other `§` and holds no other
  number (#1279).

A refused operation never reaches its handler, so its text is never changed.

## What is not guaranteed (the boundary)

Each item below is pinned as an `xfail(strict=True)` test in
`tests/unit/test_legaltime_1290_renumbering_boundary.py`. In each case the replacement is still
applied and the old punktum can be lost:

| | Case |
|---|---|
| B2 | The run ends at the first operation of another kind (an insertion, a repeal). A renumbering after it is not read. |
| N1 | A renumbering **before** the replacement is never examined. |
| N2 | A wording outside the detector: `omnummereres`, `blir stående som …`, `pkt.`, `setning`, `endres til`, `skal være`. |
| N3 | An unabsorbed renumbering whose replacement stands reports its problem only at act level. The provision it moves reads `replayed` with no problem of its own. |
| Explicit insertion | `nytt X punktum skal lyde` is not run-checked, unlike the converted insertion. |

The ledd-level analogues (a `replace_ledd` with a non-adjacent or unread ledd renumbering) are
the same boundary, one level up.

## Decision (owner, 2026-12-12)

Do not widen the heuristic to every earlier and later instruction of the act. The present
mechanism guarantees only the recognised, bounded scope above. #1290 stays open.

## Plan: read addresses, do not guess relations

The widening rejected above would relate a renumbering to a replacement by position, which is
a guess. The plan below relates them only by an **address both sentences state**.

1. **Read the address of every renumbering sentence**, not only the parsed `Shift`. Record
   which parts are certain, as a structured reading:
   - the section, if a `§` label heads it (with the text grammar, `text.section_key`);
   - the ledd, if an ordinal precedes `ledd`;
   - the unit;
   - the old and new numbers, or `unreadable`.

   The model already exists (`Shift`), extended with `ledd` and an `unreadable` flag. No
   sentence is dropped: an unreadable part is recorded as unreadable.
2. **Relate by address, not by position.** For a replacement R in section S and ledd L, the
   renumberings that can move R's punktum are those of the same act and amending law whose
   address is S, or S and L, wherever they stand in the member.

   A renumbering whose section is absent inherits one only from an explicit heading in the
   same numbered item (the `nr.` / part structure the reader already has: `change_part`,
   `part`). It never inherits from the previous paragraph.
3. **Decide per related renumbering:**
   - readable and moving R → refuse (or convert, under the #1098 proof only);
   - readable and not touching R → no effect;
   - unreadable but related by address → refuse.
4. **No relation can be stated** (no section anywhere, no item heading) → the renumbering
   stays act-level. R is **not** refused on a guess, but the provision is marked
   `unresolved: an unplaced renumbering in the same amending law may move it`.

   This is N3: visible, not silent, and not a refusal invented from proximity.
5. **Detector words** (N2) become an explicit list in one place, with a census of the pinned
   corpus for each word before it is added, and a RED test per word.
6. **Same for ledd.** The ledd guard (#1264) and the ledd range proof (#1301) use the same
   address relation.

Each step lands as its own PR. Each one needs:
- RED tests: flip the matching `xfail` here to a normal test;
- a census of the pinned members;
- the text-level diff against the previous replay;
- hand mutants and an independent review.

The guiding rule is **no new insertion and no new PROVEN from a rule change**. A step may only
add refusals or problems, unless the source proves an insertion under the #1098 standard.
