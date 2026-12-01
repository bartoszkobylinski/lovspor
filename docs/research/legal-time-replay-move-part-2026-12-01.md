# A sectionless renumbering takes its section from `data-move-part`, research, 2026-12-01

This note covers one target defect. A relative renumbering whose prose names no section, such as "Nåværende fjerde ledd blir nytt femte ledd.", became a `renumber` operation with no target. Unless the sentence before it implied the renumbering (absorption, Phase 3), the replay could not place it. ADR-0020 D7 then reported it as an act-level problem, which blankets the whole act.

Lovdata's markup around such a sentence carries a structured address. The engine already reads the same markup family's `data-change-part` as an address, under the header proof of #872. `data-move-part` was not read. This change reads it and lets it supply the missing section of such a renumbering, and nothing else.

The change **moves two operations from "target unknown" to a named section**. No operation is added or dropped, and none changes act, kind, instruction or payload. In the barnevernsloven ladder (research-only, non-pinned 2026 archive `138fa4e0…`) one act-level problem leaves every state. That operation becomes a provision-level problem of § 10-17, because its commencement ("Kongen bestemmer") is still unresolved. No date, verdict, applied count or verification count changed.

Nothing is served, published or written into `lovverk`. The MCP, API and public JSON surfaces are untouched. No ADR changed.

## 0. Baseline and inputs

| item | value |
|---|---|
| baseline | origin/main `48a2337c` (`REPLAY_VERSION` `legaltime-replay-9`) |
| `lovtidend-avd1-2001-2025.tar.bz2` | sha256 `d55f8a382bba3c0827da3df6041ed6e47fca855fbf685155abcf5d794fed0cb0`: **pinned** (the pin every earlier note uses) |
| `lovtidend-avd1-2026.tar.bz2` | sha256 `138fa4e0c3666dddbaf1ef859ea4966779141e19cfd3fd2e75bb3bccc4c16b25`: **NOT the pin**. The pinned `600c5e41…` copy is lost. This is a later download, taken from the e16 scale-study population (`lovspor-ops/e16-scale-study-2026-11-29`, copied with `cp -c`; the original was not modified). Every 2026 measurement below is **research-only** |
| oracle `gjeldende-lover.tar.bz2` | sha256 `709132bf56a5620cf6fcceb4df2b6cf8481fbb9a8ff92140f61c019fff70d490` (not the `380632d4…` of earlier notes: research-only too) |
| member | `lti/2026/nl-20260619-035.xml`, `lov/2026-06-19-35`, sha256 `7b78f095dbe057832104536f01b82ba55c8e6e6e335fa6d6c926c83e079d72bf` (in the non-pinned 2026 archive) |
| `REPLAY_VERSION` | `legaltime-replay-9` → **`legaltime-replay-10`**. Other open PRs also bump the version, so the number is renumbered at merge |

The two engine versions ran from frozen copies of `src/` (`git archive 48a2337c src` and this branch), each with `PYTHONPATH=<copy>/src`, against the same archives.

## 1. The markup and the rule

The blocking element, verbatim from the member:

```html
<article class="change" data-move-part="lov/2021-06-18-97/§10-17/ledd/4;;lov/2021-06-18-97/§10-17/ledd/5" id="kapittel-1-dokumentendring-1-endring-15"><article class="defaultP">Nåværende fjerde ledd blir nytt femte ledd.</article></article>
```

`data-move-part` is a space-separated list of `<from>;;<to>` pairs. `document.py` now stamps it on every node of a `change` element as `Node.move_part`, beside `change_part`. As with `change_part`, an inner `change` element replaces its ancestors' value, even with an empty one.

`move_part.supplied` gives a `renumber` operation the address's section only when **every** condition holds. Otherwise the operation is returned unchanged:

1. the operation is a `renumber` with an act and no section;
2. its prose is a ledd/punktum shift (`instructions._shift`) that names no section and renumbers exactly one unit;
3. `data-move-part` holds exactly one pair, and the pair is exactly `lov/<id>/§<key>/<unit>/<n>` at both ends. Both ends share one act, one section in `data-name` key form, and one unit, `ledd` or `setning`;
4. the unit equals the prose's (`ledd` → `ledd`, `punktum` → `setning`), and the two numbers equal the prose's ordinals. The ordinal table is the engine's own, so Bokmål and Nynorsk forms both count (`annet`/`andre`, `fyrste`, `Noverande`, `Tidlegare`);
5. the address's act **equals** the act the operation already has. That act was bound by the existing header-proof path (a canonical or proven intro, and `attribution.identified` for a `data-change-part`, #872). So the guard is this equality: an address never attributes anything by itself. `attribution.identified` is not called on the address. For a full `lov/YYYY-MM-DD-N` refid it returns its input, so it would add nothing. For a date-only refid, equality with an already proven date-only act implies the same proof.

