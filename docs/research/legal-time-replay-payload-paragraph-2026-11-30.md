# Legal-time replay: a punktum payload printed as `defaultP` (2026-11-30)

`REPLAY_VERSION` legaltime-replay-9 → legaltime-replay-10.

## Defect

Member `lti/2024/nl-20240625-053.xml` (lov/2024-06-25-53, part XI, amending
barnevernsloven `lov/2021-06-18-97`) prints two punktum replacements as two `defaultP`
inside one `change` article:

- `§ 12-11 sjette ledd fjerde punktum skal lyde:` then `Plikten til å legge fram
  politiattest i samsvar med første punktum gjelder også …`
  (`data-change-part="lov/2021-06-18-97/§12-11/ledd/6/setning/4"`)
- `§ 17-3 andre ledd andre punktum skal lyde:` then `Tilsynsansvaret gjelder også
  familiebaserte botilbud etter § 11-1 femte ledd.`
  (`data-change-part="lov/2021-06-18-97/§17-3/ledd/2/setning/2"`)

`_instruction_like` returns True for every `paragraph` node, so `_next_instruction` ended
the payload at the replacement sentence. Replay-9 therefore read `#11:XI:11.0` and
`#11:XI:13.0` as `replace_punktum` with no payload, and the replacement sentences as two
`unsupported` operations `#11:XI:12.0` and `#11:XI:14.0` with no target. Those carry
the member's unresolved commencement with no `known_from`, so they surface as act-level
problems in every barnevernsloven state, 2023-01-01 included.

## Inputs

| input | digest |
|---|---|
| archive `lovtidend-avd1-2001-2025.tar.bz2` | sha256 `d55f8a382bba3c0827da3df6041ed6e47fca855fbf685155abcf5d794fed0cb0` |
| member `lti/2024/nl-20240625-053.xml` | sha256 `1e9ed4aa11f45b69e230ca79e8c8da4d02385cfeba4bce2994d69e658152623b` |
| "before" parser: `src/lovspor/legaltime/instructions.py` at `48a2337c` | sha256 `98624df222e40ea9458a9b690a8e19259200eb050a6da9808284e4c841581e32` |

The oracle archive (`380632d4…`) and the 2026 archive were not available locally and
were not substituted.

## Fix

`payload_paragraph.absorbs` (`src/lovspor/legaltime/payload_paragraph.py`, called from
`instructions._next_instruction`): the one `paragraph` directly after an instruction
is that instruction's payload only when all of these hold, otherwise behaviour is
unchanged:

1. the instruction classifies `replace_punktum` or `insert_punktum`;
2. both nodes carry the same, non-empty `data-change-part` (same `change` article);
3. nothing in the paragraph could itself instruct. The veto runs on the whole text and on
   every sentence of it (so a mis-split cannot hide a shape), and rejects on any of:
   - the instruction grammar's own patterns, read anywhere: every `_RULES` pattern,
     `_STRUCTURE`, `_SUBSTITUTE`, `_SUBSTITUTE_IN`, `_UNBOUND_INTRO`, `_MULTI_REPEAL`, and
     `_REPEAL` (`oppheves`, `strykes`, `utgår`, `blir/vert sletta`, …);
   - `classify` giving a supported kind, `is_intro`, `attribution.opens_block`,
     `_unbound_intro`;
   - a second net of instruction words: `lyde/lyder`, `opphev…`, `blir`, `vert`,
     `endres/endrast/endra`, `tilføy…`, `utgår`, `strykes`, `settes inn`, `innsettes`,
     `tas inn`, or a trailing colon.

   Fail-closed: an ordinary payload sentence with one of these words (e.g. "blir") is
   not absorbed, and keeps the replay-9 reading.

Only one paragraph is absorbed. It is carried as one ledd text, as an inline payload
already is. Ledd and section instructions are untouched (a ledd payload in a
`defaultP` keeps its current reading, pinned by a test).

## Method

`scripts/legal_time_parse_diff.py`, in two processes so the versions never mix:

    PYTHONPATH=<git archive 48a2337c src>/src uv run python scripts/legal_time_parse_diff.py \
        dump data/cache/legaltime/lovtidend-avd1-2001-2025.tar.bz2 CACHE before.json
    uv run python scripts/legal_time_parse_diff.py \
        dump data/cache/legaltime/lovtidend-avd1-2001-2025.tar.bz2 CACHE after.json
    uv run python scripts/legal_time_parse_diff.py diff before.json after.json

`dump` takes every law member whose header `changesToDocuments` names one of the eight
phase-4B acts or the four pilot acts (the selection `archive.collect` makes for amenders)
and records every operation's kind, act, address, instruction, ledd texts, new provision
key and title. `diff` lists every operation id whose record changed, appeared or vanished.

Members per act: arbeidsmiljøloven 75, barnevernsloven 16, friskolelova 48,
merverdiavgiftsloven 53, naturmangfoldloven 22, straffeloven 76, tvisteloven 48,
utlendingsloven 99, arveloven 5, personopplysningsloven 2, sivilombudsloven 2,
språklova 2. 392 distinct members, 10,396 operations before.

## Changes

| op | before | after | reason |
|---|---|---|---|
| `lov/2024-06-25-53#11:XI:11.0` | `replace_punktum` §12-11 ledd 6 punktum 4, 0 ledd | same, 1 ledd (the `Plikten …` sentence) | payload absorbed |
| `lov/2024-06-25-53#11:XI:12.0` | `unsupported`, no address | — (no operation) | it was XI:11.0's payload |
| `lov/2024-06-25-53#11:XI:13.0` | `replace_punktum` §17-3 ledd 2 punktum 2, 0 ledd | same, 1 ledd (the `Tilsynsansvaret …` sentence) | payload absorbed |
| `lov/2024-06-25-53#11:XI:14.0` | `unsupported`, no address | — (no operation) | it was XI:13.0's payload |

No other operation in the 392 members changed. The table is the output of the committed
script with the grammar-derived veto (the first version, with a hand-written word list
only, gave the same four). All four are barnevernsloven; the other
eleven acts have zero changes.

Replay of barnevernsloven from the same archive (`collect`, `events_for`, `state_at`),
before → after:

| state | act-level problems | unresolved |
|---|---|---|
| 2023-01-01 | 3 → 1 | 19 → 17 |
| 2024-07-01 | 5 → 3 | 22 → 20 |
| 2025-12-31 | 7 → 5 | 22 → 20 |

The removed entries are exactly XI:12.0 and XI:14.0 in both lists. Nothing is added and
`applied` is unchanged: XI:11.0 and XI:13.0 stay unresolved through the member's own
commencement ("Del II til XII i loven oppheves 1. juli 2026", a sunset the model cannot
date). The one act-level problem left at 2023-01-01 is `lov/2022-06-17-45#2:II:22.0`
(P1 in the blocker analysis), a separate defect.

## Blocker: oracle verdict

No `verify()` verdict was produced. It needs the oracle archive (`380632d4…`), which is
not on this machine. Whether any 2023 barnevernsloven state now agrees with the oracle
is (unknown) until a run with the pinned oracle; the coverage JSONs were not regenerated.
