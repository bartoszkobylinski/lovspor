# One unsupported instruction, one section: the owner's narrow reach rule, research, 2026-12-01

This note covers one owner-ruled narrowing of ADR-0020 Decision 7's act-level blanket. Nothing is served, published or written into `lovverk`. The MCP, API and public JSON surfaces are untouched. No ADR changes. The general per-operation reach sets of lovspor-notebook #173 stay gated: this is **one** rule, not R(op).

## 0. Decision, baseline and inputs

**Owner decision** (2026-12-01, recorded verbatim at <https://github.com/bartoszkobylinski/lovspor/issues/861#issuecomment-7304526367>, item 2): "barnevernsloven `lov/2022-06-17-45#2:II:22.0` ("I § 18-2 nr. 16 skal endringen i lov 29. april 2005 nr. 20 … lyde:"). Decision: a **narrow rule**. An unsupported instruction that explicitly names exactly one section of the affected act reaches only that section (§ 18-2 here), not the whole act. It applies only when the instruction cannot change the act's structure. Instructions that create, renumber or move sections or chapters keep the act-level blanket. The general per-operation reach sets of lovspor-notebook #173 stay gated as before."

| item | value |
|---|---|
| base | origin/main `a2a97dd0` (`48a2337c` plus the CI-only commits of #1082; `src/lovspor/legaltime/` identical) |
| oracle `gjeldende-lover.tar.bz2` | sha256 `f3389ab7fb5d6f452c64089bdb65c4a897c2fac90e3836ecb99e8f9cf548a679` (new baseline pinned 2026-12-01, item 1 of the same comment) |
| `lovtidend-avd1-2001-2025.tar.bz2` | sha256 `1cacb4bf41a154099992d993eb88e01dd7d8a2a36933020fcb4f8ea6c45aa6d1` |
| `lovtidend-avd1-2026.tar.bz2` | sha256 `1480f07f44a92366d91010b1e45b66e3b889edbee50fca833f6a1866ccabf883` |
| motivating member | `lti/2022/nl-20220617-045.xml` (`lov/2022-06-17-45`), sha256 `787431d145fd54f707f4bf4cc66568436caf56e9ebcd88b7aaa2464f71d0eef7` |
| `REPLAY_VERSION` | `legaltime-replay-9` → **`legaltime-replay-10`** (other open PRs also bump to 10; the merge order renumbers) |

Before/after runs used frozen copies of `src/`: B = `git archive origin/main src`, R = this branch. Each wrote one `build_report` per act on the three pinned inputs, at the dates of the committed evidence: the eight phase-4B acts on the 2008/2012/2016/2020/2024/2026-11-06 ladder, and the four pilots and the barnevernsloven ladder on their own dates. The outputs are not committed. The old pins they would be compared with are lost (item 1), and re-baselining the replay-9 reference is a separate task.

## 1. The rule as implemented

`src/lovspor/legaltime/reach.py`, `single_section(op)`, returns the one section key an operation reaches, or None. It returns a key only when **all** of these hold:

1. `op.kind == "unsupported"` and `op.act` is set. The operation was attributed by the existing proof path (ADR-0020 D7, Phase 4B, #872). The rule never attributes anything, and an unattributed operation stays an act-level problem.
2. The section heads the instruction: `§ N …` or `I § N …`. A key that continues (`§ 28-A1`) is not read as `§ 28`.
3. Directly after the head there is no second section: no `, 13`, `og 13`, `til 13`, `og b` (`§ 12 a og b`) and no hyphen or en/em-dash range (`§ 12-1 – 12-3`). The part naming this act's units holds exactly one `§`, no `§§`, and no `og|til|eller` followed by `§` or a digit (no list, no range). A `§` after a dated citation of **another** act (`lov 29. april 2005 nr. 20 … § 5`) belongs to that act. That tail may hold only one `§` and no list. A citation of the act itself refuses.
4. No structural cue appears anywhere in the sentence:
   - `ny/nytt/nye` + `§`/`kapittel`/`kap.`/`del`;
   - `blir/vert` + `ny…`/`§`/`kapittel`/`del`;
   - `Nåværende/Nåverande/Noverande/Noværende/Gjeldende/Gjeldande/Tidligere/Tidlegare`;
   - `flytt…`, `omnummer…`;
   - `kapittel`/`kap.`, which covers chapter headings;
   - `del`/`delen` (parts);
   - act-wide words: `loven`, `lova`, `øvrig`, `hele`, `heile`, `overalt`, `samtlige`.
5. A repeal word (`oppheves`, `opphevast`, `oppheva`, `opphevet`, `strykes`, `sletta`, `utgår`, `falle/faller/fell bort`, `bortfall…`) is allowed only together with a sub-unit (`ledd`, `punktum`, `nr.`, `bokstav`). A whole-section repeal refuses.
6. The sentence instructs: it contains `lyde`, `skal`, a repeal word, `erstattes`, `føyes`, `endres/endrast/endra`, `gjøres/gjerast`, `blir` or `vert`. A payload fragment such as a heading label `§ 70.` refuses.

`replay.py` uses the key in exactly two places:
- **`_targets`.** An unsupported operation's target is `single_section(op)`, **if that key is a provision of the state at D**. Otherwise the operation has no target and is an act-level problem exactly as before. "A section of that act" is checked against the replayed state, never assumed.
- **`_Run.take`, unresolved timing.** The #858 act-level leg now fires when the operation is neither named nor has a target. For every other kind this is the old condition, because an unnamed operation has no target.

**Timing is carried unchanged.** The reached section is handled as every known-target operation already is:
- **dated and in effect:** the handler's `unsupported instruction: …` problem lands on the section, which becomes `unresolved`;
- **unresolved timing:** the section carries `commencement <reason>` in **every** state. The act-level leg's `known_from` gate does not apply here, as for every known target. Pinned by `test_a_named_target_with_unknown_timing_stays_on_its_own_section` (phase 4A) and now also by `test_an_undated_single_section_instruction_unsettles_its_section_in_every_state`;
- **pending or future:** a pending operation is listed on the section. A future one is listed and settles nothing;
- **per-unit gate (Decision 4), the `withheld` path:** a dated operation whose reached section is not yet in force at D is `withheld`. It records **no problem** on the section, exactly as for every other known-target operation (`_Run._apply` returns before `_apply`). This is safe because such a section's verdict is `not_in_force`, never `PROVEN`. At a later D, when the section is in force, the operation reaches the handler and leaves its `unsupported instruction` problem. A reached section that is in force but `unresolved` in commencement gets that reason instead.

## 2. Red first

`tests/unit/test_legaltime_single_section_reach.py` has 59 tests. Its docstring carries the verbatim II:22.0 intro, the member id and the member sha.

| run | result |
|---|---|
| red: `single_section` stubbed to return None (main's behaviour) | **4 failed, 37 passed**. The 37 are the refusals and the blanket controls, which main already satisfies. |
| green (first commit, `a4c8faad`) | 44 passed. Three refusals were added during the audit (§ 3). |
| review follow-up | Five synthetic holes returned a section under `a4c8faad`'s reader and now refuse: "§ 12 blir omnummerert.", "§ 12 skal falle bort.", "§ 12-1 – 12-3 skal lyde:", "§ 12 a og b skal lyde:", "§ 12, 13 skal lyde:". Also covered: an en-dash range without spaces, a hyphen range, `faller bort`, and the two structural children of friskolelova's headers. Positive controls check that item lists (`bokstav c og d`, `nr. 11, 12 og nytt nr. 13`), a sub-unit that falls away, and the header shapes still reach their one section. 59 passed. |

The negatives cover every refusal condition named in the brief:
- two sections: `§ 2 og § 3`, `§§ 2 og 3`, `§ 2 og 3`;
- ranges: `§§ 2 til 4`, `§ 2 til § 4`;
- structure: `Ny §`, `nytt kapittel`, renumbering (`blir § 3`, `blir ny § 2 a`, `Nåværende`, `nåverande … blir`), moving, a whole-section repeal, a chapter, a chapter heading, a part, the whole act;
- citations: the act's own citation, a tail listing two sections, no section of this act;
- shape: a section that is not the head, an annex key, a payload fragment;
- attribution and kind: an unattributed operation, a supported kind;
- a section not in the act, dated and undated: the act-level problem is kept.

`tests/integration/test_legaltime_single_section_reach_pinned.py` runs on the 2026-12-01 pins and skips otherwise (2 passed). The second test pins why a header instruction may reach one section:
- friskolelova `lov/2004-11-26-74#0:I:21.0` ("§ 4-2 endres slik:") and `I:25.0` ("§ 4-4 endres slik:") carry no payload and reach § 4-2 and § 4-4. The member is `lti/2004/nl-20041126-074.xml`, sha256 `7c76967a…7a1e`;
- their structural children `I:22.0` ("§ 4-2 andre ledd blir § 6A-4 første ledd.") and `I:26.0` ("Siste punktum blir § 6A-5.") are separate `unsupported` operations that the rule refuses and that stay act-level problems at 2008-01-01;
- if the parser ever folded a child into its header, the test fails.

The first test checks that II:22.0:
  - is `unsupported` and attributed to barnevernsloven;
  - reaches `§18-2`;
  - is no act-level problem at 2023-01-01;
  - leaves § 18-2 `unresolved` with its own problem.

## 3. Audit: every operation the rule reads, 8 phase-4B acts + 4 pilots

The twelve reports hold 314 attributed unsupported operations. The pilots have none.
- **153** satisfy the rule.
- **136** of them leave `act_level_problems` in some ladder state.
- **17** never move. They are `withheld` in both runs (arbeidsmiljøloven: its whole state is withheld), or they name a section that is not in the state at those dates, so they stay act-level as the rule requires.

The audit script asserts two things for every act and state:
- B's act-level set minus R's is a subset of these 153;
- **no operation is added** to any act-level set.

**Surprising cases found and closed during the audit.** Each is now a refusal test.
- **Wrong key.** `tvisteloven lov/2016-04-22-3#1:I:104.0` and `105.0` ("I § 28-A1 …", "§ 28-A3 …"): the first head pattern read `§ 28`. The head now refuses a key that continues. Both had stayed act-level anyway, because `§28` is not a tvisteloven section, but a wrong key is still a wrong key.
- **Missed cue.** `straffeloven lov/2018-06-15-37#5:VInkurieopprettingar:35.0` ("§ 53 fjerde ledd nåverande sjette punktum blir sjuande punktum."): the first cue list missed `nåverande`. The renumbering stays within one section, but the sentence is refused for consistency with the cue list.
- **Not an instruction.** `utlendingsloven lov/2021-05-07-32#1:I:13.0` ("§ 70."): this is the label line of § 70's new heading, the payload of `#1:I:12.0` ("Overskriften til § 70 skal lyde:"). It would have reached § 70, the payload's own section, so it was not unsafe. A fragment is still not an instruction: condition 6 now refuses it, and it stays act-level.

**Re-audit after the review follow-up** (five more refusals, § 2): the count is unchanged. Exactly the same 153 operations satisfy the rule, op for op.

**No other case surprised.** All 153 are edits inside one section:
- ledd, punktum, bokstav and nr.;
- the section's own heading;
- term substitutions within the section;
- intros such as "§ 4-2 endres slik:". Their following sentences are separate operations and keep their own classification.

Act-level problems per state, B → R:

| act | states (ladder order) |
|---|---|
| arbeidsmiljøloven | 55→50 / 92→87 / 95→88 / 96→89 / 96→89 / 98→91 |
| barnevernsloven | 3→3 / 3→3 / 3→3 / 3→3 / 6→5 / 15→11 |
| friskolelova | 37→32 / 39→34 / 45→38 / 47→40 / 57→47 / 75→65 |
| merverdiavgiftsloven | 18→15 / 31→26 / 43→36 / 63→56 / 72→63 / 72→63 |
| naturmangfoldloven | 0→0 / 0→0 / 0→0 / 0→0 / 0→0 / 2→2 |
| straffeloven | 62→60 / 120→118 / 166→143 / 173→148 / 185→153 / 194→158 |
| tvisteloven | 63→61 / 67→65 / 71→69 / 75→72 / 79→75 / 80→76 |
| utlendingsloven | 8→6 / 67→55 / 99→73 / 133→86 / 172→118 / 206→140 |
| arveloven, personopplysningsloven, sivilombudsloven, spraklova | 0→0 in every state; content-identical apart from `replay_version` |

**Proven sections are unchanged in every report.** The eight acts have 0 at every date, and the pilots' counts are identical. Before the blanket, `unresolved` grows by the reached sections (for example straffeloven 2026-11-06 67→81, utlendingsloven 73→76). The rule only ever adds a section problem where an act-level one was.

The full list (op id, section, timing, whether it left act-level in a ladder state, instruction):

| act | operation | section | timing | left act-level in a ladder state | instruction |
|---|---|---|---|---|---|
| arbeidsmiljoloven | `lov/2005-12-21-121#1:I:33.0` | §15-11 | dated 2006-01-01 | no | I § 15-11 gjøres følgende endringer: |
| arbeidsmiljoloven | `lov/2006-12-15-69#0:I:30.0` | §10-12 | dated 2007-01-01 | no | § 10-12 sjette, nytt sjuende og nytt åttende ledd skal lyde: |
| arbeidsmiljoloven | `lov/2007-06-15-21#2:II:7.0` | §15-3 | unresolved | yes | § 15-3 tiande ledd andre punktum skal lyde: |
| arbeidsmiljoloven | `lov/2007-06-29-42#0:I:3.0` | §14-13 | unresolved | yes | § 14-13 andre ledd og nytt tredje ledd skal lyde: |
| arbeidsmiljoloven | `lov/2011-12-16-58#4:IV:0.0` | §4-1 | unresolved | yes | § 4-1 nytt åttande ledd lyde: |
| arbeidsmiljoloven | `lov/2012-06-22-33#3:III:1.0` | §2-2 | unresolved | yes | § 2-2 første ledd bokstav b og ny bokstav c skal lyde: |
| arbeidsmiljoloven | `lov/2012-10-19-68#2:II:1.0` | §12-10 | unresolved | yes | § 12-10 overskriften og første ledd skal lyde: |
| arbeidsmiljoloven | `lov/2015-04-24-20#1:I:3.0` | §14-9 | unresolved | yes | § 14-9 første ledd andre punktum bokstav d, bokstav e og ny bokstav f skal lyde: |
| arbeidsmiljoloven | `lov/2015-04-24-21#1:I:16.0` | §15-13a | dated 2015-07-01 | no | § 15-13 a første, andre, tredje og fjerde ledd skal lyde: |
| arbeidsmiljoloven | `lov/2017-03-31-12#1:I:1.0` | §1-7 | dated 2017-07-01 | no | § 1-7 fjerde ledd og nytt femte ledd skal lyde: |
| arbeidsmiljoloven | `lov/2017-12-19-113#4:IV:0.0` | §18-6 | unresolved | yes | § 18-6 første leddet lyde: |
| arbeidsmiljoloven | `lov/2018-06-22-45#4:IV:7.0` | §17-2 | dated 2019-01-01 | no | § 17-2 tredje, fjerde og nytt femte ledd skal lyde: |
| arbeidsmiljoloven | `lov/2023-03-17-3#1:I:30.0` | §15-4 | dated 2024-01-01 | no | § 15-4 andre ledd fjerde og nytt femte punktum skal lyde: |
| arbeidsmiljoloven | `lov/2023-12-15-88#1:I:13.0` | §15-6 | dated 2024-07-01 | no | § 15-6 femte og nytt sjette ledd skal lyde: |
| arbeidsmiljoloven | `lov/2024-06-14-31#1:I:0.0` | §18-10 | dated 2024-07-01 | no | § 18-10 første ledd tredje og nytt fjerde punktum lyde: |
| barnevernsloven | `lov/2022-06-17-45#2:II:22.0` | §18-2 | dated 2022-06-17 | yes | I § 18-2 nr. 16 skal endringen i lov 29. april 2005 nr. 20 om innkreving av underholdsbidrag mv. § 5 annet ledd annet punktum lyde: |
| barnevernsloven | `lov/2025-06-20-39#1:I:140.0` | §12-7 | dated 2026-01-01 | yes | § 12-7 andre og nytt tredje ledd skal lyde: |
| barnevernsloven | `lov/2025-06-20-39#1:I:193.0` | §16-3 | dated 2026-01-01 | yes | § 16-3 fjerde ledd bokstav c og d skal lyde: |
| barnevernsloven | `lov/2025-06-20-39#1:I:200.0` | §16-7 | dated 2026-01-01 | yes | § 16-7 bokstav c og ny bokstav d skal lyde: |
| friskolelova | `lov/2004-11-26-74#0:I:21.0` | §4-2 | dated 2004-12-01 | yes | § 4-2 endres slik: |
| friskolelova | `lov/2004-11-26-74#0:I:25.0` | §4-4 | dated 2004-12-01 | yes | § 4-4 endres slik: |
| friskolelova | `lov/2007-06-29-92#0:I:20.0` | §3-1 | dated 2007-07-01 | yes | § 3-1 sjuande ledd skal lyde: |
| friskolelova | `lov/2007-06-29-92#0:I:35.0` | §3-7 | dated 2007-07-01 | yes | § 3-7 skal lyde |
| friskolelova | `lov/2015-06-19-75#1:I:18.0` | §4-2 | unresolved | yes | § 4-2 tredje og nye fjerde og femte ledd skal lyde: |
| friskolelova | `lov/2015-06-19-75#1:I:22.0` | §6-3 | unresolved | yes | § 6-3 annet ledd og nytt tredje ledd skal lyde: |
| friskolelova | `lov/2020-06-19-91#3:III:6.0` | §5-2 | unresolved | yes | § 5-2 fjerde ledd blir tredje ledd og skal lyde: |
| friskolelova | `lov/2021-06-18-97#18:Kapittel 18. Avsluttende bestemmelser:94.0` | §7-7 | unresolved | yes | § 7-7 overskriften og første ledd skal lyde: |
| friskolelova | `lov/2022-06-10-39#1:I:10.0` | §2-1 | dated 2022-06-15 | yes | § 2-1 andre ledd bokstav h og i oppheves. |
| friskolelova | `lov/2023-06-09-31#1:I:1.0` | §2-1 | dated 2023-08-01 | yes | § 2-1 første ledd femte og nytt sjette punktum skal lyde: |
| merverdiavgiftsloven | `lov/2010-06-25-32#1:I:17.0` | §6-29 | unresolved | yes | § 6-29 annet ledd nye bokstaver d, e og f skal lyde: |
| merverdiavgiftsloven | `lov/2010-06-25-44#1:I:11.0` | §15-1 | dated 2010-06-25 | yes | § 15-1 åttande ledd skal lyde: |
| merverdiavgiftsloven | `lov/2010-12-10-71#1:I:3.0` | §1-3 | unresolved | yes | § 1-3 annet ledd bokstav d og ny bokstav e skal lyde: |
| merverdiavgiftsloven | `lov/2011-04-15-10#7:VII:1.0` | §15-12 | dated 2011-05-01 | yes | I § 15-12 skal paragrafoverskriften lyde: |
| merverdiavgiftsloven | `lov/2014-06-20-36#2:II:5.0` | §14-1 | dated 2014-07-01 | yes | § 14-1 tredje, fjerde og femte ledd skal lyde: |
| merverdiavgiftsloven | `lov/2014-12-19-84#1:I:4.0` | §8-6 | unresolved | yes | § 8-6 første ledd tredje punktum og nytt fjerde og femte punktum skal lyde: |
| merverdiavgiftsloven | `lov/2014-12-19-84#1:I:8.0` | §16-8 | unresolved | no | § 16-8 første ledd innledningen skal lyde: |
| merverdiavgiftsloven | `lov/2015-12-18-118#1:I:3.0` | §21-2 | unresolved | yes | § 21-2 tredje ledd blir annet ledd. |
| merverdiavgiftsloven | `lov/2022-03-11-8#13:Kapittel 13 Ikrafttredelse, overgangsbestemmelser og endringer i andre lover:44.0` | §3-29 | dated 2023-01-01 | yes | § 3-29 første ledd og nytt annet ledd skal lyde: |
| merverdiavgiftsloven | `lov/2022-03-11-8#13:Kapittel 13 Ikrafttredelse, overgangsbestemmelser og endringer i andre lover:50.0` | §4-11 | dated 2023-01-01 | yes | § 4-11 fjerde ledd og nytt femte ledd skal lyde: |
| straffeloven | `lov/2005-12-21-131#7:VII:3.0` | §102 | unresolved | yes | § 102 nr. 1 vert endra slik: |
| straffeloven | `lov/2009-06-19-74#1:I:2.0` | §5 | dated 2009-06-19 | yes | I § 5 første ledd nr. 6 utgår «eller» etter komma, og i nr. 7 erstattes punktum etter «fengsel» med komma. |
| straffeloven | `lov/2009-06-19-74#1:I:3.0` | §5 | dated 2009-06-19 | yes | I § 5 tredje ledd føyes nr. 8 til i oppregningen. |
| straffeloven | `lov/2009-06-19-74#1:I:10.0` | §11 | dated 2009-06-19 | yes | I § 11 første ledd erstattes «legemsdel» med «kroppsdel». |
| straffeloven | `lov/2009-06-19-74#1:I:11.0` | §138 | dated 2009-06-19 | yes | I § 138 skal det fortsatt stå «sprenglegeme». |
| straffeloven | `lov/2009-06-19-74#1:I:12.0` | §11 | dated 2009-06-19 | yes | I § 11 første ledd føyes «vesentlig» til foran «vansirethet». |
| straffeloven | `lov/2009-06-19-74#1:I:15.0` | §16 | dated 2009-06-19 | yes | I § 16 første ledd erstattes «og som foretar noe som er ment å lede direkte til utføringen» med «og som foretar noe som leder direkte mot utføringen». |
| straffeloven | `lov/2009-06-19-74#1:I:21.0` | §37 | dated 2009-06-19 | yes | I § 37 bokstav i erstattes «samtykket til» med «samtykket i». |
| straffeloven | `lov/2009-06-19-74#1:I:22.0` | §44 | dated 2009-06-19 | yes | I § 44 annet ledd annet punktum utgår ordet «likevel». |
| straffeloven | `lov/2009-06-19-74#1:I:24.0` | §63 | dated 2009-06-19 | yes | § 63 første ledd erstattes «er straffri» med «ikke kan straffes». |
| straffeloven | `lov/2009-06-19-74#1:I:34.0` | §77 | dated 2009-06-19 | yes | I § 77 føyes det til en bokstav l, som skal lyde: |
| straffeloven | `lov/2009-06-19-74#1:I:48.0` | §158 | dated 2009-06-19 | yes | I § 158 erstattes «helbred» med «helse». |
| straffeloven | `lov/2009-06-19-74#1:I:52.0` | §196 | dated 2009-06-19 | yes | I § 196 annet ledd erstattes hakeparentesen med 312-314. |
| straffeloven | `lov/2010-06-25-46#3:III:4.0` | §274 | dated 2010-06-25 | yes | § 274 første ledd annet punktum ny bokstav f skal lyde: |
| straffeloven | `lov/2010-06-25-46#3:III:5.0` | §282 | dated 2010-06-25 | yes | § 282 bokstav a og b skal lyde: |
| straffeloven | `lov/2011-06-24-32#3:III:0.0` | §282 | dated 2011-06-24 | yes | § 282 bokstav a og b lyde: |
| straffeloven | `lov/2012-01-20-6#10:X:19.0` | §78 | unresolved | yes | § 78 bokstav h og ny bokstav i skal lyde: |
| straffeloven | `lov/2014-05-09-16#1:I:112.0` | §79 | unresolved | yes | § 79 første ledd bokstav c nytt siste ledd skal lyde: |
| straffeloven | `lov/2014-05-09-16#1:I:114.0` | §203 | unresolved | yes | I § 203 blir tredje ledd annet punktum nytt fjerde ledd. |
| straffeloven | `lov/2015-06-19-65#0::43.0` | §58 | dated 2015-06-19 | yes | § 58 nytt siste ledd skal lyde: |
| straffeloven | `lov/2015-06-19-65#0::74.0` | §309 | dated 2015-06-19 | yes | § 309 innledningen skal lyde: |
| straffeloven | `lov/2016-04-22-3#1:I:100.0` | §274 | dated 2016-04-22 | yes | § 274 første ledd annet punktum bostav d, e og f skal lyde: |
| straffeloven | `lov/2019-06-21-48#4:IV:14.0` | §80 | unresolved | yes | § 80 bokstav f og g skal lyde: |
| straffeloven | `lov/2019-06-21-50#5:V:3.0` | §135 | dated 2019-07-01 | yes | § 135 første ledd bokstav a og b skal lyde: |
| straffeloven | `lov/2020-06-19-81#2:II:1.0` | §5 | dated 2020-07-01 | yes | § 5 første ledd bokstav c) nr. 10 til ny nr. 12 skal lyde: |
| straffeloven | `lov/2020-12-04-135#3:III:8.0` | §91 | unresolved | yes | § 91 første ledd tredje punktum og nytt annet ledd skal lyde: |
| straffeloven | `lov/2020-12-04-135#3:III:20.0` | §190 | unresolved | yes | § 190 overskriften og første ledd skal lyde: |
| straffeloven | `lov/2020-12-04-135#3:III:22.0` | §191 | unresolved | yes | § 191 overskriften og første ledd skal lyde: |
| straffeloven | `lov/2021-03-05-6#1:I:1.0` | §196 | unresolved | yes | § 196 første ledd c) skal lyde: |
| straffeloven | `lov/2021-04-16-18#0::38.0` | §5 | dated 2021-04-16 | yes | § 5 første ledd nr. 11, 12 og nytt nr. 13 lyde: |
| straffeloven | `lov/2021-06-18-117#1:I:1.0` | §37 | dated 2022-07-01 | yes | § 37 første ledd bokstav j og k skal lyde: |
| straffeloven | `lov/2023-12-20-110#2:II:8.0` | §52b | unresolved | no | § 52 b første ledd bokstav a første punktum skal lyde: |
| straffeloven | `lov/2023-12-20-110#2:II:16.0` | §59 | unresolved | yes | § 59 bokstav c til ny e skal lyde: |
| straffeloven | `lov/2025-06-20-86#1:I:23.0` | §300 | dated 2025-07-01 | yes | § 300 innledningen skal lyde: |
| straffeloven | `lov/2025-06-20-86#1:I:25.0` | §301 | dated 2025-07-01 | yes | § 301 andre ledd bokstav e andre punktum oppheves. |
| straffeloven | `lov/2025-06-20-86#1:I:26.0` | §303 | dated 2025-07-01 | yes | § 303 andre ledd bokstav c andre punktum oppheves. |
| straffeloven | `lov/2026-06-12-28#1:I:9.0` | §73 | pending | no | § 73 første ledd bokstav b, c og ny bokstav d skal lyde: |
| straffeloven | `lov/2026-06-19-45#1:I:149.0` | §162 | unresolved | yes | § 162 første ledd første punktum ledd skal lyde: |
| tvisteloven | `lov/2007-12-21-127#1:I:13.0` | §37-3 | unresolved | yes | I § 37-3 nr. 5 vert det gjort følgjande endringar: |
| tvisteloven | `lov/2007-12-21-127#1:I:19.0` | §37-3 | unresolved | yes | I § 37-3 nr. 14 vert det gjort følgjande endring: |
| tvisteloven | `lov/2016-06-17-55#2:II:0.0` | §4-4 | unresolved | yes | § 4-4 fjerde, femte og nytt sjette ledd lyde: |
| tvisteloven | `lov/2020-04-17-26#1:I:4.0` | §10-1 | dated 2020-07-01 | yes | § 10-1 annet ledd innledningen og bokstav a og b skal lyde: |
| utlendingsloven | `lov/2009-06-19-38#2:II:3.0` | §94 | unresolved | yes | § 94 annet, tredje og fjerde ledd skal lyde: |
| utlendingsloven | `lov/2009-06-19-41#1:I:3.0` | §23 | dated 2010-01-01 | yes | § 23 første ledd bokstav c nytt tredje punktum skal lyde: |
| utlendingsloven | `lov/2009-06-19-41#1:I:20.0` | §62 | dated 2010-01-01 | yes | § 62 femte ledd og sjette ledd skal lyde: |
| utlendingsloven | `lov/2009-06-19-41#1:I:25.0` | §66 | dated 2010-01-01 | yes | § 66 første ledd innledningen og bokstav a skal lyde: |
| utlendingsloven | `lov/2009-06-19-74#1:I:1418.0` | §67 | unresolved | yes | § 67 første ledd bokstav c og d skal lyde: |
| utlendingsloven | `lov/2009-06-19-74#1:I:1424.0` | §108 | unresolved | yes | § 108 annet ledd bokstav c og d skal lyde: |
| utlendingsloven | `lov/2009-06-19-74#1:I:1425.0` | §108 | unresolved | yes | § 108 tredje ledd bokstav a og b skal lyde: |
| utlendingsloven | `lov/2009-12-18-132#1:I:16.0` | §108 | dated 2010-01-08 | yes | § 108 første ledd og annet ledd bokstav a skal lyde: |
| utlendingsloven | `lov/2009-12-18-132#1:I:25.0` | §120 | dated 2010-01-08 | no | I § 120 skal overskriften lyde: |
| utlendingsloven | `lov/2009-12-18-132#1:I:38.0` | §122 | dated 2010-01-08 | no | I § 122 skal overskriften lyde: |
| utlendingsloven | `lov/2010-01-15-3#2:II:3.0` | §105 | dated 2010-01-15 | yes | § 105 første ledd bokstav c og ny bokstav d skal lyde: |
| utlendingsloven | `lov/2012-01-06-2#1:I:5.0` | §103 | dated 2012-03-01 | yes | § 103 første og nytt annet ledd skal lyde: |
| utlendingsloven | `lov/2012-01-20-5#1:I:1.0` | §28 | unresolved | yes | § 28 første ledd innledningen og bokstav a skal lyde: |
| utlendingsloven | `lov/2012-01-20-5#1:I:14.0` | §81 | unresolved | yes | § 81 annet og nye tredje til femte ledd skal lyde: |
| utlendingsloven | `lov/2013-06-21-92#1:I:8.0` | §66 | unresolved | yes | § 66 første ledd bokstav d og e skal lyde: |
| utlendingsloven | `lov/2013-06-21-92#1:I:10.0` | §66 | unresolved | yes | § 66 annet ledd bokstav a og b skal lyde: |
| utlendingsloven | `lov/2013-06-21-92#1:I:11.0` | §67 | unresolved | yes | § 67 første ledd bokstav c og d skal lyde: |
| utlendingsloven | `lov/2013-06-21-92#1:I:13.0` | §68 | unresolved | yes | § 68 første ledd bokstav b og c skal lyde: |
| utlendingsloven | `lov/2013-06-21-92#1:I:32.0` | §105 | unresolved | yes | § 105 første ledd bokstav c og d skal lyde: |
| utlendingsloven | `lov/2013-06-21-92#1:I:34.0` | §106 | unresolved | yes | § 106 første ledd bokstav e og f skal lyde: |
| utlendingsloven | `lov/2014-05-09-16#1:I:123.0` | §108 | unresolved | yes | I § 108 annet ledd bokstav a skal nytt siste punkt i opplistingen lyde: |
| utlendingsloven | `lov/2015-06-19-65#0::1282.0` | §67 | dated 2015-06-19 | yes | § 67 første ledd bokstav c og d skal lyde: |
| utlendingsloven | `lov/2015-06-19-65#0::1286.0` | §108 | dated 2015-06-19 | yes | § 108 tredje ledd bokstav c og d skal lyde: |
| utlendingsloven | `lov/2015-06-19-65#0::1287.0` | §108 | dated 2015-06-19 | yes | § 108 fjerde ledd bokstav a og b skal lyde: |
| utlendingsloven | `lov/2015-06-19-65#0::1288.0` | §108 | dated 2015-06-19 | yes | § 108 sjette ledd innledningen skal lyde: |
| utlendingsloven | `lov/2015-11-20-94#1:I:5.0` | §105 | unresolved | yes | § 105 første ledd bokstav c, d og ny bokstav e skal lyde: |
| utlendingsloven | `lov/2015-11-20-94#1:I:6.0` | §106 | unresolved | yes | § 106 første ledd bokstav e, f og ny bokstav g skal lyde: |
| utlendingsloven | `lov/2015-11-20-94#1:I:9.0` | §106a | unresolved | yes | § 106 a første ledd bokstav i, j og ny bokstav k skal lyde: |
| utlendingsloven | `lov/2016-05-20-11#1:I:6.0` | §127 | dated 2016-05-20 | no | § 127 sjette ledd innledningen og bokstav c og d skal lyde: |
| utlendingsloven | `lov/2016-06-17-58#1:I:26.0` | §62 | unresolved | yes | § 62 første ledd bokstav d til f skal lyde: |
| utlendingsloven | `lov/2016-06-17-58#1:I:30.0` | §62 | unresolved | yes | § 62 nytt sjette ledd annet punktum skal lyde: |
| utlendingsloven | `lov/2016-06-17-58#1:I:34.0` | §66 | unresolved | yes | § 66 første ledd bokstav d, e og ny bokstav f skal lyde: |
| utlendingsloven | `lov/2016-06-17-58#1:I:35.0` | §66 | unresolved | yes | § 66 annet ledd bokstav a og b skal lyde: |
| utlendingsloven | `lov/2016-12-09-88#13:Kapittel 13 Ikrafttredelse og endringer i andre lover:58.0` | §84 | unresolved | yes | § 84 første ledd bokstav e, f og ny g skal lyde: |
| utlendingsloven | `lov/2017-03-31-14#8:VIII:1.0` | §105 | unresolved | yes | § 105 første ledd bokstav d og e skal lyde: |
| utlendingsloven | `lov/2017-03-31-14#8:VIII:2.0` | §106 | unresolved | yes | § 106 første ledd bokstav f og g skal lyde: |
| utlendingsloven | `lov/2017-03-31-14#8:VIII:3.0` | §106a | unresolved | yes | § 106 a første ledd bokstav j og k skal lyde: |
| utlendingsloven | `lov/2018-04-20-8#6:Kapittel 6. Forskrifter, straff og ikrafttredelse mv.:25.0` | §20 | unresolved | yes | § 20 første ledd bokstav a og b oppheves. |
| utlendingsloven | `lov/2018-04-20-9#1:I:1.0` | §66 | dated 2018-05-15 | yes | § 66 annet ledd bokstav b første strekpunkt skal lyde: |
| utlendingsloven | `lov/2018-04-20-9#1:I:8.0` | §99 | dated 2018-05-15 | yes | § 99 annet ledd og nytt tredje ledd skal lyde: |
| utlendingsloven | `lov/2018-04-20-9#1:I:14.0` | §103 | dated 2018-05-15 | yes | § 103 tredje til fjerde og nytt femte ledd skal lyde: |
| utlendingsloven | `lov/2018-04-20-9#1:I:21.0` | §104 | dated 2018-05-15 | yes | § 104 sjette og nytt sjuende til niende ledd skal lyde: |
| utlendingsloven | `lov/2018-04-20-11#1:I:3.0` | §84b | dated 2018-04-20 | yes | § 84 b tredje og nytt fjerde ledd skal lyde: |
| utlendingsloven | `lov/2018-06-22-78#1:I:3.0` | §66 | dated 2018-11-01 | yes | § 66 første ledd bokstav e og f og ny bokstav g skal lyde: |
| utlendingsloven | `lov/2018-06-22-78#1:I:4.0` | §67 | dated 2018-11-01 | yes | § 67 første ledd bokstav c og d og ny bokstav e skal lyde: |
| utlendingsloven | `lov/2018-06-22-78#1:I:5.0` | §68 | dated 2018-11-01 | yes | § 68 første ledd bokstav b og c og ny bokstav d skal lyde: |
| utlendingsloven | `lov/2018-12-20-117#1:I:1.0` | §18 | dated 2019-01-01 | yes | § 18 annet ledd bokstav c og ny bokstav d skal lyde: |
| utlendingsloven | `lov/2018-12-20-117#1:I:5.0` | §92 | dated 2019-01-01 | yes | I § 92 fjerde ledd første og annet punktum skal uttrykket «fengsling» endres til «internering». |
| utlendingsloven | `lov/2018-12-20-117#1:I:7.0` | §105 | dated 2019-01-01 | yes | § 105 første ledd bokstav e og f og ny bokstav g skal lyde: |
| utlendingsloven | `lov/2018-12-20-117#1:I:8.0` | §106 | dated 2019-01-01 | yes | § 106 første ledd bokstav g og h og ny bokstav i skal lyde: |
| utlendingsloven | `lov/2019-06-21-47#1:I:1.0` | §17 | dated 2019-10-01 | yes | § 17 første ledd bokstav k og l og ny bokstav m skal lyde: |
| utlendingsloven | `lov/2020-05-29-57#1:I:2.0` | §67 | dated 2020-06-01 | yes | § 67 første ledd bokstav b til e og ny bokstav f skal lyde: |
| utlendingsloven | `lov/2020-05-29-58#1:I:11.0` | §110 | dated 2020-07-01 | no | § 110 tredje ledd bokstav c og d skal lyde: |
| utlendingsloven | `lov/2020-06-12-65#2:II:3.0` | §100 | unresolved | yes | § 100 annet og nytt tredje ledd skal lyde: |
| utlendingsloven | `lov/2021-04-23-23#1:I:2.0` | §108 | dated 2021-04-30 | yes | § 108 tredje ledd bokstav e og ny bokstav f skal lyde: |
| utlendingsloven | `lov/2021-05-07-32#1:I:4.0` | §62 | dated 2021-09-10 | yes | § 62 første ledd bokstav a til e skal lyde: |
| utlendingsloven | `lov/2022-04-29-26#1:I:7.0` | §23 | unresolved | yes | § 23 første ledd bokstav c tredje punktum skal lyde: |
| utlendingsloven | `lov/2022-04-29-26#3:III:28.0` | §20 | dated 2022-04-29 | yes | § 20 første ledd bokstav a og b oppheves. |
| utlendingsloven | `lov/2024-04-19-19#1:I:1.0` | §66 | dated 2024-09-15 | yes | § 66 første ledd bokstav f til h skal lyde: |
| utlendingsloven | `lov/2024-06-21-47#3:III:5.0` | §100b | unresolved | yes | § 100 b overskriften og første til tredje ledd skal lyde: |
| utlendingsloven | `lov/2025-04-04-7#1:I:26.0` | §105 | dated 2025-06-02 | yes | § 105 første ledd bokstav b første punktum skal lyde: |
| utlendingsloven | `lov/2025-04-04-7#1:I:28.0` | §106 | dated 2025-06-02 | yes | § 106 første ledd bokstav b første punktum skal lyde: |
| utlendingsloven | `lov/2025-04-04-7#1:I:30.0` | §106 | dated 2025-06-02 | yes | § 106 første ledd bokstav d første punktum skal lyde: |
| utlendingsloven | `lov/2025-04-04-7#1:I:40.0` | §107 | dated 2025-06-02 | yes | § 107 fjerde ledd innledningen skal lyde: |
| utlendingsloven | `lov/2025-04-04-7#1:I:42.0` | §107 | dated 2025-06-02 | yes | § 107 femte ledd innledningen skal lyde: |
| utlendingsloven | `lov/2025-06-20-84#1:I:6.0` | §62 | unresolved | yes | § 62 første ledd bokstav d og e skal lyde: |
| utlendingsloven | `lov/2025-06-20-85#2:II:3.0` | §90a | dated 2025-10-12 | yes | § 90 a første ledd bokstav f og ny bokstav g skal lyde: |
| utlendingsloven | `lov/2026-06-12-29#1:I:15.0` | §106 | unresolved | yes | § 106 første ledd bokstav b og c skal lyde: |
| utlendingsloven | `lov/2026-06-12-29#1:I:21.0` | §106b | unresolved | yes | § 106 b tredje ledd fjerde, femte og sjette punktum og fjerde ledd skal lyde: |
| utlendingsloven | `lov/2026-06-12-31#2:II:16.0` | §98g | unresolved | no | § 98 g første ledd bokstav d og bokstav e skal lyde: |
| utlendingsloven | `lov/2026-06-12-31#2:II:22.0` | §106d | unresolved | no | § 106 d første ledd bokstav k og l og ny bokstav m skal lyde: |
| utlendingsloven | `lov/2026-06-19-45#1:I:170.0` | §21a | unresolved | yes | § 21 a første ledd innledningen skal lyde: |

## 4. barnevernsloven on the new pins, main against this branch

The ladder is 2022-12-31 / 2023-01-01 / 2023-06-30 / 2023-07-01 / 2024-01-01 / 2026-11-06.

| state | act-level B → R | what leaves | what remains |
|---|---|---|---|
| 2022-12-31 | 3 → 3 (not yet in force) | — | `lov/2024-06-25-53#11:XI:12.0`, `XI:14.0`, `lov/2026-06-19-35#1:I:30.0` (target unknown, commencement outside the grammar) |
| 2023-01-01 | 4 → 3 | `lov/2022-06-17-45#2:II:22.0` | the same three |
| 2023-06-30 | 4 → 3 | II:22.0 | the same three |
| 2023-07-01 | 4 → 3 | II:22.0 | the same three |
| 2024-01-01 | 6 → 5 | II:22.0 | the same three + `lov/2023-06-16-42#3:III:3.0`, `III:5.0` (renumbering not implied) |
| 2026-11-06 | 15 → 11 | II:22.0, `lov/2025-06-20-39#1:I:140.0` (§ 12-7), `I:193.0` (§ 16-3), `I:200.0` (§ 16-7) | 11, among them `Kapittel 6 overskriften`, `Kapittel 10 skal lyde`, `Overskriften til kapittel 5` (chapter-level, refused by the rule) and two unattributed |

**Section verdicts on main's base: no section becomes proven at any date, 2023-01-01 included.** The three operations from `lov/2024-06-25-53` and `lov/2026-06-19-35` still blanket every state. Behind the blanket, § 18-2 moves from `editorial_omission` to `unresolved` with its own problem: the pre-blanket counts go from `editorial_omission` 1 to 0 and `unresolved` 27 to 28. § 18-2 is the only provision whose replayed state differs (at 2026-11-06 also § 12-7, § 16-3 and § 16-7). Every other pre-blanket verdict is unchanged.

## 5. Stacked: with #1085 and #1088

The stack was a scratch merge, never pushed. It was built with `git merge-tree` of origin/main + `origin/fix/legaltime-payload-paragraph-split` (#1085, `e3af6ff4`) + `origin/feat/legaltime-move-part-address` (#1088, `4e93adb3`). Two trivial conflicts were resolved by hand:
- the `REPLAY_VERSION` line;
- the `from lovspor.legaltime import …` line, which imports both new modules.

Only dangling commit objects were created, no branch. The stack was measured without the rule (S) and with it (S+R).

| state | act-level S → S+R | sections S+R (oracle verdicts) |
|---|---|---|
| 2022-12-31 | 0 → 0 | not yet in force |
| **2023-01-01** | **1 → 0** (II:22.0) | **80 agree with the oracle under `verify()`** (D8: not a certified intermediate state) (42 `exact_raw`, 38 `exact_normalized`); 60 `text_differs`, 28 `unresolved`, 20 `only_in_oracle` |
| 2023-06-30 | 1 → 0 | 81 agree (+ § 12-9) |
| 2023-07-01 | 1 → 0 | 81 agree (+ § 12-9) |
| 2024-01-01 | 3 → 2 | 0: blanketed by `lov/2023-06-16-42#3:III:3.0`, `III:5.0` ("renumbering not implied by the operation before it") |
| 2026-11-06 | 12 → 8 | 0: the two renumberings, three chapter-level unsupported instructions (`lov/2025-06-20-39#1:I:53.0`, `I:106.0`, `lov/2025-12-22-115#4:IV:5.0`), `lov/2025-12-22-115#4:IV:18.0` (renumbering) and two unattributed (`lov/2025-04-25-12#9:…:367.0`, `400.0`) |

#1085 and #1088 remove the three remaining 2023 act-level problems that §4 lists. The rule removes the last one. **The exact remaining blocker after 2023-07-01** is `lov/2023-06-16-42#3:III:3.0`/`III:5.0`, two renumbering statements the engine cannot tie to the operation before them (ADR-0020 D7/D13: section renumbering stays `unresolved`). The rule does not touch them.

**What "proven" means here.** Every "proven" in this note means: **agrees with the oracle at D under `verify()`** (ADR-0020 D8: not a certified intermediate state). The replayed text at D equals the text of the consolidated oracle pinned 2026-12-01, and no act-level problem blankets the state at D. Nothing more follows. The oracle speaks only for current text. A section can agree at D and still have changed in between.

§ 14-18 is the counter-example, text A → B → A:
- `lov/2023-05-11-13#4:IV:0.0` adds "og § 36-6 a" from 2024-01-01;
- `lov/2024-12-13-78#3:III:0.0` removes it again from 2025-01-01.

The 60 `text_differs` at 2023-01-01 are, for the most part, sections amended after that date. They are an expected difference, not a refutation of the 2023 state.

### Report-only strict subset: text at D = text now = oracle

The strict subset leaves `verify()` unchanged. It is computed afterwards from the same engine objects (stacked engine, the barnevernsloven events and the oracle member's own amendment notes). A section that agrees at D is in the subset only when both conditions hold:

- **(a)** no attributed operation of any status that targets the section lies after D. That excludes an operation dated after D, and every `pending` or `unresolved` one whatever its `known_from`. "Targets" means its named section, destination, inserted provision, substitution locations, or the single section this rule gives an unsupported instruction;
- **(b)** the oracle's notes on the section ("Endret ved …", "Endres ved …") cite only laws in force on or before D. Each cited law must also have a trail operation targeting the section that is dated on or before D. A note announcing a future amendment ("Endres ved", "i kraft fra den tid Kongen bestemmer") excludes the section.

For a section in the subset, text@D = text@now = oracle follows. The trail and Lovdata's own notes both show no amendment after D.

Operations of **unknown target** after D cannot be excluded by (a). They are the 2024 renumberings `lov/2023-06-16-42#3:III:3.0`/`III:5.0`, the 2026 chapter-level instructions and the two unattributed operations. For these, (b) is the evidence: Lovdata records no amendment of the section after D.

| D | agrees under `verify()` | strict subset | excluded |
|---|---|---|---|
| 2023-01-01 | 80 | **75** | 5 |
| 2023-06-30 | 81 | **76** (+ § 12-9: note "Endret ved lov 16 juni 2023 nr. 41 (i kraft 16 juni 2023 …)", matched by the trail) | 5 (the same) |
| 2023-07-01 | 81 | **76** (as 2023-06-30) | 5 (the same) |

Strict subset at 2023-01-01 (75): § 1-1, § 1-3, § 1-4, § 1-5, § 1-6, § 1-7, § 1-8, § 1-9, § 2-1, § 2-3, § 2-4, § 3-7, § 3-8, § 4-1, § 4-3, § 5-2, § 5-5, § 5-7, § 5-8, § 5-9, § 5-10, § 7-1, § 7-2, § 7-3, § 7-4, § 7-5, § 7-6, § 8-2, § 8-5, § 8-6, § 9-1, § 9-3, § 9-4, § 9-5, § 9-7, § 9-11, § 11-2, § 11-4, § 11-6, § 11-8, § 12-2, § 12-4, § 12-5, § 12-6, § 12-8, § 12-10, § 13-3, § 14-1, § 14-2, § 14-4, § 14-5, § 14-6, § 14-7, § 14-8, § 14-9, § 14-10, § 14-11, § 14-12, § 14-13, § 14-14, § 14-15, § 14-19, § 14-21, § 14-24, § 14-25, § 15-4, § 15-9, § 15-10, § 15-11, § 16-1, § 16-2, § 16-5, § 17-1, § 17-6, § 18-1.
- 74 of the 75 carry no oracle note.
- § 15-11's note ("Endret ved lov 17 juni 2022 nr. 45.") is matched by `lov/2022-06-17-45#2:II:19.0`, dated 2022-06-17.

Excluded, with the reason (identical at all three dates):

| section | reason |
|---|---|
| § 14-18 | `lov/2023-05-11-13#4:IV:0.0` dated 2024-01-01 and `lov/2024-12-13-78#3:III:0.0` dated 2025-01-01 (A → B → A); the oracle note cites both laws, in force 2024-01-01 and 2025-01-01 |
| § 3-4 | `lov/2025-06-20-40#17:…:114.0` `pending`; oracle note "Endres ved lov 20 juni 2025 nr. 40 (i kraft fra den tid Kongen bestemmer)" |
| § 17-2 | `lov/2025-06-20-39#1:I:203.0` dated 2027-01-01; oracle note "Endres ved lov 20 juni 2025 nr. 39 (i kraft 1 jan 2027 …)" |
| § 17-4 | `lov/2025-06-20-39#1:I:207.0` dated 2027-01-01; same note |
| § 17-5 | `lov/2025-06-20-39#1:I:209.0` dated 2027-01-01; same note |

### Proof chains of the 80 sections that agree with the oracle at 2023-01-01 under `verify()` (S+R)

The parts below are common to all 80 sections.
- **Baseline:** the enacting member `lti/2021/nl-20210618-097.xml` (`lov/2021-06-18-97`), sha256 `179333dbc828dcd9aee09aa5633d470c9beb08e911dbbb84f98309dec3f138e1`.
- **Act commencement:** dated 2023-01-01, known from 2022-10-14. The proof is `forskrift/2022-10-14-1739` (`lti/2022/sf-20221014-1739.xml`, sha256 `61c047b8…`, quote sha256 `2ddf8757…`).
- **Units dated apart:** only § 2-6 (pending) and § 15-7 fjerde ledd (2023-07-01). Neither is among the 80, and all 80 are `in_force` at 2023-01-01.
- **Act-level problems:** none in that state, and no unattributed operation is in effect there.
- **Oracle:** `nl/nl-20210618-097.xml`, sha256 `325cc7f72138d6302badfbd3e65e0fe75111867e33cdfaba59ee99104546e7eb`.

| sections | amendments applied before 2023-01-01 | oracle verdict |
|---|---|---|
| § 1-1, § 1-3, § 1-4, § 1-5, § 1-6, § 1-7, § 1-8, § 1-9, § 2-3, § 3-7, § 3-8, § 4-1, § 4-3, § 5-2, § 5-5, § 5-7, § 5-8, § 5-9, § 7-1, § 7-4, § 7-5, § 8-2, § 8-5, § 9-1, § 9-3, § 9-4, § 9-7, § 9-11, § 11-2, § 11-4, § 11-8, § 12-4, § 12-5, § 12-8, § 14-12, § 14-13, § 15-9, § 16-1, § 17-1, § 17-2, § 17-4, § 17-5 (42) | none: the enacted text | `exact_raw` |
| § 2-1, § 2-4, § 3-4, § 5-10, § 7-2, § 7-3, § 7-6, § 8-6, § 9-5, § 11-6, § 12-2, § 12-6, § 12-10, § 13-3, § 14-1, § 14-2, § 14-4, § 14-5, § 14-6, § 14-7, § 14-8, § 14-9, § 14-10, § 14-11, § 14-14, § 14-15, § 14-18, § 14-19, § 14-21, § 14-24, § 14-25, § 15-4, § 15-10, § 16-2, § 16-5, § 17-6, § 18-1 (37) | none: the enacted text | `exact_normalized` |
| § 15-11 | `lov/2022-06-17-45#2:II:19.0` (member `lti/2022/nl-20220617-045.xml`, sha256 `787431d1…`), dated 2022-06-17 by the law's own commencement (proof `lov/2022-06-17-45`, same member, quote sha256 `0e2c5e3c…`) | `exact_normalized` |

§ 18-2 itself is `unresolved` in every 2023 state, carrying `lov/2022-06-17-45#2:II:22.0: unsupported instruction: …`, which is exactly the rule's effect. Without the rule, S has 0 proven at every date. Behind the blanket, S's pre-blanket counts at 2023-01-01 are the same 80 plus § 18-2 as `editorial_omission`.

## 6. What this does not do

- No general reach set R(op) (lovspor-notebook #173 stays gated). No operation of any other kind changes target.
- No attribution, timing or commencement changes: the event lists of all twelve reports are identical between B and R. Only the state buckets and verdicts move.
- No chapter, part or renumbering instruction is narrowed.
- The sections that agree with the oracle in § 5 (and the strict subset) need #1085 and #1088 merged as well. On main's base alone, barnevernsloven stays at 0 proven.
