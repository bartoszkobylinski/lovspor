# #861 item 3: a multi-act commencement list that names the act, research, 2026-11-30

This note covers one grammar addition. A partial commencement decision can date several acts' amendments in one sentence, one item per part of the amending law, each item naming the act it amends by short title:

> Loven del I, endringene i straffeprosessloven § 84, …, del II, endringene i voldsoffererstatningsloven § 1, del III, endringene i straffeloven § 27, § 67, § 332 og § 337, og del IV, endringene i politiregisterloven § 12, trer i kraft straks.

Up to `legaltime-replay-9` the scope grammar did not know this shape, so the whole decision was `partial decision outside the grammar` and every operation of the law it commences was `unresolved`. The grammar now reads each item as one scope: a part of the amending law, narrowed to the listed sections, naming one act.

Nothing is served, published or written into `lovverk`. No ADR changed, no attribution changed, no D7 blanket rule changed, and no corpus-wide replay was run. **Section verdicts were not regenerated**: the pinned oracle and the 2026 archive are not available locally (§5).

## 0. Inputs

| item | value |
|---|---|
| baseline | origin/main `48a2337c4f1f2866bb161690a043edf396a06aee` |
| `lovtidend-avd1-2001-2025.tar.bz2` | sha256 `d55f8a382bba3c0827da3df6041ed6e47fca855fbf685155abcf5d794fed0cb0` (the only archive used) |
| `lovtidend-avd1-2026.tar.bz2` | pinned `600c5e41…`, **not available locally, not used** |
| oracle `gjeldende-lover.tar.bz2` | pinned `380632d4…`, **not available locally, not used** |
| decision | `lti/2020/sf-20201204-2592.xml`, `forskrift/2020-12-04-2592`, sha256 `b80b94cf6d310a288a22e703b88a2bd65bad8df1352eab0159c73435238bf383` |
| amending law | `lti/2020/nl-20201204-135.xml`, `lov/2020-12-04-135`, sha256 `4514eddc76c5b6568f77f583d4368eb3c1b36824246757b85fb5afb336db0ae2` |
| `REPLAY_VERSION` | `legaltime-replay-9` → **`legaltime-replay-10`** (PR #955 also bumps to 10; resolved at merge) |
| governing record | ADR-0020 D5 (instruments, provenance naming both the affected act and the instrument), D6 (each dated scope dates exactly the units it names, remainder, no default inheritance), D9 |

Method: the engine's own `collect` → `events_for` / `unattributed_for` for each of the eight phase-2/4B acts, on the one archive above, once with `src/` at the baseline and once with the change. The result is each operation's timing (status, effective date, reason, proof members and quote digests), compared operation by operation. The scripts are throwaway and are not committed. Because the 2026 archive is missing, operations announced in 2026 are absent from both runs, so the totals here are not comparable with the committed coverage JSONs.

## 1. Straffeloven's unresolved timings at replay-9, by blocking shape

`lov/2005-05-20-28` at replay-9 on the 2001–2025 archive has 606 events: dated 497, pending 6, **unresolved 103**. Grouped by reason and by the sentence that blocks them (decision member, first 8 hex digits of its sha256):

| class | shape (verbatim where short) | law / member | ops |
|---|---|---|---|
| A | **multi-act list, part + act named by short title + sections, then a remainder** ("Loven del I, endringene i straffeprosessloven § 84, … del III, endringene i straffeloven § 27, …, trer i kraft straks." / "Loven for øvrig trer i kraft 1. januar 2021.") | lov/2020-12-04-135, `sf-20201204-2592` `b80b94cf` | **29** |
| B | one sentence listing sections of several acts by name, with ledd and punktum, "straffeloven" (1902) beside "straffeloven 2005", no remainder ("Lovendringene i straffeloven § 18, … straffeloven 2005 § 40 første ledd annet punktum, … samt del XII trer i kraft straks.") | lov/2012-01-20-6, `sf-20120120-0041` `c585eaa0` | 12 |
| C | list items run together without separators, plus a remainder with exceptions ("Følgende trer i kraft straks: endringene i straffeloven § 361 første ledd bokstav a under del II endringene i straffeprosessloven …") | lov/2023-12-20-110, `sf-20240524-0811` `e76f2ec8` | 15 |
| D | whole law less one part of the amending law ("Loven trer i kraft 1. desember 2024, med unntak av endringene under del V.") | lov/2024-11-29-73, `sf-20241129-2890` `d6897a8b` | 9 |
| E | whole law less another act's named unit ("…, med unntak av endringen i barneloven § 56 andre ledd andre punktum."; "…, med unntak av endringane i partilova § 3, § 4 og § 9 i vallova § 22-2 nr. 3.") | lov/2018-04-20-6 `1bc05fe5` (2); lov/2023-06-16-62 `0994e1bf` (1) | 3 |
| F | part range and a relative date ("Lovvedtaket del II-VI og VIII …"; "Lovvedtaket del VII for øvrig trer i kraft samtidig som … straffeloven første del.") | lov/2005-12-21-131, `sf-20051221-1580` `ca57fadd` | 5 |
| G | an exception list split across list items ("… trer i kraft 1. november 2007, med unntak av" + items) | lov/2007-06-29-84 `b7262a58` (2); lov/2011-06-24-30 `1d00d32f` (3); lov/2025-04-25-12 `041c1c81` (3) | 8 |
| H | "For øvrig trer loven i kraft straks." as the only sentence the block keeps | lov/2014-05-09-16, `sf-20140509-0625` `a46a7709` | 3 |
| | *subtotal `partial decision outside the grammar`* | | *84* |
| I | own commencement clause prose, `commencement sentence outside the grammar`: transitional (lov/2019-06-21-48, 9), sunset "har virkning frem til" (lov/2015-05-29-36, 2), a per-part delegation "Endring under II gjelder fra den tid Kongen bestemmer." (lov/2021-03-05-6, 1), and three other prose sentences (lov/2007-06-29-83, lov/2012-06-22-35, lov/2021-06-18-97, 1 each) | | 15 |
| J | `decision body has no commencement sentence for this law` | lov/2021-06-11-59, `sf-20210611-1872` | 2 |
| K | nested host's commencement not proven | lov/2013-04-05-12, `sf-20130405-0338` | 1 |
| L | `dateInForce outside the grammar` ("Ikrafttredelse fastsettes ved lov") | lov/2022-05-12-28 | 1 |
| | **total** | | **103** |

**Reconciling "83 of 105".** That figure comes from the phase-3 closeout (`legal-time-replay-phase3-closeout-2026-11-10.md:106`), measured at `97f5f7fe` (replay-3) with both archives. "105 unresolved timing" there is the straffeloven ladder count at 2008-03-06 (`:30`). The universe measured here differs in three ways: replay-9 instead of replay-3 (Phase 4A removed 41 militær-straffelov and straffeprosessloven operations, Phase 4B and #872/#893/#907/#918 changed attribution and nesting), the 2001–2025 archive only, and all operations rather than one ladder date. The 83 is close to the whole `partial decision outside the grammar` reason here (84), not to the multi-act shape alone: the shape the closeout quotes, FOR-2020-12-04-2592, accounts for **29**. That the closeout counted every partial-decision refusal under the multi-act heading is likely, but it was **not verified** (replay-3 was not re-run).

## 2. What was implemented, and why it needs no new ruling

Class A is the only class whose every element the accepted record already covers:

- ADR-0020 D6: a partial instrument may state scopes "by part, by section list … or as a remainder", and "each dated scope dates exactly the units it names". An item is a part narrowed to a section list; "Loven for øvrig" is the remainder the grammar already reads.
- ADR-0020 D5: the provenance names both the affected act and the instrument. Here the sentence itself names the affected act.

The other classes each need something the record does not give. B needs ledd- and punktum-level scopes across acts and a choice between two acts both called "straffeloven". C needs a separator the text does not have. D needs a part-of-the-amending-law exclusion unit (adjacent to lovspor-notebook #172). E needs exclusions naming other acts' units, and its second member is garbled. F needs a relative date. G and H are list-markup problems. I to L are not decision grammar.

The binding rule is strict. An item dates an operation only when **all** of these hold:

1. The sentence is exactly `Loven|Lova|Endringsloven|Endringslova` + one or more `del R, endringene i <name> § …` items separated by `, ` or `, og ` + `, trer i kraft ` + **exactly one** date (`1. januar 2021`, optionally after `fra`/`frå`) or `straks` + an optional final full stop.
   - When the items do not parse, the sentence goes to the other readers (and, if none of them knows it, ends as `outside the grammar`).
   - When the items parse but anything else is there, the whole sentence, and so the whole decision, is refused. That covers any reservation word (`med unntak`, `unntatt`, `likevel`, `bortsett`, …), a second date (`… 1. mars 2021 og 1. juli 2021`), and any tail after the date.
   - This tightening came from the independent review of `07de73fd`. That commit read the date with an unanchored tail, so a trailing exception or a second date was silently ignored. On the pinned archive the fix changed no operation, because neither matched sentence has a tail (§4).
2. The item names bare sections (no ledd, punktum or bokstav).
3. Every operation the amending law holds in part R is attributed to one and the same act.
4. That act's own title declares the item's name as its short title (`Lov om straff (straffeloven).` → `straffeloven`). The short title is read from that act's own enacting member in the pinned Lovtidend archive, for every act the amending law changes, the same way whichever act is replayed (owner decision 2026-12-03, #1134). It is never read from gjeldende-lover or any consolidation, from Lovdata notes, or from the amending law's "Endringer i følgende lover" list. An act stays untitled when its title is uncertain: it has no pinned enacting member (every act before 2001), several members claim it, a member that may be it is unreadable, its title declares no short title, its enacting member is not at the act's own Lovtidend path, or any pinned amender has a sentence that may touch a title or a law's name (any `tit+e?l` word: "Lovens tittel", "Tittelen til lova", "Lovtittelen", section titles too; any `overskrift`: "Lovens overskrift", "Overskrifta til lova"; "Lovens navn skal endres til"). Such a sentence untitles the acts its part amends, and every act the law changes when the part names no act or one attributed to none (review of PR #1137: lov/2003-02-21-12 was renamed by lov/2008-06-20-44 "Lovens navn skal endres til"). Section-title noise costs coverage only. A retitling is never dated against the decision, so any one leaves the act untitled.
5. The operation has a section address (an `unsupported` operation without one is not placed).

Otherwise the item is unbound, and every operation of its part is `a unit the decision names cannot be placed against the operation` (fail closed, D6: no default inheritance). An item for another part is disjoint, as any part scope is. No date is inferred from adjacency, numbering or Lovdata notes.

Review round 2 (2026-12-03) made three of these refusals decision-wide, because an item that misses its part would otherwise leave the operations it meant to the remainder:

- An item naming a part with no operation of the law refuses the decision, whatever act it names. An unknown scope is unknown for every act.
- An item naming the replayed act must bind (rules 3 and 4), and every section it lists must be a section an operation of its part amends. Otherwise the decision is refused for the law: `a list item names a part, an act or a section that no operation of its part holds`. An item naming another act is not checked against sections, because the replay cannot tell that act's units. Its part stays unplaced (rule 5 and above).
- The remainder never dates an operation attributed to no act: `operation not attributed to an act: the remainder cannot reach it`. This holds for every remainder wording, including `De andre bestemmelsene …`, which main already read.

**Owner ruling 2026-12-03 (strict D6), superseding the second bullet above and the dates in §3.** "An unreadable item makes the entire multi-act commencement decision unresolved, regardless of which act is being replayed. No per-act interpretation of decision completeness." Every item's listed sections are now checked against the readable operations of its part, whatever act the item names. An `unsupported` operation, or one without a section, matches nothing. An item whose part amends an act with a known title other than the item's name also refuses the decision.

On the pinned archive this refuses FOR-2020-12-04-2592 for every act. Part IV of `nl-20201204-135` has one instruction, "I lov 28. mai 2010 nr. 16 om behandling av opplysninger i politiet og påtalemyndigheten skal § 12 annet ledd nr. 2 første punktum lyde:". It names politiregisterloven § 12 in its own sentence, but a punktum inside a numbered list item is outside the instruction grammar, and the replay has no operation that replaces it. So the operation is `unsupported` without a section, and the item "del IV, endringene i politiregisterloven § 12" matches nothing. The 4 + 22 straffeloven dates in §3 are therefore **not** produced: all 29 part III operations are unresolved, `a list item names a part, an act or a section that no operation of its part holds`. They become readable only when the instruction grammar and the replay can carry that unit.

Review round 4 (2026-12-03) closed the last per-act difference. The replay knows one short title, its own act's (`run.decisions_for` reads it from the replayed act's enacting member). So it cannot tell an item naming another act from a misnamed item. An act-named list therefore reads only when **every act the law amends** has a known title and every item binds and is held. Otherwise the decision is unread for every act alike. Until #1134 no new title source was added, so in practice a multi-act list was unread in every replay. Since #1134 (owner decision 2026-12-03) the title of every amended act comes from its own pinned Lovtidend enacting member (rule 4), so a multi-act list reads when all its acts were enacted from 2001 on, none was retitled in the pins, and every item binds and is held. FOR-2020-12-04-2592 stays unread: straffeprosessloven (1981) has no pinned enacting member, and the owner keeps it blocked.

Review round 5 (2026-12-03) applies D6's "unknown scopes remain unresolved" to every scope beside a remainder, act-named or not. When a remainder (either wording) is present, every scope that names a part, or a section in a part, must name a part an operation sits in, and a section a readable operation of that part amends. Otherwise the decision is unread for the law, and the remainder dates nothing. Examples are `Loven del VI …` and `Romertall I og VI …` for a law without part VI, or `del II … § 99` where no operation holds § 99. This predates #1086, but the remainder is what made it date operations.

Round 6 (owner decision 2026-12-03, #1130 point 1) adds chapters to that rule. Beside a remainder, any scope that names a chapter unit, as a scope or as an exception, makes the decision unread for the law. Chapter placement comes from the replayed act's own `chapter_of`, which says nothing about other acts' operations. Using it would make the reading depend on the act being replayed. Points 2 and 3 of #1130 remain open.

**Owner ruling R1 (2026-12-05, #1134), revising the "no stadnamn exception" ruling for exactly four sentences.** "These are changes to provision/chapter headings, not an act's legal title, provided exact primary-source verification confirms this. Implement only exact source-backed classifications, each with source digest and red-first regression. No generic weakening of retitling rules." Rule A (owner decision 2026-12-04) had failed these four closed, so each one untitled every act its law changes, straffeloven included. Verified against the 2026-12-01 pins (archive `lovtidend-avd1-2001-2025.tar.bz2`, sha256 `1cacb4bf…6aa6d1`):

| Member (sha256) | Part, node | Sentence (verbatim) | Why it is a heading |
|---|---|---|---|
| `lti/2007/nl-20070126-003.xml` (`b4b4df1486417a69f90a830cb7579f0e9368e24ea16cbfb0b8e2f83970c4a850`) | part 0 (unlabelled), #1870 | "146. I lov 10. juni 2005 nr. 53 om endringar i lov 18. mai 1990 nr. 11 om stadnamn m.m. skal § 7 overskriften og første ledd første punktum lyde:" | "§ 7 overskriften" is § 7's heading. Its new text, the next node, is "Gjenopning", followed by § 7 first ledd ("Ei sak kan bli gjenopna …"). |
| `lti/2008/nl-20080307-004.xml` (`cd9379f9431a9a9fb5ec65a42be23f369133b9fc2c24603ec279a438923e1e99`) | part I, #1 | "I den alminnelige delen fjernes alle punktum i paragrafoverskriftene, og teksten i overskriften settes i kursiv." | Under "Lov 20. mai 2005 nr. 28 om straff endres slik:", it removes full stops from the section headings of the general part and sets their text in italics. No word of any title is replaced. |
| `lti/2013/nl-20130621-100.xml` (`ee3a17294f04be75a27dad7580f94ac3ebe15f327f05795eeaf8964f16fbcfc7`) | part 9 "Kapittel 9. Ymse reglar", #84 | "Overskrifta Gjerdeskjøn skal lyde:" | Item 3 amends "lov 5. mai 1961 om grannegjerde". "Gjerdeskjøn" is not that act's title. The new text "Avgjerd om gjerdehald" is followed by "§ 14 skal lyde:". |
| same member and sha256 | part 9, #133 | "Overskrifta Skjøn blir endra til:" | Item 7 amends "lov 29. november 1968 um særlege råderettar over framand eigedom". "Skjøn" is not that act's title. The new text "Avgjerd om omskiping, avskiping eller utvising" is followed by "§ 18 skal lyde:". |

Limitation: these four sentences only, each only in its own member with that member's sha256, at its own part and node, with its exact parsed text (`retitle_ruled.py`). A republished member, a moved node, the same words in another member, and every near-identical sentence still fail closed. Examples are lti/2025/nl-20250620-088's "I følgende paragrafer oppheves punktumet i paragrafoverskriften:" and another named heading such as "Overskrifta Skjønn skal lyde:". No template or pattern was added. The other title words of the same members are still read: lti/2007/nl-20070126-003 still untitles lov/1918-08-14-2 and lov/1992-06-26-86 ("Lovens tittel skal lyde:", items 9 and 97). Replay `legaltime-replay-16`. Tests: `tests/unit/test_legaltime_1134_r1_ruled_headings.py` and `tests/integration/test_legaltime_1134_r1_pins.py`.

Measured on the pins (main `d9560a0e` against the R1 branch, same harness): 15 acts gain a title and none loses one. Operation timings, section verdicts and act-level problems are unchanged in every replayed act. straffeloven is now titled, but FOR-2020-12-04-2592 stays unread (0 + 0, 29 part III operations unresolved): straffeprosessloven (1981) still has no pinned enacting member, and an act-named list reads only when every act the law amends is titled.

**Owner ruling R2 (2026-12-05, #1134), conditional GO: a narrow exception to rule 4.** "An authoritative Lovtidend amending-law introduction that expressly identifies the amended act by date, number and parenthesised short title may establish that identity at its publication date." This is the only exception to rule 4's "the title comes from the act's own enacting member, never from what another law cites". It is identity only. It gives no date of legal effectiveness, no historical provision text and no pre-2001 baseline. It applies only to an act the static map leaves untitled for want of a pinned enacting member (`no pinned Lovtidend enacting member`). The static map stays independent of the decision's date (`titles.py`). The exception is a separate date-scoped model, `dated_titles.py`, read for each decision:

- **Evidence.** The latest intro published before the decision's day counts, in the form "I lov <date> nr. <n> om <title> (<short>) gjøres/skal/blir/vert …:". The decision's day is the earlier of its refid's date and its publication day. An intro published on that same day never counts, because the order within the day is unknown. Members before 2010 carry midnight as their time. The intro must sit in a pinned Lovtidend law (`lti/…/nl-…`), never a regulation and never gjeldende-lover. That law's header must list the act as changed, and the reader must attribute that part's operations to the act. Before its short title, the intro may cite no other act. The intro is never the "Endringer i følgende lover" list, a heading or a note.
- **Refusals (fail closed).** The act stays untitled for that decision when:
  - no intro qualifies;
  - any two intros published before the decision's day give different short titles. This covers every pinned intro up to the decision, not only the window. On the pins, ten acts have such intros. The pairs include what look like renames (kredittilsynsloven and finanstilsynsloven, firmaloven and foretaksnavneloven). They also include a nynorsk form, spelling variants and a likely misprint (straffeprosesslova, produktkontrollloven, finansiseringsvirksomhetsloven). This classification is a reading of the names only and has not been verified. The rule treats every pair alike;
  - any pinned law published from the evidence's day through the decision's day retitles the act under rule A (`retitle.retitled_acts`, which includes unattributed retitlings), the evidence's own law included;
  - any pinned member in that window is unreadable, or is undated and so could fall in it.
- **D6.** Every input is the pinned archives, and the reading is a function of the act and the decision alone, so every replayed act reads one decision alike.
- **Evidence for the candidate (2026-12-01 pins).**
  - The candidate member is `lti/2020/nl-20200424-033.xml` in `lovtidend-avd1-2001-2025.tar.bz2` (archive sha256 `1cacb4bf41a154099992d993eb88e01dd7d8a2a36933020fcb4f8ea6c45aa6d1`), member sha256 `d01dc248b83d44dd77b2e7bd5b5624114c52a49be84c1bb3835c0e50af4688b3`. Its dateOfPublication is 2020-04-24 12:00 and its refid is lov/2020-04-24-33.
  - Its part I is "I lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker (straffeprosessloven) gjøres følgende endringer:".
  - Its header lists lov/1981-05-22-25 as changed. The reader attributes all 5 part I operations to lov/1981-05-22-25.
  - The decision is `lti/2020/sf-20201204-2592.xml`, sha256 `b80b94cf6d310a288a22e703b88a2bd65bad8df1352eab0159c73435238bf383`, published 2020-12-04 14:20.
  - The index holds 1,090 members dated 2020-04-24 to 2020-12-04: 107 laws and 983 regulations. No member is unreadable and none is undated.
  - Of the 107 laws, 12 carry the retitle flag. Rule A attributes a retitling of lov/1981-05-22-25 to none of them.
  - Four laws list the act and amend it: 033, 2020-06-12-65, 2020-06-19-84 and 2020-12-04-135. Of the four, only 033's intro gives a short title.
  - **The candidate still fails closed.** Before 2020-12-04 the pins hold 24 qualifying intros for lov/1981-05-22-25. Twenty-three say "(straffeprosessloven)". One, part II of the nynorsk `lti/2004/nl-20040702-061.xml` (sha256 `11a42cf8b5b2e16835a3975ec8b475b914a5258218824248a7025fa48eab2f68`, 2004-07-02), says "(straffeprosesslova)". The conflict refusal therefore applies, and straffeprosessloven gets no identity at FOR-2020-12-04-2592. Whether a nynorsk form of the same short title is one identity is an open owner question. The code does not decide it.
- **What it does not do.** It does not title straffeloven, which a pinned amender's title-touching sentences still untitle (R1 is a separate ruling). On its own, it therefore does not read FOR-2020-12-04-2592. It never uses #1143's 1981 identity record or its continuity claim.

Code: `dated_titles.py` (grammar `intro_name`, `reading`, `titles_at`), `archive.py` (`dated_titles`), `commencement.py` (`resolve_timings` binds each decision with `titles_at`), `run.py` (the report's `dated_titles` and `dated_readings`). Tests: `tests/unit/test_legaltime_1134_dated_identity.py`.

Code: `scopes.py` (`_act_named_list`, `bind_names`, `short_title`, `Scope.act_name`), `commencement.py` (`Decisions.short_titles`, `_Decision.bind`), `titles.py` and `archive.py` (`short_titles`: every amended act's title from its pinned Lovtidend enacting member, with member and archive digests, #1134), `run.py` (`decisions_for` passes them all; the report's `short_titles` records them). Tests: `tests/unit/test_legaltime_861_act_named_lists.py`, with the verbatim sentences of `sf-20201204-2592` and instructions of `nl-20201204-135`.

## 3. Before and after, every changed operation

Straffeloven, `lov/2020-12-04-135` part III (intro "I lov 20. mai 2005 nr. 28 om straff gjøres følgende endringer:"). All 29 were `unresolved`, `partial decision outside the grammar`. Evidence sentences, member `lti/2020/sf-20201204-2592.xml`:

- **S1** (item for part III), quote sha256 `dbf8796280542dee2ea0847f7f8c073efff6eae0664546444ee2a71437e3a291`: the list sentence quoted at the top of this note. "straks" is the resolution's own day, 2020-12-04 (the existing `_when` rule).
- **S2** (remainder), quote sha256 `dc660b0b44b2565b8431998589e081dcf5840895ca04f52548ab1837237f73b9`: "Loven for øvrig trer i kraft 1. januar 2021."

| op | instruction | after | proof |
|---|---|---|---|
| III:1.0 | § 27 første ledd annet punktum skal lyde: | dated 2020-12-04 | S1 |
| III:3.0 | § 67 første ledd tredje punktum skal lyde: | dated 2020-12-04 | S1 |
| III:43.0 | § 332 første ledd tredje punktum skal lyde: | dated 2020-12-04 | S1 |
| III:45.0 | § 337 tredje ledd skal lyde: | dated 2020-12-04 | S1 |
| III:5.0 | § 77 bokstav i skal lyde: | dated 2021-01-01 | S2 |
| III:6.0 | § 87 første ledd skal lyde: | dated 2021-01-01 | S2 |
| III:11.0 | § 96 skal lyde: | dated 2021-01-01 | S2 |
| III:13.0 | § 174 første ledd bokstav c skal lyde: | dated 2021-01-01 | S2 |
| III:14.0 | § 184 skal lyde: | dated 2021-01-01 | S2 |
| III:16.0 | § 185 annet ledd skal lyde: | dated 2021-01-01 | S2 |
| III:18.0 | § 186 første ledd skal lyde: | dated 2021-01-01 | S2 |
| III:24.0 | § 196 første og annet ledd skal lyde: | dated 2021-01-01 | S2 |
| III:27.0 | § 196 nytt fjerde ledd skal lyde: | dated 2021-01-01 | S2 |
| III:29.0 | § 257 første ledd bokstav b skal lyde: | dated 2021-01-01 | S2 |
| III:30.0 | Ny § 260 a skal lyde: | dated 2021-01-01 | S2 |
| III:32.0 | § 262 skal lyde: | dated 2021-01-01 | S2 |
| III:34.0 | § 264 annet punktum skal lyde: | dated 2021-01-01 | S2 |
| III:36.0 | § 272 første ledd bokstav e skal lyde: | dated 2021-01-01 | S2 |
| III:37.0 | § 274 første ledd bokstav e skal lyde: | dated 2021-01-01 | S2 |
| III:38.0 | § 284 tredje ledd oppheves. | dated 2021-01-01 | S2 |
| III:39.0 | § 305 skal lyde: | dated 2021-01-01 | S2 |
| III:41.0 | § 316 skal lyde: | dated 2021-01-01 | S2 |
| III:47.0 | § 352 første ledd bokstav c skal lyde: | dated 2021-01-01 | S2 |
| III:48.0 | § 355 skal lyde: | dated 2021-01-01 | S2 |
| III:50.0 | Ny § 355 a skal lyde: | dated 2021-01-01 | S2 |
| III:52.0 | § 374 skal lyde: | dated 2021-01-01 | S2 |
| III:8.0 | § 91 første ledd tredje punktum og nytt annet ledd skal lyde: | unresolved, `a unit the decision names cannot be placed against the operation` | decision title |
| III:20.0 | § 190 overskriften og første ledd skal lyde: | unresolved, same | decision title |
| III:22.0 | § 191 overskriften og første ledd skal lyde: | unresolved, same | decision title |

The four S1 operations are exactly the four sections the part III item lists. The three still unresolved are `unsupported` instructions with no parsed section, so no scope can place them (binding rule 5). They are never applied in any case.

Straffeloven: unresolved 103 → **77**, dated 497 → **523**, pending 6 → 6. **26 operations newly dated, all straffeloven** (4 by the act-named item, 22 by the remainder that the readable item makes reachable). **Flagged for the owner: 22 of the 26 new dates come from the D6 remainder, not from the act-named item.** They rest on S2, "Loven for øvrig trer i kraft 1. januar 2021.", which names the amending law and not straffeloven. Reading that remainder is the shape ADR-0020 D6 already authorises ("or as a remainder"), and the grammar already reads it in other decisions; it becomes reachable here only because S1 is now readable. Only 4 of the 26 dates come from a sentence that names straffeloven itself (S1). If the owner reads "a date may be attached only when the sentence names the affected act" strictly, the 22 should stay `unresolved`. That would be a further rule, not implemented here.

## 4. Unchanged elsewhere: the eight acts

Operation by operation (status, effective date, reason, proof members and quote digests), events and unattributed operations, 2001–2025 archive:

| act | events | before (dated / pending / unresolved) | after | changed | unattributed (n, changed) |
|---|---|---|---|---|---|
| arbeidsmiljøloven `lov/2005-06-17-62` | 355 | 269 / 0 / 86 | same | 0 | 87, 0 |
| barnevernsloven `lov/2021-06-18-97` | 154 | 122 / 15 / 17 | same | 0 | 2, 0 |
| friskolelova `lov/2003-07-04-84` | 299 | 229 / 0 / 70 | same | 0 | 18, 0 |
| merverdiavgiftsloven `lov/2009-06-19-58` | 323 | 161 / 0 / 162 | same | 0 | 7, 0 |
| naturmangfoldloven `lov/2009-06-19-100` | 49 | 44 / 0 / 5 | same | 0 | 2, 0 |
| **straffeloven** `lov/2005-05-20-28` | 606 | 497 / 6 / 103 | **523 / 6 / 77** | **29** (§3) | 124, 0 |
| tvisteloven `lov/2005-06-17-90` | 154 | 107 / 6 / 41 | same | 0 | 63, 0 |
| utlendingsloven `lov/2008-05-15-35` | 516 | 294 / 8 / 214 | same | 0 | 46, 0 |

No operation was added or dropped, and none changed act, kind or address. Every change is in §3.

Reach of the new reader: over every decision and host decision in the eight acts' evidence, it reads exactly two sentences.

- S1 above.
- "Loven del V, endringene i naturmangfoldloven § 74, trer i kraft 1. januar 2021." in `lti/2020/sf-20201211-2725.xml` (sha256 `966a314d00837958898272f3b6c4ac6bbf8dea9a3ac36b9c838ab621169f5b0d`), commencing `lov/2019-06-21-54`.

  The two naturmangfoldloven operations it reaches (`lov/2019-06-21-54#5:V:1.0`, `#5:V:3.0`) do not change. An earlier decision, `lti/2019/sf-20190621-0786.xml`, already leaves them `unresolved` (`partial decision outside the grammar`), and an unresolved timing is never settled again by a later decision (`_fold`). They stay unresolved with identical proofs.

Neither decision cites any of the eight acts itself, so no act's own commencement (`baseline_commencement`) is reached.

## 5. What is blocked: section verdicts

The pinned oracle (`gjeldende-lover.tar.bz2`, `380632d4…`) and `lovtidend-avd1-2026.tar.bz2` (`600c5e41…`) are not available locally, and no other snapshot was substituted. So:

- the coverage JSONs, the straffeloven ladder and the four pilots were **not regenerated**, and the pinned integration tests skipped;
- whether any section verdict moves is **unknown**. Proven stays bounded by the D7 act-level blanket in any case: straffeloven carries act-level problems at every ladder date (status matrix, `legal-time-coverage-2026-11-14-918.json`), and dating 26 operations does not remove them;
- the 2026 amenders' operations are missing from both runs above, so the totals in §1 and §4 are for 2001–2025 only.

Verdict regeneration should be run on the pinned inputs before this is merged, with the outputs compared as in the #918 note.