The address supplies a section and nothing else:
- it never attributes an unattributed operation;
- it never overrides a section the prose names;
- it is read for no other operation kind. A section renumbering (`Nåværende § 5 blir § 6.`), a list item or a chapter keeps today's reading.

Absorption runs after the reader, as before. When the address agrees with the section absorption would assign, absorption proceeds unchanged. When they **conflict** (address § X, predecessor § Y, and the predecessor implies the shift), neither wins (`instructions._conflicts`):
- the renumbering keeps no section, as on main before absorption;
- it is not absorbed;
- the predecessor is not converted to an insertion.

In both archives, no absorbed operation's address disagrees with its absorbed section (§ 3), so the conflict path changes no measured operation.

To stay under the 700-line file ratchet, `instructions.py` moved `_clause_like` and its two patterns, unchanged, to `attribution.clause_like` / `attribution.OPENS_PAYLOAD`. The new rule lives in its own module, `move_part.py`.

## 2. Red first

`tests/unit/test_legaltime_move_part.py`, 48 tests. They use inline synthetic laws, plus the three renumbering elements copied verbatim from the member (no raw XML file is added).

| | main `48a2337c` | branch |
|---|---|---|
| positives (stamp ×2, § 10-17 ×2, siblings alone ×2, Nynorsk/Bokmål ×4, lettered §, date-only proven act) | 12 failed | 12 passed |
| pins (§ 8-3 and § 3-2 siblings keep their absorbed reading; absorption in the same section still decides; an address beside a predecessor that implies nothing is kept) | passed / n/a | passed |
| conflict: address § 10-17 against an absorbing § 8-3 predecessor (insertion, and an implied insertion from `replace_ledd`) | not applicable on main; 2 failed at the first branch commit `ab4e4c67` (absorbed to § 8-3) | 2 passed (no section, not absorbed, predecessor unconverted) |
| malformed attribute: empty, `;;` alone, non-integer ordinal, trailing `;;`, spaced `;;`, chapter, bokstav path, bokstav unit | passed | passed |
| negatives: ordinal mismatch (old, new), unit mismatch, cross-section, cross-act, cross-unit, no pair, three ends, a deeper path (`ledd/2/setning/4`), a chapter address, a non-key section, a regulation; two pairs, two identical pairs, a prose range against one pair; an unproven date-only act, an act other than the operation's, an unattributed operation; a prose-named section; a section renumbering; a non-renumber operation; a sectioned repeal | passed (nothing is supplied today) | passed |

The legaltime unit suite (`pytest tests/unit -k "legaltime or legal_time"`, nice 10): 1782 passed.

## 3. Audit: every operation of the 12 acts' amenders, before and after

The scope is the amenders of the eight phase-4B acts and the four pilots, in both archives. Every law member whose header lists one of the twelve acts was dumped per operation (kind, act, address, instruction, payload) by both versions. The counts below were measured with `scripts/legal_time_parse_diff.py` from PR #1085 (commit `e3af6ff4`, branch `fix/legaltime-payload-paragraph-split`), copied unchanged and run from a scratchpad. It is not committed with this branch; the script lands in the repository with #1085. They were re-measured after the conflict rule (§ 1): the dumps, the barnevernsloven report (apart from `replay_version`) and the move-part audit came out byte-identical.

| archive | members | operations | changed | dump sha256 before / after |
|---|---|---|---|---|
| 2001-2025 (pinned) | 392 | 10,396 | **1** | `ab0ed3b36723e2d7c1c3450fba96e340ccc30a8ee04fae31ce7ff02db434cac8` / `92c7bc2029b7d2841d6fa9e26ceb9f71e4478bc1bc21c0b7cdccd88be6a994a8` |
| 2026 (research-only) | 19 | 425 | **1** | `f623d53213d317401d51bd2a7138bca373ff8e2fbaf622dd48d79bcff362a390` / `2713111b4c9c780f9cdb08f89ef4f17675effa75c31159f9604bcaf78826f977` |

Both changed operations gained a section and changed nothing else:

