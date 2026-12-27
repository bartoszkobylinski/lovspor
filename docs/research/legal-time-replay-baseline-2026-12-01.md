# Legal-time replay: a new pinned baseline on the 2026-12-01 publicData archives (#861), research, 2026-12-01

The pinned oracle `gjeldende-lover.tar.bz2` (`380632d4…`) and the pinned `lovtidend-avd1-2026.tar.bz2` (`600c5e41…`) are lost on the local machine. The owner decided on 2026-12-01 to establish a new pinned baseline: fetch fresh archives from Lovdata publicData, record their sha256, re-run replay-9 on them, and explain every difference from the earlier replay-9 evidence ([#861 comment](https://github.com/bartoszkobylinski/lovspor/issues/861#issuecomment-7304526367), decision 1).

This note is that baseline. No engine code changed, `REPLAY_VERSION` stays `legaltime-replay-9`, and no pinned test constant changed. Nothing is served, published or written into `lovverk`.

**Result.** On the new archives, the engine gives the same section verdicts as before for all 13 reports: the eight coverage acts, the four phase-1 pilots and the barnevernsloven ladder. Act-level problems are also unchanged. Every difference has one input cause: a commencement regulation published after the old 2026 archive, `forskrift/2026-11-13-2341`. It dates 8 operations of `lov/2026-06-19-48` to 2027-01-01, and before it they were `pending`. The republished 2001-2025 archive changes nothing in any report. Zero rows are "(unexplained)".

## 0. Baseline and inputs

| item | value |
|---|---|
| engine | origin/main `48a2337c4f1f2866bb161690a043edf396a06aee`, `REPLAY_VERSION` `legaltime-replay-9` |
| fetched | 2026-12-01 by `lovspor ops legal-time fetch` from `https://api.lovdata.no/v1/publicData/`, with `pins.json` alongside |
| durable copy | outside the repo (owner's external volume, `lovspor-legaltime-pins/2026-12-01/`, with `SHA256SUMS`) |
| governing record | ADR-0019 R2 (2026 archive `research_only`, unchanged), ADR-0020, ADR-0024 (read, unchanged) |

### The three pins

| archive | sha256 | bytes | members | newest member (the engine's `horizon`, newest `published_at`) | newest law (`nl-`) member |
|---|---|---|---|---|---|
| `gjeldende-lover.tar.bz2` (oracle) | `f3389ab7fb5d6f452c64089bdb65c4a897c2fac90e3836ecb99e8f9cf548a679` | 5,812,628 | 753 | newest `dateOfPublication` 2026-06-23 (`nl-20260623-064/073/075`); newest `lastChangeInForce` 2026-11-03 (`nl-18140517-000`); newest `lastupdated` 2026-11-09 (`nl-19990716-066`) | `nl/nl-20260623-075.xml` |
| `lovtidend-avd1-2001-2025.tar.bz2` | `1cacb4bf41a154099992d993eb88e01dd7d8a2a36933020fcb4f8ea6c45aa6d1` | 69,320,166 | 38,183 | 2026-11-17T13:20 (`lti/2025/sf-20250828-3115.xml`, added in this republication) | `lti/2025/nl-20251222-130.xml` |
| `lovtidend-avd1-2026.tar.bz2` | `1480f07f44a92366d91010b1e45b66e3b889edbee50fca833f6a1866ccabf883` | 1,748,346 | 1,283 | 2026-11-30T15:30 (`lti/2026/sf-20261130-2559/2560.xml`) | `lti/2026/nl-20260623-077.xml` |

The previous pins, as the committed replay-9 evidence records them:

| archive | sha256 | members | horizon |
|---|---|---|---|
| oracle (lost) | `380632d48c82e48bb6fa37c6c6e6f13d55c77defa5f83400c5120ca6989593e9` | 753 | lastModified 2026-11-04 |
| 2001-2025 (kept) | `d55f8a382bba3c0827da3df6041ed6e47fca855fbf685155abcf5d794fed0cb0` | 38,182 | 2026-06-23T08:35 |
| 2026 (lost) | `600c5e4191efa1c36190df66f967a14333111518bae48273abfea39c0c18f6d2` | 1,204 | 2026-11-05T14:50 |

### Commands

These are the commands of the Phase 3 note §1 and the #893 note §0. The archives are in `data/cache/legaltime/`. Every run has `--oracle data/cache/legaltime/gjeldende-lover.tar.bz2` and both `--archive`s.
- **Coverage ladder:** `--at 2008-01-01 2012-01-01 2016-01-01 2020-01-01 2024-01-01 2026-11-06`. The acts are utlendingsloven, straffeloven, arbeidsmiljøloven, friskolelova, tvisteloven, merverdiavgiftsloven, naturmangfoldloven and barnevernsloven, the same eight as `legal-time-coverage-2026-11-14-918.json`.
- **Pilots:** the dates of each committed pilot file:
  - arveloven: 2020-12-31, 2021-01-01, 2021-06-01, 2022-01-01, 2023-10-01 and 2026-11-06;
  - personopplysningsloven: 2018-07-20, 2021-07-01, 2022-01-01 and 2026-11-06;
  - sivilombudsloven: 2021-07-01, 2022-06-10, 2026-01-01 and 2026-11-06;
  - språklova: 2021-12-31, 2022-01-01, 2025-07-01 and 2026-11-06.
- **Barnevernsloven staged ladder:** 2022-12-31, 2023-01-01, 2023-06-30, 2023-07-01, 2024-01-01 and 2026-11-06.

The runs were one at a time, at nice 10, from a frozen copy of `src/` at `48a2337c`. The per-act reports were reduced by `scripts/legal_time_coverage.py` (unchanged).

### Committed evidence

| file | sha256 |
|---|---|
| `docs/research/data/legal-time-coverage-2026-12-01-baseline.json` (eight acts) | `b4d42f9ff8db6bd20c358eaea29db8fb73e9787139882aa7614835dad84b7e1d` |
| `docs/research/data/legal-time-coverage-2026-12-01-baseline-pilots.json` (four pilots and the barnevernsloven ladder, keyed by short name) | `231c2e7cee3957c065230c94a009327f1091cf4f32e76bdfa9213da44409274f` |

The per-act reports are not committed. They are 0.04 to 22 MB, as before. The committed replay-9 evidence files are left as they were: `legal-time-replay-2026-11-06-*.json`, `legal-time-replay-2026-11-08-barnevernsloven.json` and every earlier coverage file. The pinned tests compare against them (§ 5).

## 1. Totals at the end state (2026-11-06)

Every section of the replayed state and of the oracle lands in exactly one of three classes:
- **proven**: `exact_raw`, `exact_normalized` or `editorial_omission` after the act-level blanket (ADR-0020 D7);
- **agree behind blanket**: the verdict before the blanket is one of those three, but an act-level problem blankets the act;
- **other**: everything else. That is `text_differs`, `unresolved`, `only_in_oracle`, `only_in_replay` and `oracle_annex`, before the blanket.

The before-blanket class per section was recomputed with `verify._section_verdict`, the function `verify()` itself calls before it applies the blanket. Its per-class totals equal the report's `counts_before_blanket` for every act.

| act | refid | sections | proven | agree behind blanket | other | end status |
|---|---|---|---|---|---|---|
| utlendingsloven | `lov/2008-05-15-35` | 212 | 0 | 49 | 163 | replayed |
| straffeloven | `lov/2005-05-20-28` | 400 | 0 | 293 | 107 | replayed |
| arbeidsmiljøloven | `lov/2005-06-17-62` | — | — | — | — | `unresolved_baseline` (no verification) |
| friskolelova | `lov/2003-07-04-84` | 92 | 0 | 34 | 58 | replayed |
| tvisteloven | `lov/2005-06-17-90` | 442 | 0 | 293 | 149 | replayed |
| merverdiavgiftsloven | `lov/2009-06-19-58` | 206 | 0 | 89 | 117 | replayed |
| naturmangfoldloven | `lov/2009-06-19-100` | — | — | — | — | `unresolved_baseline` (no verification) |
| barnevernsloven (coverage and staged ladder) | `lov/2021-06-18-97` | 188 | 0 | 123 | 65 | replayed |
| arveloven (pilot) | `lov/2019-06-14-21` | 183 | 183 | 0 | 0 | replayed |
| personopplysningsloven (pilot) | `lov/2018-06-15-38` | 134 | 35 | 0 | 99 (the GDPR annex, `oracle_annex`) | replayed |
| sivilombudsloven (pilot) | `lov/2021-06-18-121` | 35 | 35 | 0 | 0 | replayed |
| språklova (pilot) | `lov/2021-05-21-42` | 22 | 22 | 0 | 0 | replayed |

### Act-level problems per ladder state

| act | 2008-01-01 | 2012-01-01 | 2016-01-01 | 2020-01-01 | 2024-01-01 | 2026-11-06 |
|---|---|---|---|---|---|---|
| utlendingsloven | 8 | 67 | 99 | 133 | 172 | 206 |
| straffeloven | 62 | 120 | 166 | 173 | 185 | 194 |
| arbeidsmiljøloven | 55 | 92 | 95 | 96 | 96 | 98 |
| friskolelova | 37 | 39 | 45 | 47 | 57 | 75 |
| tvisteloven | 63 | 67 | 71 | 75 | 79 | 80 |
| merverdiavgiftsloven | 18 | 31 | 43 | 63 | 72 | 72 |
| naturmangfoldloven | 0 | 0 | 0 | 0 | 0 | 2 |
| barnevernsloven | 3 | 3 | 3 | 3 | 6 | 15 |

The barnevernsloven staged ladder has these act-level problem counts:

| 2022-12-31 | 2023-01-01 | 2023-06-30 | 2023-07-01 | 2024-01-01 | 2026-11-06 |
|---|---|---|---|---|---|
| 3 | 4 | 4 | 4 | 6 | 15 |

The four pilots have 0 at every date.

## 2. Input differences

### 2001-2025: republished, d55f8a38 → 1cacb4bf

The member lists were compared by path and by member sha256. The result is 1 member added, 0 removed and 28 changed. **None of the 29 is read by any of the 13 reports.** No report's `members` list names any of them.

- **Added:** `lti/2025/sf-20250828-3115.xml`, "Vedtak om opphevelse av mandat for forvaltningen av Statens obligasjon…", published 2026-11-17T13:20. It is the archive's new horizon.
- **23 changed members differ only by a space** after a footnote label (`<span class="footnoteLabel">n</span>` followed by the text). This was checked by inserting that space into the old member and comparing byte for byte. The 23 are:
  - `lti/2010/sf-20100423-0587`
  - `lti/2011/sf-20110606-0669`, `sf-20110617-0631`, `sf-20111024-1060`, `sf-20111216-1398`
  - `lti/2012/sf-20120605-0645`
  - `lti/2013/sf-20130425-0497`, `sf-20131030-1291`, `sf-20131108-1294`
  - `lti/2014/sf-20140515-1599`
  - `lti/2015/sf-20150219-0140`, `sf-20150408-0417`, `sf-20150703-0871`
  - `lti/2016/sf-20161205-1447`
  - `lti/2017/sf-20170524-0676`, `sf-20170710-1198`
  - `lti/2019/sf-20190711-1001`
  - `lti/2020/sf-20200309-0720`
  - `lti/2022/sf-20220207-0186`, `sf-20220502-0847`, `sf-20220812-1435`
  - `lti/2023/sf-20230626-1313`
  - `lti/2025/sf-20251209-2484`
- **5 changed members have other content changes.** Three of them now state a correction (`lastupdated` 2026-11-09):
  - `lti/2004/sf-20040416-0629`, small helicopter landing sites (12 changed lines);
  - `lti/2008/sf-20081219-1480`, Sametinget elections (12);
  - `lti/2017/sf-20170421-0515`, fittings on ships (11).

  Two state no `lastupdated`:
  - `lti/2016/sf-20160419-0574` (11 changed lines);
  - `lti/2021/sf-20210414-1250` (4).

  All five are forskrifter outside the 13 acts' evidence. Line counts are after the footnote-space normalisation, on the XML split at tag boundaries.

The per-member sha256 before and after is in the measurement ledger (`diff-2001-2025.json`, scratch). It is not committed, because it lists member digests only.

**Isolation run.** All 13 reports were rebuilt with the old `d55f8a38` 2001-2025 archive, and with the new 2026 archive and the new oracle. Every report is identical to the new-pins report except `inputs` and `archives`, the pin records. So are the recomputed before-blanket verdicts. The republication changes no event, timing, ladder state, act-level problem or section verdict.

### 2026: 600c5e41 (lost) → 1480f07f

The member count goes from 1,204 to 1,283, and the horizon moves from 2026-11-05T14:50 to 2026-11-30T15:30. The old member list cannot be recovered, because the archive is lost. A member published after the old horizon is certainly new. Seventy members carry a date after 2026-11-06 in their file name, and none of them is a law (`nl-`).

Across the 13 reports, **exactly one** member published after the old horizon is read:
- **`lti/2026/sf-20261113-2341.xml`** `forskrift/2026-11-13-2341`, "Ikraftsetting av lov 19. juni 2026 nr. 48 om endringer i konkursloven mv. (rekon…", published 2026-11-13T13:10, role `decision`.

It is a new decision member in seven reports: utlendingsloven, straffeloven, arbeidsmiljøloven, friskolelova, tvisteloven, merverdiavgiftsloven and arveloven. It is not one in naturmangfoldloven, barnevernsloven or the other three pilots.

### Oracle: 380632d4 (lost) → f3389ab7

The old oracle's per-act member sha256 is recorded only in the committed evidence of the four pilots and barnevernsloven. Against those records:

| act | oracle member | old sha256 | new sha256 |
|---|---|---|---|
| arveloven | `nl/nl-20190614-021.xml` | `41cfb998…` | `d9ea1729…` (changed) |
| personopplysningsloven | `nl/nl-20180615-038.xml` | `dadc8a73…` | same |
| sivilombudsloven | `nl/nl-20210618-121.xml` | `a347d9ae…` | same |
| språklova | `nl/nl-20210521-042.xml` | `06421d33…` | same |
| barnevernsloven | `nl/nl-20210618-097.xml` | `325cc7f7…` | same |

The arveloven oracle member changed, but no section verdict, ledd count or `oracle_notes` count moved. With the old member lost, its byte difference cannot be read. It does not reach any verdict, so it produces no reconciliation row. For the seven other coverage acts, the earlier coverage files never recorded the oracle member's digest. Every verification field of the 918 coverage is identical (§ 3), so no verdict there reflects an oracle change.

## 3. Reconciliation against `legal-time-coverage-2026-11-14-918.json`

`legal-time-coverage-2026-11-14-918.json` was compared field by field with the new coverage, leaving out `replay_version` and the archive pins.

**Identical for all eight acts:**
- the whole `verification` block. That covers `counts`, `counts_before_blanket`, `sections_proven`, `sections_proven_before_blanket`, `ledd_counts`, `ledd_proven`, `text_differs`, `notes_without_replay_event` and `replay_events_without_note`;
- `baseline` and `commencement`;
- the end state's `unresolved_reasons` and `act_level_reasons`;
- `act_level_problems` and `unresolved` at every ladder state;
- `kinds`, `events`, `unattributed_operations` and `unsupported_instructions`.

**Section verdict changes: none.** The 918 coverage keeps per-class counts and the `text_differs` list for each act, not one verdict per section. At that resolution no verdict moved in any act. The four pilots and the barnevernsloven ladder carry per-section verdicts in their committed evidence. There, all 562 section verdicts compare equal key by key (183 + 134 + 35 + 22 + 188).

**Act-level problem changes: none.** The counts are equal at every ladder state of the eight acts. The operation-id sets are equal at every state of the barnevernsloven ladder and the four pilots.

**What did change.** Every change is caused by `forskrift/2026-11-13-2341`. It commences `lov/2026-06-19-48` on 2027-01-01, and these operations go from `pending` (known 2026-06-19) to `dated 2027-01-01` (known 2026-11-13):

| act | operations (`lov/2026-06-19-48#…`) | moves |
|---|---|---|
| utlendingsloven | `20:XX:0.0` (`replace_bokstav` § 77 fifth ledd c) | `pending` 9 → 8, `future` +1 at every ladder date; `timing.dated` 296 → 297 |
| straffeloven | `6:VI:17.0`, `6:VI:17.1` (`substitute_term`) | `pending` 16 → 14, `future` +2 at every date; `timing.dated` 504 → 506 |
| arbeidsmiljøloven | `6:VI:30.0`, `6:VI:30.1` (`substitute_term`) | `pending` 2 → 0, `future` +2 at every date; `timing.dated` 270 → 272 |
| arveloven (pilot) | `4:IV:0.0` (`replace_ledd` § 178 third-seventh ledd), `6:VI:25.0`, `6:VI:25.1` (`substitute_term`, § 103) | `pending` 3 → 0, `future` +3 at every date; `timing.dated` 19 → 22; `notes_without_replay_event` 0 → 2 (`§103`, `§178`) |
| friskolelova, tvisteloven, merverdiavgiftsloven | none | `members.decision` +1 only (147 → 148, 99 → 100, 96 → 97): the decision is read, but none of these acts' operations is in `lov/2026-06-19-48` |

Arveloven's `notes_without_replay_event` moves for a mechanical reason. The oracle's notes on § 103 and § 178 ("Endres ved lov … 2026 nr. 48") were already there (`oracle_notes` 1 on each, before and after). `verify._note_checks` counts a section as touched when it has an applied, pending or problem operation. The operations are now dated 2027-01-01, so at 2026-11-06 they are neither applied nor pending. The notes therefore meet no replay event. That follows from the new decision, not from the oracle.

Naturmangfoldloven and barnevernsloven (coverage) are equal to the 918 coverage in every field. **(unexplained) rows: 0.**

Personopplysningsloven, sivilombudsloven, språklova and both barnevernsloven reports are content-identical to their committed replay-9 evidence, apart from `inputs` and `archives`.

## 4. What the new pins cannot show

- **The old oracle and the old 2026 archive are lost.** A difference inside them that reaches no report is invisible: arveloven's oracle member is one, and any 2026 member the 13 acts never read is another. Every difference that reaches a report is attributed above.
- **Engine drift since the 918 run** (`f23a3c04` → `48a2337c`, the ADR-0023 B3/B4a commits) cannot be measured on the old inputs, because those are lost. On the new inputs, no output differs from the 918 evidence except through `forskrift/2026-11-13-2341`. That is consistent with no output drift, and `REPLAY_VERSION` is unchanged.
- **Determinism** was not re-measured by two identical rebuilds. The isolation run (§ 2) is a second build with a different 2001-2025 archive, and it reproduced every field except the pins.

## 5. Pinned tests that reference the old digests (unchanged in this PR)

These tests skip, with "local archives are not the pinned ones", on a machine that holds only the new pins. A skip is not a pass. Re-pinning them is a separate change.

| test | what it pins | what re-pinning would need |
|---|---|---|
| `tests/integration/test_legaltime_phase3.py` | `PINS` = d55f8a38 + 600c5e41. It rebuilds the barnevernsloven ladder byte for byte against `legal-time-replay-2026-11-08-barnevernsloven.json` | the new 2001-2025 and 2026 digests, and a regenerated evidence file. Its content is unchanged (§ 3); only `inputs` and `archives` differ |
| `tests/integration/test_legaltime_pilot.py` | the `inputs` of each committed `legal-time-replay-2026-11-06-*.json`, rebuilt byte for byte | regenerated pilot evidence files. Arveloven's carries the § 3 change (3 operations dated 2027-01-01, decision +1, 2 notes without event) |
| `tests/integration/test_legaltime_phase4.py`, `test_legaltime_phase4b.py`, `test_legaltime_872.py` | `PINS` = d55f8a38 + 600c5e41 | both new digests, and their expected counts re-checked against a run |
| `tests/integration/test_legaltime_{893_nested,918_renamed_host,payload_list,structure,step_evidence,rename_research}_pinned.py` | `PIN` = d55f8a38 (2001-2025 only), plus member digests of the members they read | the new 2001-2025 digest only. None of the members these tests name is among the 29 changed or added members, so their member digests and node ids carry over unchanged |
| `tests/unit/test_legaltime_{893_nested_timing,phase4b_attribution,872_date_only_attribution}.py` | `d55f8a38…` in a docstring only (provenance of a quoted sentence) | nothing; the quoted members are unchanged |
