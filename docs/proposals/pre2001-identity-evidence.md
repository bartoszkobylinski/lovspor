# Proposal: identity-only evidence for acts promulgated before 2001 (#1134)

**Status:** proposal. The record for LOV-1981-05-22-25 is committed **unreviewed**, so the engine binds nothing from it and replay output is unchanged.
**Tracking:** [#1134](https://github.com/bartoszkobylinski/lovspor/issues/1134), on top of the pinned-Lovtidend short titles of PR #1137 (`titles.py`).
**Date:** 2026-12-04

## 1. Owner ruling

The owner ruled on #1134, in essence:

> Original Norsk Lovtidend promulgation scans may be used as identity-only evidence for pre-2001 acts. For straffeprosessloven: ID LOV-1981-05-22-25. Source: Norsk Lovtidend Avd. I, 1981, No. 15, page 356. NB URN: NBN:no-nb_digitidsskrift_2025092580001_016. The evidence must pin the exact source bytes, page, digest, transcription, source location and reviewer. Verify the item's rights metadata and access conditions. This approval covers historical act identity and the title declared at promulgation ONLY. It does NOT authorize: pre-2001 legal-time baselines, historical provision text, commencement or amendment dates, source-policy changes for other content classes, Lovverk ingestion or public serving, treating the original title as automatically valid in 2020. Before using this identity for FOR-2020-12-04-2592, investigate title changes between 1981 and the decision date using primary evidence; if continuity cannot be established, leave the title unbound. Keep identity provenance separate from legal-time evidence. Prepare a narrow documented implementation proposal and tests; do not silently integrate new source policy into #1137.

The owner also ruled that a Stortinget Besl. O. counts as primary evidence for continuity. Seven amenders of straffeprosessloven were read only that way, because NB holds no Lovtidend copy of them.

## 2. Scope

An identity record says one thing: this act, with this id, was promulgated under this title, which declares this short title. It is used for one purpose only. It binds the short title of an amended pre-2001 act in the strict D6 title check (`scopes.bind_names`, research note `legal-time-replay-861-commencement-lists-2026-11-30.md` rule 4).

The problem it solves: since #1134, an act-named commencement list reads only when every act the amending law changes has a certain title, taken from its own pinned Lovtidend enacting member. Acts enacted before 2001 have no such member, because the Lovdata Lovtidend dataset starts in 2001. So FOR-2020-12-04-2592, which names straffeprosessloven (1981), stays unread in every replay.

## 3. The record

**File.** One JSON file per act, `src/lovspor/legaltime/identity_evidence/LOV-<yyyy>-<mm>-<dd>-<n>.json`. It is validated by `lovspor.legaltime.historical_identity.IdentityRecord`, a pydantic model that forbids extra fields. A record that does not validate is refused (`IdentityEvidenceError`). Nothing in it is optional except where marked.

| field | meaning |
|---|---|
| `schema` | `lovspor-pre2001-identity-1` |
| `lov_id`, `act`, `promulgated` | `LOV-1981-05-22-25`, `lov/1981-05-22-25`, `1981-05-22`. All three must agree, and the year must be before 2001. |
| `scope` | always `identity-only` |
| `via` | always `manual-unverified`: the record is hand-assembled, not written by a pipeline. This says how the record was made and never changes with review. |
| `owner_ruling` | the ruling the record relies on |
| `title.verbatim` | the title line as printed, with the original capitalisation |
| `title.short_title_printed`, `title.short_title` | the parenthesised name as printed (`Straffeprosessloven`) and normalised (`straffeprosessloven`) |
| `title.comparison_rule` | `scopes.short_title: the parenthesised name, lower-cased`. The model checks that `short_title(verbatim)` equals `short_title` and that the printed name lower-cases to it. |
| `title.capitalisation_note` | why the capital S is editorial |
| `source` | publication (its year must be the promulgation year, and its issue date no earlier than promulgation), year, issue, issue date, printed page, NB item id, URN, page id, IIIF manifest, and the page image pinned as URL, UTC retrieval time, bytes and sha256 (plus later identical rechecks). Also the masthead page (issue number and date) with its sha256, and NB's ALTO OCR of the page, pinned. |
| `transcription` | the verbatim text of the title block, the method, and who checked it |
| `rights` | NB's item record pinned (URL, retrieval time, bytes, sha256) and its `accessInfo` field for field. The model requires `isPublicDomain: true`, `accessAllowedFrom: EVERYWHERE`, `license: publicdomain` and `viewability: ALL`. Also the manifest licence and attribution text, the statutory-text basis (åndsverkloven § 14), and what is not known: NB API terms and database right are `(unknown)`. |
| `corroboration` | optional: e.g. the Besl. O. that enacted the act, pinned |
| `continuity` | `from` (must equal `promulgated`), `through`, method, a completeness statement, and every amender in that span: LOV id, `source_kind` (`lovtidend-page` or `besl-o`), locator, `urn` (a single NB URN, or null when the NB reference is a page range or an item id; the raw reference then sits in the locator), `verdict` (`no-retitle` or `retitles`), finding, optional note. The model refuses an amender dated outside the span. |
| `review` | `status` `unreviewed` or `reviewed`, `reviewer`, `reviewed_at`, note. `reviewed` requires a named human reviewer and a date; `unreviewed` requires both to be null. The model refuses a reviewer name that is a placeholder (`(unknown)`, `null`, `none`, `n/a` …), one with no letter once whitespace and invisible format characters are removed, and one with a word naming an agent, AI, a model, Claude or an automated check. `reviewed_at` must not be earlier than the record's latest retrieval time. No wall clock is read. |
| `not_authorised` | the uses the ruling excludes, restated in the record (must not be empty) |

**Not committed.** The page image, the masthead image, the ALTO XML and the Besl. O. PDF stay out of git. Only their digests are recorded. NB renders the JPEG on request, so a later fetch may hash differently. The stable reference is the URN plus the page id. The five fetches recorded so far, 2026-12-03 and 2026-12-04, gave identical bytes.

## 4. Review: what it is and what it is not

A record is **reviewed** only when a named human reviewer has checked it against the sources and set `review.status: reviewed`, `review.reviewer` and `review.reviewed_at`. The reviewer:

- confirms the transcription against the page;
- confirms the rights snapshot is current enough;
- attests that the amender list in `continuity` is complete. The engine cannot check this.

The checks run by the agent session that assembled the record are **not** a review. That covers the visual reading of the page, the ALTO comparison, the hash rechecks and the continuity search. The committed record is therefore `unreviewed` with `reviewer: null`.

`via` stays `manual-unverified` after review. It records how the record was made. `review` records who vouched for it. The two fields are never merged.

## 5. How the engine may consume a record

The only consumer is `archive.short_titles`. For each amended act, after `titles.title_of` has run, it calls `historical_identity.with_identity`. A record can change an act's title only when **every** condition below holds. Otherwise the `ShortTitle` that `title_of` produced is returned unchanged, so it stays the same object, with the same refusal and the same report bytes. The one exception is a record that is present but refused (item 2): its refusal is added to the title's.

1. `title_of` refused the act with `no pinned Lovtidend enacting member`, and only that. Every other refusal stands, including several claimants, an unreadable member, a misplaced member or a pinned retitling.
2. A record exists for the act and validates (§3). A record that cannot be read or does not validate binds nothing. The title then keeps `title_of`'s refusal with `; identity record <file> refused` appended, and the replay goes on.
3. `review.status` is `reviewed`, with a named reviewer.
4. No amender in the record has the verdict `retitles`.
5. Continuity has no gap. The record runs from promulgation to at least the day before 1 January of the first year of the pinned Lovtidend archive. That archive must start no later than 2001, because its first law member is dated 2001.
6. No pinned amender changes the act's title. This is the existing `titles.retitled_acts` check, unchanged: from 2001 to the pins' horizon the engine verifies the range itself.
7. The coverage reaches the pinned archive's horizon, the newest publication time in the pinned Lovtidend archive. The title map is static. It is checked once, at the horizon, and never against a decision's own date. Every decision the replay reads comes from the pinned archive, so none is dated after the horizon. The pure function `refusal(record, decision, span)` accepts any date, but the wiring passes only the horizon.

When all of these hold, the title is `ShortTitle(act, name=<short_title>, identity=IdentityProvenance(record, record_sha256, reviewer))`. The member and archive fields stay null. The identity provenance is a separate field, so it never poses as pinned Lovtidend evidence. The report's `short_titles` entry carries `identity` only when a record bound. An unbound title's report record is unchanged.

**Assumption, stated rather than proven:** the pinned Lovtidend archive is complete from 1 January of its first year. `titles.py` already assumes the archive is complete for its retitle check.

## 6. What a record must never feed

- a baseline, a version, or any replayed state of the act itself. The act's own replay still has no enacting member and stays `unresolved_baseline`;
- provision text of any date;
- a commencement, in-force, amendment or event date;
- `Evidence.baseline`, `Evidence.amenders` or `Evidence.decisions`;
- lovverk, the static site, MCP, or any published or served surface;
- the source policy of any other content class.

## 7. Out of scope (explicit)

- Pre-2001 legal-time baselines, versions or provision text.
- Commencement or amendment dates for pre-2001 acts.
- Any source-policy change for other content classes. Lovdata HTML, Lovdata Pro and consolidations stay excluded. NB scans are not a general text source.
- Lovverk ingestion and public serving.
- Treating the promulgated title as valid at a later date without a continuity record and the pinned retitle check.
- Records for any act other than LOV-1981-05-22-25.
- Flipping the committed record to `reviewed`. That is the owner's act (§9).

## 8. LOV-1981-05-22-25 (straffeprosessloven)

- **Source:** Norsk Lovtidend Avd. I 1981, Nr. 15, issued 15 June 1981 (masthead on scan `_0001`, printed page 343), printed page 356 (scan `_0014`). NB item `9a7d2ace4c9bddabfc09b1c98cb9642d`, URN `URN:NBN:no-nb_digitidsskrift_2025092580001_016`.
- **Page image:** 610,352 bytes, sha256 `dbc8f58ae5639209d5a89d6b081a2a771b30799c69d0149d4d2f674e7c179f7d`. The held copies were re-hashed on 2026-12-04 and match.
- **Transcription:** "22. mai Nr. 25 Lov om rettergangsmåten i straffesaker (Straffeprosessloven). Ot. prp. nr. 35 (1978—79). Innst. O. nr. 37 og Besl. O. nr. 48 (1980—81). Odels- og Lagtingsvedtak hhv. 30. april og 11. mai 1981. Fremmet av Justisdep." NB's ALTO OCR of the page reads the title line the same way.
- **Rights, as observed:** NB `accessInfo` on 2026-12-04T10:32:51Z was `isPublicDomain: true`, `accessAllowedFrom: EVERYWHERE`, `license: publicdomain`, `viewability: ALL`, actions `download`, `text`. The item JSON hashed the same as at 05:29:15Z. The manifest licence is `https://www.nb.no/lisens/#public-domain`. NB API terms: (unknown). Database right: (unknown). Stortinget reuse terms for the Besl. O.: (unknown).
- **Capital S:** printed `(Straffeprosessloven)`. The decision writes `straffeprosessloven`. `scopes.short_title` lower-cases the name, so the two compare equal, and the capital is not a change of title.
- **Continuity 1981–2000:** 60 amending laws, all `no-retitle`. 53 were read in the printed Lovtidend via NB. 7 were read via Besl. O.: 1987-06-12-53, 1987-12-18-97, 1988-07-08-70, 1989-06-16-64, 1989-06-16-68, 1992-11-27-113, 1999-12-03-82. Several laws change chapter headings (`overskrift`) inside the act or retitle other acts; none changes this act's title. LOV-1998-06-26-53 amends the act (part III) but is missing from the pinned consolidation's change notes; NB full-text search found it. Completeness of the list is not proven, and the reviewer attests it. The record names the holes in the primary search:
  - NB holds only 3, 3, 1 and 2 Lovtidend items for 1982, 1984, 1987 and 1989, and no copy of 1992 Nr. 23 or of 1999 Nr. 20 onwards;
  - the Besl. O. scan covers only the sessions 1986/87, 1987/88, 1988/89, 1992/93 and 1999/00;
  - a law outside both was checked only against the consolidation's change notes, which is the only check for 1982 and 1984.
- **Continuity 2001–:** checked by the engine from the pins (`titles.retitled_acts`). The research session found 186 pinned amenders in 2001–2020 and no retitling.

## 9. Effect, and the owner gate

With the committed record (unreviewed), the replay is unchanged. Straffeprosessloven stays `no pinned Lovtidend enacting member`, and FOR-2020-12-04-2592 stays unread. Tests cover this, and a pinned replay diff of this branch against its base shows 0 changes (PR description).

The test `test_the_owner_gate_a_reviewed_record_would_read_for_2020_12_04_2592` uses a reviewed copy of the record in a temporary directory. It shows that a review would bind `straffeprosessloven` and the list would read. To activate it, the owner (or a named reviewer):

1. reviews the record and sets `review.status: reviewed`, `review.reviewer`, `review.reviewed_at`;
2. in the same PR, bumps `REPLAY_VERSION`, because the output then changes, and re-runs the pinned replay with every changed operation explained.

## 10. Code and tests

- `src/lovspor/legaltime/historical_identity.py`: the model, loader, gate (`refusal`, `bound_name`, `with_identity`).
- `src/lovspor/legaltime/identity_evidence/LOV-1981-05-22-25.json`: the record.
- `src/lovspor/legaltime/titles.py`: `IdentityProvenance` and `ShortTitle.identity`.
- `src/lovspor/legaltime/archive.py`: `pinned_span` and the call in `short_titles`.
- `src/lovspor/legaltime/run.py`: `_title_record`, which writes `identity` into the report only when set.
- `tests/unit/test_legaltime_1134_pre2001_identity.py`.