| op | member (sha256) | act | instruction | `data-move-part` | before → after |
|---|---|---|---|---|---|
| `lov/2026-06-19-35#1:I:30.0` | `lti/2026/nl-20260619-035.xml` (`7b78f095…`) | barnevernsloven `lov/2021-06-18-97` | Nåværende fjerde ledd blir nytt femte ledd. | `lov/2021-06-18-97/§10-17/ledd/4;;…/§10-17/ledd/5` | no section → `§10-17` |
| `lov/2024-12-06-74#7:VII:3.0` | `lti/2024/nl-20241206-074.xml` (`accd0768…`) | jordlova `lov/1995-05-12-23` | Nåværende fjerde punktum blir nytt femte punktum. | `lov/1995-05-12-23/§3/setning/4;;…/§3/setning/5` | no section → `§3` |

The second member is in scope because it also amends `lov/2009-06-19-100`. Its jordlova operation follows "§ 3 andre, tredje og fjerde punktum skal lyde:" (`data-change-part` `…/§3/setning/2 … /setning/4`), a replacement that does not imply the shift. So absorption could not place it, and the address agrees with the section before it.

The member's two siblings were already placed by absorption, and they are unchanged. `#1:I:5.0` (§ 3-2, after "§ 3-2 nytt fjerde punktum skal lyde:") and `#1:I:19.0` (§ 8-3, after "§ 8-3 fjerde ledd skal lyde:", converted to `insert_ledd`) both carry a `data-move-part` on the same section.

**Every operation read from a node carrying `data-move-part`.** There are 56 in 2001-2025 and 22 in 2026 (a research script over the after-version, outputs sha256 `490c2cf472535bdfff335166aa614ac46b2feec01ac569a37fb332bd53407300` and `782986775ab397eb4ef1d17c8a7563f9287d067e09464ee3568b2dee04154032`). Of these:
- every absorbed renumbering's address names the section absorption gave it: **0 disagreements**;
- 2 operations were supplied a section (the table above);
- 13 `renumber` operations still have no section. Each fails a condition:

| op | act | why refused | instruction |
|---|---|---|---|
| `lov/2024-06-14-34#1:I:16.0` | `lov/2003-07-04-84` | prose outside the shift grammar (a three-item list) | Nåværende andre til fjerde ledd blir tredje, fjerde og nytt femte ledd. |
| `lov/2024-06-25-53#12:XII:3.0` | `lov/2023-06-09-30` | 2 pairs | Nåværende tredje og fjerde punktum blir fjerde og femte punktum. |
| `lov/2025-04-04-7#1:I:21.0` | `lov/2008-05-15-35` | a section renumbering | Nåværende § 90 a blir ny § 90 g. |
| `lov/2025-05-27-17#2:II:5.0` | `lov/1956-12-21-1` | prose names a section the shift grammar does not read | Nåværende § 2 tredje og fjerde ledd blir fjerde og nytt femte ledd. |
| `lov/2025-06-20-37#1:I:4.0` | `lov/2005-06-17-62` | 5 pairs | Nåværende første til femte ledd blir tredje til sjuende ledd. |
| `lov/2025-06-20-83#2:II:8.0` | `lov/1992-12-04-132` | 2 pairs | Nåværende tredje og fjerde ledd blir fjerde og nytt femte ledd. |
| `lov/2025-12-22-115#4:IV:18.0` | `lov/2021-06-18-97` | 2 pairs (and a deeper `ledd/1/setning` path) | Nåværende annet og tredje punktum blir tredje og nytt fjerde punktum. |
| `lov/2025-12-22-121#2:II:5.0` | `lov/2009-06-19-58` | prose names a section the shift grammar does not read | Nåværende § 3-30 tredje ledd blir nytt fjerde ledd. |
| `lov/2026-06-12-28#1:I:17.0` (2026) | `lov/2005-05-20-28` | prose outside the shift grammar (carries a payload) | Nåværende annet ledd blir nytt tredje ledd og skal lyde: |
| `lov/2026-06-12-31#2:II:13.0` (2026) | `lov/2008-05-15-35` | prose names a section | Nåværende § 98 a tredje ledd blir fjerde ledd. |
| `lov/2026-06-19-41#26:…:77.0` (2026) | `lov/2016-05-27-14` | prose names a section | Gjeldende § 8-4 sjette ledd blir nytt syvende ledd. |
| `lov/2026-06-19-48#1:I:107.0` (2026) | `lov/1984-06-08-58` | 4 pairs | Nåværende tredje til sjette ledd blir femte til åttende ledd. |
| `lov/2026-06-19-58#1:I:2.0` (2026) | `lov/2003-07-04-84` | prose names a section | Nåværende § 2-1 tredje til syvende ledd blir fjerde til nytt åttende ledd. |

## 4. Barnevernsloven replay (research-only)

Command, run at both versions:

```bash
uv run lovspor ops legal-time replay --act lov/2021-06-18-97 \
  --archive data/cache/legaltime/lovtidend-avd1-2001-2025.tar.bz2 \
  --archive data/cache/legaltime/lovtidend-avd1-2026.tar.bz2 \
  --at 2022-12-31 --at 2023-01-01 --at 2023-06-30 --at 2023-07-01 --at 2024-01-01 --at 2026-11-06 --at 2026-12-01 \
  --oracle <gjeldende-lover.tar.bz2, sha256 709132bf…>
```

Report sha256: before `50bb6259428c6a8ccdfc4b1fcbcc6f8501fa8cdb720808327ca2aef6661bfd15`, after `e6aad903e704fc1f75b075df5f0aa33e4a959c0a6dcf310ff14858f065d84b74`. Neither is committed.

| state | status | applied / future / pending / unresolved | act-level problems before → after |
|---|---|---|---|
| 2022-12-31 | not_yet_in_force | 0 / 119 / 3 / 48 | 3 → **2** |
| 2023-01-01 | replayed | 13 / 119 / 3 / 50 | 4 → **3** |
| 2023-06-30 | replayed | 14 / 117 / 3 / 51 | 4 → **3** |
| 2023-07-01 | replayed | 14 / 117 / 3 / 51 | 4 → **3** |
| 2024-01-01 | replayed | 20 / 109 / 3 / 53 | 6 → **5** |
| 2026-11-06 | replayed | 101 / 15 / 3 / 66 | 15 → **14** |
| 2026-12-01 | replayed | 101 / 15 / 3 / 66 | 15 → **14** |

The status and the four counts are identical at both versions. The verification counts are `{'unresolved': 188}` at every date, at both versions. The structural diff of the two reports holds only these changes:
- the event's operation gains `section: §10-17`;
- `lov/2026-06-19-35#1:I:30.0` leaves `act_level_problems` in every state and in the verification;
- the same operation appears as a provision-level problem on § 10-17 ("commencement sentence outside the grammar") from 2023-01-01 on;
- `replay_version` changes.

So the operation is now placed but still undated. The member's commencement is "Kongen bestemmer", and no decision dating it is in evidence.

**What still blankets 2023-01-01** (3 operations, none involving `data-move-part`):
- `lov/2022-06-17-45#2:II:22.0`, an unsupported instruction: "I § 18-2 nr. 16 skal endringen i lov 29. april 2005 nr. 20 … § 5 annet ledd annet punktum lyde:" (an amendment of an amendment, outside the grammar);
- `lov/2024-06-25-53#11:XI:12.0` and `#11:XI:14.0`, "target unknown". Each is a payload sentence ("Plikten til å legge fram politiattest …", "Tilsynsansvaret gjelder også …") that the reader takes as a separate instruction after the `replace_punktum` before it. That is the payload-paragraph split that `fix/legaltime-payload-paragraph-split` addresses, not a renumbering.

## 5. What stays unresolved, and why

- **Multi-pair renumberings** (5 in the audit). Barnevernsloven `lov/2025-12-22-115#4:IV:18.0` is one of them. It stays an act-level problem ("renumbering not implied by the operation before it") at 2026-11-06 and 2026-12-01. The rule requires exactly one pair. A range would need every pair matched in order against the prose's pairs. The owner's scope for this change was one pair, so ranges fail closed.
- **Prose that names a section in a shape the shift grammar does not read** ("Nåværende § 2-1 tredje … ledd blir …", 5 cases). The prose does name a section, so the address must not supply one. The fix belongs in the prose grammar, where the section would be read from the sentence itself.
- **Renumberings that carry a payload** ("… blir nytt tredje ledd og skal lyde:") and three-item lists stay outside the shift grammar.
- **Section, chapter and list-item renumberings** with `data-move-part` (`§90a;;§90g`, `kapVIII;;kapXI`, `bokstav/c;;bokstav/d`) are out of scope: the address is read for no other kind.
- **Absorption against the address**: a conflict leaves the renumbering without a section (fail closed). No conflict exists in either archive today.
- The 2026 numbers rest on a non-pinned archive and a non-pinned oracle. They are research-only until a pinned 2026 copy is restored and the measurement is repeated against it.
