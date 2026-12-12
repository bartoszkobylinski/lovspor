# Forarbeider full corpus: architecture reset (PROPOSED)

**Status:** PROPOSED. Nothing here is Accepted, approved or authorized. It is a proposal for **ADR-0018 Amendment 2**, or a successor ADR if the owner prefers. It authorizes no fetch, signature, release or code change.
**Date:** 2026-11-12
**Tracking:** [#738](https://github.com/bartoszkobylinski/lovspor/issues/738)
**Builds on:** [ADR-0018](https://github.com/bartoszkobylinski/lovspor-notebook/blob/main/docs/adr/ADR-0018-government-forarbeider-corpus.md), [the PR3B contract and its Amendment 1](forarbeider-pr3b-release-contract.md), ADR-0017 and ADR-0019 (the crosswalk boundary), and the shipped slices A1, A2a, A2b, B1a (#875), B1b (#881) and B2 (#884).
**Owner decides; reviewer reviews; nothing here is legal advice.**

Each claim carries a tag: **[O]** observed in code, docs or Pilot-0 evidence; **[A]** assumption or inference; **[L]** needs legal review; **[D]** owner decision.

## 0. Why reset

The goal is a **comprehensive, historical, versioned corpus of Norwegian legislative preparatory works, with complete document texts**, provenance, and links to laws, amendments and parliamentary history. A1–B2 were built as a selective, curated-excerpt release path [O]:

- a chapter-level allowlist;
- whole-chapter withholding on any unsupported structure;
- `partial_curated_excerpt` coverage as the normal outcome;
- per-document confirmation phrases;
- a batch limit of 25.

Pilot-0 on Prop. 31 L (2025–2026) shows what that costs [O, owner-private Pilot-0 report, 2026-11-12]:

- 4 of 9 chapters were withheld, all of them consultation chapters;
- automatic clearance is unreachable today, because A2a requires a `terms_url` that regjeringen.no does not have for text;
- even with a terms page, the CSP nonce in every served page breaks the raw-digest comparison.

This proposal keeps every mandatory constraint: legal compliance, privacy, provenance, reliable withdrawal, and no automatic publication of unresolved material. It changes what the pipeline optimizes for: **completeness, with explicit, measured gaps**.

## 1. Architecture audit: what blocks a full corpus

Each barrier below is either a **legal** constraint (it stays, possibly reshaped) or a **code** constraint (our own choice, which can change).

| # | Barrier (where) | Kind | What it really protects | Proposal |
|---|---|---|---|---|
| B1 | Whole chapter withheld on `unsupported_structure`, e.g. adjacent `blockquote` (`chapter_body.py:_open`) [O] | **code** | rendering fidelity: two quote groups must not merge into one | Span-level blocks with explicit group boundaries; a chapter is complete when every span is represented (§4.3) |
| B2 | Any `quotation` makes a chapter `flagged` and routes it to per-chapter review (`batch_classify`) [O] | **legal + code** | åndsverkloven § 14 second paragraph: a work not made for the document and quoted in it keeps its own protection [O, statute] | Classify the quoted **span**, not the chapter; decide by source policy (§3.4) |
| B3 | Annex, table, image, figure and footnote withhold the whole chapter (`WITHHELD`) [O] | **code**, partly **legal** | tables and footnotes are usually government text [A]; images and annexes can be third-party works [O, § 14 second paragraph] | Tables and footnotes become supported structures; images and annexes become separate attachment records with their own rights state (§4.4) |
| B4 | `hearing_participants` fires on the bare substring `høring` (`chapter_body.py:62`) [O] | **code** | personal data of consultation participants | Pattern-specific detectors at span level, measured precision (§3.5) |
| B5 | `sensitive_data` fires on `biometrisk` [O, Pilot-0: the actuarial "biometrisk risiko"] | **code** | special-category data | Same as B4 |
| B6 | A2a requires a `terms_page` evidence file and a `terms_url` (`PolicyEvidenceKind`, `policy_source.py:100-104`) [O] | **code** (the law requires none) | that the owner read the site's terms | `terms_basis: page | none_identified` (§3.2) |
| B7 | Terms bytes compared raw, "no normalisation" (Amendment 1 point 8) [O] | **code** | detects a changed terms page | Nonce-normalized comparison with the raw digest kept (§3.3); robots.txt stays raw |
| B8 | Standing policy scoped to `prop-l` and `prop-ls` [O] | **code** + **[D]** | rights assessed per source and type | Source-level policy per document family (§3.1) |
| B9 | Per-batch typed phrase; batch of at most 25 documents (`MAX_DOCUMENTS`) [O] | **code** | owner act per release; bounded blast radius | Keep one owner act per release, sized by a release manifest rather than a document count (§5.3) |
| B10 | Manifest coverage is `partial_curated_excerpt` or `every_listed_chapter` [O] | **code** | never claim completeness wrongly | Document-level `completeness` record with explicit gaps (§2.3) |
| B11 | A document can be released once only; no re-release after withdrawal (`release_conflict`) [O] | **code** | no silent overwrite | Versioned documents: a new version is a new record, history kept (§2.2) |
| B12 | Fetch is an explicit list only; `--max` 200 per run [O] | **legal-adjacent** + **[D]** | Amendment 1 point 6, "not harvesting" | Discovery from official catalogues with a recorded inventory and owner-approved scope; requests stay polite and robots-bound (§4.1) |
| B13 | Private, owner-only staging; raw pages never in Git [O] | **legal** + good practice | rights in the raw HTML; privacy | Unchanged; a content-addressed cache with retention (§4.2) |
| B14 | `forarbeider/` lives inside the lovverk repo (Amendment 1 point 5) [O] | **code** + **[D]** | isolation from law readers | Separate repository, or LFS-free sharding, sized in §5.4 |
| B15 | Receipts, journal and reader keyed to whole-document renderings (`batch_records`, `release_reader`) [O] | **code** | integrity | Extend them to versioned documents and attachments; the transaction stays (§5.1) |
| B16 | Withdrawal removes a whole document file (B1b) [O] | **code** | takedown | Span- and document-level withdrawal with a tombstone (§3.6) |
| B17 | Git history is permanent [O] | **fact** | — | Unchanged; that is why gating comes before Git (§3.6) |
| B18 | The crosswalk (forarbeid → act) follows ADR-0017 evidence rules; votes stay in Politik (ADR-0019) [O] | **policy** | parliamentary data boundary | Unchanged; links are produced as crosswalk records, never as text inference (§2.5) |

**Genuine legal constraints** [L]:

- § 14 covers official proposals, reports and statements "given by public authority" [O, statute], but not quoted third-party works, annexes not made for the document, poetry, music or artistic works [O, § 14 second paragraph].
- § 24 database right, with § 14 applied "tilsvarende" [O]; its effect on regjeringen.no as a collection is unresolved [L].
- § 29 quotation right: "i samsvar med god skikk og i den utstrekning formålet betinger" [O]. Whether it covers republishing a whole proposition, quotes included, is unresolved [L].
- personopplysningsloven: a processing basis for any personal data republished [L].
- robots.txt and politeness govern access, never reuse [O, Amendment 1 point 8].

Everything else in the table is our own choice.

## 2. Target architecture

### 2.1 Document-first model

The unit is a **document version**, not a chapter excerpt.

- **Document** (stable identity): `family` (`prop-l`, `prop-ls`, `prop-s`, `ot-prp`, `nou`, `innst`, …), `source` (`regjeringen.no`, `stortinget.no`), the source's immutable numeric id, session, number, title, ministry or committee.
- **Version**: one observed, content-addressed state of the whole document, with the ordered list of its parts and attachments and each part's text digest. A changed source (a correction, an errata, a reissued PDF) is a new version; old versions stay.
- **Part**: a chapter or section, as an ordered list of **spans** (heading, paragraph, list item, quote, table, footnote). Each span carries its own text digest and **rights class** (§3.4) and its own **privacy state** (§3.5).
- **Attachment**: an annex, figure, image or PDF, with a digest, media type, rights state and a reason when absent.
- **Gap**: an explicit record of anything expected but not present: a chapter not fetched, an annex not supported, a span withheld for rights or privacy, an extraction failure. A gap has a code and a scope (document, part or span). It does **not** record the version it belongs to: the version manifest contains the gap, never the reverse (§2.2).

Today's `ForarbeidRecord`, `ChapterResult` and `TextBlock` map onto Document, Part and Span; the migration is in §5 [O].

### 2.2 Versioning and identity

- Identity is `<source>:<family>:<numeric id>` (today: `regjeringen-<id>`) [O]. It never changes across versions.
- **Version identity is content-only and acyclic.** `version_id = SHA-256(canonical version content)`, where the canonical content is, in a fixed order:
  - the document identity;
  - the raw SHA-256 of every source response the version was extracted from (§4.2);
  - the extractor and normalizer versions;
  - the ordered parts, each with its spans' text digests, rights class and privacy state;
  - the attachments by raw digest;
  - the gaps by `(code, scope locator)`.

  Nothing inside the hashed content may name a version id: no `since_version`, no `previous_version` and no release reference.
- **Lineage lives outside the hash.** A separate, append-only *version history* record per document lists the version ids in observed order, each with its retrieval time and the gaps that first appeared in it (a gap's "since" is derived by comparing consecutive versions, never stored inside one). Release, withdrawal and attestation records reference version ids; none is referenced by them.
- Determinism: the same raw responses and the same extractor versions give the same `version_id`. A rerun that changes nothing adds no version.
- Release history is the sequence of released versions per document, plus withdrawals. Git is the recording time, never the legal or publication time [O, today's time axes].

### 2.3 Two completeness axes, document by document

Completeness has **two independent axes**. Both are computed from records and never typed by a person. They are never merged into one flag.

**Source completeness** (ingestion and extraction): did we capture and faithfully extract everything the source publishes?

| Field | Meaning |
|---|---|
| `parts_expected` | from the source's own table of contents (chapter navigation, PDF bookmarks) |
| `parts_extracted` | parts whose every span was extracted |
| `attachments_expected`, `attachments_captured` | annexes and figures captured in the raw cache |
| `extraction_gaps` | gaps with an extraction code (`not_fetched`, `unsupported_structure`, `parse_failed`) |
| `extraction_fidelity` | measured against the source (§2.4) |
| `source_state` | `source_complete` only when parts and attachments are all extracted or captured and `extraction_gaps` is empty; otherwise `source_incomplete` |

**Publication completeness** (release eligibility): of what we extracted, how much may be published?

| Field | Meaning |
|---|---|
| `spans_publishable` | spans whose rights class is cleared by the signed policy and whose privacy state is clear |
| `release_gaps` | gaps with a release code (`rights_unresolved`, `privacy_unresolved`, `third_party_work`, `withdrawn`) |
| `attachments_publishable` | captured attachments whose rights class is cleared |
| `publication_state` | `publication_complete` only when `source_state` is `source_complete` **and** `release_gaps` is empty; otherwise `publication_incomplete` |

**Invariants.**

1. `publication_complete` implies `source_complete`; the converse never holds by default.
2. A document can be `source_complete` and `publication_incomplete`: everything extracted, with third-party consultation quotes unresolved. That is a normal, reportable state, not an error.
3. No reader, index, MCP tool or rendering may present a `publication_incomplete` version as complete. Every rendering states `publication_state` and lists its release gaps; the NOT-enacted-law label always appears [O, today's labels carry over].
4. Release gaps are never filled by shortening the expectation: `parts_expected` and `attachments_expected` come only from the source.

### 2.4 Corpus-level metrics, per axis

Published per release and per family. Each metric is computed from records, never estimated. A metric whose input is missing is reported as `unknown`, never as 0.

| Axis | Metric | Definition |
|---|---|---|
| source | `documents_discovered` | documents in the source's official catalogue for the scope (§4.1) |
| source | `documents_ingested` | at least one version staged |
| source | `documents_source_complete` | the latest version is `source_complete` |
| source | `parts_expected` / `parts_extracted` | summed over documents |
| source | `extraction_fidelity` | share of source text tokens present in spans, plus span-verbatim precision (Pilot-0 measured 100% and 100% on 5 clean chapters [O]) |
| source | `attachments_missing` | expected minus captured |
| source | `source_coverage` | sessions × families covered, with the oldest session reached |
| publication | `documents_released` | at least one version released |
| publication | `documents_publication_complete` | the latest released version is `publication_complete` |
| publication | `spans_rights_unresolved`, `spans_privacy_unresolved` | open release gaps by class |
| publication | `attachments_unpublishable` | captured but not cleared |

### 2.5 Links to laws and parliamentary history

- **Forarbeid → act:** crosswalk records (ADR-0017), from a structured source such as Stortinget's `sak` linkage or Lovtidend's commencement data, each with evidence. Never inferred from text similarity [O, ADR-0017 rules].
- **Votes and debates** stay in Politik (ADR-0019) [O]. The forarbeider corpus carries only the crosswalk keys (session, decision kind, number, `sak_id`).
- **Lovverk** keeps law text. Forarbeider stays a separate, opt-in dataset; no law reader changes [O].

### 2.6 Data flow

```mermaid
flowchart LR
  subgraph Discover["Discover (owner-approved scope)"]
    CAT[Official catalogue pages / APIs] --> INV[Inventory record\nper family + session]
  end
  subgraph Fetch["Fetch (private staging)"]
    INV --> F[Polite fetcher\nrobots, spacing, UA] --> CAS[(Raw cache keyed by\nraw SHA-256, owner-only)]
    CAS --> NIDX[Normalized-digest index\ncomparison only]
    F --> PROOF[Fetch-run record\nraw + normalized digests]
  end
  subgraph Extract["Extract (offline, deterministic)"]
    CAS --> X[Document parser\nparts, spans, attachments] --> VER[Version manifest\n+ completeness + gaps]
  end
  subgraph Classify["Classify (offline)"]
    VER --> R[Rights classes\nper span/attachment]
    VER --> P[Privacy detectors\nper span]
  end
  subgraph Clear["Clear (policy, exceptions)"]
    R --> POL{Source policy\nsigned by owner}
    P --> POL
    POL -- clears --> ELIG[Eligible spans]
    POL -- exception --> REV[Exception review\nper span/attachment]
    REV --> ELIG
    POL -- unresolved --> GAP[Explicit gap]
  end
  subgraph Release["Release (automatic under an owner-signed policy, §9)"]
    ELIG --> PLAN[Release manifest\nversions + gaps]
    GAP --> PLAN
    PLAN --> TXN[B1b transaction\nlock, journal, read-back] --> REPO[(forarbeider repo\nworking tree)]
    REPO --> MERGE[Commit + push to main\n= publication (§9)]
  end
  subgraph Read["Read"]
    MERGE --> ATT[Bot-signed publication\nattestation, §9.3] --> RDR[B2 reader / later MCP, search]
  end
  PROOF --> POL
```

## 3. Rights and privacy (PROPOSED)

### 3.1 Source-level authorization

One owner-signed policy per **source × family** (for example regjeringen.no × {`prop-l`, `prop-ls`, `nou`}), not per document. It binds:

- the rights assessment for that family (§ 14 coverage, the § 24 position for the method and volume, the § 29 position on quotations) [L];
- the personal-data assessment, its processing basis and the residual-risk acceptance [L];
- purpose, takedown contact, retention, deindexing and Git permanence (unchanged from Amendment 1);
- the **span rights classes** this policy clears (§3.4) and the ones it never clears;
- `terms_basis` (§3.2).

**Signature:** today's typed phrase plus the crosswalk's real anchor. The policy is signed with `ssh-keygen -Y sign`, and the signer must appear in a repository-pinned `allowed_signers` file the owner merged, as `src/lovspor/crosswalk/approval-signers` already works [O, crosswalk #840]. That gives authenticated identity where today the record says `identity_authenticated: false`. Under §9 (D11), the owner key signs policies, exceptions, withdrawals and stop/resume records only. Release manifests and publication attestations are signed by a separate **bot key**, never by the owner key [D].

**SSH signing trust boundary (PROPOSED).**

- **What a signature proves:** the signed bytes were signed by a private key whose public key is listed, for this namespace, in `allowed_signers` at the trusted commit. It proves nothing about who held the key, or about whether the owner understood what they signed.
- **Trust root:** the `allowed_signers` file in the engine repository, changed only by an owner-authored, owner-merged PR, pinned by SHA-256 in a test (as `test_crosswalk_shipped_signers.py` pins the crosswalk file [O]). Verification reads the file from the engine's own checked-out tree, never from a path a command argument names.
- **Namespaces:** one per purpose (`lovspor-forarbeider-policy`, `lovspor-forarbeider-release`, `lovspor-forarbeider-publication`), so a signature for one purpose never verifies for another.
- **Validity window:** each entry carries OpenSSH `valid-after` and `valid-before`. Verification uses the time the record states, which must also be no later than the machine clock. A record dated outside the key's window denies.
- **Rotation:** a new key is added by an owner-merged PR *before* it is used, with an overlap; the old key's `valid-before` is then set to the cut-over moment. Records signed by the old key inside its window stay valid.
- **Revocation:** a revoked key is moved to a pinned revocation list (`revoked_keys`, used with `ssh-keygen -Y verify -r`). Every verification consults it.
- **Compromise:**
  - revoke the key, with its `valid-before` set to the last moment it is trusted;
  - list every record signed after that moment as untrusted;
  - re-verify all records and treat any signed after the cut-over as unsigned;
  - withdraw affected releases forward-only (§3.6);
  - publish an incident note.

  Records signed before the cut-over stay valid only if the owner states that the key was safe until then. Otherwise the cut-over is the key's first use.
- **Residual risk:** the engine repository and the owner's GitHub account are the trust root. Whoever can merge to the engine can change `allowed_signers`; the engine's branch protection, with only the owner merging *engine* changes, is therefore part of the boundary. This concerns the engine repository, not forarbeider releases, which §9 automates.

### 3.2 Documented absence of website terms

As of 2026-11-12, regjeringen.no publishes **no text-reuse terms**. The only reuse page is for images and video (id2715005, updated 27.02.2026) [O, owner-private terms dossier, 2026-11-12].

- `terms_basis: none_identified` requires a signed `terms_search_record`: pages searched with URLs and read dates, the method, the finding, and an expiry no later than the policy's `valid_until` and **at most 30 days by default** (Pilot-1). A longer validity, up to 90 days, needs its own separate owner decision recorded in the policy; it is not implied by signing.
- The policy names a **terms locus** (`https://www.regjeringen.no/no/om-nettstedet/id450429/`, approved by the owner on 2026-12-10 after the bare `/no/om-nettstedet/` began answering 301 to it, #1258) that every current proof reads. No redirect is followed: a locus that redirects reads as `unreadable`. A changed locus denies automatic clearance (`terms_locus_changed`) until the owner searches and signs again.
- The absence of terms is **never** treated as a licence: the rights basis remains the statute, and the record says so.

### 3.3 Narrow CSP nonce normalization

Observed: two fetches 28 s apart differed only in `<meta name="csp-nonce" content="…">` and `<script nonce="…">` values [O, Pilot-0].

- **Rule:** the comparison digest is SHA-256 over the served bytes after replacing exactly two kinds of value:
  - the value of every `nonce="…"` attribute;
  - the `content` value of the one `<meta name="csp-nonce">` element.

  Each is replaced with the fixed token `NONCE`, by a byte-level grammar (ASCII attribute syntax, base64 alphabet plus `&#x2B;` and `=`). Nothing else is touched.
- The raw digest and the raw bytes are still recorded and stored, and the cache is keyed by the raw digest (§4.2). The normalized digest is a comparison value only. Readers see both digests.
- **Fail-closed:** a byte that differs anywhere else, or a nonce outside that grammar, means the normalized digests differ, and the evaluation denies.
- **Scope:** it applies to HTML evidence pages (a terms page or the locus) and to the source pages' `source_sha256` equality across runs. It never applies to robots.txt, which is compared raw.

### 3.4 Span-level rights classes

Each span or attachment gets exactly one class, assigned deterministically from structure and markup, never from free-text guessing:

| Class | Examples | Default |
|---|---|---|
| `official_text` | government prose, headings, the ministry's tables and footnotes | cleared by the source policy (§ 14 first paragraph) [L] |
| `statute_text` | quoted law and regulation text, draft law text (lovforslag) | cleared (§ 14 first paragraph: laws and regulations) [L] |
| `public_statement` | statements by public bodies quoted in a consultation (municipalities, directorates) | cleared if the policy says so (§ 14 first paragraph "uttalelser … avgitt av offentlig myndighet") [L] [D] |
| `third_party_quote` | consultation statements by private organisations or persons | **not** cleared by default. Either the policy clears it under § 29 at document scale [L] [D], or it stays an explicit gap |
| `third_party_work` | images, figures and annexes not made for the document | never cleared by the policy; an exception review, or a gap |
| `unknown` | anything not classified | gap; never cleared |

Detecting quote boundaries is reliable (`blockquote` is structural [O]). Detecting the *speaker* (public body vs private) is not reliable from markup alone [A]. Until a reliable signal exists, every quote is `third_party_quote`, and the policy decides the class as a whole.

### 3.5 Privacy

- Detectors run per span and are pattern-specific: e-mail, phone, national id, a named natural person in a consultation list, special-category terms with domain exemptions (for example `biometrisk risiko`). Each carries a measured precision on a labelled synthetic and real sample [A: to be built].
- A span with a privacy hit is `privacy_unresolved` (a gap) until an exception review clears it. It is never automatically published.
- Detector silence is not proof [O, Amendment 1]: the policy's residual-risk acceptance still applies.

### 3.6 Takedown, withdrawal and history

- Withdrawal targets a **version**, a **part**, a **span** or an **attachment**. It writes a forward-only change: the target is removed and a tombstone with a reason code is recorded in the version manifest.
- Readers never serve tombstoned content [O, B2 behaviour carried over]. Git history, forks and caches keep earlier bytes [O]. Gating therefore stays **before** Git: nothing unresolved is ever committed.

## 4. Ingestion at scale

### 4.1 Discovery [D]

- Inventory per family and session, from official catalogue pages or APIs. The inventory record lists each document's URL and id, with its own fetch-run proof.
- Fetching stays robots-bound and spaced, with one identifying User-Agent [O, A1 rules]. Discovery replaces the owner-typed list with an **owner-approved scope** (family × sessions), recorded and signed.
- This changes Amendment 1 point 6 ("not harvesting"). It is a policy decision **[D]**, not a code detail.

### 4.2 Resumable, deduplicated, deterministic

- **Raw cache:** keyed by the **raw SHA-256** of each response body, exactly as served, owner-only, outside Git. Every response is kept; two fetches of the same URL are two entries when their bytes differ (each has its own nonce). The raw bytes and the per-response identity (URL, retrieval time, status, raw digest) are never discarded or rewritten.
- **Normalized index:** a separate, derived index `normalized_sha256 → [raw_sha256, …]`, built by the §3.3 rule and recorded with the rule's version. It is used only to *compare*: is this response the same page as that one, nonce aside? It never names a stored object, never replaces a raw digest in a version, and never serves bytes.
- **Provenance:** every version, proof and comparison names the raw digests it used. A comparison result also records the normalized digests and the rule version that produced them, so it can be recomputed from the raw bytes.
- **Runs** are resumable: a run record lists done, pending and failed URLs; a restart skips done ones.
- **Extraction** is a pure function of (raw bytes, extractor version). Same inputs, same version manifest [O, today's determinism carries over].

### 4.3 Span-level extraction (replaces whole-chapter withholding)

- Adjacent quote groups become separate `quote` spans with an explicit group boundary; the renderer emits a separator so they never merge. This removes B1.
- Tables become `table` spans with a defined Markdown rendering, or an attachment when the shape is unsupported (a gap, not a withheld chapter).
- Footnotes become `footnote` spans linked from their anchor.
- A structure the parser does not support becomes one `unsupported_structure` gap at span scope; the rest of the part is kept.

### 4.4 Attachments

PDF annexes and figures are stored in the raw cache with their digests. They are released only when their rights class is cleared (§3.4); otherwise they appear as gaps with a source link.

## 5. Migration (reuse first)

### 5.1 Components

| Component | Fate |
|---|---|
| A1 fetch (`regjeringen_fetch`), robots, spacing, UA, raw storage, run records | **retain**; extend with the normalized digest (§3.3) and resumable runs |
| Metadata and edition (`page.py`, `edition*`) | **retain**; extend the families |
| Chapter extractor (`chapter_body.py`) | **extend**: spans, quote groups, tables, footnotes; deprecate whole-chapter `WITHHELD` for supported structures |
| Detectors (`_CANDIDATES`) | **replace** with span-level detectors that have measured precision |
| PR3A review ledger, dossier, authorization | **retain** for exceptions only |
| A2a standing policy | **extend**: families, `terms_basis`, SSH signature, span classes |
| A2b batch plan | **extend** to release manifests over versions and gaps; the 25-document cap becomes a size bound |
| B1a checkout guard | **retain**; extend the trusted roots to a per-repository table (FC9b) |
| B1b transaction, lock, journal, recovery | **retain**; extend operations to version files and attachments |
| B1b withdrawal | **extend** to version, part, span and attachment scope |
| B2 reader and publication attestation | **retain**; extend to versions and completeness; attestation signed with SSH (§3.1) |
| Manifest v2 | **retain** read support; add **manifest v3** (versions, completeness, gaps) |
| Renderer | **extend**: span types, gap notices, completeness banner |

### 5.2 Compatibility

- Readers read v2 and v3. A v2 member is lifted to a single-version v3 document with `source_state = source_incomplete` (v2 never recorded the full extraction) and `publication_state = publication_incomplete`, with release gaps for its unreleased chapters. It is never complete [O, the v1 → v2 lifting precedent].
- Existing B1b receipts, confirmations and plans stay valid for v2 releases. New releases write v3 only.
- Existing withdrawals stay. A v2 tombstone is carried as a document-scope tombstone in v3.

### 5.3 Release sizing

The owner's act covers one **release manifest**: versions, gaps, counts and a signed digest. Its size is bounded by bytes and file count, not by a document count, so the B1b transaction stays bounded.

### 5.4 Storage and repository growth [A, an order-of-magnitude estimate to measure]

- Pilot-0: 9 chapters, about 24 KB of extracted text across the 5 clean chapters [O]. A full proposition is roughly 50–500 KB of Markdown [A].
- About 300 relevant documents a year across families [A]. Over 20 sessions that is about 6,000 documents, roughly 0.3–3 GB of Markdown before history.
- That growth argues for a **separate repository** (`lovverk-forarbeider`) rather than `lovverk/forarbeider/` **[D]**, bootstrapped before the first public release (FC9b), because content published in lovverk could never leave its history. It keeps lovverk clones small and the Lovdata law readers untouched. Shard by `family/session/`. No Git LFS; attachments that are too large stay as source links with gaps.

### 5.5 Rollback

- Every slice is behind an explicit command or flag; nothing changes existing readers until they opt in.
- A bad release is withdrawn forward-only (§3.6), never rewritten.
- A bad code slice is reverted. Its records stay readable because v2 and v3 readers coexist.

## 6. Roadmap (dependency-ordered, bounded PRs)

Priority: **one legally cleared, COMPLETE Prop. L before mass ingestion.** Source completeness (FC1–FC6) is separate from publication completeness (FC7–FC10).

**Repository first (recommended, conditional on [D] 9).** If the owner accepts a separate `lovverk-forarbeider` repository, it is bootstrapped and trusted (FC9b) **before** any first public release (FC10). Nothing is ever published into `lovverk/forarbeider/` first and migrated later: migrating published content would leave it in lovverk's permanent history. If the owner declines the separate repository, FC9b is skipped and FC10 targets `lovverk/forarbeider/` under today's B1a guard.

| PR | Scope and interfaces | Migration | Red-first acceptance tests | Fail-closed | Completeness impact |
|---|---|---|---|---|---|
| **FC0** (this PR) | This document only | none | — | — | — |
| **FC1** Normalized comparison digest | `regjeringen_fetch`: `normalized_sha256` recorded beside the raw `sha256`, with the rule version; `policy_source` compares normalized for HTML evidence; storage stays keyed by raw digest | run records get one more field (schema 3) | a nonce-only change matches; any other byte change denies; robots.txt stays raw; stored files are still named by raw digest | grammar mismatch denies | unblocks every policy comparison (B7) |
| **FC2** `terms_basis: none_identified` | `policy_models`, `policy sign`, `policy_source`: `terms_search_record`, locus URL, expiry (30 days by default, longer only with an explicit recorded owner decision, at most 90); faults `terms_locus_changed`, `terms_search_expired` | policies stay `terms_basis: page` by default | sign refuses without a record; expiry denies; a 31-day validity without the extra decision refuses; a changed locus denies | yes | unblocks clean clearance on regjeringen.no (B6) |
| **FC3** Span model and quote groups | `chapter_body`: spans with group boundaries; renderer separator | `ChapterResult` schema 2 (spans); v1 results still read | adjacent quotes give separate spans; render round-trip; no merge | unknown structure becomes a span gap | Pilot-0: the 4 withheld chapters become representable (B1) |
| **FC4** Tables and footnotes | span types; Markdown rendering; attachment fallback | none | synthetic tables and footnotes render deterministically | an unsupported shape becomes a gap | removes B3 for government tables and footnotes |
| **FC5** Span rights classes and detectors | classifier per span; detectors with domain exemptions; precision report | `PlannedChapter` gets a span classification | every class has a fixture; `biometrisk risiko` exempt; real-personal-data fixtures still fire | `unknown` is a gap | removes B4 and B5 false positives |
| **FC6** Version manifest v3, both completeness axes | Document, Version, Part, Span, Attachment, Gap; acyclic `version_id` and separate version history (§2.2); source and publication completeness computed | readers read v2 and v3; v2 lifts to source- and publication-incomplete | `publication_complete` only with `source_complete` and zero release gaps; no version id inside hashed content; a lifted v2 is never complete | missing input becomes `unknown` | measured completeness on both axes (B10) |
| **FC7** Source policy v2 and SSH signatures | families, span classes, `ssh-keygen -Y verify` against the pinned `allowed_signers` and `revoked_keys`, per-purpose namespaces, validity windows (§3.1) | v1 policies keep working until expiry | an unsigned or untrusted signer denies; a signature over other bytes denies; another namespace denies; a revoked key denies; a record dated outside the key window denies | yes | scalable authorization (B8) |
| **FC8** Release manifest over versions | plan, confirm and apply on versions and gaps; size bound | B1b receipts v2 kept | an over-size manifest refuses; gaps recorded; idempotent retry | yes | removes B9 and B11 |
| **FC9** Withdrawal v2 | version, part, span and attachment tombstones | v2 withdrawals carried over | a tombstoned span is never served; history warning | yes | precise takedown (B16) |
| **FC9b** Repository bootstrap and trusted root (prerequisite of FC10 if [D] 9 is accepted) | the owner creates `lovverk-forarbeider` (empty, the rulesets of §9.7) and records its initial commit; the B1a guard gets a per-repository trusted-root table (lovverk root, forarbeider root); release-clone commands take the target repository explicitly | B1a `TRUSTED_ROOT_COMMITS` becomes per repository; lovverk's entry unchanged | a clone of the new repo with the pinned root passes; lovverk's root is refused for forarbeider writes and vice versa; an unknown root is refused | yes | removes B14 before anything is public |
| **FC10** First complete Prop. L | an operator run on one proposition: fetch, extract, classify, owner policy (FC7), release to a disposable clone, then to the release repository **only after owner authorization** | none | see the acceptance rule below the table | any unresolved span or attachment is a release gap | first `publication_complete` document, or a documented NO-GO |
| **FC11** Discovery and resumable ingestion | inventory per family and session; resumable runs | none | a resumed run skips done URLs; inventory digests recorded | robots refusal stops | `documents_discovered`, `source_coverage` |
| **FC12** More families | NOU, Ot.prp., Prop. S, Innst. (stortinget.no; own terms and policy [D]) | none | per-family extractor fixtures | an unknown family refuses | family coverage |
| **FC13** Repository growth controls | sharding by `family/session/`, size budgets per release, clone-size monitoring in `lovverk-forarbeider` (bootstrapped in FC9b) | none: there is no lovverk `forarbeider/` content to migrate, because nothing was ever released there | an over-budget release refuses; shard paths deterministic | yes | scale |
| **FC14** Search, MCP, API | opt-in reader tools over released versions only | none | tombstones never served; completeness banner always shown | yes | access |

**FC10 acceptance rule (unambiguous).** FC10 succeeds only if one Prop. L is released whose latest version is `source_complete` **and** `publication_complete`: every expected part and attachment is extracted and cleared, and there are zero release gaps. A partial release is **not** an FC10 success, whatever its share of chapters.

If unresolved rights, privacy or extraction gaps prevent that, FC10 reports **NO-GO**, with:
- the candidate;
- both completeness records;
- every gap by code;
- what would clear each gap.

The criterion is never redefined, and choosing a different candidate is a new FC10 attempt, reported as such.

## 7. Open owner and legal decisions

**Since 2026-12-07** the owner decided the items below as listed in [owner decisions §9](forarbeider-owner-decisions.md#9-owner-decisions-of-2026-12-07-binding). That page numbers them differently: item 6 is D4, item 7 is D5, item 8 is D6 and item 9 is D3. Items 1, 6, 8 and 9 are decided. Item 7 is deferred to FC11. Item 10 belongs to a later family gate (D9). The [L] items 2–5 stay **unresolved**: the owner's D10 decision requires a written assessment before public release and clears none of them. The list below is kept as written. The FC10 plan is in [`forarbeider-fc10-roadmap.md`](forarbeider-fc10-roadmap.md).

1. **[D]** Adopt this direction (full corpus, explicit gaps) as ADR-0018 Amendment 2, or as a successor ADR.
2. **[L]** § 14 first paragraph coverage of each family (Prop. L/LS/S, NOU, Ot.prp., Innst.).
3. **[L]** The § 24 position of regjeringen.no and stortinget.no as databases, for discovery-scale extraction, given § 24's "§ 14 gjelder tilsvarende".
4. **[L] [D]** § 29: may third-party consultation quotes be republished as part of a complete proposition? If not, they stay gaps.
5. **[L]** Personal data in consultation lists and quoted statements: the processing basis, and whether span-level redaction suffices.
6. **[D]** `terms_basis: none_identified` with a terms locus, for regjeringen.no; terms-search validity 30 days by default, with any longer validity (at most 90 days) a separate decision.
7. **[D]** Discovery from official catalogues instead of owner-typed lists (changes Amendment 1 point 6).
8. **[D]** SSH-signed policies, release manifests and publication attestations, with the trust boundary in §3.1 (namespaces, validity windows, rotation, revocation list, compromise procedure).
9. **[D]** A separate `lovverk-forarbeider` repository instead of `lovverk/forarbeider/`. **Recommended before any first public release** (FC9b before FC10).
10. **[D]** Stortinget documents (Innst.): source terms (stortinget.no or data.stortinget.no) and their own policy.

## 8. What this proposal does not change

- No chapter text, evidence bytes or personal data in this repository, CI, issues or PRs.
- `normative: false`, `source_license: null`, the § 14 basis (never NLOD), the NOT-enacted-law label, deterministic rendering.
- Nothing publishes without an owner-signed policy that authorizes it: under §9, the owner authorizes the policy, not each release.
- Law readers, MCP law tools, search and embeddings stay unchanged until FC14, and FC14 is opt-in.
- Votes and debates stay in Politik; forarbeid → act links follow ADR-0017.

## 9. Amendment A: policy-driven automatic publication (PROPOSED)

**Status:** decided by the owner on 2026-12-07 (D11 confirmed; [owner decisions §9](forarbeider-owner-decisions.md#9-owner-decisions-of-2026-12-07-binding), ADR-0025); PROPOSED until then. Production GO is a separate owner decision that has not been given. It records the owner's direction of 2026-11-12, stated in session: *manual approval of each document, batch, PR or merge is rejected; human approval is required for source-level policy, legal scope, security trust roots and material policy changes, not routine releases.* Formal approval was pending until 2026-12-07 (decision D11 in [the owner decision gate](forarbeider-owner-decisions.md)).

This amendment replaces §5.3 and the owner-act steps of §2.6 ("Release (owner act)", "Owner commit + merge = publication"). Nothing else in §§1–8 changes. Rights, privacy, provenance and integrity gates are unchanged, and **unresolved content is never published**.

### 9.1 Authorities, kept apart

| Authority | Holder | May | May never |
|---|---|---|---|
| **Policy** | the owner's SSH key (namespace `lovspor-forarbeider-policy`) | sign source/family policies, including `automated_publication`, scope, budgets and legal-assessment references; sign exception clearances; sign withdrawals; sign stop and resume records | — |
| **Trust roots** | the owner, by owner-merged changes to the engine and by repository settings | change `allowed_signers`, `revoked_keys`, the bot's public keys, the trusted root commits, branch protection and repository visibility | be exercised by any automated process |
| **Execution** | the release runner: a dedicated macOS user account on the owner's Mac, run by launchd | fetch within the signed scope, extract, classify, plan, prepare and validate the proposed bytes, sign release manifests and publication attestations with the **bot key**, and publish with the **bot credential**: the App mutation on path A, or a bot-key-signed commit and fast-forward push on path B (§9.3) | sign a policy, clear an exception, change a trust root, publish anywhere but `main` of the one repository, force-push |
| **Repository write** | the bot credential: a GitHub App installation token with Contents: write on `lovverk-forarbeider` only (preferred, path A), or the tested alternative of §9.7 (path B) | update `main` of that one repository: through `createCommitOnBranch` with `expectedHeadOid` (A) or a fast-forward push (B) | administration, settings, other repositories, deleting branches or tags, force-push |

**Owner policy keys never reach the runner.**
- The owner key lives in the owner's macOS account Keychain, passphrase-protected. The runner is a separate macOS user with no access to that Keychain or agent.
- The runner receives only signed records: policies, stop, resume, clearances and withdrawals.
- AR7 also checks that the runner's ssh-agent and key files hold no key whose fingerprint is an owner key in `allowed_signers`; if one is found, the run refuses.

The bot key is listed in `allowed_signers` with **only** the namespaces `lovspor-forarbeider-release` and `lovspor-forarbeider-publication`. A bot signature in the policy namespace fails verification by construction. A compromised runner therefore cannot widen its own authority: the policy, trust roots and credential scope all live outside it.

### 9.2 Eligibility (unchanged gates, now automatic)

A document version is **eligible** for automatic publication only if:

1. an unrevoked, unexpired, owner-signed policy covers its source and family and states `automated_publication: true`, with a reference to a completed legal assessment (D10). No assessment reference, no automated publication;
2. a current source proof (fresh within the policy's window, nonce-normalized comparison per §3.3) matches the policy;
3. it is `source_complete` **and** `publication_complete` (§2.3). A version with any release gap is not eligible. Its eligible content is never published as a partial document under the automatic path; it waits in quarantine;
4. its integrity checks pass: raw digests re-hash, extraction reproduces, and the version id recomputes.

Everything else is **quarantined** (§9.6), never silently cleared and never silently dropped.

**Default, restated:** automatic release is `publication_complete` only.

**[D] (open):** may the automatic path ever publish `publication_incomplete` documents with explicit gap notices? This amendment says **no** by default. Changing that is a material policy change and needs owner approval.

### 9.3 The automated release transaction

One **release run** is a loop of bounded batches. Each batch is a transaction, and every step is idempotent and keyed by the batch's **release manifest digest**.

**Two publication paths.**
- **Path A, the GitHub App (primary):** GitHub creates the commit and moves `main` in one API call.
- **Path B, local commit and fast-forward `git push`:** an explicitly tested **fallback** (§9.7). It is never mixed with path A inside one batch.

The repository's configured path is part of the expected settings that AR7 verifies.

**Two validation phases, never confused:**

| Phase | What is validated | Where | What it can and cannot show |
|---|---|---|---|
| **Pre-publication** | the **proposed bytes**: the files the batch would add or remove, the manifest, the base commit | locally, in the release clone's working tree | that the proposal is correct and authorized as far as the runner can see. It cannot verify a GitHub commit, because none exists yet. On path A, B2 checks only the proposed tree, never "the commit" |
| **Post-publication** | the **actual commit** on `main` | read from GitHub after the publication event | that what GitHub published is exactly the proposal: parent, file set, manifest bytes, signature. It runs only after the commit exists |

#### Common steps

1. **Pre-checks.** Each step stops, with nothing written, when its condition fails:
   - the kill switch is off (§9.5);
   - the policy is valid now;
   - the daily budgets have room;
   - the release clone passes the B1a guard;
   - the local `main` equals the remote `main` (one read-only API read or `ls-remote`).
2. **Plan.** Select eligible versions not yet released, in deterministic order (family, session, id, version id), until a batch bound is reached: **100 files or 25 MB, whichever comes first** (recommended answer, pending). The manifest lists:
   - the versions with their digests;
   - the **base commit**, which becomes `expectedHeadOid` on path A;
   - every file to add or delete, with its digest;
   - the policy digest;
   - the source-proof digests;
   - the counts.

   Same inputs, same manifest, same digest.
3. **Prepare and validate locally (pre-publication).** The B1b transaction (lock, journal, staged bytes, documents then index then manifest, read-back) writes the proposed files into the release clone's working tree. Then the **proposed bytes** are validated:
   - every rights, privacy and completeness gate is evaluated again on exactly these bytes;
   - the dataset read-back equals the manifest's file set;
   - nothing outside the dataset changes;
   - the manifest file `releases/<digest>.json` is part of the proposal.

   **Any rejection here publishes nothing.** The batch is abandoned, the working tree is rolled back, and the documents responsible are quarantined (§9.4).
4. **Sign the manifest** with the bot key (namespace `lovspor-forarbeider-release`). The signed manifest is part of the proposed bytes.
5. **Authorize the publication, immediately before it.** The runner re-reads and re-checks, in this order:
   - the stop latch and the stop file;
   - an owner-signed `stop` record;
   - the signed policy: still unrevoked, unexpired, and the one the manifest names;
   - the revocation lists;
   - the daily budgets, counting this batch;
   - the source proof, still inside its window;
   - the integrity of the proposed bytes and of the manifest signature;
   - the remote `main` still equal to the manifest's base commit.

   It then writes a **publication attempt record**: manifest digest, base commit, path, time. These checks are local. They show that the runner *believed* the publication was authorized when it decided; they are **not cryptographic proof** of authorization at the moment GitHub accepted it (§9.3a).

   Any failure aborts without publishing. A stop or revocation **sets a persistent stop latch**; once set, no step initiates another publication until an owner-signed `resume` record clears it.

   **Exception, FC9 remediation (owner decisions D-A to D-E, 2026-12-09).** A forward-only withdrawal is a distinct remediation operation, not a publication of content. It may pass:
   - the owner-signed `stop`, only when its single-use owner `RemediationAuthorization` names `owner_stop`;
   - a latch whose every reason is an owner stop (`owner_stop:`, `active_stop:`), again only with `owner_stop`;
   - a latch whose every reason is a withheld outcome (`published_authorization_unknown:`, `published_unauthorized:`), only with `withheld_halt`;
   - the ledger halt `ledger_withheld_unresolved`, only with `withheld_halt`.

   It never passes any other latch reason: an integrity failure, a foreign commit, an unknown outcome, an unverifiable history, a receipt conflict, anything naming a revocation, or the legacy single-file latch. It never passes a revoked credential or an unverifiable control chain either. It clears nothing: the latch, the STOP and the ledger halt stay exactly as they were.

#### Path A: GitHub App (primary)

- **A6. Publish.** Call GraphQL `createCommitOnBranch` on `main`, at once after step 5, with:
  - `expectedHeadOid` = the manifest's base commit;
  - the proposed additions and deletions;
  - a message carrying the manifest digest.

  **The successful mutation is the publication event:** GitHub creates the commit and moves `main` to it atomically. If `main` is no longer the base, GitHub refuses the mutation (`expectedHeadOid` mismatch) and nothing is published.
- **A7. Verify the actual commit (post-publication).** Read, from GitHub, the commit the mutation returned (or, if the response was lost, see §9.3a). Check:
  - its parent is exactly the base commit;
  - its changed-file set is exactly the manifest's;
  - the manifest bytes in its tree are the signed manifest, and the bot signature verifies;
  - **GitHub's signature verifies**, and the commit is attributed to the expected App identity (the App's bot account, App id pinned in the expected settings; signature class `github_app`, §9.7);
  - `main` was at this commit when read (later commits are recovery's concern).
- **A8. Receipt, only after A7 passes:** manifest digest, commit, the time GitHub reported, App id, policy digest, bot key fingerprint. Then a **publication attestation**, signed by the bot key (namespace `lovspor-forarbeider-publication`).

  If A7 fails, the batch is treated as a published integrity anomaly: recorded as published, never republished, reported, latch set (§9.3a).

#### Path B: local commit and fast-forward push (tested fallback)

- **B6. Commit locally:** one commit by the bot identity, **signed with the bot key** (signature class `bot_key`, §9.7), with the message carrying the manifest digest.
- **B7. Validate the local commit (still pre-publication):** the B2 checks can run on this local commit, because it exists before publication. Every file is the manifest's, nothing outside the dataset changed, and the signature verifies.
- **B8. Re-run step 5** on the commit; the publication attempt record names the commit.
- **B9. Publish:** a fast-forward `git push` to `main`. **The accepted push is the publication event.** A rejected push publishes nothing and goes to recovery. Never force, never rebase.
- **B10. Verify post-publication:** the remote `main` equals the pushed commit, and the remote commit's content and bot signature are as validated.
- **B11. Receipt and attestation**, as in A8.

#### The authorization-to-publication race (both paths)

- A stop, revocation or policy expiry that lands between step 5 and the publication event (A6 or B9) cannot be seen by the runner. The window is short (one local check and one network round trip) but cannot be closed by client code.
- The authoritative emergency stop is **revoking the bot credential or uninstalling the App on GitHub**: GitHub then refuses the publication, whatever the runner does.
- A batch that slipped through the window is a completed publication. It is classified, reported, and withdrawn forward-only if the owner decides (§9.3a, §9.7).

#### Recovery, by path and last completed step

| Path | Last completed step | Recovery |
|---|---|---|
| both | before 3 | nothing to undo |
| both | 3 or 4 (proposal prepared, nothing sent) | roll back (B1b recover) or re-run from step 5 with the full authorization |
| A | 5 (attempt record written; mutation not sent, or **response unknown**) | **§9.3a first**: look on the remote for a commit whose parent is the base and whose message carries the manifest digest. Found: the batch **was published**; verify it as A7, receipt it, never re-send. Not found and `main` is still the base: nothing was published; re-run from step 5. Re-sending the same mutation is safe even if the first call had succeeded unseen, because `main` has then moved and `expectedHeadOid` makes GitHub refuse the duplicate |
| A | A6 succeeded, A7 or A8 not done (crash before receipt) | §9.3a: verify the commit as A7, write the receipt (`recovered_from_remote: true`) |
| B | B6 or B7 (local commit, not pushed) | re-run from B7 with the full step 5 authorization; if validation fails, reset the local branch to the remote and quarantine |
| B | B9 sent, **outcome unknown**, or later | §9.3a: recover from the remote history, never from local state alone |

A batch whose manifest digest is already on the remote, and verified, is `UNCHANGED`. **A verified remote batch is never republished**, on either path.

### 9.3a Recovery from the remote history

A runner that fails around a publication event may not know whether it happened. The remote is the record of what was published, so recovery reads it before anything else and before any new plan:

1. Read `main` from GitHub. Take every commit after the last commit with a receipt.
2. For each such commit, oldest first, establish **integrity** (step 2a) and, separately, **authorization** (step 2b).

**2a. Integrity: is this a well-formed pipeline commit?** Verify, do not assume:
   - it is a fast-forward descendant of the last receipted commit, and its parent is the base its manifest names;
   - **its signature has the class the configured path requires:**
     - path A, `github_app`: GitHub reports the signature verified and attributes the commit to the pinned App identity;
     - path B, `bot_key`: the signature verifies with `ssh-keygen -Y verify` against the bot key in `allowed_signers` (namespace `lovspor-forarbeider-release`), the key valid at the commit's stated time.

     A commit of the wrong class, of another App, or with a signature GitHub does not verify, fails integrity;
   - the tree holds exactly one new `releases/<digest>.json`, whose digest matches the commit message (a release commit). A **withdrawal commit** (FC9 slice 2) is its own class instead. It holds:
     - exactly one new `withdrawals/<digest>.json`, named in its message (`forarbeider withdrawal <digest>`);
     - the bot's signature beside it (`withdrawals/<digest>.sig`) and the owner's instruction signature (`withdrawals/<digest>.instruction.sig`);
     - only the files its transaction lists, removals included;
     - its parent at the base.
   - the manifest's own bot signature verifies. **A valid App commit carrying a manifest whose bot signature is invalid fails integrity**;
   - every file the commit changed is listed in the manifest, and no file outside the dataset changed;
   - the manifest names a policy that verifies against the owner key.

**2b. Authorization: did the policy still hold at the publication event?** This is a separate question. A policy valid at *planning* time proves nothing about the moment GitHub accepted the mutation or the push: a revocation, an expiry or a stop can land in between.

- **Commit author and committer timestamps are not authoritative:** they are client-set on path B, and on path A they are GitHub's statement, not something signed for us.
- **Evidence used, each with its limit:**
  - **(i) the runner's publication attempt record:** step 5 passed, at the runner's clock, for exactly this manifest digest and base. A local record, not proof.
  - **(ii) GitHub's own record:** on path A, the mutation's response and the commit GitHub created; on either path, the repository activity API entry for the ref update (actor, `before` and `after` commits, timestamp). Asserted by GitHub, not signed for us; retention limited [A, verify].
  - **(iii) the owner-signed times on revocation and stop records:** the owner's claim of when they took effect, signed but not timestamped by any third party.
- **Classification:**
  - `authorized`: (i) exists for this manifest, (ii) exists, and (ii)'s time is earlier than every revocation, expiry and stop time in (iii) that applies to the policy;
  - `unauthorized`: (ii)'s time is later than an applicable revocation, expiry or stop time, or the policy was not valid at planning time;
  - `authorization_unknown`: anything else. That includes a missing (i), a missing or expired (ii), and an ordering within the uncertainty of the clocks involved.
- **What cannot be proven:**
  - the exact moment GitHub performed a publication, by any cryptographic means available to us;
  - that an owner-signed revocation was signed at the time it states;
  - that no publication happened in the race window of §9.3.

  The classification is an evidence-based judgement, recorded with its inputs, **never a proof**.

3. **Outcome, by integrity and authorization:**
   - **integrity valid, `authorized`:** a completed publication. Recovery writes its receipt (`recovered_from_remote: true`) and counts its budget (§9.5). This is bookkeeping for something already public, **not a new publication authorization**.
   - **integrity valid, `authorization_unknown` or `unauthorized`:**
     - the commit is recorded as **published**, because it is public, and **never republished**;
     - it is counted against budgets once, and **reported** to the owner with the evidence;
     - the **stop latch is set**: **unknown authorization halts every subsequent release** until a separate owner-signed record resolves it (acknowledge, or a resolution citing a completed forward-only withdrawal as evidence; the withdrawal itself resolves nothing).
4. Even when the policy is expired or revoked *now*:
   - nothing is republished, re-planned or re-sent on its authority;
   - a policy revoked with a withdrawal-relevant reason makes recovery **report** the affected commit for an owner-signed withdrawal decision (§9.7), which it never performs on its own.
5. A commit that fails an **integrity** check, or a commit not made by the pipeline's identity on the configured path (for example a manual push), **halts the pipeline**: the stop latch is set and the owner is notified as for a possible compromise. Nothing further is published until an owner-signed `resume` record clears the latch.
6. Only after recovery has receipted or halted on every new remote commit may a new batch be planned, against the recovered base.

**Crash boundaries and races (AR4 tests every one):**

*Both paths:*
- a crash before the proposal;
- **local changes rejected before publication** (a gate fails on the proposed bytes): nothing is sent, the tree is rolled back, the documents are quarantined;
- a crash during the receipt write;
- a remote advanced by a valid pipeline commit we did not record;
- a remote advanced by a foreign or unverifiable commit;
- **recovery after policy expiry or revocation:** a published batch is receipted and classified, never republished; nothing new is planned on that policy;
- **the policy revoked after planning but before publication:** step 5 refuses; in the race window, recovery classifies the commit, records it as published, reports it and sets the latch;
- **a valid remote commit with unknown authorization:** recorded as published, never republished, reported, latch set.

*Path A:*
- **the App mutation succeeded but its response was lost:** recovery finds the commit by base and manifest digest, verifies and receipts it, and re-sends nothing; a re-send is refused by `expectedHeadOid`;
- **an `expectedHeadOid` mismatch:** GitHub refuses; nothing is published; recovery runs before any re-plan;
- **the wrong App identity, or a GitHub signature that does not verify:** integrity fails, the pipeline halts;
- **a valid App commit with an invalid bot-signed manifest:** integrity fails, the commit is recorded as published, reported, and the pipeline halts;
- a crash after the mutation and before the receipt.

*Path B:*
- a crash after the local commit and before the push;
- a push sent with no answer;
- a push that landed, then a crash before the receipt;
- a remote advanced between step 5 and the push (rejected non-fast-forward).

### 9.4 Failure isolation

- A failure attributable to a document (a render failure, an integrity mismatch, a detector anomaly in its spans) quarantines **that document** with a reason code. The batch is re-planned without it, so unrelated eligible documents proceed.
- A failure not attributable to a document stops the run and trips the kill switch:
  - trust or policy (a signature, revocation or expiry);
  - repository (guard, push protection);
  - source (robots refused, a proof mismatch for the whole source).
- No retry loop republishes a quarantined document. Only an owner-signed exception clearance releases it from quarantine.

### 9.5 Kill switch, budgets, anomalies, notification

- **Kill switch, three independent levels.** Any one stops publication before the next push (a remediation withdrawal passes level 2 only as §9.3 step 5 allows, and never levels 1 or 3):
  1. a local stop file in the runner's private workspace, checked before every step;
  2. an owner-signed `stop` record (policy namespace). Revoking the policy has the same effect;
  3. revoking the bot credential on GitHub (immediate, outside the runner).

  Resuming needs an owner-signed `resume` record, or a new policy.
- **Budgets per day and per source:** documents, files, bytes, commits, fetch requests. Budgets are part of the signed policy. Reaching one ends the run cleanly, with no partial batch. A remediation withdrawal is not counted against them. It is bounded by its own owner authorization (files and bytes) and recorded once, as a `remediation` ledger entry kept apart from settled, consumed and reserved usage. Exhausting the ordinary budget never blocks it, and spending its authorization twice is refused.
- **Each batch is counted exactly once.** The budget ledger is keyed by the release manifest digest. A batch is counted when its commit is confirmed on the remote: after post-publication verification (§9.3 A7 or B10), or by recovery (§9.3a). A retried, recovered or `UNCHANGED` batch never counts twice. A batch that never reached the remote never counts against publication budgets.
- Step 5 checks the ledger *plus* the batch about to be published, so a publication never exceeds a budget.
- **Anomaly detection.** Each item halts the run and notifies. Thresholds are in the policy:
  - the quarantine rate per run above a threshold;
  - a detector hit-rate shift;
  - extraction fidelity below a floor;
  - a sudden change in a source page's size or structure distribution;
  - a robots.txt or terms-locus change;
  - a policy nearing expiry;
  - a publication refused twice (an `expectedHeadOid` mismatch or a rejected push).
- **Notification** goes through the existing alert channel (`LOVSPOR_ALERT_WEBHOOK`, a secret ntfy topic; its value is never logged) plus a daily summary. The summary gives counts and codes only: no text, names or paths.

### 9.6 Quarantine

Quarantined documents **stay visible in the completeness metrics**:
- they count in `documents_ingested`, and in `documents_source_complete` when that holds;
- each reason is a release gap in `spans_rights_unresolved`, `spans_privacy_unresolved` or `attachments_unpublishable`;
- a separate `documents_quarantined` count is reported;
- nothing is dropped from the denominators.

A quarantine record holds the document or version id, the scope (document, part, span or attachment), the reason code, the first time seen and the evidence digests. It lives in the runner's private workspace, is never published and never expires silently.

Owner actions on quarantine are **exceptions**, by design rare:
- sign a clearance for a specific span class or span;
- sign a permanent exclusion with a reason;
- change the policy (a material change).

### 9.7 Git model and visibility

- **Repository:** `bartoszkobylinski/lovverk-forarbeider`, private during preparation (recommended answer, pending). Making it public is an owner act (trust root), not a release step.
- **Bot identity, preferred: a GitHub App** owned by the owner's account and installed on `lovverk-forarbeider` only:
  - its only repository permission is **Contents: write**, plus the read-only metadata permission every App has;
  - it uses short-lived installation tokens;
  - its identity is specific: a ruleset bypass actor of type `Integration` names this App by its id, so it bypasses for this App and no other actor [A, verify against current GitHub docs and on a disposable test repository before AR7];
  - it commits through the API (for example GraphQL `createCommitOnBranch`, whose `expectedHeadOid` gives GitHub-enforced compare-and-swap on the base commit). GitHub signs such commits as the App, which satisfies "require signed commits" without a machine user's key [A, verify: request size limits for 25 MB batches; if too small, the Git Data API with a non-forced ref update, verified the same way].
  - Our own provenance signature is the **bot key's signature on the release manifest and the publication attestation** (§9.1), independent of GitHub's commit signature.
- **Two commit signature classes, never mixed:**
  - `github_app` (path A): GitHub signs the commit it creates, and its verification API reports the signature valid and attributes the commit to the App's bot identity. We verify GitHub's statement and the pinned App identity; we hold no key for this signature.
  - `bot_key` (path B): the runner signs the commit with the bot key, and verification is `ssh-keygen -Y verify` against `allowed_signers`. GitHub's own "verified" badge then also requires that key to be registered on the bot's account.

  The expected class follows the configured path. A commit of the other class fails integrity (§9.3a). The bot key's signature on the **manifest and attestation** is present on both paths.
- **Alternatives, only if the App path fails the test:**
  - a **machine user** with write on this repository only and its SSH signing key registered, as a bypass actor by its user identity;
  - a **deploy key** with write access. **Caution:** a ruleset bypass actor of type `DeployKey` carries `actor_id: null`, which means **every** deploy key with write access on the repository bypasses, not one chosen key [A, verify]. If used:
    - exactly one write deploy key may exist;
    - AR7 refuses on any second write key;
    - no deploy key may sit on any other bypass list.

  Whichever path is used, it is documented with the test that proved its permissions.
- **Two rulesets on `main`.** GitHub enforces both:

  | Ruleset | Rules | Bypass actors |
  |---|---|---|
  | **R-integrity** | block force pushes; restrict deletions; require linear history; require signed commits | **none** (not the bot, not the owner, not admins) |
  | **R-writers** | restrict updates (only bypass actors may update `main`) | the bot (the App by id, or the tested alternative) and the repository admin (the owner) |

  - The bot's bypass applies **only** to R-writers. It never bypasses R-integrity.
  - No pull request rule is configured: releases are direct fast-forward updates, with no per-batch PR or merge.
- **Claims are limited to what GitHub enforces:**
  - who may update `main`;
  - no force-push or deletion;
  - linear history;
  - commits carrying a signature GitHub verifies;
  - the credential's repository and permission scope;
  - `expectedHeadOid` when the API path is used.

  Nothing else restricts the bot on GitHub's side. Policy validity, eligibility, budgets, stop state, manifest correctness, source proof and completeness are **client checks only**. The documentation never states that GitHub restricts the bot to "valid releases".
- **The pipeline stays disabled** unless AR7 can read and verify the actual settings:
  - rulesets and every bypass actor;
  - the App installation's permissions and repository selection;
  - deploy keys and their write flag;
  - collaborators and roles;
  - visibility.

  Unverifiable is treated as wrong.
- **Stolen-credential risk:** a stolen bot credential (and, for the manifest signature, the bot key) could push well-formed commits that skip every client check. That risk is mitigated by:
  - (a) revoking the credential or uninstalling the App: immediate, enforced by GitHub;
  - (b) the independent auditor below;
  - (c) withdrawal.
- **Independent auditor (read-only).** A job under the *owner's* account, not the runner's:
  - it re-verifies every new commit on `main` by the rules of §9.3a step 2 (bot signature, manifest, file set, historical policy binding);
  - any violation alerts the owner at once.

  It holds no write credential.
- **Releases become visible** at the publication event (the App mutation on path A, the accepted push on path B), when `main` moves, and publicly once the repository is public. Each release is one commit with a manifest, so `git log` is the release log.
- **Provenance in the commit:**
  - the bot identity and its signature;
  - the manifest digest in the message;
  - the manifest in the tree, naming the policy digest, the source-proof digests and every version digest.
- **Withdrawal** is a new commit by the same pipeline. It executes an **owner-signed** withdrawal record: the tombstone, the removal and the index update. It cannot erase history:
  - the earlier commit remains reachable in `main`'s history;
  - every clone, fork, mirror, cache and package made before the withdrawal keeps the bytes;
  - rewriting `main` would break every downstream clone, is forbidden by protection, and still would not reach existing copies.

  That is why every gate runs **before** the first publication event, and why unresolved content is quarantined, never published.

### 9.8 What changes in shipped and planned slices

| Slice | Change |
|---|---|
| **B1a** guard | the release clone belongs to the runner account; trusted root per repository (FC9b); `main` is the release branch of `lovverk-forarbeider` (today the guard refuses `main` only through the plan's `forarbeider/` branch grammar, which the automatic path replaces) |
| **B1b** apply/recover/withdraw | the typed-phrase confirmation is replaced, on the automatic path only, by "the plan is the signed policy's"; the manual mode stays for exceptions. The transaction, lock, journal and recovery are unchanged and now **prepare the proposed bytes** (§9.3 step 3); publication is added after them: the App mutation (path A) or a local commit and push (path B), with remote recovery (§9.3a) |
| **B2** reader and attestation | **pre-publication**, B2-style checks validate the *proposed bytes* (and, on path B only, the local commit). **Post-publication**, B2 verifies the *actual GitHub commit*: parent, file set, manifest and its bot signature, and the signature class (`github_app` or `bot_key`). On path A, B2 never claims to verify a commit before it exists. The owner attestation is replaced by the bot-signed publication attestation; the reader verifies policy → manifest → commit → attestation |
| **FC7** policy v2 | adds `automated_publication`, budgets, anomaly thresholds, the legal-assessment reference, stop and resume records |
| **FC8** release manifest | becomes the automatic planner and batch transaction (§9.3); the manifest is bot-signed and names the base commit used as `expectedHeadOid` |
| **FC9** withdrawal v2 | executed by the pipeline from an owner-signed withdrawal record |
| **FC9b** bootstrap | creates the repository, branch protection, the bot credential and pins the bot keys: all owner acts, documented and checked by a read-only verifier |
| **FC10** | the first complete Prop. L is published by the automatic path, once D10 is done and the policy enables it; the acceptance rule is unchanged |
| **FC11** discovery | feeds the automatic path; its scope is part of the signed policy |

### 9.9 Implementation PRs (bounded; each red-first, fail-closed)

| PR | Scope | Red-first tests | Fail-closed |
|---|---|---|---|
| **AR1** Policy v2 automation fields | `automated_publication`, budgets, thresholds, legal-assessment reference; stop and resume records; namespace checks (bot key never verifies as policy) | a bot-signed policy is refused; no legal reference means not automated; an expired or revoked policy denies | yes |
| **AR2** Deterministic automatic planner | eligibility (§9.2), ordering, batch bounds, manifest | same inputs give the same digest; an incomplete version is never planned; a 101-file batch splits | yes |
| **AR3** Quarantine and failure isolation | quarantine records, per-document attribution, re-plan without the failing document | one bad document does not block the others; quarantine is never auto-cleared | yes |
| **AR4** Publication transaction and remote recovery | §9.3 steps 3–5, path A (`createCommitOnBranch` with `expectedHeadOid`, against a **stubbed GraphQL endpoint** in tests) and path B (commit and fast-forward push against a **local bare remote**); post-publication verification; publication attempt records; §9.3a for both paths; stop latch | every crash boundary and race listed in §9.3a, including: **the App mutation succeeded but the response was lost** (found by base and manifest digest, receipted, nothing re-sent); **an `expectedHeadOid` mismatch** (refused, nothing published); **wrong App identity or an invalid GitHub signature** (halt); **a valid App commit with an invalid bot-signed manifest** (recorded as published, reported, halt); **local changes rejected before publication** (nothing sent, rollback, quarantine); **recovery after policy expiry or revocation** (receipted and classified, never republished); a policy revoked after planning but before publication; a valid remote commit with unknown authorization (published, reported, halt); a batch counted exactly once | yes |
| **AR5** Kill switch, budgets, anomalies, notification | three-level stop, budget accounting, anomaly checks, an alert sink | the stop file halts before the publication call; a budget hit ends the run cleanly; an anomaly halts and notifies (sink mocked; no secret in logs) | yes |
| **AR6** Publication verification, attestation and reader | post-publication verification of the actual commit by signature class (`github_app`: GitHub reports the signature verified and attributes the commit to the pinned App identity; `bot_key`: `ssh-keygen -Y verify` in the release namespace); the bot-signed publication attestation; the B2 reader verifying the chain | a commit of the wrong class for the configured path, another App or an unverified GitHub signature is refused; an attestation by an unlisted key or the wrong namespace is refused; a reader never treats proposed bytes as a published commit | yes |
| **AR7** Bootstrap and settings verifier (read-only) | before every run, reads the **actual** remote settings through the GitHub API (repository rulesets and their bypass actors, the effective rules on `main`, collaborators and roles, deploy keys and their write flag, visibility) and compares them with the expected configuration of §9.7 | a missing rule, bypass on R-integrity, a bot with admin or an unexpected visibility refuses the run; **an unexpected ruleset bypass actor** (any actor beyond the expected App id and the admin role, including a `DeployKey` actor with `actor_id: null` when the App path is used) refuses; **an unexpected write-enabled deploy key** refuses; App permissions wider than Contents: write, or installed on other repositories, refuse; the App id, slug and installation id must equal the pinned identity, and the configured publication path (A or B) must equal the expected settings; any API read that fails refuses; a fixture of API responses per case | yes |
| **AR8** Independent auditor | the owner-account, read-only re-verification of every new `main` commit by §9.3a step 2: signature class per configured path, App identity, parent and base, file set, manifest bot signature, historical policy binding | a forged, unsigned, out-of-manifest or wrongly policy-bound commit alerts; a commit of the wrong signature class or another App alerts; a valid App commit with an invalid bot-signed manifest alerts; a commit with valid integrity but `authorization_unknown` or `unauthorized` alerts; a valid, authorized one passes | alerts on failure |

**AR1 status (#947, AR1b).** AR1 shipped as release contracts and pure gates (#947). AR1b adds the rest of the AR1 row:
- owner-signed limits (batch caps, daily budgets) in the namespace `lovspor-forarbeider-limits`;
- the budget ledger's accounting records with their replay verifier and planner;
- owner-signed stop and resume records in the namespace `lovspor-forarbeider-control`;
- one resolved trust root for all release evidence;
- a sealed-provenance boundary, so a source label alone is never trusted.

The owner role may now hold the policy, limits and control namespaces; a bot key can hold none of them. Two hash chains still prove less than they appear to, so their gates stay failed until AR5 adds what is missing:
- **Budget ledger.** A local chain proves neither append-only storage nor concurrency safety. AR5 must provide:
  - an atomic append with compare-and-swap on the chain head;
  - durability before the publication call;
  - an external anchor of the head, outside the runner;
  - a single-writer lock;
  - reserve before publication, settle after verification;
  - reconciliation against the published history.
- **Control chain.** Whoever holds the chain can withhold its newest stop. AR5 must anchor the chain's head outside the runner.

The provenance seal is narrower than it looks, too. It assumes that all code running in the engine process is trusted:
- **`issue_provenance()` is an ordinary callable, not a runtime authorization boundary.** Any code in the same process can import it and seal a record it built itself, without knowing the HMAC key.
- **The AST import test is a review aid, not runtime security.** It limits which modules in this repository import the function today. It cannot stop code loaded at runtime.
- **Untrusted code must never reach the sealing capability.** Before AR4–AR8 integrate the gates into a production path, that path must guarantee that no untrusted code, plugin, extension or API input runs in, or can call into, the process that seals and judges evidence. Caller input reaches the engine only as raw material that a verifier checks, never as evidence.
- **An in-process HMAC seal is not auditable proof.** It shows only that this process's verifier produced the record. It proves nothing to an auditor, another process or a later run, and it is lost on serialization by design.
- **Persisted or externally verified evidence needs real signatures (AR6).** It must carry a signature that can be checked against the trust root, never a seal.

**AR2 status.** AR2 adds the expected-document inventory and the batch planner:
- **Owner-signed inventory** in the namespace `lovspor-forarbeider-inventory`. It binds the exact policy and scope, an inventory id and version, a validity window, the digests of the discovery evidence the owner reviewed, and every expected document with its stable upstream id, type and discovery URL. It attests `completeness: complete`. Two valid inventories conflict, and the owner replaces one by revoking it.
- **No inventory from a catalogue yet.** FC11 discovery has no verifier of a catalogue's authenticity, and D7 is open. Catalogue pages alone therefore stay `missing` (`catalogue_verifier_not_implemented`) and never become an inventory.
- **Deterministic planner.** FC8b rebuilds each offered document's selection, so only the newest verified version is used and a blocked head is never replaced. Every inventory document, and every document offered outside it, gets one visible disposition: `planned`, `blocked`, `excluded`, `missing` or `outside_inventory`.
- **Sizes counted from artifacts.** Each document's file count and byte size are computed from its bound artifact bytes. An artifact that is missing, or does not hash to its key, excludes the document. Planned documents are split, in id order, into the fewest batches that keep both the hard caps and the signed batch limits. A document larger than any batch is blocked.
- **Stable, binding identifiers.** Plan and batch ids are digests of the inventory, policy, limits, selection and artifacts, so any change makes a stored plan `stale`.
- **What the planner leaves to the gates.** It plans a document only when its sole blockers are the release-wide ones that FC8b gives every document today: the unanchored head, D10 and D11. The plan names those blockers, and the AR1 gates still fail on them. Any other blocker, such as FC7, FC7b, completeness, privacy or a foreign policy, keeps the document out of every batch.
- **Gate integration.** The inventory gate requires a sealed plan bound to the sealed inventory and the signed limits, of which the manifest is exactly one batch, selection by selection and binding by binding. Two observations can share a selection and a version yet rest on different FC6, FC5, FC7 or FC7b records or lineage heads, so each planned document names both digests, and a batch document whose binding differs refuses the release (`batch_artifact_binding_mismatch`). A document the plan did not plan blocks the release (`document_not_planned`). Planned documents grouped differently from the plan's batches refuse it (`batch_not_in_plan`). The constraints gate checks caps and budgets against the planner's count. The caller's batch size is only compared with that count; without a plan it is `batch_size_unverified`.

Limitations:
- Sizes use the bound private artifacts (`size_basis: bound_artifacts`). AR4 must recount them from the rendered publication bytes it proposes.
- Daily budgets are checked when a batch is reserved, by the ledger and the constraints gate, not when it is planned.
- Today no real document is plannable: publication completeness is never reached, so every selection carries a per-document blocker.

**AR3 status.** AR3 adds quarantine, failure attribution and re-planning (§9.4, §9.6):
- **Attribution by exact code, fail closed.** Every failure in the AR2 base plan, and every failure a later stage reports, is looked up in an explicit table. A failure is quarantined only when it is proven to belong to one document: extraction, rendering, artifact integrity, rights or privacy spans, attachments, source or publication completeness. Anything else is a global failure: the trust root or a signature, the policy (another policy, none evaluated, not applicable), FC7b authorization, a rewritten or forked lineage (the private store), a source-wide proof mismatch, the repository, publication authorization. An unknown code, a summary code without its details, or an FC7 decision that cannot be read or contradicts its counts is a global failure of category `unknown`. One global failure halts the run: nothing is merged and nothing is re-planned.
- **Pending decisions are not failures.** The release-wide blockers (the unanchored head, D10, D11) and FC7b's always-blocking codes (D6, D10, D11, the missing integration) neither quarantine nor halt; the AR1 gates judge them.
- **Quarantine records.** Each record is keyed by document, exact version, scope (document, part, span or attachment) and reason code. It keeps `first_seen`, the evidence digests and policy of its latest observation, and an append-only history (`observed`, `evidence_changed`, `cleared`, `reinstated`). Spans and parts are named by their FC5 ids and attachments by a digest: no text, URL or name. A retry gives the same bytes. A failure no longer reported, a new version (another record) or a policy change never clears a record.
- **The ledger** is private (`published: false`) and canonical; a successor that drops or rewrites anything is detected (`successor_findings`). Quarantine is separate from the runner's STOP: a halt is reported for the kill switch to act on, and no stop record is written.
- **Owner exceptions** are signed in the namespace `lovspor-forarbeider-quarantine`, which only an owner key may hold. They bind the exact policy, document, version and evidence digests. A clearance covers one finding, one reason class of a version, or one version; an exclusion is permanent and has a reason code. A forged exception, a bot or revoked key, another namespace or an unverifiable revocation halts the run. An expired, premature, revoked or foreign-policy exception is only rejected. A stored `cleared` is never trusted: clearances are re-verified on every run, and a record whose clearance is not offered, or whose evidence changed, is reinstated. A clearance lifts only the quarantine: the document's FC7, privacy, completeness and integrity blockers, and every AR1 gate, still apply.
- **Re-planning.** The planner accepts only a sealed quarantine assessment made from the same root, inventory and limits for exactly its base plan (`plan_quarantine_unverified`, `plan_quarantine_mismatch`, `plan_quarantine_stale`). A restricted document is `quarantined`: it is visible with its version, binding, artifacts and every reason, but never batched. The other documents keep their order and are partitioned again within the same caps. The basis names the quarantine set's digest, so changed membership changes the plan and batch ids. A plan made without a quarantine assessment blocks the inventory gate (`plan_quarantine_unassessed`).
- **Metrics:** `documents_expected`, `documents_ingested`, `documents_source_complete`, `documents_quarantined`, `documents_excluded_by_owner`, `documents_planned`, `spans_rights_unresolved`, `spans_privacy_unresolved`, `attachments_unpublishable` and release gaps by category. Quarantined documents stay in every denominator.

Limitations:
- The ledger is a local file. Like the budget ledger, it proves neither that it was not withheld nor that it was not replaced; atomic persistence, compare-and-swap and an external anchor of its digest are AR5. A lost ledger is not detectable before then.
- `collect_evidence` does not run quarantine yet. AR4 must pass the sealed quarantine assessment into the planning it does, and report the stage failures (rendering, publication) it finds.
- Under any trust root other than the engine-pinned one (every test and pilot root), every real run halts: each real document carries `fc7b:trust_root_not_engine_pinned`, which is global. In the offline pilot this was the only global failure; Prop. 31 L would otherwise get 416 span findings (rights) and one completeness finding.

**AR4a status.** AR4a builds the offline preparation half of AR4 (§9.3 step 3): the exact proposed bytes of one batch, prepared and validated in an isolated clone, with a crash-safe journal. Nothing is authorized, signed or published.
- **Transaction contract** (`publication_models`, version `publication-transaction/1`). A transaction binds the sealed plan, the batch, the quarantine set the plan honoured, each document's selection and binding digests, the base commit and the proposed files with digests, sizes and the digests they replace. The id is the digest of all of that. Paths A and B are separate record types, and the path is part of the content. So a transaction prepared for path A is never path B's: it gets another id and another release manifest.
- **Publication tree of `lovverk-forarbeider`.** Exactly four kinds of file exist: `documents/regjeringen-<id>.md`, `INDEX.md`, `catalogue.json` (the membership list) and one `releases/<sha256>.json` per batch, named by the digest of its own bytes. A proposal can touch no other path.
- **Isolated clone.** The local source repository is only read. Git clones it with `--no-local --no-hardlinks --template=` into a private work directory outside every repository, checks out the base detached and removes the clone's only remote. The source's `main` must be exactly the expected base. Git runs through `lovspor.git_prepare`, whose allowlist has no shape for `commit`, `push`, `fetch`, `add` or any ref update. Only `publication_clone` imports it.
- **Bindings first.** Each of these halts before anything is written: a plan without the planner's seal, a plan without a quarantine assessment, a quarantine other than the plan's, a batch the plan does not have, a missing row, a selection or binding digest other than the planned one, or a quarantined document in the batch.
- **Re-evaluation on the proposed bytes.** The bound FC6 manifest and raw pages must reproduce the extraction. The bound FC7 decision must be the selection's version and policy, with its rules satisfied and every rendered span `allow`. The selection must state source and publication completeness.
- **Rendering.** Only non-annex spans are rendered, escaped as in the manual renderer. Unsafe text is refused. Counts are recounted from the rendered files, and the plan's caps apply to them.
- **Write and read-back.** The B1b `flock` lock and descriptor-only staging inside `.git` are reused, with a new journal of preparation states: `staging`, `staged`, `documents_written`, `index_written`, `manifest_written`, `reading_back`, `prepared`, and `rolling_back`, which only goes back. The read-back requires all of the following:
  - `HEAD` is still the base;
  - Git reports exactly the proposal's paths: new files `??`, replaced files ` M`, nothing ignored, staged or elsewhere;
  - every file holds its digest.
- **Failure handling.**
  - A document-local failure writes nothing and is returned as an AR3 stage failure (`artifact_integrity_mismatch`, `render_failed`) with its evidence digests. AR3 then quarantines the document, and the re-planned batch of the other documents prepares.
  - A global or ambiguous failure halts, and is never downgraded however many local failures there are. Examples: an FC7 decision that is unavailable or contradicts the plan, another base, a version or release already published, a base tree whose documents are not exactly its catalogue's, or a read-back that finds an unexpected change.
  - A failed read-back rolls the proposal back. The halt carries a `PreparationHalt` record for AR5. No stop record is written.
- **Recovery.** A journal is accepted only if it is canonical and describes its own transaction; anything else is refused and nothing is touched. Recovery reconstructs a proposal only when every write landed, the caller expects exactly the journaled transaction, and the read-back proves it. Otherwise it rolls back. It never goes forward from `rolling_back`, never overwrites a file edited by hand, and never publishes.

Limitations:
- **No real document can be prepared today.** FC6 never computes `publication_complete` (`publication_constraints_absent`), so no real selection is planned. Under any trust root but the engine-pinned one, the AR3 run halts first. In the offline pilot, Prop. 31 L halted on `fc7b:trust_root_not_engine_pinned`, and its AR2 plan has no batch. AR4a was demonstrated on invented documents whose rows *state* completeness, as the AR2 and AR3 tests do.
- **AR4a is a library.** No CLI command reaches it yet, and `collect_evidence` does not call it.
- **Left to AR4b:** step 5's publication authorization and attempt record; paths A and B themselves (the GraphQL mutation and the local commit and push); the post-publication verification; §9.3a. **Left to AR5:** the stop latch, budget reservation and a durable halt record. **Left to AR6:** the bot signature on the release manifest (`signature: not_signed_ar6_pending`). **Left to AR7:** the remote settings, and comparing the source `main` with the remote. Each is listed in `unavailable_checks` and never reported as passed.
- The renderer is a first, deterministic format for spans only. Tables, footnotes and annexes are not rendered.

**AR4b-1 status.** AR4b-1 adds §9.3 step 5 and the publication call of both paths, executable **in simulation only**. Production execution is denied by construction.
- **Authorization evidence** (`publication_execution_models`, version `publication-authorization/1`). It binds:
  - the attempt id, which is derived from the transaction and its next sequence number, never chosen;
  - the transaction, plan, batch and release manifest;
  - every proposed file and its digest;
  - the path, the base commit and the remote `main` as read at that moment;
  - the policy, the trust root and the publisher's key;
  - the STOP state, the quarantine, the limits and the budget reservation;
  - the check time and every check.
- **Check results.** Each check is `passed`, `failed` or `unavailable`, and unavailable is never passed. The decision follows from the checks alone, and the verifier seals the evidence. Evidence built or edited by a caller is refused, and so is evidence for another attempt or older than 120 seconds.
- **`authorize` checks everything itself, at the moment of the attempt:**
  - the AR4a `prepared` journal and its read-back;
  - the sealed plan and quarantine;
  - the trust root;
  - the FC7b approvals and revocations;
  - the bot publisher key;
  - the owner-signed limits;
  - the STOP/RESUME chain and the persistent stop latch;
  - a ledger reservation for exactly this transaction that covers the batch and one commit;
  - the remote head against the base;
  - the configured path and App identity;
  - on path B, the local commit's parent, paths, blobs and bot signature in the release namespace.
- **What stays unavailable.** The following cannot pass yet:
  - the AR1 gate verdict, which has no passing state;
  - FC7b's pending blockers (D6, D10, D11, the missing integration, an unpinned trust root);
  - the AR5 anchors of the control chain and the ledger;
  - the AR6 manifest signature;
  - the AR7 settings.

  Production needs every check passed, so it is denied. A simulation may waive exactly those, each listed in `waived`.
- **Attempt records** (`publication_attempts`). They are append-only and hash-linked, with one folder per transaction. `prepared_to_send` is written and synced **before** the mutation; after it comes exactly one of `published`, `refused` (provably nothing published) or `outcome_unknown`. Retries follow the last record:
  - after `published`, a retry is `unchanged` once recovery's `published_authorized` receipt names the sent commit, and `verification_required` until then (AR7c-10); nothing is sent again either way;
  - after a `prepared_to_send` with nothing following, or after `outcome_unknown`, a retry is `recovery_required`, and nothing is sent blindly.

  A STOP, a revocation or an unknown outcome sets the persistent stop latch, which only an AR5 owner resume will clear.
- **Simulation adapters** (`publication_sandbox`). A simulation waives the checks above, so its label is no boundary. It sends only through these two adapters. Each is proved before authorization, again before `prepared_to_send` is recorded, and again right before the mutation:
  - **Path A** uses exactly the in-memory `SimulatedGitHub`, checked by type identity. It is a slotted, final class, so an instance cannot swap its methods and a subclass is refused. Any other transport, a real client included, is refused before it is read or posted to.
  - **Path B** uses a `DisposableRemote`. `create_disposable_remote` makes it fresh, with no template, as the only entry of a private, empty sandbox. Before every use it is re-verified on disk:
    - no symlink or `..` in its name;
    - exactly its fixed configuration (bare, `denyNonFastForwards`, `denyDeletes`);
    - no hooks and no alternates;
    - the marker holds its random token.

  Any other path, a pre-existing repository included, is refused.
- **Path A** (`publication_path_a`). It builds one `createCommitOnBranch` with `expectedHeadOid` = the base. The mutation binds the repository, `main`, a headline naming the manifest digest, a body naming the transaction, plan and batch, and exactly the proposed bytes. The response is judged as follows:
  - a stale-head refusal is `refused`;
  - a well-formed commit with `main` reading as it is `published`;
  - anything else, including a lost response, is `outcome_unknown`.

  The module holds no transport. The only implementation is the tests' in-memory stub.
- **Path B** (`publication_path_b`, `lovspor.git_publish`).
  - The commit object is built from a separate index, so the clone's index and the AR4a read-back are untouched. It is signed in the `gpgsig` header by the caller's signer, in the release namespace, and validated before authorization.
  - It is pushed `<commit>:refs/heads/main` to an **absolute local `.git` path** only. The allowlist has no force, delete or mirror shape, no `+` refspec and no URL.
  - The result is judged from the remote `main` afterwards.

Limitations:
- **Production is disabled.** No GitHub transport, network remote or production signer exists. Real Prop. 31 L remains blocked upstream: the AR3 run halts on the unpinned trust root.
- **Unknown outcomes stop at `recovery_required`.** Resolving them from the remote history (§9.3a), post-publication verification (A7/B10), receipts and attestations are AR4b-2 and AR6.
- **The attempt folder and the stop latch are local.** Like the AR3 ledger, they prove neither that they were not withheld nor that the newest record was not replaced by an equally canonical one. Anchoring is AR5.
- **The budget reservation is only read.** Writing it atomically, reserving before the call and settling after verification are AR5.

**AR4b-2 status.** AR4b-2 adds §9.3a recovery from the remote history and post-publication verification for both paths, in simulation only. Production stays disabled, and recovery holds no send, push or execute.
- **Reading the remote** (`publication_remote`). The history after the transaction's base is read oldest first from the remote itself, never from the attempt records, an API answer or the local clone:
  - path A reads the in-memory `SimulatedGitHub`, standing in for GitHub's commit and activity records: parent, message, changed files, whether GitHub verified the signature and for which App, and the ref-update time;
  - path B reads the `DisposableRemote` bare repository's own objects and its reflog. The disposable remote now logs ref updates, and a push records the simulation clock.

  `main` that does not descend from the base (a root, a merge, an unreadable commit, more than 32 commits) halts as `halted_history_unverifiable`.
- **Integrity** (`publication_integrity`, §9.3a 2a). Every check is `passed`, `failed` or `unavailable`:
  - `ancestry`: one parent, the base;
  - `signature_class`: on path A, GitHub verified the signature for the pinned App; on path B, the bot key the root lists, in the release namespace, at the commit's stated time. A key revoked since is judged as if not revoked here, because the revocation carries no time;
  - `message`: the transaction's headline and body;
  - `files`: exactly the proposed paths, each with its SHA-256;
  - `manifest`: exactly one release file, named by its digest, binding this transaction's plan, batch, path and policy, and listing every other changed file;
  - the manifest's bot signature: AR6a, below.
- **Authorization** (§9.3a 2b) is classified separately, as a judgement from evidence and never a proof. The owner's revocation and control records are evaluated as of a moment, by keeping only those signed by then:
  - a key revoked in the trust root has no time, so the result is `authorization_unknown`;
  - the policy not holding at the runner's `prepared_to_send` time is `unauthorized`;
  - a missing attempt record or a missing remote event is `authorization_unknown`;
  - otherwise the policy is evaluated at the event and at ±300 seconds: holding at all three is `authorized`, at none is `unauthorized`, and anything mixed is `authorization_unknown`.

  The AR1 verdict, FC7b's pending blockers and the AR5/AR7 anchors are listed as waived and never passed.
- **Receipts** (`publication_recovery_models`, `publication_receipts`, version `publication-receipt/1`). They are canonical, append-only and hash-linked, and bind:
  - the transaction, attempt and manifest;
  - the commit, its parent and the path;
  - both verdicts with their checks and reasons;
  - the classification.

  They hold no time of their own, so recovering twice writes nothing. A receipt on record is re-derived, and one the remote contradicts is refused (`receipt_conflict`, latch set). Edited, reordered or truncated receipts are refused on read.
- **Outcomes** (`publication_remote_recovery`):
  - **nothing after the base:** `not_published`. An attempt left `prepared_to_send` or `outcome_unknown` is closed `refused`.
  - **integrity verified:** the commit is recorded as published, with a receipt and a `published` attempt record. It is never resent. `execute` returns `unchanged` when a `published_authorized` receipt names the sent commit (or names this transaction, with the attempt records gone), and `verification_required` for any other receipt (AR7c-10). It is counted once, through an idempotent AR3 ledger `commit` settlement that recovery plans and the caller appends.
  - **any authorization but `authorized`:** the latch is set.
  - **integrity failure** (`halted_integrity_failed`, or `halted_foreign_commit` for a commit not naming the transaction), **or any commit after ours:** the latch is set.

  Recovery runs under STOP and under the latch, and clears neither.
- **Races.**
  - **A moving remote.** `main` is read before the history walk and again after it, an empty walk included. A `main` that moved meanwhile gives `halted_history_unverifiable` (`remote_head_moved_during_read`); one that cannot be read the second time gives `remote_main_unreadable`. Either way there is no receipt, no attempt is closed, and the latch is set.
  - **Concurrent runs on one workspace.** Every execution (from authorization to its last record) and every recovery (from its first remote read through receipts, attempt records and the latch) holds `<workspace>/workspace.lock` by `flock`. A second holder is refused at once with `corpus_locked: workspace`, never queued, so it cannot deadlock; retried later, it finds the receipts already written.
  - **Lock ordering.** The workspace lock is a leaf: nothing takes another lock while holding it, and the AR4a clone lock is never taken under it.

Limitations:
- **The two reads of `main` bound the walk; they are not an atomic snapshot.** `main` can still move after the final read and before the receipt is written, and GitHub offers no read that pins it. A pinned or conditional read, or matching the activity API, is AR7. Until then a move after the final read is caught by the next recovery, as a foreign commit after ours.
- **The workspace lock is advisory and local.** It serializes processes that use it on one machine and one filesystem. It is not a distributed lock, and it does not stop the owner, who can write the private workspace directly.
- **The ref-update times are simulated.** On path A they are the endpoint's `now`; on path B they are the reflog written with the simulation clock. Reading GitHub's activity API, with its retention limits [A, verify], belongs to the production transport (AR7 and later).
- **Revocations in the trust root carry no time.** Any revoked key makes authorization unknown. Owner-signed, timed key revocations are AR5.
- **Receipts and attempt records are local.** Anchoring them is AR5. The ledger settlement is planned, not written.

**AR5a status.** AR5a adds durable, independently anchored control-plane state. It changes no AR1–AR4 behavior: the AR5 gates (`ar5_control_anchor`, `ar5_ledger_anchor`) stay unavailable until AR5 wires this evidence in.
- **Record families covered:**
  - `publication_attempts`, per transaction;
  - `recovery_receipts` and the `stop_latch`, per workspace;
  - the AR1b `budget_ledger`, per ledger;
  - the owner's `control_history`, per policy;
  - the AR3 `quarantine_ledger`, one canonical document.

  The workspace families are read through the existing readers. The caller holds the bytes of the other three and passes them in. The records stay the source of truth.
- **Control entries bind their signatures.** Each control entry is anchored as the record bytes together with the exact detached signature bytes, length-framed; a missing signature is framed as absent. Removing or replacing a signature therefore changes the head, and the state is no longer `verified`. Whether a signature is the owner's stays `verify_control`'s to judge: an anchored entry is never an authorized one.
- **Anchor contract** (`control-plane-anchor/1`, `control_plane_anchor_models`). One canonical anchor binds:
  - the family and its record schema;
  - the repository, and the scope with its kind;
  - the digest of the chain head, the record count and the last sequence;
  - the anchor's own sequence and the digest of the anchor before it;
  - `verification: verified`.

  It is deterministic and holds no record content.
- **Trust model.** An anchor counts only if an **anchor witness** outside the runner signed it:
  - **Its own role.** The witness key holds a new trust-root role, `anchor_witness`, in the namespace `lovspor-forarbeider-anchor` only. A key holding that role together with the owner's or the bot's is refused, and neither an owner nor a bot key can sign an anchor.
  - **Compare-and-swap.** The witness keeps one append-only chain per family and scope. It accepts an anchor only if it names the current head and the next sequence. It never replaces or removes an anchor, and never lowers a record count.
  - **Verification.** The verifier checks every anchor against the trust root: signature, role, revocation and validity window. Hashes alone authenticate nothing.
  - **Independence.** A witness located inside the workspace it anchors, or holding it, is refused (`store_not_independent`). A second file in the same workspace is never an anchor.
  - **The offline witness** (`OfflineAnchorWitness`) has its own private directory and its own key, which never enter the workspace. It writes each anchor as a temporary file, flushes it, then links it to its final name. Writers are serialized by an `flock` on the witness's own lock file.
- **Verification** (`control_plane_anchor.verify`):
  - The local chain must have canonical bytes and intact hash links (`local_invalid`).
  - The witness chain must be canonical, belong to this family and scope, be unbroken, never lower its count, and be witness-signed (`anchor_invalid`). An unreadable witness is `store_unavailable`.
  - A caller's pin of the newest anchor it has seen must still be in the chain (`anchor_rolled_back`).
  - Then the state is one of:
    - `unanchored`: there is no anchor, even if the family is empty. A missing anchor is never a clean history; `initialize` anchors an empty family explicitly, once, and refuses existing records that have no anchor.
    - `local_rolled_back`: fewer records than anchored (truncation, deletion, an older copy, a deleted stop latch, a withheld newest stop).
    - `diverged`: an anchored head the records do not reproduce (substitution, a rewritten chain, a forked writer).
    - `verified`: exactly the anchored records. Only this state is exposed, as `verified_state`.
    - `pending_anchor`: exactly one record more than anchored.
    - `unanchored_tail`: more than one record more than anchored.
- **Crash safety** (`durable_append`, for the workspace families). It holds the workspace lock, verifies, appends through the existing writer, re-reads the chain, then anchors. An interruption:
  - **before the append** leaves the state verified and unchanged;
  - **after the append, before the anchor** leaves `pending_anchor`, which only a retry of the same record completes;
  - **during the anchor update** leaves no partial anchor, so the state is `pending_anchor`;
  - **after the anchor, before the acknowledgement** leaves the state verified, and a retry is `already_applied`.

  `anchor_pending` anchors exactly one pending record. More than one halts.
- **Lock ordering:** clone lock (AR4a, never under the workspace lock), then the workspace lock, then the witness lock, which is a leaf. AR4's execution and recovery never take the witness lock.

Limitations:
- **The offline witness is not a production authority.** Whoever holds its directory can roll it back. Then:
  - a newer workspace shows as `pending_anchor` or `unanchored_tail`, never as verified;
  - a consistent rollback of both the workspace and the witness is caught only by a caller's pin kept elsewhere.

  An append-only production witness (for example a transparency log, or a protected remote) is AR7, together with a production signer for the witness key.
- **Existing AR4 records have no anchors.** They are `unanchored`, and adopting them needs an owner decision (AR5).
- **An anchored quarantine ledger cannot be succeeded yet.**
  - Once a quarantine ledger is anchored, anchoring a different one is refused (`diverged`).
  - A witness chain in which a second document follows the first is `anchor_invalid` (`quarantine_successor_unverified`), for both documents.
  - Initializing an empty ledger and anchoring the first document still work.
  - **Later integration (AR5).** A successor may be verified only when all of these hold:
    - the predecessor's bytes reproduce the anchored head;
    - AR3's `successor_findings(previous, current)` is empty;
    - every clearance it relies on was re-verified under the owner's signed exceptions.

    The proof must travel with the new anchor, so the verifier can check it.
- **The ledger, control and quarantine writers are AR5.**
- **Not in this PR:** wiring `verified_state` into the STOP/RESUME and budget gates, owner resume, and budget reservation and settlement (AR5).

**AR5b status.** AR5b connects the AR5a anchors to STOP/RESUME and adds owner-authorized recovery from a stop. Simulation only. Production stays denied: in production `ar5_control_anchor` is still unavailable until AR7 provides a production witness, and `ar5_ledger_anchor` (AR5c), AR6 and AR7 are unchanged.
- **Verified control state before authorization** (`publication_anchors`, check `ar5_control_anchor`):
  - The verifier itself verifies three families against the witness: `control_history` for the plan's exact policy, the `stop_latch`, and the transaction's `publication_attempts`.
  - Any state other than `verified` denies: missing, stale, rolled back, diverged, unavailable, or not independent. No simulation may waive this check.
  - Nothing the caller passes counts as verified. The verifier also reads the latch from the workspace itself, not only from the adapter.
  - **A STOP cannot be bypassed by offering older valid control records.** Once the STOP is anchored, withholding it is `local_rolled_back`.
- **Sealed evidence never outlives a later STOP.** `publish_authorized` accepts evidence while it is fresh (120 s), but under the workspace lock and before `prepared_to_send` it re-reads the state the evidence was issued against:
  - the latch in force is refused (`stop_latch_set`);
  - a latch transition since the evidence is refused (`authorization_stale:stop_latch`); the evidence binds `stop_latch_head_sha256`;
  - the owner records are verified again at the send time: a stop in force or a lapsed resume lease is refused (`stop_control:…`), and a control head other than the evidence's is refused (`authorization_stale:control_history`);
  - the three anchored families are verified again against the witness (`anchor:…`).
  - The latch is read once more right before the send. A refusal sends nothing and makes no network call. `execute` is unaffected: it authorizes fresh under the same lock.
- **Appends are anchored.**
  - Execution and recovery anchor every attempt record, receipt and latch transition they write.
  - A denial is recorded only while the attempts verify. When the witness is down nothing unanchorable is written, and the denial still stands.
  - A `prepared_to_send` that cannot be anchored is never sent.
  - A recovery first completes any record a crash left unanchored.
- **The latch is an auditable chain** (`<workspace>/stop-latch/NNNNNN.json`, `LatchEvent`):
  - Transitions alternate `set` and `cleared`, are hash-linked and are never removed or replaced. A `cleared` names the owner RESUME it rests on, and the evidence that the cause was resolved.
  - The AR4b-1 single-file latch reads as set for good, and nothing clears it.
  - Execution, recovery and the bot never clear the latch.
- **STOP** (`record_stop`):
  - The newest owner record must be a STOP in force that `verify_control` accepts.
  - The latch is set at once, even while the witness is down. The STOP record and the latch transition are anchored when the witness can.
  - A STOP that is only offered also denies, through `stop_control`.
- **Owner RESUME** (`resume`) clears the latch only when all of these hold:
  - the newest owner record is a RESUME that `verify_control` accepts and that leaves the policy `not_stopped` (it names the stop it resumes, in that stop's scope, within its lease, with no later stop);
  - it extends the anchored control history exactly;
  - it was signed after the latch was set;
  - the cause is resolved, by anchored attempts and receipts:
    - no attempt is left at `prepared_to_send` or `outcome_unknown` (an unknown outcome needs AR4b-2 recovery first);
    - every receipt is `published_authorized`;
    - an unverifiable history or a receipt conflict is never resolved here;
  - the `cleared` transition is anchored.

  Refused: bot keys, forged signatures, another policy, a stale sequence, a replayed older history, a revoked owner key, a RESUME signed before the latch, a down witness.
- **Ordering and crash safety.**
  - STOP, RESUME, execution and recovery all hold the workspace lock, so they never interleave. The second of two concurrent calls is refused (`corpus_locked: workspace`) and decides nothing.
  - An execution that holds the lock first completes. A STOP recorded after it denies every later execution.
  - The only lock taken under the workspace lock is the witness's, which is a leaf.
  - Crashes:
    - after the STOP's latch is set, before its anchor: still stopped, and a retry anchors it;
    - before the clearing: still latched, and a retry resumes;
    - after the clearing, before its anchor: denied (`stop_latch:pending_anchor`) until a retry completes it.

Limitations:
- **Withdrawal after a halt is AR5c with the owner.** A foreign commit, a failed integrity check or an unverifiable history is never resumed here.
- **The budget ledger anchor, reservation and settlement are AR5c** (see the AR5c status below).
- **A STOP that is neither offered nor anchored cannot be seen.** Its effect starts once it is offered or recorded.

**AR5c status.** AR5c anchors the budget ledger and settles every verified publication exactly once. Simulation only. Production stays denied: in production `ar5_ledger_anchor` is unavailable until AR7 provides a production witness; AR6 and AR7 are unchanged.
- **Durable ledger** (`publication_ledger`, `<root>/<ledger_id>/NNNNNN.json`, outside every workspace, shared by them): the AR1b entries, created once, never replaced or removed, anchored as the `budget_ledger` family, scope `<ledger_id>`. A ledger several workspaces share names its own witness (`BudgetLedger.witness`); each workspace keeps its own witness for its workspace families.
- **Consistency model.** Only a ledger whose chain reproduces exactly the witnessed head is read or extended. Every write: under the ledger lock, verify against the witness, judge the operation with `plan_entry` on that chain (next entry, `already_applied` for an exact retry, or a refusal), create the entry `O_EXCL`, read it back, anchor it. A crash between write and anchor leaves `pending_anchor`, which blocks the ledger until the **same** operation is retried: the retry proves the pending bytes are exactly what it would append and completes the anchor. A pending entry anything else wrote is never anchored.
- **Before a simulation publishes:** `ar5_ledger_anchor` verifies the durable ledger against the witness, never waived. `budget` reads only the durable ledger: a reservation for exactly this transaction and batch, covering its usage, within the owner-signed limits and daily caps (AR1b). A missing ledger is never zero usage. Another release's open reservation, from any workspace, denies (`ledger_settlement_pending`). `publish_authorized` re-verifies, under the workspace and ledger locks it holds until the send has been recorded, the ledger anchor and this transaction's exact open reservation (not cancelled or settled, this batch, covering its usage, within the caps verified now, no other open reservation); sealed evidence never outlives its reservation (`authorization_stale:reservation:<why>`), and a cancel during the interval is refused (`corpus_locked: ledger`).
- **Ledger-wide invariant: at most one open reservation.** A reservation is open until the ledger settles (`commit`) or cancels it. It may have been sent, so its outcome is unresolved for the whole ledger: while it is open no other release, from any workspace, reserves (`ledger_reservation_open`) or is authorized (`ledger_settlement_pending`). The rule reads only the witnessed ledger, under the ledger lock, never a workspace's records or a caller's flag.
- **Reservation** (`reserve`): the transaction's exact usage for the day, anchored; a retry is `already_applied`; a conflicting reservation, another open reservation, an exceeded cap or unverified limits is refused and writes nothing.
- **Settlement** (`settle`, from AR4b-2 recovery only): the workspace's whole receipt chain is read once and verified against the witness; the receipt settled is the chain's receipt with exactly the offered receipt's canonical bytes, never the offered object. It must name this transaction, its release manifest, its path and base, a pipeline commit whose parent is that base, and be the transaction's only published receipt in the chain (else `receipt_not_in_anchored_chain`, `receipt_<field>_mismatch` or `receipt_ambiguous`). It settles the single reservation under the same batch; the `commit` entry carries the batch's exact usage, the verified remote commit and the receipt's digest, and is anchored. A second settlement naming another commit or receipt is refused (`ledger_conflicting_settlement`). An API answer or an attempt record never settles. `published_authorization_unknown` and integrity failures are withheld: the reservation stays open and the latch stops the workspace.
- **Locks.** Workspace lock, then the ledger lock (`<root>/<ledger_id>.lock`, across workspaces and processes), then the witness lock (a leaf). Nothing holding the ledger lock takes a workspace lock; the clone lock is never taken under either. A second holder is refused at once (`corpus_locked: ledger`).
- **Crashes** (each a test): before the reservation (nothing written, denied); after its append, before its anchor (denied until the same reservation is retried); after the anchor, before the send (recovery: `not_published`, one send later); after the mutation, before the response (recovery settles once); after the receipt, before the ledger commit (the next recovery settles); after the ledger commit, before its anchor (the next recovery completes it); after the anchor, before the acknowledgement (the next recovery is `already_settled`, nothing more is charged).

Limitations:
- **Withdrawal after a halt and adopting pre-existing unanchored records remain open; quarantine successors: AR5d-4, below.**
- **A withheld settlement is resolved by the owner** (AR5b RESUME does not settle it); its reservation keeps counting against the day.
- **Settlement under revoked owner limits is refused**: the publication stays unsettled and spending stays blocked until the owner signs limits again.
- **One open reservation per ledger serializes publication**: reserve, publish, settle, then the next batch. An abandoned reservation (reserved, never sent) blocks the ledger until it is cancelled; an owner-authorized cancel is not implemented here (AR5d-3 adds it, below).
- **Workspace families shared one scope per witness** (`stop_latch` and `recovery_receipts` were scoped `workspace`, #1013): workspaces could not share a witness store for them. It failed closed (a collision is a rollback or divergence), and a shared ledger therefore names its own witness. AR5d-1 removes the collision (below); the ledger's own witness stays valid.

**AR5d-1 status.** AR5d-1 gives each publication workspace an anchored identity and anchors the workspace families in its scope, so independent workspaces can share one witness store (#1013). Simulation only. Production stays denied; AR5c's ledger, settlement and reservation rules are unchanged.
- **Identity contract** (`workspace-identity/1`, `workspace_identity_models`). One canonical, immutable record, `<workspace>/workspace-identity.json`:
  - a random 256-bit `workspace_id`, drawn once;
  - the `repository` and the publication `domain` (`forarbeider-publication`);
  - the version and the creation time.

  The path is not part of it. The scope of the workspace families is `workspace:` followed by the SHA-256 of the record's exact bytes, so the repository, the domain and the random id are bound into every anchor key.
- **Trust model.** The record is a name, never a credential. It counts only once the witness has anchored it, as the one record of a new family, `workspace_identity`, in that same scope (`control_plane_anchor.workspace_scope`). Requests carry no identity: the verifier reads the file and asks the witness. Refused, with `workspace_identity:<why>` in `ar5_control_anchor`, and nothing sent:
  - a missing file (`missing`);
  - a link, a shared or hard-linked file, or a workspace that is not private (`unsafe`);
  - unreadable or non-canonical bytes, another repository or domain (`unreadable`, `not_canonical`, `repository_mismatch`);
  - a well-formed record the witness never anchored, such as a caller's claim (`unanchored`);
  - an identity whose anchor is pending or rolled back at the witness (`pending_anchor`, `local_rolled_back`, …), or an unreachable witness (`store_unavailable`).
- **Establishing** (`workspace_identity.establish`), under the workspace lock, with AR5a primitives only: anchor the empty family in the new scope, write the file once (a flushed temporary file hard-linked to the final name, never replaced), then anchor it as the family's one record. A crash before the write leaves no identity (the orphaned empty anchor names a random scope nobody holds); a crash after it leaves `pending_anchor`, which denies until a retry completes it; a retry after success is `already_established`. Leftover temporary files are removed under the lock first; a leftover hard link makes the identity `unsafe` until then. Only an **empty** workspace gets an identity (`workspace_not_empty`), and an identity file the witness does not hold is never registered again.
- **Anchor isolation.** `stop_latch` and `recovery_receipts` (through `durable_append`, `publication_anchors`, STOP/RESUME, execution, recovery and the AR5c receipt binding) are anchored and verified in the identity scope. A latch set in one workspace never stops another on the same witness (tested both ways); STOP and RESUME read and write only their own workspace's latch, in its scope. Two things stay shared on purpose:
  - `publication_attempts` stays per transaction. A transaction is content-addressed, so two workspaces attempting one transaction meet in one chain: that is the exactly-once guard, not a collision.
  - `control_history` stays per policy: an owner STOP binds every workspace of the policy. The `budget_ledger` stays per ledger.
- **Copies and relocation.**
  - A moved workspace keeps its identity and its scope; the path never mattered.
  - A copy, or the identity file copied into an empty workspace, is the **same identity**, and an identity has **one exclusive writer at a time** (below). The witness's compare-and-swap lets only one history continue: once either copy advances (a writer claim, an attempt, a receipt, a latch), the other is `local_rolled_back` or `diverged` and never re-anchored. Each case is a test, including the copy publishing first.
- **One writer per identity** (`workspace_writer`, `workspace_writer_models`; review blocker on PR #1020). A copy has its own workspace lock, and attempts are scoped per transaction, so before this two copies could send two **different** transactions, each with its own reserved ledger and its own remote. Now every send first claims the identity's writer slot at the witness:
  - a new family, `workspace_writer`, in the identity scope: an append-only chain of `claim` (random `claim_id`, transaction, attempt, time, lease end) and `release` records, anchored empty by `establish` before the identity file is written;
  - `claim` requires the chain to be exactly the anchored one, the newest claim released or its lease (300 s) over, and time not running backwards; it appends the claim and anchors it through the witness's compare-and-swap. The anchored head is the fencing token: of two copies, one claim is anchored; the other is `anchor_head_moved`, `local_rolled_back` or `diverged`, whatever its transaction or ledger;
  - right before the send, `require_current` proves the claim is still the anchored head with at least 60 s of lease left; a takeover is only possible after the lease, so a writer taken over never begins a send;
  - the claim is released after the outcome is recorded, or when a check refuses before the send.

  Writer exclusivity is told apart from, and tested separately from: same-transaction exactly-once (the attempt chain), budget serialization (a reservation per transaction), and remote expected-head protection (authorization's `remote_head` check and the remote's own `expectedHeadOid`).

  Crashes: a claim appended but not anchored is `pending_anchor` and is anchored by the next claim; a claim anchored and never released holds every writer of the identity off until its lease ends, then exactly one claim takes over and the old holder is fenced (`local_rolled_back`); a release the witness missed is completed by the next claim. A removed writer chain is `local_rolled_back`, never restarted. No identity is regenerated.
  - Another workspace's identity substituted into a workspace compares its chains with the other workspace's anchors, and is refused as soon as they differ.
- **Legacy (pre-AR5d) workspaces and anchors.**

  | Case | Behavior |
  |---|---|
  | Workspace with no identity | denied (`workspace_identity:missing`); nothing is written or anchored |
  | Establishing on a workspace holding records, a latch or receipts | refused (`workspace_not_empty`); records, latch and legacy anchors untouched; no STOP is reset |
  | Legacy anchors (scope `workspace`) | readable only through `legacy_verdicts`, read-only; never consulted for authorization |
  | Legacy anchors copied under an identity scope | `anchor_invalid` (`anchor_foreign`): an anchor names its scope and is never reinterpreted |
  | Nonempty family under a new identity | `unanchored`; `initialize` refuses existing records, so nothing is silently re-initialized |

  AR5d-2 (below) decided that no populated legacy workspace is migrated. No anchors exist outside tests.
- **Concurrency** (real processes): four processes establishing one workspace make exactly one identity (the others are refused `corpus_locked: workspace` or confirm it); two workspaces anchoring latches through one witness at once both verify; two processes publishing different transactions from two copies of one identity at once send exactly once, and the other is refused `workspace_writer:<why>`. Lock order is unchanged: workspace, ledger, witness (a leaf). Establishing takes no ledger lock.

Limitations:
- **A new workspace is a new writer.** An empty workspace with a fresh identity has empty families: a latch set in another workspace does not bind it. Workspace-wide halts belong to the owner's policy-scoped STOP; whether a halt in one workspace should block new identities for the repository is an owner decision (AR5d-2).
- **The lease is a time bound, not a remote-side fence.** A send that begins with at least 60 s of lease left and outlasts it could overlap a takeover; the simulated remotes cannot check a fencing token. The expected-head check still refuses a second commit on one remote. A production remote and witness are AR7.
- **The offline witness can be rolled back by whoever holds it** (AR5a). A truncated identity history shows as `pending_anchor`, which denies; `establish` then completes the same identity, never a new one.
- **Migrating legacy workspaces is AR5d-2**, with the owner. Decided below: none is migrated.

**AR5d-2 status.** AR5d-2 closes legacy workspace admission without a migration mechanism. Simulation only; production stays denied.
- **Inventory.** No durable publication workspace, witness store or ledger exists outside tests:
  - no CLI or deployment reaches `publication_execute`, `publication_remote_recovery`, `publication_stop_resume`, `publication_ledger` or `workspace_identity`;
  - a search of the owner's machine (home directory, the external volume) found no `workspace-identity.json`, `stop-latch.json`, `stop-latch/`, `workspace-writer/` or `workspace.lock` outside pytest temporary folders;
  - the hosted droplet runs the MCP server only.

  Every legacy state (a workspace without identity, anchors under the literal scope `workspace`, historical attempts and receipts, the AR4b-1 `stop-latch.json`, pending anchors, quarantine and budget histories) is therefore a test fixture. **No migration framework is built.** If real legacy state appears, it stays denied until the owner decides.
- **Policy.**
  - A populated legacy workspace is never migrated, and its evidence is kept read-only.
  - New identities come only from `establish`, only for an empty workspace.
  - Historical records are never anchored under a new identity.
  - STOP, pending outcomes and open reservations are never cleared silently.
  - An ambiguous state stays denied.
- **`establish` completes the identity.** Step 1 now anchors every family of the new scope empty (`stop_latch`, `recovery_receipts`, `workspace_writer`; `workspace_identity.SCOPED`), while the workspace is locked and provably empty. Before this, a workspace given its identity by `establish` alone was denied `stop_latch:unanchored`: the families were anchored only by the test rig, through the raw `initialize` primitive.
- **Legacy evidence is never anchored as current** (`control_plane_anchor.legacy_evidence`, checked in `anchor_pending`, the one path that completes a pending record). Suppose an identity file is copied by hand next to legacy state. The legacy latch or receipt is then one record ahead of the new scope's empty anchor, so it reads as `pending_anchor`, just like a crash's record. Before this check, recovery or a durable append would anchor it: the copy took over the identity's latch, and the identity's own workspace became `local_rolled_back`. Now a record that the witness holds as a legacy head, under the literal scope, is refused (`anchor:legacy_evidence`) and stays pending, so the copy is denied. A legacy history that cannot be proved (unreadable, unsigned, unavailable) is never taken to mean there is none.
- **A workspace without an anchored identity is read-only** (`publication_anchors.identified`), whenever a witness is given:
  - a denied execution writes no attempt record and sets no latch. Before this, it appended a `denied` attempt and anchored it in the transaction's chain, which every workspace shares;
  - recovery is refused (`workspace_identity:<why>`) before it completes a pending record, writes a receipt or attempt, or anchors anything.

  An owner STOP is the one exception: `record_stop` still sets the latch locally (fail-safe; it can never be anchored there), and RESUME stays refused (`workspace_identity:missing`). Requests without a witness are AR4's: they anchor nothing.
- **Admission matrix.**

  | State | establish | execute / publish | recovery | STOP / RESUME | writer claim | ledger |
  |---|---|---|---|---|---|---|
  | Empty workspace | establishes; all families anchored empty | admitted | admitted | admitted | admitted | per ledger |
  | Populated, no identity (legacy) | `workspace_not_empty`; nothing touched | denied (`workspace_identity:missing`); nothing written | refused; nothing written | STOP sets the local latch; RESUME refused | refused | cannot settle (no anchored receipts) |
  | AR4b-1 `stop-latch.json` | `workspace_not_empty` | denied (`stop_latch_legacy_file`) | refused | refused | refused | n/a |
  | Identity copied by hand next to legacy records | not called | denied (pending or tail at the witness); the identity's own workspace still publishes | runs; the legacy record is never anchored | latch stays pending | `local_rolled_back` once the original claims | n/a |
  | Legacy anchors copied into an identity scope | n/a | `anchor_invalid` (`anchor_foreign`) | refused | refused | n/a | n/a |
  | Missing, corrupt, forged or unanchored identity | refused with its reason | denied | refused | RESUME refused | refused | n/a |
  | Another workspace's open reservation or attempts for the transaction | n/a | denied (`publication_attempts:local_rolled_back`); the ledger is unchanged | per remote evidence only | n/a | n/a | never cleared |

- **Not covered** (an owner decision, below): a legacy record that the witness **never** anchored is indistinguishable from a crash's record, if someone copies an identity file next to it by hand. Records carry no identity, so only a schema change could tell them apart. The effect is bounded:
  - a single such record can be completed under the copied identity;
  - from then on the identity's own workspace is `local_rolled_back`, and is therefore denied;
  - a latch so adopted only halts;
  - a receipt so adopted is re-derived from the remote by every recovery, and halts on conflict.

Owner decisions left open:
- whether to bind workspace records to their identity (a new receipt and latch schema), so that even legacy records the witness never anchored can be refused;
- what to do if a real legacy workspace is ever found: it stays denied until then;
- a repository-level halt for new identities (from AR5d-1).

**AR5d-3 status.** AR5d-3 lets the owner cancel an abandoned reservation, only on proof that nothing was ever sent, and keeps every withheld settlement withheld. Simulation only; production stays denied. Routine settlement stays automatic (AR4b-2 recovery, AR5c): nothing here asks the owner about a normal publication.

- **One reservation's states** (the ledger and the transaction's anchored attempts together):

  | From | Event | To | Who |
  |---|---|---|---|
  | none | `reserve` | open, never sent | automatic |
  | open, never sent | `prepared_to_send` anchored (under the workspace and ledger locks) | open, sent | automatic |
  | open, never sent | owner instruction and the proof below | **cancelled** | owner, AR5d-3 |
  | open, sent | recovery: `published_authorized` | settled | automatic (AR5c) |
  | open, sent | recovery: `not_published` | open, sent; a retried send is safe (the remote's expected head refuses a duplicate) | automatic |
  | open, sent | recovery: authorization unknown, integrity failed, revoked limits, receipt conflict | open, withheld; the latch is set | automatic halt |
  | open, withheld | an owner decision | not implemented here: design below. M14 slice 1 adds `account_withheld` for an unknown or unauthorized authorization ([ledger v2](forarbeider-ledger-v2.md)) | owner |
  | cancelled, settled | anything | terminal; never reserved again (AR1b) | — |

  **"Open, sent" never becomes "cancelled".** After a send begins, an unchanged remote proves nothing: the request may still be in flight, its response may be lost, or its process may have died after the mutation. A timeout, a lapsed lease or a missing answer is never evidence of nonpublication. Such a reservation is resolved by recovery, and a retried send if need be.
- **Trust boundaries.**
  - Trusted: the owner key (control namespace, owner role, trust root) and the witness (AR5a).
  - Verified here, never trusted: everything the caller passes, every workspace record (attempts, receipts, writer claims, identity), the ledger and the remote.
  - **The authoritative attempt history** (review fix): a transaction reserved in a ledger has one attempt history, anchored on the ledger's witness, the witness that anchors its reservation (`publication_anchors.attempts_witness`). A workspace that keeps its own witness for its own families (identity, latch, receipts, writer, control history; AR5c) still anchors the transaction's attempts there. A send begins only once its `prepared_to_send` is anchored on that witness (AR4b-1), so a writer that cannot anchor there, because the witness is unavailable or because it names another one, never sends. The cancellation reads the same history: nothing a caller names about witnesses is compared, and a substituted ledger witness holds no anchored ledger, so step 7 refuses.
- **The proof** (`publication_cancel.cancel_reservation`), all read under the workspace lock, then the ledger lock, then the witness (a leaf), and held until the last write:
  1. the workspace identity is the anchored one (AR5d-1);
  2. the instruction verifies (below) and binds this repository, ledger, transaction, batch, path, base and identity scope;
  3. the transaction's attempts are read on their authoritative witness, the ledger's (above), where every sender of the transaction, on whatever witness its own families are kept, must anchor its `prepared_to_send` before sending;
  4. the transaction's attempts verify against that witness and hold no `prepared_to_send`, `outcome_unknown` or `published` (`cancel:send_initiated:<state>`); their head is the one the owner signed. A copied workspace, or another workspace, on any witness, that began a send, is `local_rolled_back` or `diverged` there (`cancel:anchor:publication_attempts:<status>`);
  5. no receipt for the transaction is in the anchored receipt chain (`cancel:receipt_on_record`);
  6. no writer of the identity can be live: the writer chain verifies, and its newest claim is released or lapsed (`cancel:workspace_writer:claim_held`). The lapse only shows that the writer can no longer begin a send; step 4 shows that none began;
  7. the ledger verifies against its witness; its head and the reservation's bytes are the ones the owner signed; the reservation is open and names this batch (`instruction_stale:ledger_head`, `instruction_reservation_mismatch`, `reservation_not_open`);
  8. the remote `main` is the base, read before and after the walk (`cancel:remote_advanced`, `cancel:remote:<why>`).
- **Writes.**
  1. A `refused` attempt record carrying `reservation_cancelled_by_owner` and the instruction's digest, anchored for the transaction. It is the durable decision and a fence: `execute` returns `refused`, and `publish_authorized` refuses (`reservation_cancelled`), without sending.
  2. The AR1b `cancel` entry, appended and anchored through the ledger's own write path.

  `publication_ledger.record` now refuses a `cancel` (`ledger:cancel_needs_owner_instruction`). The cancellation clears no latch and no STOP, settles nothing and permits no publication.
- **Owner instruction** (`ReservationCancellation`, namespace `lovspor-forarbeider-control`, its own record type and domain):
  - Binds: the operation (`cancel_abandoned_reservation`), repository, ledger id, transaction, batch, path, base commit, the reservation entry's SHA-256, the ledger head's SHA-256, the attempts head's SHA-256 (or none), the identity scope, a reason, an instruction id, the signer, `signed_at` and `valid_until` (at most 24 hours later). There is no wildcard.
  - Refused: an unlisted key, a bot key (it cannot hold the namespace), another namespace, a STOP or other record offered in its place, expired, signed after the check time, valid for more than a day, or bound to anything else.
  - Stale: evidence that changed after signing (ledger head, attempts head).
  - Replay: the same instruction completes or finds its own cancellation (`already_cancelled`). Another instruction for a cancelled reservation is refused. An instruction cannot apply elsewhere: it binds one reservation, and a cancelled release is never reserved again.
- **Races.**
  - Send against cancellation, in-process and across processes, from this workspace, from another on the same witness, or from one on its own witness sharing the ledger: both hold the workspace lock (same workspace) or the ledger lock (shared ledger) from their first check to their last write. The second is refused (`corpus_locked`); then it finds the first one's records (a cancellation fences the send; a begun send refuses the cancellation).
  - Sealed evidence issued before a cancellation never sends (the fence, then AR5c's reservation recheck).
  - Copied identities: step 4 above, and AR5d-1 writer fencing.
  - **Remote mutation between the check and the cancel entry.** Only a send of this transaction could publish it. Every send anchors `prepared_to_send` first, under the ledger lock this cancellation holds, and step 4 proved that none exists. So no request for it exists anywhere, and none can start once the reservation is cancelled. A foreign commit in that interval is not this transaction's: the next recovery halts on it. No atomic remote read is needed, because no sender exists.
- **Crash matrix** (each a test, both paths). In every case nothing is sent before the retry, the retry ends `cancelled` or `already_cancelled`, and there is exactly one decision record and one anchored `cancel` entry.

  | Crash point | State left | Retry |
  |---|---|---|
  | during the remote verification | nothing written | proves again, cancels |
  | after the decision record, before its anchor | attempts `pending_anchor`; a send is denied | completes the anchor, cancels |
  | after the anchor, before the ledger entry | the reservation is still open, and the fence stops every send | appends the entry |
  | after the ledger entry, before its anchor | ledger `pending_anchor` | completes it (the same operation) |
  | after the anchor, before the acknowledgement | done | `already_cancelled` |

- **Withheld settlement: unchanged, and never cancelled.** A transaction that was published, or whose outcome is unknown, is refused by step 4 or 5. Its reservation stays open, so it keeps counting against the day, and the latch keeps the workspace stopped:
  - `published_authorization_unknown`;
  - an integrity failure;
  - revoked owner limits (nothing can be appended under unverified limits, a cancel included);
  - a conflicting receipt;
  - an unknown remote outcome.

  The four facts stay apart:
  - A, what happened remotely: the receipt;
  - B, whether it was authorized: the receipt's classification, never rewritten;
  - C, budget: the open reservation;
  - D, further publication: the latch and STOP.

  No owner signature relabels B.
- **Why exceptional accounting is a design, not code.** Closing a withheld reservation means recording budget consumed by a publication that was not proved authorized. The v1 ledger can say this only as a `commit`, which `verify_ledger` reads as a routine settlement (`settled`). A reader of the ledger alone could not tell an owner exception from a verified, authorized publication. The entry also cannot name the owner instruction: every field is in the canonical bytes, so adding one changes every entry. Revoked limits are worse: each entry binds the limits' digest, so new limits make the whole ledger fail replay (`ledger_limits_mismatch`). **Bounded proposal (ledger schema v2, owner decision):**
  - a `consume` operation, distinct from `commit`, naming the receipt's digest, its classification as recorded, the owner instruction's digest and the basis `owner_exception`. It closes the reservation at the batch's exact usage, and `verify_ledger` reports it apart from settled usage;
  - an owner instruction `account_withheld`, bound like the cancellation to one receipt and one reservation, which neither relabels authorization nor clears a latch;
  - RESUME unchanged: an unknown or unauthorized receipt still blocks it until a separate owner decision (acknowledge, or a resolution citing a completed forward-only withdrawal; the withdrawal alone resolves nothing);
  - ledger succession under new limits: a new ledger whose first entry names the predecessor's head and carries its open reservations over;
  - (no longer needed: the review fix anchors every reserved transaction's attempts on the ledger's witness, which makes every begun send of a shared ledger visible wherever it is cancelled.)

**M14 status (ledger v2), slices 1 and 2.** Owner decision 4 approved the bounded proposal above. Slice 1 (merged, #1216) implements `consume` and `account_withheld`; slice 2 (merged, #1226, `fcbc52cf`) implements ledger succession. M14 is complete. Simulation only; production stays denied. The schema, the replay and migration semantics, the witness-facing contract and the interface M9 needs are in [`forarbeider-ledger-v2.md`](forarbeider-ledger-v2.md).
- **v1 history is preserved.** v1 entries keep `schema_version: 1` and their exact bytes. A v2 entry (`ConsumeEntry`) fixes its own operation, and a ledger may mix the two schemas. The witness still anchors the `budget_ledger` family as opaque digests.
- **`consume`** names the receipt's digest, its classification as recorded (`published_authorization_unknown` or `published_unauthorized`), the commit, the owner instruction's digest and the basis `owner_exception`. It closes only an open reservation, at exactly the reserved amounts. `verify_ledger` reports it as `consumed`, apart from `committed`, and every budget sum still counts it: the planner and `release_gates`. Duplicate consumptions, settlement after consumption, consumption after settlement and reservation after consumption are refused.
- **`publication_withheld.account_withheld`** is the only writer: `record` refuses a `consume`. It verifies the owner-signed `WithheldAccounting` under the workspace and ledger locks and binds it to the repository, ledger, transaction, batch, path, base and identity scope. It proves that the signed receipt is the anchored chain's bound, sole published receipt, with the signed classification and commit, and that the signed reservation and ledger head are current. A crash is completed only by the same instruction, which must still be valid. A pending entry proves nothing: the whole proof runs again, against the witnessed chain before the entry. After expiry the entry stays pending and the ledger fails closed.
- **A consumed withheld publication halts the whole ledger** (`ledger_withheld_unresolved`): no release from any workspace is reserved or authorized. The latch is workspace-scoped and the ledger is shared, so this keeps §9.3a. The resolving owner decision (acknowledge, or withdraw forward-only) is not designed yet and is the only thing that may lift the halt.
- **The four facts stay apart.** The receipt and its classification are untouched. The latch stays set and RESUME refuses exactly as before. Nothing is authorized.
- **Slice 2: succession under new owner-signed limits** (`publication_succession.succeed`, the only writer):
  - **Seal.** A terminal v2 `seal` in the predecessor names the one successor and the new limits' digest and binds the chain's own limits. After it the predecessor plans nothing and is never verified evidence (`ledger_sealed`), even under its old limits, so it never authorizes spending again.
  - **Genesis.** The successor's first entry carries exactly what the predecessor's books hold:
    - open reservations as their original v1 entries, so the digests owner instructions sign are unchanged;
    - per-day `committed` and `consumed` usage;
    - closed releases;
    - unresolved withheld releases, which keep the successor halted (`ledger_withheld_unresolved`).

    Lower new limits are therefore judged against the carried usage. A carried reservation settles, is cancelled or is consumed in the successor.
  - **Lineage** (`publication_lineage`). Every reader of a successor recomputes its genesis from the predecessor, verified on its witness, recursively. A fork, a tampered genesis, an unsealed predecessor, and a rolled-back or substituted predecessor are refused.
  - **Crashes.** Every crash boundary between seal, successor scope and genesis leaves a state the witness names, spends nowhere and is completed only by the same succession, to the same bytes. While a seal names the successor, it takes no first entry but its genesis, empty or not, and a pending first entry is never anchored. A pending seal completes at its own time and UTC day, also after midnight. Completing a pending reservation runs the open-reservation and withheld-halt checks, carried state included.
  - **STOP.** The successor is read on the predecessor's witness, where the owner's control history lives, so a STOP binds it.
  - **Unchanged:** the witness contract and the M9 interface. No acknowledge, resolution, withdrawal or RESUME change is made.
- **Remaining:** integrity failures stay withheld (not in the bounded proposal). The owner decision that resolves a withheld release is open. A pending entry stranded by an expired instruction blocks its ledger, succession included. Ledger identity stays runner configuration. Production prerequisite (M9/M15 dependency, not an M14 slice): before production GO the active ledger identity is bound, independently of the runner, to authorized lineage, so a runner-selected fresh ledger can neither reset budgets nor bypass inherited halts. Details: [`forarbeider-ledger-v2.md`](forarbeider-ledger-v2.md) §7.

Limitations and remaining blockers:
- **Closed by the review fix: a sender on another witness.** Before it, AR5c let a workspace anchor a reserved transaction's attempts on its own witness, so a cancellation on the ledger's witness could not see that sender's `prepared_to_send` (reproduced red: an in-flight send from such a workspace was cancelled). The attempts now live on the ledger's witness; the earlier mitigation (`cancel:ledger_witness_not_workspace_witness`, an owner confirmation of the topology) is removed. Residual: a sender that bypasses `execute` altogether and talks to the remote directly is outside every AR5 control; its publication after a cancellation is never settled and sets the latch (tested).
- **Trusted, not proved:** the witness. One that drops or forks a family's anchors (AR5a: whoever holds the offline store can roll it back) could hide a `prepared_to_send`; a production witness is AR7.
- Withheld settlements, revoked limits and ledger succession stayed blocked until the owner decided on the v2 design (owner decision 4; implemented as M14, see its status above).
- The decision record lives in the canceller's workspace. The ledger's `cancel` entry does not name the instruction (v1 schema).
- Not in this PR: a global halt, owner cancellation of a sent reservation, quarantine successors, AR6 and AR7.

**AR5d-4 status.** AR5d-4 adds anchored, independently re-provable successors of the AR3 quarantine ledger. Simulation only; production stays denied; nothing clears a quarantine automatically.

- **Before.** AR5a anchors the ledger as one document (`quarantine_ledger`). A changed document is `diverged` and can never be anchored; a signed anchor over another document is `anchor_invalid` (`quarantine_successor_unverified`). That family is unchanged: an old anchor never authorizes a changed document.
- **New family** `quarantine_succession` (`forarbeider_quarantine_succession/1`, scope = ledger id), anchor schema unchanged (`control-plane-anchor/1`). Its records are `QuarantineSuccession` entries in `<root>/<ledger_id>/NNNNNN.json`, created once (AR5c storage primitives), linked by the digest of the entry before. Each entry carries:
  - the predecessor's digest (and, for a first entry continuing a `quarantine_ledger` document, that document);
  - the successor document and its digest;
  - the exact signed owner exceptions and revocations it relies on (record bytes and detached signature), the policy digest they were judged under, and the judgement time.
- **The proof of one transition** (`quarantine_succession.transition_reasons`), replayed by every reader and by the writer before it writes, with the real AR3 engine:
  1. the predecessor's digest is the one named; both documents are canonical AR3 ledgers;
  2. `successor_findings` is empty: no record dropped, no history rewritten, no exclusion dropped (AR3 has no justified removal, so none is accepted);
  3. the named policy is one the reader holds, by digest (`policy_unavailable`);
  4. `verify_exceptions` re-verifies every carried exception and revocation against the **reader's** trust root at the judgement time; a signature failure fails the proof (`exception:quarantine_exception_untrusted`), so a key revoked later fails every later read;
  5. every new `cleared` event names a carried, verified clearance that `clears` the record as it then stood (policy, version, evidence, target); every new exclusion names a verified exclusion of that document (`unjustified_clearance`, `unjustified_exclusion`);
  6. the successor is a fixed point of `settle` under exactly those exceptions (`not_settled_under_the_verified_exceptions`): a stored `cleared` without a verified clearance is never accepted;
  7. time does not run backwards (`clock_regressed`, `event_after_the_judgement`).
- **Genesis.** A first entry either starts from the empty ledger, which requires that `quarantine_ledger` holds no document for the scope (verified empty or unanchored), or continues the document anchored there, which must be `verified` with exactly that document. A document anchored there after the chain began breaks the chain (`genesis:quarantine_ledger:local_rolled_back`): it is never silently adopted, and anchored history is never discarded.
- **Reading** (`read_quarantine`): the chain must be `verified` against the witness (a pending entry is untrusted), the genesis must agree, every transition is replayed. Anything else refuses (`quarantine_succession:<why>`).
- **Writing** (`append_successor`), under the store lock (a leaf above the witness lock; no workspace or budget-ledger lock is taken):
  1. read and verify the chain; anchor an unanchored, empty chain empty first;
  2. the caller's expected predecessor must be the verified head (`predecessor_not_the_anchored_head`): one successor per anchored predecessor; the same successor again is `already_applied`;
  3. prove, create (`O_EXCL`), anchor; the witness's compare-and-set refuses a competing anchor.
- **Crash and race matrix** (each a test):

  | Case | Result |
  |---|---|
  | crash before the create | nothing written; retry `appended` |
  | crash after the create, before the anchor | `pending_anchor`: readers refuse; a different successor or another time is `pending_entry_is_another_successor`; the exact retry `completed`, then `already_applied` |
  | two processes, two successors of one predecessor | exactly one `appended`; the other `corpus_locked: ledger` or `predecessor_not_the_anchored_head` |
  | a copied store adds a competing successor | `anchor:local_rolled_back` |
  | witness unavailable | `anchor:store_unavailable`, nothing written; readers refuse |
  | witness rolled back | readers refuse (`anchor:pending_anchor`) |
  | local entry deleted, edited or truncated | `anchor:local_rolled_back`, `anchor:local_invalid`, `store:ledger` |
  | an entry the witness signed but whose proof fails | `entry_<n>:<reason>` on every read |
  | a fresh process with only the files, the witness and the trust root | proves the same head |

Limitations:
- The witness is trusted, not proved (AR5a): one that drops or forks anchors could hide a successor; a production witness is AR7.
- The writer needs every policy the chain's entries name, to replay them (matched by digest, never trusted).
- No AR3 path removes a quarantine record, so no justified removal exists; an owner decision would be needed to add one.
- `run_quarantine` still takes the previous ledger's bytes from its caller, for independent AR3 use; the publishing pipeline reads quarantine only through `read_quarantine` since the AR5 integration gate (below).
- A global halt, AR6 and AR7 are not in this PR.

**AR5 integration gate status: partial integration, AR5 is not complete.** The publishing pipeline no longer trusts a caller's quarantine *ledger bytes*: it reads the head of an anchored AR5d-4 chain, and every anchor is verified under the request's one trust root. It does **not** yet know *which* anchored chain is the publication's: the caller still names the chain, so a properly anchored foreign chain can still be substituted in simulation (#1037, open, blocked on AR7). Simulation only; production stays denied; no flag is enabled.

- **Before.** The planner, AR4a preparation and authorization accepted any `QuarantineEvidence` carrying the in-process `quarantine_assessment` seal. `run_quarantine` issues that seal over whatever ledger bytes its caller offers, so neither the AR5d-4 chain nor its witness was ever required. Reproduced on `7fbfedae`:
  - a document the anchored chain quarantines was sent (paths A and B);
  - a pending successor was ignored;
  - evidence issued before a successor was spent after it;
  - a witness authority under a second trust root was accepted.
- **Adapter** `publication_quarantine` (no change to AR3, the planner or the metrics):
  - `witnessed_quarantine` reads the head only through `read_quarantine` (the chain is `verified`, its genesis agrees, and every transition is replayed). It then verifies the head entry's carried owner exceptions **now**: `clock_regressed`, `exception:<halt>` (e.g. a signing key whose window has since closed), and `clearance_not_current` (`settle` is not a fixed point now: lapsed or revoked).
  - `plan_witnessed` refuses a caller ledger (`caller_ledger_refused`). It runs AR3 on the anchored head with the head's exceptions and those offered. It plans only when the run leaves the head unchanged; otherwise it returns `successor_required` with the successor and the material for `append_successor`. A lapsed clearance is reinstated through that successor, never honoured.
  - `prepare_witnessed` runs AR4a only after that binding holds now.
  - `quarantine_reasons` binds the sealed assessment's and the sealed plan's quarantine digests to the anchored head's set, and the head's policy digest to the plan's policy.
- **Authorization.**
  - New check `ar5_quarantine_anchor`: never waivable in simulation; in production `unavailable` (`quarantine_anchor_production_witness_ar7_pending`).
  - It reads the chain on the ledger's witness, when the ledger names one, as the attempts are (AR5d-3).
  - `trust_root` also requires the witness authority's root to be the request's (`anchor_trust_root_not_the_requests`).
- **Before the send** (`_still_current`, under the locks):
  - the trust roots are the evidence's (`authorization_stale:trust_root`);
  - the anchored head is still the evidence's (`authorization_stale:quarantine:<why>`).
  - The chain's lock is held from the authorization to the outcome record. Lock order: workspace, budget ledger, quarantine chain, witness. `append_successor` takes only the last two, so no successor is anchored between the final check and the send, and no send starts while a successor is written (`corpus_locked: ledger`).
- **Forged control records** (found by the gate's audit, reproduced on `7fbfedae`):
  - **#1027.** `publication_anchors.settle` anchors a pending latch `cleared` event only on proof (`clearing_reasons`):
    - it names the newest record of the request's owner control history;
    - that history verifies at the clearing's time as a RESUME that leaves the policy not stopped;
    - that history is itself anchored;
    - the RESUME was signed after the `set` it clears.
    A hand-written clearing stays `pending_anchor`, so recovery and `resume` never adopt it and the send is denied.
  - **#1028.** The cancellation resume path accepts its decision record only when it directly follows the attempts head the owner signed, with no `prepared_to_send`, `outcome_unknown` or `published` before it (`cancellation_record_not_the_owners`).
  - **#1029.** The owner's control history is verified and anchored on its authoritative witness: the ledger's, when the ledger names one (`control_authority_of`), as the attempts are (AR5d-3). A STOP recorded from any workspace sharing the ledger binds every other one, and a workspace on another witness that withholds the head is denied (`control_history:local_rolled_back`).
    - Default chosen for the owner to confirm or reject in review. The alternative, one pinned control witness per repository, needs AR7's pin.
- **Bootstrap.** Each operation is explicit and runs once; none adopts or resets a history.
  - `initialize_quarantine` anchors one ledger's empty chain, explicitly and once.
  - It refuses entries on disk, an anchored chain (`already_anchored`) and a document anchored under `quarantine_ledger` (`genesis:quarantine_ledger:<status>`); such a document is continued by the first `append_successor`.
  - Without it, readers refuse `anchor:unanchored`: a fresh deployment cannot publish until the owner bootstraps.
  - `publication_anchors.initialize_attempts` anchors one transaction's empty attempts on their authoritative witness (the ledger's, AR5d-3). Records on disk or an anchored chain refuse it.
  - `publication_ledger.initialize_ledger` anchors one budget ledger's empty chain on its witness. Entries or an anchored ledger refuse it.
  - `publication_anchors.initialize_control` anchors one policy's empty control history on its authoritative witness. Any anchored chain refuses it. `sync_control` then anchors the owner's records.
  - The test rig now bootstraps through these operations.

| Component | Authority | Verified at | Failure mode | Tests | Status |
|---|---|---|---|---|---|
| Quarantine membership | AR5d-4 chain on the ledger's witness, owner exceptions re-verified now | `plan_witnessed`; `authorize` (`ar5_quarantine_anchor`); `_still_current` | refuse or deny; `successor_required` | `test_forarbeider_quarantine_integration` | fixed here |
| Planning and batch preparation | the anchored quarantine head | `plan_witnessed`, `prepare_witnessed` | `successor_required`; refuse, nothing staged | `test_forarbeider_quarantine_integration` | fixed here |
| Quarantine source identity | the engine-selected AR7a log for the repository and `publication_quarantine` (AR7b-2), and the quarantine ledger its owner-signed v2 bootstrap names (AR7b-3) | `plan_selected`, `prepare_selected`; `authorize` (`ar7_quarantine_source`); `same_source` in `_still_current` and again after `prepared_to_send`, then the send under the selected log's store lock and `unproven_at_send` after it | deny; `authorization_stale:quarantine_source:<why>`; a move during the send latches (`quarantine_source_unproven_at_send:<why>`); recovery `unknown` or `conflicting` (latch) | `test_forarbeider_quarantine_source`, `test_forarbeider_publication_source`, `test_forarbeider_source_send_race`, `test_forarbeider_ledger_identity` | **fixed in simulation by AR7b-2 and AR7b-3 (see its status below); the raw AR5 `plan_witnessed`/`prepare_witnessed` still trust their caller and are no publication authority** |
| Anchor trust root | the request's trust root | `authorize` (`trust_root`); `_still_current` | deny; `authorization_stale:trust_root` | same | fixed here |
| Plan, policy approvals, limits | owner signatures, trust root | `authorize` | deny | `test_forarbeider_publication_execute` | existing |
| STOP/RESUME, latch | owner records anchored on the ledger's witness; latch anchored, a clearing only on an anchored owner RESUME | `authorize`, `_still_current`, `settle` | deny; latch; clearing `pending_anchor` | `test_forarbeider_publication_stop_resume`, `_stale_authorization`, `_forged_control_records` | #1027 and #1029 fixed here |
| Workspace identity, writer | anchored identity and writer chain | `authorize`, `claim`, `require_current` | deny; refuse | `test_forarbeider_workspace_identity`, `_workspace_writer` | existing |
| Attempts, receipts | anchored on the ledger's witness (AR5d-3) | `execute`, recovery | `recovery_required`; latch | `test_forarbeider_publication_remote_recovery`, `_recovery_races` | existing |
| Budget ledger | durable, anchored | `authorize`, `_still_current` | deny | `test_forarbeider_publication_ledger` | existing; ledger identity unbound to limits: ledger v2 |
| Cancellation | owner instruction and proof; a resumed decision bound to the signed head | `cancel_reservation` | refuse | `test_forarbeider_reservation_cancellation`, `_cross_witness_cancellation`, `_forged_control_records` | #1028 fixed here |
| Bootstrap | the owner's explicit operation | `initialize_quarantine`, `initialize_attempts`, `initialize_ledger`, `initialize_control` | refuse any existing history | `_quarantine_integration`, `_forged_control_records` | fixed here (quarantine, attempts, ledger, control history) |

Remaining gaps, classified:
- **Fixed here:** #1027, #1028 and #1029 (above), and the bootstrap of every family: quarantine, `publication_attempts`, `budget_ledger` and `control_history`.
- **Owner confirmation:** #1029's witness choice (the ledger's) is a default, to be confirmed or rejected in review.
- **#1037, quarantine source identity: open, an AR7 dependency.** The owner chose an owner-signed `PublicationSourceBinding v1` (not ledger v2), then confirmed the stop: the missing pin is an AR7 contract, not a guard to work around in AR5. No anchor v2, pin store or binding is implemented here.
  - **What stays possible, in simulation only.** A second quarantine chain, initialized and anchored on the same witness under the same repository and trust root, passes `plan_witnessed`, `prepare_witnessed`, `ar5_quarantine_anchor` and the check before the send, and the batch is published although the publication's own chain quarantines a document of it. Nine strict `xfail` reproductions in `test_forarbeider_quarantine_source` pin this (paths A and B; one workspace and both shared-ledger configurations; planning, preparation and the send). Each turns the suite red the moment a binding lands.
  - **Why production cannot publish through it.** `Production` carries no transport, remote or signer. Its authorization is denied (`ar5_quarantine_anchor` is `unavailable`, `quarantine_anchor_production_witness_ar7_pending`, and never waivable), and `publish_authorized` refuses any non-`Simulation` environment (`production_execution_disabled`) before the final check. No CLI command, workflow or `sync.yml` step calls the publication pipeline, and `PublicationSettings.source` is fixed at `unverified_ar7_pending`. `test_production_never_sends_through_a_foreign_chain` substitutes the foreign chain under `Production()` in every legitimate configuration: denied, the remote unchanged.
  - **Why an identifier binding would be a sham.** Every anchor is accepted when any key holding `ANCHOR_NAMESPACE` in the trust root signed it (`control_plane_anchor`, the anchor signature check), and anchors are deterministic. So a second witness store under the same key and root anchors a chain with the publication's own ledger id and other content, and both verify (`test_a_chain_id_alone_never_identifies_the_source`). The legitimate multi-witness configurations are exactly such stores. A signed binding of ids, or a binding anchored on whichever witness the caller names, would therefore be satisfied by a substitute, or rolled back to an older binding on a fresh store.
  - **Minimal bootstrap contract (proposed, not implemented):**
    1. **One designated binding authority.** The trust root gives a dedicated witness key the new namespace `lovspor-forarbeider-binding-anchor` (no change to the trust-root format, only a new namespace on one signer line). The same trust as AR5a: this key keeps exactly one history and never serves a second store. Workspace witnesses keep their own keys and stores, so multi-witness setups stay legal.
    2. **The record.** `PublicationSourceBinding v1`, owner-signed (owner role, its own namespace `lovspor-forarbeider-source-binding`). It names: repository, publication domain, `policy_id` and the policy digest, the budget ledger id, the quarantine ledger id, `sequence`, the previous binding's digest (none for the first), `signed_at`, `valid_from` and `valid_until`.
    3. **Anchoring.** Family `publication_source_binding`, scope = the repository (never an id the caller picks), anchored only under the binding namespace. `initialize_binding` is the owner's explicit one-time operation and refuses any anchored or on-disk history. A change is the owner signing sequence n+1 over the head's digest, appended under the witness's compare-and-set. Readers trust only the verified head: pending, rolled back, diverged, expired or not-yet-valid denies. Nothing resets or adopts a history.
    4. **One authority for the bound families.** The budget ledger and the quarantine chain the binding names must be verified on the binding authority (with the attempts and control history, which already follow the ledger's witness). Without this, the same-id substitute above still passes.
    5. **Where it is checked.** `plan_witnessed`, `prepare_witnessed`, authorization (a new, never-waivable `ar5_source_binding`, its head digest sealed into the evidence) and the final check before the send (`authorization_stale:source_binding`). The checks: the binding names the settings' repository, the plan's policy, `request.ledger.ledger_id` and the source's `ledger_id`, and the ledger and chain are anchored on the binding authority. Any other source, or another budget/quarantine pair, is refused. No per-publication manual approval.
  - **Owner decisions (second round):** (a) a dedicated binding witness with an independent, trusted pin of its history; "one key, one store" alone is not enough, the bootstrap is explicit, and a second store under the same key is detected. (b) Yes: the binding, the budget ledger and the quarantine succession are verified on the binding authority, and workspaces keep their own witnesses. (c) Owner namespace `lovspor-forarbeider-source-binding`, witness namespace `lovspor-forarbeider-binding-anchor`. A pin kept next to the witness, or an operational assumption, does not count.
  - **Stopped: AR5 has no independent, durable, updatable pin.** Evidence:
    - `AnchorPin` is "the newest anchor a caller has seen". The caller holds and passes it, and no execution path supplies one.
    - `ENGINE_TRUST_ROOT_SHA256` is the only pin independent of the request. It is a constant updated by an owner-merged release, fit for static data but not for a witness history that grows with every anchor. The shipped trust root holds no keys.
    - `control_plane_witness`: the offline witness "cannot prove that its directory was not rolled back"; append-only on its own authority is AR7. `test_a_witness_and_store_rolled_back_together_read_the_old_head_as_verified` shows it: both directories restored together read the older head as `verified`.
    - `control-plane-anchor/1` carries no store identity and is deterministic, so a second store under the same key and root is indistinguishable (`test_a_chain_id_alone_never_identifies_the_source`).
  - **The AR7 contract #1037 needs** (precise; everything else in the bootstrap contract above is implementable in AR5 once it exists):
    1. **Log identity.** The binding witness is an append-only log with an identity: a log id (the digest of its public key and a genesis nonce the owner chooses at bootstrap). Every anchor it issues (anchor schema v2) names the log id, a strictly increasing tree size and the root hash of the log at that size, inside a signed checkpoint. A second store under the same key has another genesis, so another log id, and is refused by identity, not by content.
    2. **Independent checkpoint pin.** The verifier trusts a checkpoint only against a pin held outside the request, the workspace and the witness's own directory:
       - the log id and key ship in the engine-pinned trust root (`ENGINE_TRUST_ROOT_SHA256`), changed only by an owner-merged release;
       - the newest checkpoint the verifier has accepted (log id, tree size, root hash) lives in a durable pin store owned by the verifier's host, writable only by the verifier and readable by the owner.
       A caller-held `AnchorPin`, a pin file next to the witness, or an operational assumption does not satisfy this.
    3. **Update only on a consistency proof.** The pin advances from (n, root_n) to (m, root_m) only when m ≥ n and the witness supplies an RFC 6962-style consistency proof that verifies between the two roots. The pin is written with compare-and-set on its previous value, so two verifiers never fork it. Nothing else moves it.
    4. **Rollback protection.** A checkpoint with a smaller tree size than the pin, the same size with another root, a failed or missing consistency proof, or another log id is a rollback or a fork: refused, and the refusal latches the publication until the owner acts. Restoring the witness and the store together (`test_a_witness_and_store_rolled_back_together_read_the_old_head_as_verified`) is caught because the pin is not restored with them.
    5. **Trusted bootstrap.** No trust-on-first-use. The owner creates the binding log, records its log id and key in the trust root, and merges that release. `initialize_binding` then anchors binding sequence 1 (owner-signed) once and writes the first pin from the release, not from what the witness says. Successors are owner-signed sequence n+1 over the head's digest, appended under the witness's compare-and-set, and adopted only when the pin advances by a consistency proof. A trust-root change of the binding log is an owner release with a signed hand-over from the old log's last checkpoint. Nothing resets or adopts a history.
    6. **Behaviour when unavailable.** Fail closed at every one of the four checks:
       - the witness unreachable, no consistency proof, the pin store unreadable or locked, or a pin from another log: planning and preparation refuse, authorization denies (`ar5_source_binding` failed, never waivable), and the check before the send denies with nothing sent;
       - an attempt already `prepared_to_send` goes to recovery, as an unavailable anchor does today;
       - no fallback to the last-seen head, a cached binding or the caller's chain, and no grace period.
       Production stays denied until a production witness and pin store exist (AR7).
  - With that contract in place, AR5 adds the record, the `publication_source_binding` family and the four checks (planning, preparation, `ar5_source_binding`, before the send). Without it, any binding guard would be the sham the owner ruled out.
  - Superseded by AR7a, AR7b-1 and AR7b-2 (below): the 9 strict `xfail` reproductions are now tests of the AR7b-2 gate.
- **Production-only (AR7):** the witness pin, a production witness and an unpinned trust root (FC7b). `AuthorizationInputs.ledger` is read only without a durable ledger, which simulation denies.
- **Ledger v2 / exceptional accounting:** ledger identity bound to the owner-signed limits; anchored policy and limits revocations.
- **AR4a at the publishing boundary.** `prepare_witnessed` chooses a batch's membership only once the sealed assessment and the sealed plan are proved to be the anchored head's quarantine now (`quarantine_witness:prepare:<why>`, nothing cloned or staged). The raw AR2 planner (`plan_release`) and AR4a `prepare_publication` stay as they are for independent use, as `run_quarantine` does for AR3. The publishing pipeline enters through `plan_witnessed` and `prepare_witnessed`, and nothing prepared from another quarantine can be authorized or sent (`ar5_quarantine_anchor`, the final check).

**AR6a status: bot-signed release manifest.** The release manifest publishes only under the bot's genuine signature, on both paths, verified before the send and again in recovery. Simulation only; production stays denied; no flag is enabled. AR5's #1037 stays open.

- **Signed bytes.** Exactly the bytes of `releases/<sha256>.json` as AR4a renders them: canonical JSON of `ReleaseManifestFile` v1, the bytes whose SHA-256 names the file and is the transaction's `release_manifest_sha256`. Nothing is added, stripped or re-serialized.
- **Detached, no circularity.** The signature is never inside the manifest or the published tree, so the manifest digest and the transaction id do not depend on it and no digest changes meaning. `sign_release_manifest` (§9.3 step 4) signs only a `prepared` journal of exactly this transaction whose read-back still proves every byte, and records the SSHSIG beside the journal, one record per manifest: `.git/lovspor-release-manifest-signatures/<release_manifest_sha256>.sig` (directory `0700`, record `0600`).
  - **Why per manifest.** A clone is not one transaction's for good: `clone_path` chooses it by batch and path, preparation recovery without an expected transaction rolls a published proposal back and makes room for another, and `ExecutionRequest.clone` is a plain path. With one shared file a later signing replaced an earlier publication's evidence, and recovery of that publication then failed its re-derived receipt (`receipt_conflict`, latch set; reproduced on both paths). A record named by the manifest digest cannot be touched by another manifest; recovery reads only its own transaction's record.
  - **Create-only.** Under the clone's lock (`recovered_lock`, a live holder refuses with `corpus_locked`), a private `.next` file is written, synced and renamed into place only when no record exists, and the directory is synced. Signing the same manifest again keeps the record when it holds exactly the new signature (Ed25519 SSHSIG over the same bytes with the same key is the same bytes); any other existing record is never replaced (`manifest_signature_exists`). A crash before the rename leaves no record (a leftover `.next` is removed by the next signing); the retry signs.
  - **Never adopted.** A record is found by its digest only. The retired shared file is ignored; a missing, corrupted or foreign record is `unavailable` or `failed`, never another manifest's evidence. A receipt already on record then conflicts (`receipt_conflict`, latch set): fail-closed, never reclassified as verified. The clone `.git` is the runner's evidence store until AR6b publishes the signature; a deleted clone takes its records with it and recovery fails closed.
  - The manifest's `signature` field keeps its v1 constant `not_signed_ar6_pending`: the bytes embed no signature. Renaming it would change every manifest's bytes, digest and transaction id, a manifest v2; it is left to AR6b, which publishes the signature with the commit.
  - The transaction keeps `ar6_release_manifest_signature_not_implemented` in its `unavailable_checks` for the same reason: that list is hashed into the transaction id, and it states what AR4a preparation itself cannot check (signing is step 4, after preparation).
- **Binding.** The manifest names the repository, the path and base commit, the plan, the batch and its sequence, the quarantine set, the policy, every document and every other file; the signature covers all of it. The transaction id cannot be named inside the manifest (the id is the digest of content naming the manifest), so the transaction is bound the other way: the signed bytes must be the transaction's manifest by digest, and every shared field must agree.
- **One verifier** (`publication_manifest_signature.verify_manifest_signature`), used by the authorization, the final check before the send and recovery. Its refusals, each named:
  - `manifest_signature_missing`; `manifest_signature_unreadable` (a link, a file others can write, over the size bound); `manifest_bytes_not_the_proposal`;
  - `manifest_digest_not_the_transactions`, `manifest_unreadable`, `manifest_not_canonical`;
  - `manifest_repository_mismatch`, `manifest_publication_mismatch` (path or base), `manifest_plan_mismatch`, `manifest_batch_mismatch`, `manifest_quarantine_mismatch`, `manifest_documents_mismatch`, `manifest_files_mismatch`, `manifest_policy_mismatch` (against the sealed plan's policy);
  - `manifest_signature:<why>` from the trust root's own check (`check_signature`, `ssh-keygen -Y verify`): malformed, wrong namespace, signer not in the root, a role without the release namespace (an owner key), revoked, outside its validity window, invalid; and `manifest_signature:not_the_bot` for a verified key that is not the configured bot principal.
  No owner key is involved; no new cryptography.
- **Before the send.**
  - `ar6_release_manifest_signature` is a real check in both modes and is no longer waivable in simulation. On path A it verifies the proposed bytes only, never a commit GitHub has not made; on path B it runs besides, never instead of, the local commit's `bot_signature` check.
  - The evidence seals the signature's digest (`release_manifest_signature_sha256`). `_still_current` verifies the held signature again under the locks and requires it to be the evidence's (`authorization_stale:manifest_signature:<why>`).
  - Any failure denies before `prepared_to_send`, so nothing is recorded as sent and no remote mutation runs.
- **Recovery** (as AR6a shipped it; since AR6b the signature is read from the commit, below). `manifest_signature_check` verifies the *published* manifest bytes against the runner's record for that manifest digest, at the `prepared_to_send` time (else the remote event's, else recovery's clock). Since #1040, a bot key revoked since does not fail it: the check is cryptographic (`check_historical_signature`), and the untimed revocation leaves the authorization unknown (`published_authorization_unknown`, latched, never attested, settlement withheld); see the #1040 status below. A signature that fails is `failed`. None held is `unavailable` (`manifest_signature_not_held_ar6b_pending`), and `WAIVABLE_INTEGRITY` is now empty, so neither is ever `integrity_verified`. Such a commit stays a published anomaly (`halted_integrity_failed`, receipted, latch set), never `not_published`; existing receipts are not rewritten.
- **Remaining AR6 dependencies.**
  - **AR6b** (below): publishing the manifest signature with the commit, the bot-signed publication attestation (`lovspor-forarbeider-publication`), and a receipt naming the bot key fingerprint.
  - **Later AR6 / AR8:** the independent auditor that re-verifies every new `main` commit from the remote alone.
  - Not here: #1037, the AR7 witness pin and settings verification, ledger v2.

**AR6b status: published manifest signature and publication attestation.** A publication can be verified from the remote and the trust root alone, without the runner's clone or workspace. Simulation only; production stays denied; no flag is enabled. #1037 stays open; #1040 (historical key validity) stays a separate owner decision.

- **Evidence graph.** Each arrow is a verification; nothing points back, so no digest depends on what it proves:
  1. policy → manifest bytes: the manifest names the policy (id, version, digest). The owner's signature on the policy is not published, so the reader reports the reference as the manifest's statement (AR8 verifies it).
  2. manifest bytes → manifest signature: the genuine AR6a SSHSIG (bot, `lovspor-forarbeider-release`) over exactly the manifest's bytes.
  3. manifest + remote commit → verified receipt: parent = the manifest's base, the path's signature class, exactly the manifest's files plus the manifest and its signature (§9.3a 2a).
  4. verified publication facts → publication attestation: the bot's SSHSIG (`lovspor-forarbeider-publication`) over the facts and the receipt, published after the commit exists.
- **The manifest signature is published in the same commit** as `releases/<release_manifest_sha256>.sig`, beside the manifest. It is never a proposed file: the transaction does not list it, so the manifest's bytes, the manifest digest, the transaction id and `ReleaseManifestFile` v1 are unchanged (its `signature` field keeps its v1 constant; renaming it would be a manifest v2). The commit publishes exactly the transaction's files and this one companion.
  - Path A adds it to the `createCommitOnBranch` additions; path B writes it as a blob into the separate index (`update-index --cacheinfo`), never from the working tree. B7 requires the companion's blob to be the recorded signature.
  - The bytes sent are the recorded signature read once, after `_still_current`, and only if their digest is the one the evidence sealed (`authorization_stale:manifest_signature:not_the_evidences`). Nothing is substituted after authorization.
  - A later batch's base tree may hold earlier companions; `base_files` accepts exactly that name and never proposes it.
  - Recovery verifies the **published** signature against the **published** manifest bytes. The runner's `.git` record is only the signing record; nothing post-publication reads it. A commit without a companion, or with an empty, foreign, wrong-namespace, revoked or invalid one, fails integrity (`manifest_signature_not_published`, `manifest_signature:<why>`): a published anomaly, receipted, latched, never `not_published`.
- **Receipts** are `publication-receipt/2`: they add `manifest_signature_sha256` and `bot_fingerprint`, the bot key the published signature verified for. A verified publication always names both. Version 1 was written only by simulations before AR6b and is refused on read; no release has happened, so nothing real migrates. The AR5a family schema follows.
- **Attestation contract** (`publication-attestation/1`, `publication_attestation_models`). It is canonical, holds no time of its own, and keeps two kinds of statement apart:
  - **remote facts**, which a reader re-derives and requires equal, field for field: repository, branch, path, signature class (and App id on A), commit, parent, the manifest's path and digest, the published signature's path, digest and bot fingerprint, every changed file with its SHA-256, and the policy, plan and batch the manifest names;
  - **runner claims**, which no reader can check: transaction, attempt, attempt time, the remote event time as the runner read it, the authorization verdict and what it waived, and the receipt (version, sequence and the SHA-256 of its canonical bytes). They are reported as claims, never as verified.
  - It lists what no reader can verify: the policy's owner signature, authorization at the publication event, the budget settlement, the AR7 settings and the tag protection.
- **Where it lives.** It cannot be in the commit it names (the commit id is the digest of its tree). It lives in a create-only tag on the same repository, `refs/tags/forarbeider-attestation-<commit>`, pointing at a root commit whose tree is exactly `attestation.json` and `attestation.sig`.
  - **Discovery** is by name: whoever has the commit id knows the one tag to read.
  - **Binding:** the attestation must name the tag's commit, so one copied under another commit's tag, or from another repository, is refused.
  - **Authentication:** the bytes are self-authenticating (bot key, publication namespace, checked against the trust root). The storage commit is checked as well: on path A, GitHub verified its signature for the pinned App; on path B, the bot key signed it in the publication namespace.
  - **Create-only:** path A's simulated Git Data API never moves an existing ref (`Reference already exists`); path B pushes `<root>:refs/tags/forarbeider-attestation-<commit>`, never forced, to a remote refusing non-fast-forward updates and deletions. `lovspor.git_publish` gains exactly these shapes (`hash-object` of a blob, `mktree -z`, `update-index --cacheinfo` of a signature companion, `ls-remote` and `push` of an attestation tag).
  - **On GitHub** a tag ruleset must restrict updates and deletions of `forarbeider-attestation-*`. AR7 verifies it; until then it is an expectation, not a fact [A, verify the Git Data API path and that App-created commits are signed].
- **The independent reader** (`publication_attestation.verify_publication`) takes the remote, the trust root, the settings, a commit and the time keys are judged at. It finds the commit on `main` (within 1024 commits), re-derives every fact, verifies the published manifest signature, then reads the tag. Answers:
  - `attested`: the facts verify, and the attestation verifies and states exactly them;
  - `unattested` (`attestation_missing`): the facts verify, and there is no attestation, whether never written, withheld or removed. It is **never** attested;
  - `invalid`: a fact fails, or the attestation fails (`attestation_not_this_commit`, `attestation_facts_mismatch`, `attestation_signature:<why>`, `attestation_incomplete`, `attestation_unreadable`, `attestation_not_canonical`, storage reasons, `attestation_store_unreadable`);
  - `not_found`: not on `main`.
- **Attesting** (`attest`) happens only for a receipt `published_authorized`, and only after the reader, run now on the remote, re-derives the very facts the receipt names (commit, parent, manifest, signature digest, bot fingerprint, path).
  - A contradiction sets the latch (`attestation_conflict:receipt_contradicted:<field>`).
  - The bytes are deterministic, so attesting is create-only, idempotent and crash-recoverable without a journal. A tag holding exactly these bytes is `already_attested`; one holding anything else is `attestation_conflict` and latches. A lost answer is read back; an outcome that stays unknown is `attestation_unknown`, safe to retry.
  - It holds the workspace lock, never touches `main`, never republishes and never changes the budget ledger.
- **Recovery** reports `attestation` read-only and never writes or repairs it:

  | Remote state | Classification | `attestation` | Latch |
  |---|---|---|---|
  | nothing after the base | `not_published` | none | no |
  | published, valid, authorized, no tag | `published_authorized` | `missing` (attestable) | no |
  | published, valid, authorized, tag verifies on this receipt | `published_authorized` | `attested` | no |
  | published, any invalid evidence (commit, manifest or its signature) | `halted_integrity_failed` | none | yes |
  | published, valid, authorization unknown or unauthorized | `published_authorization_unknown` / `published_unauthorized` | `not_attestable` | yes |
  | a tag that does not verify, rests on another receipt, or attests a non-authorized publication | as above | `invalid` | yes |

  Receipts stay immutable, and the budget is settled exactly once, by recovery as before. A missing attestation never becomes integrity-valid independent proof.
- **Limitations.**
  - Keys are judged at the time the reader gives, with the full revocation list. A bot key revoked or expired since makes the proof `invalid` (reason `signer_key_revoked` or `signer_key_outside_validity`): fail-closed, never `attested`. #1040 changed recovery's integrity checks only, not the reader.
  - The tag store can withhold. Absence reads as `unattested`, and append-only behaviour on GitHub rests on rulesets AR7 must verify.
  - The policy record is not published, so the reader cannot verify the owner's policy signature (AR8).
  - The reader walks at most 1024 commits back from `main`.
  - There is no production transport, signer or GitHub tag API client, and the global auditor (AR8) is not here (AR6c below adds a bounded, read-only diagnostic slice of it).

**AR6c status: independent publication history auditor (bounded, unanchored).** A read-only, deterministic audit of a window of remote `main`, judged from the remote and the trust root alone. It is a diagnostic slice of the AR8 auditor, not AR8 itself. Simulation only; production stays denied; no flag is enabled. It has no deployment, no schedule and no credential.

- **Trust contract** (`publication_audit.AuditRequest`, recorded in the report's `scope` and `boundary`):
  - the repository, branch and path come from the expected settings, and the trust root is named by its SHA-256;
  - the audit time is the time keys are judged at, with the full revocation list (#1040 changed recovery only; a key revoked since is still `release_invalid` here, fail-closed);
  - the traversal limit defaults to 1024 commits;
  - the **boundary** is a commit the caller supplies, optionally with the canonical bytes of a prior report that ended there.
- **The boundary is never trusted** (`boundary.trusted: false`). The audit proves only that the boundary is an ancestor of the observed head.
  - A prior report must be readable and canonical, have the same scope, carry the verdict `verified_window`, end at this boundary and be made no later than this audit.
  - A prior report is unsigned, so it is evidence of nothing beyond that consistency.
  - Every report is `anchoring: unanchored`. Until AR7 supplies an independent pinned checkpoint, no report claims full-history coverage or rollback resistance.
- **Walk.**
  - `main` is read once before the walk and once after it.
  - The walk goes from the observed head, by first parent, until it reaches the boundary.
  - It reuses the AR6b verifiers for every commit: `derive_facts` for the commit, its manifest and the manifest's bot signature, and `read_attestation` for the tag. There is no second signature or manifest check.
  - It trusts no receipt, workspace, clone or runner classification.
- **Per-commit classification:**
  - a merge, or a root, ends the walk;
  - a commit with a release manifest or its signature is a release. It is `release_invalid` when any fact fails: signature class, parent and base, file set, message, manifest or manifest signature. A release that changes `withdrawals.json` or anything under `withdrawals/` is `release_invalid` (`release_touches_withdrawals`): a release never does;
  - otherwise, a commit with a withdrawal manifest is a withdrawal (FC9 slice 3a, `withdrawal_verify`). It is verified from the commit and the trust root alone, never from a receipt or the runner: path A signature class and one parent; exactly one `withdrawals/<sha256>.json`, named by its digest, canonical, with the instruction's tombstones; the configured publication on the parent; the headline; exactly the manifest's files, the manifest and both signatures, bytes at their digests and removals deleted; the owner's signature on the instruction and the bot's on the manifest, judged at the audit time; a canonical register holding every tombstone of the manifest. Any failure is `withdrawal_invalid`;
  - anything else is `foreign`.
- **Register history across the window.** Each verified withdrawal's register must be the previous withdrawal's register in the window plus exactly its own tombstones (`register_not_folded`). The window's oldest withdrawal is checked against itself only. Releases cannot change the register, and any other commit is already an anomaly. So within an audited window, a register and its manifests can no longer be removed or rewritten unnoticed.
- **Attestation of a valid release:**
  - `attested`;
  - `missing` (no tag; never attested);
  - `invalid`;
  - `unverifiable` (the store could not be read).
- **Duplicates across the window:**
  - two releases of one manifest, one batch id or one plan sequence are duplicate facts;
  - two attestations claiming one transaction conflict. The claim is compared, never verified.
- **Verdicts.** Anomalies outrank gaps; the report lists both.
  - `anomalies_found` means at least one of:
    - a foreign commit;
    - an invalid release;
    - an invalid withdrawal, or a register not folded;
    - a missing or invalid attestation;
    - a merge;
    - duplicate or conflicting facts;
    - a consistent prior report whose head the walk passed, all the way to the root (`history_rewritten_since_prior_audit`).
  - `incomplete` means at least one of:
    - an unavailable remote;
    - an unreadable commit;
    - an unverifiable attestation;
    - the traversal limit;
    - a head that moved during the audit;
    - a boundary not reached;
    - no boundary;
    - an empty window;
    - a prior report that does not hold.
  - `verified_window` means **only** that every commit between the observed head and the boundary is a release whose facts and attestation verify or a withdrawal whose facts and register history verify, that the boundary was reached, and that the head did not move. It does not prove the history before the boundary, rollback resistance, authorization at publication, the quarantine source's identity (#1037), historical key validity (#1040), tag protection (#1046), the policy's owner signature, budget settlement, or anything about attestation tags of commits off `main`. Each report lists these under `not_verified`.
- **Report** (`publication-history-audit/2` since FC9 slice 3a, which added the withdrawal classes, facts and counts; a `/1` prior report no longer bounds an audit and reads as `boundary_report_unreadable`; canonical JSON with no time of its own beyond the audit time). It holds:
  - the scope and the trust-root SHA-256;
  - the boundary and its source;
  - the observed and final heads;
  - every examined commit (newest first) with its classification, attestation state, manifest digest, plan, batch, reasons and the claimed transaction, labelled as a claim; for a withdrawal, its manifest and instruction digests, its tombstone ids and the register's digest after it;
  - the counts, the anomalies, the gaps and the verdict.

  It never holds document bodies or source content. The same remote, inputs and audit time give the same bytes, so a repeated or restarted audit gives an identical report.
- **Read-only by construction.** `AuditSource` holds only three read callables: the head, a commit and an attestation tag. The auditor cannot publish, create or move a tag, write a receipt, set the latch or settle a budget. The tests check that both remotes and the workspace are unchanged byte for byte.
- **Limitations.**
  - It does not enumerate attestation tags of commits that are not on `main`.
  - It does not check that batch sequences are ordered across plans.
  - Path A's simulated endpoint cannot represent a merge commit, so the merge case is tested on path B only. On path A, a boundary off `main` ends as an unreadable commit, not a root.
  - The AR7 pin, the #1037 source binding, the #1040 key-validity redesign, the #1046 tag rulesets, ledger v2, ADR-0028 and `sync.yml` are untouched.

**AR7a status: independently pinned, monotonic checkpoint for a witness log (foundation).** A witness log whose latest state is pinned outside the request, the workspace and the witness store, so rollback, substitution and equivocation are caught. It is a foundation that an AR5 family can adopt later. No AR5 anchor is migrated and no AR5 verification changes. Simulation only; production stays denied; no flag is enabled. #1037 stays open: this PR does not bind a quarantine source.

- **What AR5 cannot detect alone** (`test_forarbeider_ar5_rollback_gap.py`, strict `xfail` until adoption). A witness signature proves who made an anchor, not that it is the newest or the only one. The AR5 pin is an optional value the caller keeps in memory; nothing persists it. Run against the shipped AR5 witness, each of these verifies:
  - the witness and the store restored together from an older copy;
  - the same, under an old pin;
  - two copies of the witness store, one key, each growing its own history;
  - a competing signed successor written after a restore;
  - a restart, which forgets the pin.
- **Log identity (A).**
  - The owner approves one log by signing a `LogBootstrap` in the new owner namespace `lovspor-forarbeider-log`.
  - The bootstrap names the repository, a purpose, a nonce, the witness keys that may sign checkpoints and the authority (a local bare repository and a ref `refs/heads/witness/<name>`).
  - The log id is the SHA-256 of the canonical bootstrap. So it names what the owner approved, never a key, a namespace or a directory, and the caller cannot choose where the pin is read.
  - The genesis checkpoint follows from the log id, so approving the bootstrap approves the genesis.
- **History consistency (B).**
  - A `Checkpoint` names the log id, its sequence (the number of entries), the chained root over every entry, the entry it added and its predecessor's digest.
  - A witness key signs it in the new witness namespace `lovspor-forarbeider-checkpoint`. The key must be one the bootstrap lists and the trust root holds, unrevoked, at the check time.
  - `consistent(older, newer, proof)` checks a proof link by link. It shows only that one checkpoint extends another, never that no newer one exists.
- **Independent latest-state pin (C).**
  - **The authority.** The pin is a Git ref whose commit holds the newest signed checkpoint. It moves only by a fast-forward push of a child of the commit the writer verified; that push is the compare-and-swap. Receive-pack updates the ref under its lock, so of two concurrent pushes at most one lands.
  - **Monotonic by the authority's own settings.** `receive.denyNonFastForwards` and `receive.denyDeletes` refuse a forced rewind, a forced sibling and a deletion from any client. Git applies both only to `refs/heads/*`, which is why the ref lives there. A verifier refuses an authority without both settings (`authority_not_monotonic`).
  - **The whole lineage is judged (#1051).** Any writer of the authority can push fast-forward commits, so the tip alone proves nothing about the commits beneath it. A replayed older checkpoint, an invalid commit later "healed" by genuine ones, and a fork buried under a valid last link all fit a check of the tip, its depth and its last link. So the verifier reads every commit from the root to the tip along first parents. Each must have at most one parent and hold exactly the pin file. Each must hold a witness-signed checkpoint of this log that extends the one before it, starting from genesis. An object that cannot be read (a missing ancestor) is `authority_unavailable`. A bad commit in the history fails the log closed for good (`pin_invalid`, reason `pin_lineage_*`): any writer of the authority can deny it, never rewrite it. Reading is one pass of three Git reads per checkpoint. A long log needs a cheaper reader or a trusted earlier pin; neither is built here.
  - **Independence.** The authority, the store and the workspace must not be one another or nested. The authority must be an absolute local path to a `.git` repository; a URL has no command shape (`lovspor.git_checkpoint`, no force shape).
- **Non-equivocation (D).** Two stores sharing one key can each sign a successor, but the pin names one. The other store then holds a checkpoint the pin contradicts and is `diverged`, permanently. A forked history pushed on top of the pin fails the lineage check (`pin_invalid`).
- **Currentness is not consistency.**
  - `current` returns `verified` only when the store's head is the pinned checkpoint.
  - Otherwise it returns one of: `pending_advance`, `unpinned_tail`, `store_rolled_back`, `diverged`, `store_invalid`, `store_unavailable`, `pin_missing`, `pin_invalid`, `pin_behind_known`, `authority_unavailable`, `authority_not_monotonic`, `authority_not_independent`, `bootstrap_invalid`.
  - `standing` judges a presented checkpoint as `current`, `stale`, `conflicting`, `unpinned` or `invalid`.
  - `require_current` refuses every status except `verified`. It is the gate a dependent publication must pass; this PR wires it into nothing.
- **Bootstrap and advancement.**
  - No trust on first use: `current` never creates a pin, and a missing pin is `pin_missing`. `bootstrap` creates the pin once, from the owner-approved genesis, and never over an existing pin or a non-empty store.
  - `advance` holds the store's lock (a leaf) and works in order:
    1. it verifies the current state;
    2. it writes the signed successor to the store, create-only;
    3. it moves the pin from the commit it verified.
  - A crash between steps 2 and 3 leaves `pending_advance`, and the last trusted pin is intact. The next `advance` completes it, and a retry of the same entry is `completed`, then `already_applied`.
  - An authority that cannot be read or moved denies the advance and every dependent.
- **Selection is not signature validity (#1052).** The bootstrap reaches `current` from the caller. The owner can approve two logs for one repository and purpose (other nonces, other authorities), and each verifies. A verdict proves only that the offered log is owner-approved and that its history is pinned by its own authority. It never proves that this log is *the* one permitted for that repository and purpose. AR7a does not decide that; AR7b-1 does (below).
- **Trust assumptions.**
  - The pin is as monotonic as the authority. Whoever administers the authority repository can change its settings or rewrite the ref outside receive-pack.
  - A caller that passes the newest checkpoint it already trusts (`known`) catches such a rewind (`pin_behind_known`).
  - The only authority here is a local bare repository (simulation). A production authority would be a GitHub ref whose ruleset forbids force pushes and deletion, with no bypass for the runner's App. It needs its settings verified (the AR7 settings verifier, #1046) and is not implemented. Its design (M9-0, accepted 2026-12-09) is in [`forarbeider-m9-witness.md`](forarbeider-m9-witness.md): `bartoszkobylinski/lovspor-witness-pins` with a no-bypass integrity ruleset and a writer ruleset whose sole bypass is the witness App, exact CAS through `createCommitOnBranch` with `expectedHeadOid`, and full correspondence between the pinned log and the anchor store.
  - Keys are judged at the check time (#1040).
  - `ENGINE_TRUST_ROOT_SHA256` stays the immutable digest of the shipped trust root, never a latest-checkpoint pin. The shipped files are unchanged.
- **Not in this PR:** adopting the checkpoint in any AR5 family, `PublicationSourceBinding` and quarantine chain selection (#1037), ledger v2, GitHub rulesets (#1046), production publication, the AR8 auditor, ADR-0028 and `sync.yml`. Owner approval is needed only for a bootstrap and material trust changes, never per batch.


**AR7b-1 status: authoritative witness-log selection (#1052).** The engine selects exactly one witness log per repository and purpose. AR7a still verifies whatever log it is offered; selection is a separate fact. Simulation only. No AR5 call site changes, no quarantine source is bound (#1037), and no flag is enabled.

- **Red at eef5351c.** `require_current` was AR7a's only gate. Run with genuine owner signatures on real bare authorities, it accepted:
  - a second owner-approved, pinned log for the same repository and purpose;
  - a caller switching between logs;
  - a purpose nobody registered;
  - a trust root the caller built.
  No mapping existed, so every log passed.
- **Trust anchor.** `trust/witness-logs` ships with the engine. `ENGINE_LOG_REGISTRY_SHA256` pins its digest in code: SHA-256 over `lovspor-forarbeider-log-registry/1\n` and the file's bytes. It is a second constant, beside `ENGINE_TRUST_ROOT_SHA256`, whose meaning is unchanged. Only a registry whose bytes match is `engine_pinned`. The shipped registry is empty, so production selects nothing.
- **Mapping format.**
  - ASCII, one line per log: `<owner>/<repository> <purpose> <log_id>`, where `log_id` is `log_id_of` of the canonical owner-signed bootstrap. Comment lines begin with `#`.
  - A repository and purpose appear once, and so does a log id. A line out of format refuses the whole registry (`registry_invalid`).
  - `load_log_registry()` takes no directory, so no caller can supply or override the mapping.
- **Selection contract.** `select(witnessing)` returns a `SelectionVerdict` with three separate flags:
  - `owner_approved`: the bootstrap is canonical and owner-signed;
  - `authoritative`: the engine-pinned registry maps the bootstrap's repository and purpose to exactly this log id, judged under the engine-pinned trust root;
  - `pinned_consistent`: AR7a's `current` is `verified`, so the whole lineage holds and the head is the pin.
- **Statuses.** `selected` only when all three flags hold. Otherwise one of:
  - `bootstrap_invalid`;
  - `registry_unavailable`, `registry_invalid` or `registry_not_engine_pinned`;
  - `trust_root_not_engine_pinned`;
  - `log_unregistered`, for a missing mapping or an unknown repository or purpose;
  - `log_not_selected`, for a second log or a wrong identity;
  - `log_not_current`, carrying AR7a's status as the reason.
- **Order and gate.** The authority is read only for a selected log. `require_selected` is the publication-facing gate: it requires all three flags and returns the selected log's pinned checkpoint and the registry digest. `require_current` keeps its AR7a meaning (consistency only); only the AR7b-2 source gate (`publication_source`) imports the registry.
- **Rotation and migration.**
  1. The owner signs the new log's bootstrap.
  2. The witness bootstraps its pin.
  3. One reviewed engine PR changes the registry line and `ENGINE_LOG_REGISTRY_SHA256` together.

  From that build on, the old log is `log_not_selected`. Its history stays verifiable through AR7a, but nothing selects it and nothing falls back to it. Editing the file without the digest, or restoring an older file, is `registry_not_engine_pinned`. Nothing is selected on first use, and nothing is chosen from a signature, a pin, a directory or the newest log seen.
- **Remaining gaps.**
  - The registry is only as reviewed as the engine's merge process: whoever can merge to the engine can rotate.
  - `ENGINE_TRUST_ROOT_SHA256` still pins an empty trust root, so no production log can be selected until D6/D11 are accepted.
  - AR5 families do not call `require_selected`; the AR7b-2 quarantine source gate does (below). No other family is migrated.
  - Keys are still judged at check time (#1040).

**AR7b-2 status: `PublicationSourceBinding`, the quarantine source bound to the selected log (#1037).** A publication's quarantine chain must be the one the engine-selected witness log includes at its pinned checkpoint. Simulation only. The shipped registry and trust root stay empty, so production binds nothing; no flag is enabled; no other AR5 family is migrated.

- **Red at 0490f73c.** With genuine witness signatures, real anchored chains and real sends (paths A and B), main published a document the publication's own chain Q1 quarantines when the caller offered:
  - Q2, another chain on the same witness and root under another ledger id;
  - a fork: copies of the witness store and chain from before Q1 quarantined it;
  - the witness and chain rolled back together;
  - no source log at all;
  - a restart offering Q2 after a denied attempt.
  10 failed (`published`), plus the 9 strict `xfail` reproductions of #1037.
- **Authority.** Only `require_selected` (AR7b-1) names it: the engine registry maps the repository and the purpose `publication_quarantine` to one owner-approved log, whose AR7a pin is current. The log must be judged under the request's own trust root. `require_selected` now also returns the bootstrap's repository and purpose and the verified checkpoint history; AR7a's `current` returns the verified chain.
- **Inclusion proof.** The source log's entry 0 opens it for one chain (`SourceEntry`: repository, quarantine ledger id, index 0). Entry `k` is the SHA-256 of the canonical `SourceEntry` naming the chain's `k`-th stored succession record by its SHA-256. The chain is the source only when the pinned checkpoint's sequence is 1 + the number of records and its `root_sha256` is the root recomputed from genesis over exactly those entries. AR7a's chained root is the commitment, so the recomputation is the proof: every record, in order, nothing else. Signatures, ids and equal quarantine sets prove nothing. The AR5 reading still proves the content (replay, owner exceptions now).
- **`PublicationSourceBinding` (`publication-source-binding/1`).** Repository and purpose; selected log id and registry digest; trust root; checkpoint sequence, root and digest; quarantine ledger id, record count, head record digest, ledger digest and set digest; transaction, plan and policy. Authorization seals it in `AuthorizationEvidence.quarantine_source`.
- **The gate.** `ar7_quarantine_source`, never waivable; `unavailable` in production (`quarantine_source_production_ar7_pending`). The final check binds again in `_still_current` and once more after `prepared_to_send`, under the chain's lock, and requires the identical binding. Any change since authorization (a new record, an advanced checkpoint, another log or root) refuses (`authorization_stale:quarantine_source:<why>`). Nothing is carried across a checkpoint change. Reasons: `source_log_missing`, `log_selection_<status>`, `source_log_purpose_not_quarantine`, `source_log_not_the_repositorys`, `source_trust_root_not_the_requests`, `quarantine_source_not_the_logs`, `quarantine_source_behind_log`, `quarantine_source_unlogged`, `quarantine_source_moved`, `quarantine_not_the_bound_source`.
- **Planning and preparation.** `plan_selected` and `prepare_selected` prove the selected source first; the test rig prepares through `prepare_selected`. The raw AR5 `plan_witnessed`/`prepare_witnessed` keep trusting their caller for independent use; what they prepare from another chain is denied at authorization and the send.
- **The writer.** `log_source` logs the opening and every record the selected log lacks, under the chain's lock (then the checkpoint store's, a leaf). It refuses an unselected log and a log whose history is not a prefix of the chain's entries. A crash between the store write and the pin is `pending_advance`, which denies, and the next `log_source` completes it. A send holds the chain's lock from the final check on, so nothing is logged in between.
- **The final checkpoint race (re-review of #1055).** The final check proves the binding at one instant, but `witness_checkpoint.advance` takes only the checkpoint store's lock, and a witness key holder needs neither. Red at `7ba666bf`, paths A and B: an `advance` in another thread or another process between the final check and the send moved the pin from 1 to 2, and the remote received the publication bound to 1. A key holder writing the store and the authority's ref directly, a store write stopped before the pin (`pending_advance`) and an authority unreadable after the check also published, with nothing recorded. 12 failed (`race-red-7ba666bf.log`).
  - **Contract.** Authorization promises that the sealed binding is the selected log's *current* checkpoint (B), not merely one still in its history (A). A holds anyway, because the authority is append-only.
  - **Fix.** From the final check to the end of the send, the send holds the selected log's checkpoint store lock (`publication_source.log_held`). `advance`, `bootstrap` and `log_source` take it, so no engine writer moves the pin until the remote has answered. After the send, under that lock, `unproven_at_send` binds again. Any difference sets the stop latch (`quarantine_source_unproven_at_send:<why>`). The remote result stands: a publication stays published, and recovery judges it as before.
  - **Missing atomicity, not faked.** Exact currentness against a key holder who bypasses every engine writer needs a conditional send: a send the remote accepts only while the authority pins one commit. The authority is another repository than the publication's remote. Path A's API conditions only on the target's own head, and path B pushes to the remote alone, so neither adapter has such a send. Such a move is detected after the send and latched; it is not prevented.
- **Recovery.** The send keeps the exact evidence under its digest (`<workspace>/source-evidence/<digest>.json`, created once). `recover` reads only the evidence the attempt's `prepared_to_send` record names and reports `source_authority`: `verified` when the selected log's current history holds the bound checkpoint and that checkpoint logs the bound head; `conflicting` when it contradicts it (sets the latch); `unknown` when the evidence, the log or its selection cannot be shown. The classification never changes: a publication stays a publication. Receipts, settlement and the latch are otherwise unchanged.
- **Rotation.** A new log follows AR7b-1's procedure, then `log_source` logs the chain into it. The old log is `log_selection_log_not_selected` for new publications and for `log_source`. A publication bound to the old log recovers as `unknown` (`source_log_not_selected_now`), still published.
- **Remaining gaps.**
  - ~~The quarantine ledger id is fixed by the log's opening entry (#1056), written with the witness key the owner approved for the log, not by an owner signature.~~ Closed in simulation by AR7b-3 (below): the owner-signed bootstrap v2 names the ledger.
  - The registry is only as reviewed as the engine's merge process (AR7b-1), and the shipped trust root is empty (D6/D11).
  - A witness-key holder can still advance the source log outside `log_source` (#1057). That denies every later publication and never admits another chain. If it happens during a send, the send stands and the latch is set (the race above).
  - Recovery's `verified` covers only commits sealed by this gate; older evidence is `unknown`.
  - #1040, #1046, ledger v2, AR8, ADR-0028 and `sync.yml` are untouched.

**AR7b-3 status: the owner approves the quarantine ledger a source log speaks for (#1056).** Which chain the selected source log includes is fixed by the owner-signed bootstrap, not by the witness-signed opening entry. Simulation only. The shipped registry and trust root stay empty; no flag is enabled; no other family is migrated.

- **Red at `a3d5c002`** (main after #1055), paths A and B, genuine owner and witness `ssh-keygen` signatures and real Git authorities. Two genuine chains live under one repository and `publication_quarantine`: Q1 (the publication's own) and Q2 (another ledger id, same witness and root). On a freshly selected log with only its genesis pinned, the witness key holder:
  - ran the engine's own `log_source` with Q2 first: it logged Q2's opening;
  - or signed Q2's opening entry and moved the pin itself, with no engine writer.
  In both cases, the gate then bound publications to Q2: the remote received a publication from Q2. 4 failed (`red-main-a3d5c002.log`).
- **Owner authority.** `LogBootstrapV2` (`witness-log-bootstrap/2`, `schema_version` 2) is v1 plus `quarantine_ledger_id`. It is signed by the owner in the same log namespace, which the trust root grants to the owner role only, and it is kept in canonical bytes. For `publication_quarantine` the ledger id is mandatory; for every other purpose it is absent. `parse_bootstrap` reads either version by its `bootstrap_version` discriminator, and `extra="forbid"` plus the canonical-bytes check refuse a v1 record with a ledger added, v2 content under the v1 label and an unknown version.
- **Identity contract.** `require_selected` returns the selected bootstrap's version and its `quarantine_ledger_id`. `owner_ledger` requires a v2 bootstrap (`source_log_bootstrap_not_v2`) and the offered chain's ledger id to equal the one it names (`quarantine_ledger_not_the_bootstraps`). Only then are the entries recomputed, under the bootstrap's ledger id. One gate (`_logged_chain`) serves plan, prepare, authorize, the `_still_current` check, the final pre-send check and the post-send proof, and `log_source` checks the same identity before it takes a lock or writes. A valid chain under any other ledger id is refused, however consistent its signatures, checkpoint, root and pin are. Neither a caller, a witness entry nor a witness signature can override the bootstrap.
- **Migration contract.** A v2 bootstrap is another record, so its `log_id` is never a v1 log's (`test_v1_and_v2_are_never_one_record`). Nothing is reinterpreted, migrated or accepted twice. Rotation is owner-approved and ordered:
  1. the owner signs the v2 bootstrap;
  2. the witness bootstraps its pin (genesis);
  3. one reviewed engine change maps the repository and purpose to the new `log_id` and pins the registry digest;
  4. `log_source` logs the chain into it.
  Until step 3, the v2 log is `log_selection_log_not_selected`. A v1 log stays verifiable by AR7a and selectable by AR7b-1, but `log_source`, every publication gate and recovery refuse it (`source_log_bootstrap_not_v2`). From step 3 on, the old log is `log_not_selected`. The production registry and trust root remain empty.
- **Recovery.** A published commit stays published after a rotation. `source_authority` is `verified` only under a selected v2 log whose bootstrap names the bound ledger, whose history holds the bound checkpoint and whose checkpoint logs the bound head. A binding naming another ledger is `conflicting` (`source_ledger_not_the_bootstraps`). A v1 selection is `unknown` (`source_log_bootstrap_not_v2`), never `verified`.
- **Preserved.** The source checkpoint store lock through the send, the post-send `unproven_at_send` latch, exactly-once, Q1/Q2 inclusion and binding equality: the race tests run on v2 logs unchanged.
- **Tests.** `test_forarbeider_ledger_identity` (A/B). It covers:
  - a valid owner-approved ledger;
  - the wrong ledger with valid signatures;
  - a swapped opening entry;
  - a bootstrap whose ledger was altered, or which the witness signed;
  - a quarantine bootstrap without a ledger;
  - v1 offered to the v2 gate;
  - a v2 log signed but not registered;
  - v1-to-v2 rotation;
  - the selected v2 log after a restart (a spawned interpreter);
  - recovery: verified, conflicting, and unknown under v1;
  - concurrent writers for Q1 and Q2;
  - a crashed opening retried.
  A same-ledger-id fork with as many records still exercises the root-only guard.
- **Remaining gaps.**
  - The witness key holder can still advance the selected log with junk (#1057). That denies every later publication and never admits another chain.
  - The owner's approval of the ledger is only as good as the owner key and the reviewed registry (D6/D11).
  - #1040, #1046, #1057, ledger v2, AR8, ADR-0028 and `sync.yml` are untouched.

**AR7c-1 status: an independent, fail-closed GitHub protection verifier (#1046).** A read-only verifier judges recorded GitHub REST responses against the reviewed §9.7 configuration. Its verdict cannot be `verified` today, because GitHub does not show bypass lists to a reader that cannot write. Simulation only: no ruleset is changed, no credential exists, no flag is enabled, and the authorization check `ar7_repository_settings` stays `unavailable`.

- **Red at `d6b4c84d`.** Main has no verifier. `ar7_repository_settings` is a constant `unavailable` (`repository_settings_unverified_ar7_pending`), and `PublicationSettings.source` is `unverified_ar7_pending`. The new tests fail at collection (`ModuleNotFoundError: lovspor.forarbeider.github_protection`).
- **What must be protected, and how.**

  | Ref | Operation | Requirement |
  |---|---|---|
  | `refs/heads/main` | force-push | `main_no_force_push` |
  | `refs/heads/main` | deletion | `main_no_deletion` |
  | `refs/heads/main` | history rewrite | `main_linear_history`, plus no force-push |
  | `refs/heads/main` | unsigned commits | `main_signed_commits` |
  | `refs/heads/main` | update by anyone but the reviewed writers | `main_writers_restricted` |
  | `refs/tags/forarbeider-attestation-<commit>` | move or replace | `tag_no_update` |
  | `refs/tags/forarbeider-attestation-<commit>` | delete | `tag_no_deletion` |
  | `refs/tags/forarbeider-attestation-<commit>` | create, by the publisher | `tag_runner_can_create` |

  `releases/<digest>.sig` is a file in `main`'s tree, so `main`'s history rules protect it. The AR7a witness authority refs stay local, and nothing here replaces them.
- **Effective rules model** (`github_protection_rules`):
  - Only an `active` ruleset counts; `evaluate` and `disabled` count for nothing.
  - The ruleset's target must be the ref's kind. A branch rule never protects a tag.
  - The ruleset must come from this repository, or from its organization with a provable repository condition.
  - Its `ref_name` conditions must provably cover every target ref.
  - An operation is forbidden when one such ruleset carries the rule with no bypass actor at all. GitHub aggregates rulesets, so a looser ruleset beside it does not weaken it.
  - Whether a bypass in one ruleset escapes another is undocumented. Every actor listed on any `update` ruleset of `main` is therefore assumed able to write, and that set must lie within the reviewed writers. The runner App must have mode `always` on all of them.
  - For `main`, a ruleset counts only when `GET /rules/branches/main`, which reports active rules only, reports its rule too. A disagreement leaves `main` `unknown`.
- **Patterns** (`github_protection_refs`). GitHub matches with `fnmatch` and `FNM_PATHNAME`. Coverage is accepted only for these forms; any other glob is unproven:
  - `~ALL`, branches only;
  - `~DEFAULT_BRANCH`, with an observed default branch `main`;
  - the exact ref;
  - a literal prefix of `refs/tags/forarbeider-attestation-` and one final `*` (which does not cross `/`) or `**`.

  An exclude is harmless only when it provably reaches none of the protected refs.
- **Evidence and verdict.**
  - The reader (`github_protection_reader`) issues only GET requests on paths built from the expectation, and records each response raw. The reader App's token grant is recorded without the token.
  - The verifier parses the bodies itself. Paths it did not ask for are ignored, and there is no field through which a caller supplies a verdict. `require_verified` recomputes the verdict from an observation.
  - Each requirement is `pass`, `fail` or `unknown`. The verdict is `unsafe` on any fail and `verified` only when everything passed with nothing missing or contradictory. Anything else is `incomplete`. The verdict model refuses a status that does not follow from its requirements.
  - These things deny:
    - missing responses, non-`200` responses and missing fields;
    - a full first page (`per_page=100`);
    - a ruleset whose list entry and detail differ;
    - an effective rule without its `ruleset_id`, or from an unlisted ruleset;
    - an unreadable ruleset;
    - inaccessible organization rulesets;
    - a stale observation (over 120 s), or a ruleset updated after it.
- **Identity and credentials.**
  - The repository must match by numeric id, full name, owner type, default branch and archive state.
  - The runner installation must match by id, App id and slug, with exactly `contents: write, metadata: read`, on exactly this one repository, not suspended. Since AR7c-4A (#1071) an observation never decides this; see the AR7c-4A status below.
  - On path A there must be no write deploy key, and no `DeployKey` bypass actor. A `DeployKey` actor's `actor_id` is `null`, meaning every deploy key.
  - The reader must be the reviewed reader App, never the runner. Every permission in its token grant must be `read`.
- **Recheck boundary and TOCTOU.**
  - A verdict holds for one observation: `valid_until` is at most 120 s after it, and `configuration_sha256` names what was judged.
  - `recheck` refuses `verified` when the configuration changed or the new observation is not newer. A check made before a ruleset change therefore never vouches for a publication after it.
  - The boundary is one recheck immediately before the publication mutation and one after it. Those are the AR4 authorize and post-send points; they are not wired in this PR.
  - Open risks:
    - the window between the last recheck and the push;
    - any GitHub administrator, who can change rules or bypass lists at any moment. No claim is made against one.
- **The missing guarantee (architectural decision required).**
  - GitHub returns `bypass_actors` only to a caller with write access to the ruleset ("Get a repository ruleset"). Changing rulesets needs Administration: write.
  - A reader that cannot change configuration therefore cannot prove who may bypass R-integrity or the tag rules. `independent_bypass_evidence` is `unknown` in every observation, and a bypass list in a read-only reader's observation is not trusted either.
  - The best possible verdict, the §9.7 configuration as the owner sees it, passes every other requirement and is `incomplete`. No flag lifts this.

  Options for the owner:
  - **(a)** An owner-held, write-capable read job in a separate environment, never on the runner, publishing an owner-signed observation that the engine verifies by signature. It weakens "the inspecting credential cannot change configuration" to "it is held only by the owner, who can change configuration anyway".
  - **(b)** The runner App's own `current_user_can_bypass` (`never`) on every protecting ruleset. It proves that the runner cannot bypass. It does not prove that nobody else can, and it comes from the runner's own credential.
  - **(c)** Keep production denied until GitHub exposes bypass lists to read-only callers.
- **Also beyond any GitHub read** (listed on every verdict):
  - that GitHub enforces what its API reports;
  - that an `Integration` actor id is the App id (§9.7 [A, verify]);
  - that a tag `update` rule blocks moving a tag, which needs a disposable-repository probe;
  - collaborators and visibility, which are not in this slice;
  - path B's machine identity, which is `unknown`.
- **Tests:** `test_forarbeider_github_protection.py`, on fixtures in GitHub's REST shapes (`forarbeider_github_protection_support.py`). There is no constant pass: each case mutates one field of the §9.7 configuration.
- **Sabotage:** 21 of 21 mutants killed, covering:
  - bypass and union semantics;
  - enforcement, target and source;
  - effective rules;
  - patterns and excludes;
  - staleness and recheck;
  - list against detail;
  - pagination;
  - reader permissions, repository id and runner permissions;
  - deploy keys and tag creation.
- **Production blockers unchanged:** `ar7_repository_settings` stays `unavailable`; AR5 production witnesses, #1040, #1057, AR8, ADR-0028 and `sync.yml` are untouched.

**AR7c-2 status: owner-signed GitHub protection evidence closes AR7c-1's bypass gap, in simulation (#1046).** An observer the owner operates, apart from the publishing runner, reads complete rulesets, bypass lists included. It signs what it read in a namespace of its own and anchors each evidence in its own engine-selected witness log. A verifier then judges the signed bytes with AR7c-1's rules. Simulation only: the shipped trust root and log registry stay empty, so production has no observer key and no anchor and is never `verified`. No ruleset is changed, `ar7_repository_settings` stays `unavailable`, and no flag is enabled.

- **Red at `a0d9fd7a`.**
  - The trust root refuses an observer entry ("an entry must hold exactly one role").
  - AR7c-1 judges the §9.7 configuration as the owner reads it `incomplete`, with only `independent_bypass_evidence` unknown.
  - The AR7c-2 tests fail at collection.
- **The missing evidence, and why an observer.** GitHub returns `bypass_actors` only to a caller with write access to the ruleset. The publishing runner must never hold such a credential, and AR7c-1's reader is read-only by contract. So the evidence has to come from somewhere else. Its trust boundary is the observer's signing key and its anchor log, not the runner.
- **Observer contract** (`github_observer`, `github_observation_models`).
  - **Credential:** a GitHub App installation token with exactly `administration: write, metadata: read` on the publication repository: the minimum that shows bypass lists. It is used for GET only, through AR7c-1's reader. It is another App than the runner's, which keeps exactly `contents: write, metadata: read`.
  - **Keys:**
    - a signing key with the trust-root role `protection_observer`, alone in namespace `lovspor-forarbeider-protection-observation`. An entry that adds any other namespace is refused, so it is never the owner's policy key, the bot's or a witness's;
    - a witness key named in its log's owner-signed bootstrap.
  - **Evidence** (`github-protection-evidence/1`):
    - `repository` and `repository_id`;
    - `checked_refs`;
    - `rulesets` (id, name, target, source, include and exclude patterns, `updated_at`);
    - the raw `observation` (every REST response, bypass lists included);
    - `started_at` and `ended_at`, at most 120 s apart;
    - `observer` (App id, slug, installation id) and `credential_scope`;
    - `nonce`, `sequence`.

    Its digest is the SHA-256 of the canonical bytes. A token-shaped key (`token`, `access_token`, `authorization`, `private_key`, …) or value (`ghs_`, `ghp_`, `github_pat_`, a PEM private key) refuses the record.
  - **One pass:**
    1. read;
    2. build the evidence with sequence = the pinned sequence + 1;
    3. sign;
    4. `advance` its log with the evidence digest (AR7a compare-and-swap).

    A crash before step 4 leaves the evidence unanchored, and unanchored evidence never verifies.
- **Trust model and verifier** (`github_observation.verify_signed`). Every requirement must pass:
  - `evidence_signature`: a key the engine-pinned root lists for the observation namespace, valid and not revoked when the reading ended, **and bound to the expected observer App**. Three things are kept apart:
    - the observer **role**, which any observation key has;
    - the approved observer **identity**, the reviewed App in the expectation;
    - the authorized signing **key**, one whose principal in the engine-pinned trust root is `observer-app-<that App id>`, or `observer-app-<id>.<label>` for another key of the same App (rotation; the root refuses a principal listed twice).

    The binding is read only from the pinned root, never from the evidence, a runtime lookup or the witness store. A key bound to another App, or to none (`observer-app-<id>x`, `test-observer`), signs nothing for this observer. Before the review fix any observation key verified for any observer. The fixed case is evidence declaring observer B, signed with observer A's genuine key and anchored correctly: at `98fe7c94` it was `verified`, also from a fresh interpreter (`red-identity.log`);
  - `evidence_canonical`;
  - `evidence_scope`: the repository id and name, the reviewed observer App (never the runner), the refs, and ruleset identities equal to those in the raw responses;
  - `observer_privilege`: the scope is exactly the minimum, the recorded grant agrees, and every bypass list was shown and understood. An unknown actor type, or an actor without an id, refuses;
  - `evidence_window`: 120 s;
  - `evidence_anchor`;
  - AR7c-1's rule requirements on the signed raw responses;
  - `send_recheck`.

  No input carries a result: `Judging` holds the signed bytes, the root, the expectation, the anchor and the time. Since AR7c-3, the gate is `github_recheck.require_rechecked`, which recomputes the verdict. **A signature proves what the observer reported, not what GitHub enforced.**
- **The durable anchor.**
  - The engine registry selects the observer's log for (repository, `github_protection`) (AR7b-1). Its pin lives in an authority outside the runner (AR7a).
  - The pinned checkpoint must carry the evidence's sequence with its digest as entry:
    - an older sequence is superseded, which is replay or rollback;
    - the same sequence with another digest is equivocation;
    - a later sequence is not anchored yet.
  - A store rolled back after a restart makes AR7a refuse the log.
  - No selected log gives `unknown`, so the verdict is `incomplete`, which is production today. A timestamp or nonce alone is never taken for ordering.
- **Recheck boundary and TOCTOU.**
  - Just before the publication mutation, the runner's own read-only observation must show the same rulesets and effective rules as the evidence, bypass lists aside (a read-only reader is not shown them). `rules_sha256` compares them, and a change since the capture denies.
  - **The send observation had no provenance (closed by AR7c-3).** `Judging.send` was an `Observation` the caller handed in, so a caller could substitute an earlier copy and `send_recheck` passed. AR7c-3 removes the field: only the engine's own read reaches `send_recheck`.
  - What stays open:
    - the window between that recheck and the push;
    - a bypass-only edit, which a read-only reader cannot see unless `updated_at` moves;
    - any GitHub administrator at any time.

    No claim is made against an administrator.
- **Operational boundary (owner acts, none performed here).**
  - **Isolation:** the observer runs on owner-controlled infrastructure. It never shares the runner's host, user, filesystem, environment, CI secrets or GitHub App. Its token and keys never reach the runner. The runner receives only the signed evidence bytes and the signature.
  - **Privilege:** the observer App is installed on the publication repository only, with Administration: write and Metadata: read. It is configured for GET-only use, a contract the reader enforces in code. It is not a bypass actor anywhere: AR7c-1 refuses any `Integration` bypass beyond the runner on R-writers.
  - **Rotation:** add the new observer key to the trust root with a validity window (one owner-merged change, with the root digest), switch the observer, then revoke the old key. Evidence keeps verifying only under a key valid at its `ended_at`, and is anchored by sequence regardless of key.
  - **Revocation and compromise:**
    - revoke the key in `revoked-keys`; every evidence signed with it stops verifying;
    - uninstall or rotate the observer App;
    - rotate the observer log's witness key, or select a new log by the AR7b-1 rotation, if the anchor key is suspect;
    - treat every publication since the compromise as unverified until AR8 re-audits.

    A compromised observer can sign false evidence. The defences are the owner's monitoring and AR8, not this verifier.
- **Tests:** `test_forarbeider_github_observation.py`: real `ssh-keygen` signatures, a bare Git authority, GitHub-shaped bodies. The cases:
  - valid evidence verifies, also in a spawned interpreter;
  - a forged observer;
  - a wrong key role or namespace;
  - a bypass list changed after signing, or re-signed;
  - non-canonical or malformed bytes;
  - another repository, either in the evidence or in the raw responses;
  - ruleset identities that disagree with the raw responses;
  - another observer App;
  - an observer that is the runner;
  - replay, rollback after restart, equivocation, unannounced evidence, no anchor, an unselected or foreign anchor;
  - expiry, a missing page, an unreadable detail;
  - an under- or over-privileged observer, a contradicting grant;
  - unknown bypass identities;
  - token scrubbing;
  - rules changed between capture and send, a missing or stale send read;
  - rotation, revocation, an unpinned root;
  - no supplied verdict.
- **Review fix: observer identity binding.** `test_forarbeider_github_observer_identity.py` covers:
  - the correct observer and key;
  - B signed by A;
  - two approved observers, each with its own key;
  - the expected identity against the declared one;
  - a rotated key;
  - unbound and lookalike principals;
  - a revoked or expired bound key;
  - the bound key under another namespace;
  - another installation of the right App;
  - a fresh interpreter with the genuine anchor;
  - the send provenance gap.

  Sabotage killed 9 of 9 mutants:
  - binding unchecked;
  - bound to the declared App instead of the expected one;
  - an unbound key accepted;
  - the key comparison removed;
  - any principal binding;
  - no rotation suffix;
  - an unanchored binding;
  - the provenance gap unnamed;
  - the send digest ignored.

  "Verification skipped when the key entry exists" was also killed. The earlier AR7c-2 mutants were rerun: 16 killed, and the other two now apply to code that no longer exists.
- **Sabotage:** 17 of 18 mutants killed. They covered:
  - the signature, an unpinned root, canonical bytes;
  - scope (repository id, ruleset identities), privilege (scope, grant, hidden bypass);
  - the window;
  - the anchor (none, sequence only, superseded, foreign repository);
  - the send recheck (digest, freshness);
  - secret scrubbing;
  - an observer namespace folded into the owner role.

  The survivor, "the observer may be the runner", was an unreachable duplicate. The reader-is-observer check and AR7c-1's reader-is-not-runner check already enforce the invariant, so the duplicate was removed. AR7c-1's 21 mutants were rerun on the changed rules and all are still killed.
- **Changes outside the new modules:**
  - `policy_trust` gains the `protection_observer` role. The shipped files are unchanged, and so is their digest.
  - AR7c-1 exposes `rule_requirements` and `rules_sha256`, and an unread ruleset list now leaves the rule requirements `unknown` instead of `fail`.
  - The AR7b-1 import boundary test now also admits the observer anchor.
- **Remaining gaps:**
  - the observer's deployment, App and keys, which are owner acts;
  - the owner adopting the `observer-app-<id>` principal binding (D6/D11). The shipped root has no observer key;
  - a provenance-bound send read inside authorization (AR7c-3 provides the read; wiring stays open);
  - wiring into AR4 authorization, after independent review: `ar7_repository_settings` stays `unavailable`;
  - the disposable-repository probe of tag `update` semantics;
  - the `Integration` id being the App id;
  - collaborators and visibility;
  - path B identity.


**AR7c-3 status: the send recheck is read by the engine itself (#1046).** AR7c-2's `send_recheck` judged an observation the caller supplied. The engine now makes that read itself, through its own configured read-only GitHub App over verified TLS. A caller passes only the signed evidence and the observer's witness log. Simulation only: no reader configuration ships, so every trusted recheck is refused `reader_unconfigured`. Nothing calls it from authorization, and `ar7_repository_settings` stays `unavailable`.

- **Red at `a516a34a`** (main's own `src`, log kept locally):
  - owner-signed evidence, a real selected witness anchor;
  - GitHub then drops the tag ruleset's `deletion` rule;
  - the caller supplies a fresh-looking copy of the old read-only view as `Judging.send`;
  - `verify_signed` returns `verified`, and so does `require_signed_verified`. An honest read gives `incomplete`.
- **The operation:** `github_recheck.recheck(signed, anchor)`, and the gate `require_rechecked`. Neither takes an observation, verdict, clock, token, App identity, host or endpoint. The engine:
  1. loads `trust/github-reader`, pinned by `ENGINE_READER_CONFIG_SHA256`, beside the trust root, in the pattern of the log registry;
  2. reads the reader App's PEM key from the configured absolute path, refusing a file anyone else can read;
  3. mints a token at `POST /app/installations/<id>/access_tokens` with an RS256 JWT, asking for `administration: read, metadata: read` on the one repository id, and refuses any other grant;
  4. checks `GET /app` (the configured App) and `GET /repos/<repo>/installation` (the configured installation), both with the JWT;
  5. reads AR7c-1's pages without the runner's, which an installation token cannot read (#1071);
  6. judges the evidence with AR7c-2's requirements, with that read as the send observation.
- **What the send recheck now checks:**
  - the reviewed repository and the reviewed reader App;
  - a read-only grant;
  - the same rulesets, effective rules and deploy keys (id and write access) as the evidence, bypass lists aside;
  - the read was made after the evidence and is fresh.

  A refusal anywhere leaves it `unknown`. `verify_signed` alone judges the evidence and never passes `send_recheck`.
- **Authenticity:**
  - **Server:** TLS 1.2+ to `api.github.com:443`, with certificate and hostname verification against the system store.
  - **Client:** the App key. GitHub issues the token only to that App's installation.
  - **Refused:**
    - another host or an untrusted certificate;
    - a redirect, which is never followed;
    - a non-JSON or oversized body;
    - no `X-GitHub-Request-Id`;
    - a `Link: rel="next"`;
    - not exactly one `Date`, or a `Date` more than 60 s from the engine clock (a replayed or cached response).
  - **The limit:** GitHub does not sign REST responses. Provenance is the TLS session, at the moment of the read, and it is not provable to a third party afterwards.
  - **What the tests show:** they talk TLS to a local fixture that holds an `api.github.com` certificate from a test authority and verifies the JWT. That proves the engine's protocol and boundary. No test has reached the real `api.github.com`. Whether `/repos/<repo>/installation` returns the calling App's own installation is read from GitHub's docs, which do not say it outright.
- **Trusted wiring vs. inputs.** The engine clock (`github_recheck._CLOCK`), the transport's `_ADDRESS` and `_CA_FILE`, and the engine pins are module-level code and configuration. Tests replace them with `monkeypatch`, as for the trust root and the registry. They are never publication inputs. All are absent or `None` in the shipped engine, and a test asserts it.
- **A deliberate exception to "forarbeider stay offline" (#738).** `github_transport.py` is the one module in the package that reaches the network, and only through `socket`, `ssl` and `http.client`. Only `github_recheck.py` imports it. `test_forarbeider_boundary.py` pins both facts, and it now also forbids `http` and `ssl` everywhere else. The exception is a reviewer's decision, not an assumption.
- **Final-check contract (not wired here):**
  - during authorization (step 5);
  - again immediately before the mutation (A6 `createCommitOnBranch`, B9 `git push`). A read holds for at most `OBSERVATION_FRESH_SECONDS` (120 s), and an earlier verdict is never reused;
  - after the mutation (A7, B10), for audit and recovery only. A failed recheck there never relabels the publication unpublished (§9.3a).
- **Paths A and B** read the same rulesets and need the same recheck. The reader is neither the observer nor the runner (`ReaderConfig` refuses either). On path A the runner's identity rested on the observer's evidence, which cannot be complete against real GitHub (#1071); AR7c-4A replaces that source.
- **Remaining risks:**
  - no recheck is atomic with the push: a ruleset changed between the last read and the mutation is not seen;
  - a change to bypass lists alone is invisible to a read-only reader (a test shows it verifies), and it stays named on every verdict;
  - a GitHub administrator, at any time;
  - a compromised engine host holds the reader key.
- **Tests** (`test_forarbeider_github_trusted_recheck.py`, 38 cases):
  - an unchanged configuration verifies, through the gate too;
  - the RED's concealed change is refused;
  - no parameter accepts an observation;
  - the evidence alone is never `verified`;
  - another host, an untrusted authority, the system store only;
  - no network, a redirect, an unread page, a stale or future `Date`, two `Date` headers, no request id;
  - another App, an App that changes after the identity check, wider grants (4), a token down-scoped below the installation, an unknown installation, another installation;
  - a key the App does not hold, a world-readable key;
  - another repository, a detail altered against its list entry, a new write deploy key;
  - a bypass-only change (verified, named), an old read that does not stay valid;
  - unconfigured, unpinned, shipped state absent;
  - reader is neither observer nor runner;
  - a substituted observer key is still `unsafe`;
  - the anchor is judged at the engine's time, not the caller's;
  - a fresh interpreter reads again and refuses a concealed change.

  The 59 AR7c-2 rule tests call the private judge with a fixture read.
- **Sabotage:** 25 of 25 mutants killed, across the send recheck (refused or missing read, rules, keys, reader, repository, freshness, incompleteness), the transport (redirect, next page, `Date` and duplicate `Date`, request id, grant, `/app`, installation, hostname, any certificate, key mode, JWT issuer, down-scoping), the configuration pin, reader separation, the runner-free expectation and the engine-time anchor. The first run left three survivors, and three new tests kill them.

**AR7c-4A status: the path-A runner's identity, from authorities that can establish it (#1071).** AR7c-1 read the runner's installation through two pages that the observer's installation token cannot read. Against real GitHub, `runner_identity` was therefore never established, and AR7c-1's fixtures hid that by serving both pages to any caller. Simulation only: no approval and no runner key ship, so `runner_identity` stays `unknown` and the verdict stays `incomplete`. `ar7_repository_settings` stays `unavailable`.

- **Endpoint contracts** (GitHub REST docs, fetched 2026-11-30, API version 2026-03-10):

  | Endpoint | Token | Identifies |
  |---|---|---|
  | `GET /repos/{o}/{r}/installation` | JWT only | the installation of the App whose JWT it is. The page title says "for the authenticated app"; that the caller's own installation is returned is an inference |
  | `GET /user/installations/{id}/repositories` | GitHub App user access token only | the repositories the user can reach within that installation |
  | `GET /app`, `GET /app/installations/{id}` | JWT only | the App; one installation's App, permissions, selection, account and suspension |
  | `GET /installation/repositories` | installation token only | the installation's repositories. Without `repository_ids` a token covers "all repositories that the installation was granted access to" |
  | `GET /apps/{slug}` | any; another App's private App is not readable | a public App, or one in the same organization |
  | `GET /orgs/{org}/installations` | organization `Administration: read` | every installation in an organization, but not its repositories. There is no personal-account equivalent |

  No REST endpoint lets a different App or a personal token list the Apps installed on a personal account or one of its repositories. So no independent observer can read the runner's installation.
- **Red at `6e9500d2`** (main's own `src`, over AR7c-3's TLS fixture, which verifies real RS256 JWTs; log kept locally):
  - AR7c-1's fixture-served pages give `runner_identity` `pass`;
  - the same read with an installation token gets `401` on the JWT-only page and `403` on the user-token page, so `runner_identity` is `unknown`;
  - the JWT-only page read with the reader's JWT returns the reader's own installation. The code then judges it as the runner's: `fail` against the wrong principal.
- **Authority per field:**

  | Field | Authority |
  |---|---|
  | runner App id and slug | B and C |
  | installation id | B and C |
  | repository scope | B and C |
  | permissions | B and C |
  | not suspended | B |
  | repository numeric id | A and C |
  | path-A publishing identity | A (the `Integration` bypass actor) and C |

  The authorities:
  - **A** is what the observer reads with its own token.
  - **B** is the runner's report: what its own JWT and a metadata-only installation token read. It is signed in `lovspor-forarbeider-runner-identity` by a key the trust root binds to the runner App (`runner-app-<id>`).
  - **C** is the owner's approval of the installation. It ships as `trust/runner-installation`, pinned by digest and valid for at most 90 days. It can only name exactly `contents: write, metadata: read` on exactly the one repository.
  - **D** is what none of them proves. Within C's validity, a change to the installation is an owner act and is not seen. The runner report rests on TLS, not on a GitHub signature. Whether a suspended installation can still mint tokens is undocumented. The completeness of the repository list is assumed.
- **Rule:**
  - `runner_identity` passes only when B is signed, bound, fresh, read after C, read with exactly the documented token types, and agrees with C and the pin.
  - A runner that reports trouble is believed (`fail`). A runner that reports the pinned scope is not believed alone (`unknown`).
  - Path B stays `unknown`: its publisher is not a GitHub App.
  - The observer's evidence never supplies a runner field.
- **Versioning:** the evidence is now `github-protection-evidence/2`, and the observer no longer reads the runner pages. Version 1 is refused by name, as `incomplete`, never reinterpreted.
- **Interface:** `recheck(signed, anchor, runner_report)`. The runner report is a signed publication input, like the evidence. The approval is loaded only by the engine.
- **Tests:** 38 new cases, covering:
  - the observer's installation taken for the runner's, and an observer key signing a runner report;
  - an installation token on a JWT-only endpoint, a JWT on the installation-token endpoint, and a user-token endpoint;
  - a substituted runner App, keys bound to another App or to none, a report naming another runner or repository, and a tampered report;
  - another or a replaced installation, suspension, a widened scope, widened permissions, a widened App registration or report grant, and another account;
  - a self-report without approval, a missing report, a stale or over-long approval, and a report older than the approval or its window;
  - path B;
  - the approval pin, the retired evidence version, and the limits named on every verdict.

  The AR7c-2 and AR7c-3 positive cases now carry a signed runner report and a pinned approval.
- **Sabotage:** 29 of 29 mutants killed, across:
  - each B field and the token plan;
  - the user-endpoint refusal;
  - signature, namespace and key binding;
  - freshness;
  - the approval's presence, currency, runner, pin, scope and length;
  - path B;
  - AR7c-1 deciding the runner;
  - the judge ignoring the runner read;
  - the retired version;
  - the recheck dropping the report.
- **Blockers before production:**
  - the owner creates the runner's identity key and its `runner-app-<id>` trust-root entry;
  - the owner reviews the installation and ships `trust/runner-installation` with its pin;
  - the runner learns to produce the report;
  - the behaviour of the two undocumented points is checked on a disposable repository.

**AR7c-4B status: live GitHub probes on disposable resources (#1077, #1046).** The probes are opt-in. They run only against allowlisted, private, marker-described disposable repositories, and refuse Lovspor's own repositories by name. They never run in CI. Full record: [`docs/evidence/ar7c4b/`](../evidence/ar7c4b/README.md).

- **Live verified on 2026-11-30**, as the owner (an admin), by rulesets with no bypass actor:
  - a tag `update` rule refuses moving a matching tag, through the REST API (`422` "Repository rule violations found") and through `git push --force` (`GH013`);
  - a tag `deletion` rule refuses deleting one;
  - creating a new matching tag stays allowed;
  - `non_fast_forward` refuses force-pushing `main` and a matching branch;
  - `deletion` refuses deleting a matching branch;
  - an admin is shown `bypass_actors`, has `current_user_can_bypass: "never"`, and is bound.

  Each refusal is told apart from authentication or permission errors by its rule-violation message, beside an unprotected control ref that the same credential changed.
- **#1077, run once on 2026-12-01 (#1094):** the installation-scope and suspension probes ran against a disposable test App (`metadata: read` only) installed on the two disposable repositories. All eight results are LIVE VERIFIED, among them: the listing without `repository_ids` named exactly the installed repositories, a suspended installation could not mint a token (`403`), and a token minted before the suspension was refused. The installation was restored and checked. `runner_identity` keeps naming both as assumptions: see the AR7c-5 status below.
- **Contract change, justified by the evidence:** `tag_update_rule_blocks_moving_a_tag_needs_a_disposable_repository_probe` becomes `tag_and_branch_rule_enforcement_was_live_probed_once_on_2026_11_30_not_on_every_run`. `github_enforces_what_its_api_reports` stays: one probe is not per-run enforcement.

**AR7c-5 status: the authorization path reaches the engine's recheck (#1046, #1071, #738).** Simulation only. No reader configuration, runner approval or runner key ships, so in the shipped engine `ar7_repository_settings` stays `unavailable`, and production stays denied.

- **What was missing:**
  - `authorize` listed `ar7_repository_settings` as `unavailable` without looking. AR7c-3's `recheck` and AR7c-4A's `runner_identity` were reached by nothing on the publication path.
  - A runner report's `nonce` was bound to nothing. A genuine, fresh report made for one attempt also verified another attempt within the 120 s window. The RED test shows `passed` for a replayed report.
- **The connection** (`publication_repository_settings.py`):
  - `AuthorizationInputs.protection` is the caller's offer: the owner-signed protection evidence, the observer's witness log and the runner's signed report. All three are untrusted inputs, judged and never believed.
  - The check binds the attempt's settings (repository, path, runner App) to the engine-pinned expectation (`trust/github-reader`). A mismatch is `failed`.
  - It runs `github_recheck.recheck` with the attempt's challenge, `runner_challenge(attempt_id, transaction_id)`. The challenge is a domain-separated SHA-256 the engine derives; no input supplies it. The report's `nonce` must equal it. This is checked after the signature and the key binding, never before.
  - `verified` gives `passed`. `unsafe` gives `failed`. Anything else, or a refused reader configuration, gives `unavailable` with the verdict's reasons.
- **Authorization decisions:** none becomes more permissive.
  - Production: `decide` denies every attempt (`production_execution_disabled`), whatever the checks say.
  - Simulation: the check was waived before. A `passed` check decides what the waiver decided. A `failed` check now denies a simulation that the waiver let through, so this is stricter.
  - No offer: the check keeps its old reason, `repository_settings_unverified_ar7_pending`.
- **Runner key, provisioning and rotation** (unchanged contract, now on the path):
  - The owner creates the runner's identity key on the runner host. The private key never enters a repository.
  - Its public key enters the trust root under `runner-app-<App id>`, in the namespace `lovspor-forarbeider-runner-identity`. The trust root is pinned by `ENGINE_TRUST_ROOT_SHA256`, so adding a key is an engine release.
  - To rotate, add `runner-app-<App id>.<label>`, then list the old key in the trust root's `revoked-keys`. An engine release whose root lists it accepts nothing it signed, including reports signed before. Tests show a revoked key refused and its rotated successor accepted.
  - A key bound to another App, or to no App, signs nothing for the runner.
- **#1077 evidence and the contract:** `RUNNER_BEYOND` is unchanged, and so is every verdict that names it.
  - **Observed once:** the behaviour in #1094 (2026-12-01, one disposable `metadata: read` App, two repositories, a user account). It supports the assumptions; it does not guarantee them.
  - **Documented by GitHub:** a token minted without `repository_ids` covers "all repositories that the installation was granted access to".
  - **Still assumed on every run:** that the listing is complete, and how a suspended installation behaves on another occasion, account or plan.

  Removing either assumption would be a contract change that needs its own rationale and review.
- **Tests:** `test_forarbeider_ar7_repository_settings.py` (32 cases, through the real engine against AR7c-3's TLS fixture). They cover:
  - absent offer, report, approval and anchor;
  - the shipped engine;
  - a forged, tampered, foreign-bound, unbound or revoked signature, and a rotated key;
  - a report for another attempt or transaction, or with an arbitrary nonce;
  - a stale or malformed report;
  - another installation, account, selection, permissions, a suspension, or a wider repository list;
  - an incomplete paginated listing;
  - a runner that could not read its installation;
  - settings for another runner or path;
  - a concealed change;
  - GitHub unreachable;
  - unsafe evidence denying a simulation.

  Besides these:
  - `test_forarbeider_github_runner_identity.py` adds four challenge cases;
  - `test_forarbeider_publication_execute.py` adds three through `authorize` and `execute`.
- **Production blockers** (unchanged by AR7c-5):
  - **Owner acts:** the reader App and `trust/github-reader` with its pin; the runner's identity key and its `runner-app-<id>` trust-root entry; a reviewed `trust/runner-installation` with its pin.
  - **Runner:** it learns to produce the report for the attempt's challenge. *(The producer is AR7c-7 and `execute` calls it since AR7c-8, both below; no production runner exists.)*
  - **Final checks still to wire:** the recheck immediately before the mutation (A6, B9). Only authorization (step 5) is wired. *(Wired by AR7c-6, below.)*
  - **Other gates:** `ar1_gate_verdict`, FC7b's blockers, the AR5 anchors and `ar7_quarantine_source` in production.
  - **Path B:** it stays `unknown`, because its publisher is not a GitHub App.

**AR7c-6 status: a new engine recheck immediately before A6 and B9 (#1046, #738).** Simulation only. Production stays denied, and nothing ships that lets it run.

- **What was missing.** AR7c-5 read GitHub at authorization (step 5) only. Protection changed between authorization and the mutation was never read, and a simulation with no offer published, the check waived. The RED test shows `published` for path A with no offer, for an offer the shipped engine cannot read, and for path B.
- **Where it runs.** One place for both paths: `publication_execute._sent_held`.
  - It runs after the `prepared_to_send` record (`_prepared`), the anchor, latch and writer-claim checks, `log_held` and `same_source`.
  - It runs immediately before `_send`, which makes the A6 GraphQL `createCommitOnBranch` post (`publication_path_a.send`) or the B9 `git push` (`publication_path_b.push`).
  - Nothing reads the network between it and the mutation. Only the sandbox re-proof and, on path A, the re-hash of the clone's files lie between them.
- **What it is** (`publication_pre_mutation.recheck_before_send`): `publication_repository_settings.judged` called again, never the authorization's result.
  - The engine mints its own reader token, reads GitHub over its pinned TLS reader with its own clock, and judges the offered signed evidence and the runner's signed report against the owner approval it loads.
  - It uses the same challenge as at authorization: `runner_challenge(attempt_id, transaction_id)` of this attempt.
  - The attempt's settings must be the engine-pinned expectation.
- **Fresh at the mutation itself.** A passed recheck is a read valid for at most `OBSERVATION_FRESH_SECONDS` (120 s). After it the engine still keeps the record (fsync), proves the sandbox, re-hashes the clone and builds the payload and the transport, with no upper bound in time. A RED test on `d4ea20e5` moved the engine clock 121 s inside each of those steps, and A6/B9 still published.
  - The pass now carries its bound (`Gate`): `checked_at`, and `valid_until`, the earlier of the verdict's `valid_until` (the evidence's window; the engine's own send read is never older, so its window ends no earlier) and, when a runner report was judged, its `ended_at` plus the same 120 s. The bound is kept in the recheck record. No new window is invented.
  - `publication_pre_mutation.expired_at_send`, called inside `_send` after the payload and transport are built and immediately before `publication_path_a.send` / `publication_path_b.push`, reads `github_recheck._CLOCK` (the clock the read was judged by, never the caller's) and requires `checked_at <= now <= valid_until`, as when the read was judged.
  - Expired: nothing is posted or pushed; the attempt is recorded `refused` with first reason `pre_mutation_recheck_expired` and the clock and bound; no latch, no `outcome_unknown`, and the next `execute` is a new attempt, read and judged again.
  - A pass without a bound (no verdict, or a runner report the bound cannot be read from) refuses before the send.
- **Never waived.** Only `passed` lets the send go ahead. `failed` and `unavailable` refuse, in a simulation too. So the shipped engine (no reader configuration) never sends, and path B, whose runner identity stays `unknown`, never sends.
- **The refusal.**
  - Nothing is sent: tests spy on the post and on the push.
  - The attempt is recorded `refused` through the existing hash-linked `_after`, with first reason `pre_mutation_recheck_refused`, then `ar7_repository_settings:<status>` and the verdict's reasons.
  - It is never `outcome_unknown`, and it sets no latch. Recovery is not required. A later `execute` is a new attempt, authorized and rechecked again; nothing retries on its own.
  - Errors after the claim (an attempt already rechecked, an unsafe folder) release the writer claim and raise, as `same_source` does. The head stays `prepared_to_send`, and recovery closes it.
- **Separate evidence.** Each recheck is kept once in `pre-mutation-rechecks/<attempt_id>.json`, beside, never inside, the authorization evidence in `source-evidence/`. The record holds the check, the verdict, the authorization digest it follows and the time. A second recheck of the same attempt is refused (`corpus_tree_mismatch: attempts`).
- **Unchanged:**
  - after a send, `outcome_unknown`, its latch and recovery;
  - the STOP latch, the workspace lock, the budget reservation check in `_still_current` and the hash-linked attempt records;
  - A7/B10 after-send verification, which stays audit and recovery and never makes a sent mutation unpublished.
- **Not closed:**
  - No read is atomic with the push (TOCTOU). A change after this read and before the mutation is not seen. The freshness guard bounds how old the read is when the post or push starts; time spent inside the transport call itself (connect, upload) is not bounded. Every verdict still names `rules_changed_between_the_send_recheck_and_the_push`.
  - Bypass-list-only changes stay invisible to the read-only reader. A test shows such a change still passes, and names it.
  - Repository-list completeness stays an assumption (#1077).
- **Tests:**
  - `test_forarbeider_ar7_pre_mutation_gate.py`, 22 cases through the real engine against AR7c-3's TLS fixture. They cover:
    - a ruleset, deploy-key or runner-installation change after a passing authorization;
    - a stale engine read, an altered report, a report for another attempt, an arbitrary nonce;
    - another runner App, path B with and without its own reader pin;
    - no reader pin, no approval pin, a missing reader key, GitHub unreachable;
    - one new read per recheck, the kept record, and one recheck per attempt.
  - `test_forarbeider_pre_mutation_execute.py`, 18 cases through `execute` with spies. They cover:
    - exactly one recheck after `prepared_to_send` and before the post or push, for this attempt and transaction;
    - no send after any refusal on either adapter;
    - sealed evidence of a pass never reused;
    - production never reaching the gate;
    - an ambiguous send staying `outcome_unknown`.
  - `test_forarbeider_pre_mutation_freshness.py`, through `execute` with a held engine clock: a delay in the record's durable write, in path A's payload, in the transport or the remote, and the exact boundary (`valid_until` sends, 1 µs past refuses). Spies count zero posts and pushes when stale.
  - Earlier tests of other properties of a send ask for the `pre_mutation_recheck_passes` test double (`tests/unit/conftest.py`). It replaces only this gate, in the test that asks for it, with an unbounded pass; the freshness guard still runs, and its tests never ask for the double.
- **Production blockers:** those of AR7c-5, without the "final checks still to wire" item. Path B can only send once an independently approved identity contract exists.

**AR7c-7 status: the runner produces its own signed report (#1071, #738).** Simulation only. No approval, runner key or reader configuration ships, no workflow calls the producer, and production stays denied.

- **What was missing.** AR7c-4A defined the report and the engine's judgement of it, AR7c-5 bound it to an attempt's challenge, and AR7c-6 rechecks it before the send. No code outside the tests made one.
  - `capture_report` was called only by test support, with a recorded-shape `read` function.
  - The signature was a test helper's.
  - No runner-side transport existed. `GitHubReader` mints only the reader's scope on one repository id.
  - RED on `cf2b7650`: the end-to-end tests cannot import `github_runner_report`.
- **The producer** (`github_runner_report.produce_report(attempt_id, transaction_id, credentials)`):
  - The runner supplies the two ids, which must be 64-hex digests, and its two credentials: the runner App's PEM key and a `Signer` for its runner-identity key.
  - The producer decides everything else from engine files:
    - the App, the installation and the repository come from the engine-pinned `trust/runner-installation`;
    - the nonce is `runner_challenge(attempt_id, transaction_id)`;
    - the reads are exactly `runner_reads`, each with its token type;
    - the token scope is `REPORT_SCOPE` with no repository list;
    - the namespace is `RUNNER_IDENTITY_NAMESPACE`.
  - It reads through `RunnerClient`, a subclass of AR7c-3's transport client, now `github_transport.AppClient` (extracted from `GitHubReader`, unchanged behaviour). That means verified TLS, no redirect, no unread next page, a fresh `Date` and a JSON body. A grant other than `REPORT_SCOPE`, or a path outside the plan, is refused. The package boundary test now names two importers of the network transport: `github_recheck` and `github_runner_report`.
  - It builds the existing `RunnerIdentityReport` through `capture_report` and signs `report_bytes` (canonical).
  - Before returning, it judges the signed report with the engine's own judgement, `github_runner_identity.approved_report`, split out of `_approved` without changing behaviour, over the engine-pinned trust root. Anything but `pass` refuses (`runner_report_refused: ...`, `runner_report_unread: ...`). The engine judges the report again, from scratch, at authorization and before the send.
  - No approval or unpinned trust root: refused before any request. No verdict, endpoint, permission, App, installation, namespace or principal comes from the caller, and no token is held in or returned with the report.
- **Finding, fixed (#1129).** A `bot_execution` trust-root entry may hold several bot namespaces. A `runner-app-<id>` key that also held the release or publication namespace was accepted as runner evidence, which made the runner and the bot one identity. RED: `approved_report` returned `pass`. The engine now refuses a runner report from a key whose entry holds any other namespace (`unknown`).
- **Owner provisioning:** [`docs/forarbeider-ar7-provisioning.md`](../forarbeider-ar7-provisioning.md). It gives exact steps, their order, and rotation for:
  - the reader App with `trust/github-reader` and its pin;
  - the runner key and its `runner-app-<id>` entry with `ENGINE_TRUST_ROOT_SHA256`;
  - `trust/runner-installation` with its pin.

  It keeps code readiness apart from owner approval.
- **Tests** (`test_forarbeider_ar7c7_runner_report.py`, offline): the runner App on AR7c-3's TLS fixture GitHub beside the engine's reader (`forarbeider_runner_report_support`), with throwaway keys.
  - **Positive, path A.** The producer's report, never hand-built, verifies under the trust root as `runner-app-<id>`. The authorization check passes, and the pre-mutation recheck passes with a bound of at most `ended_at + 120 s`, which expires on the engine clock. The runner's requests are exactly the mint and the four planned reads.
  - **Refused:**
    - replay into another attempt's authorization or pre-mutation recheck, or an invalid attempt id;
    - another installation, wider installation permissions, another repository, a wider token, a suspension;
    - another App's key, a missing App key;
    - a foreign, unbound, observer or revoked signing key, or a key shared with the bot;
    - a report tampered after signing, or carrying another report's signature;
    - a missing page, a stale `Date`, a GitHub error, a malformed body, GitHub unreachable;
    - a report gone stale before authorization;
    - protection changed, or the approval withdrawn, between authorization and the send;
    - no approval, no trust-root pin, or the shipped engine.
  - **Rotation:** a rotated `runner-app-<id>.<label>` key still passes.
  - **Path B:** blocked with a genuine report.
- **Unchanged:** AR7c-6's freshness guard and refusal semantics, the append-only attempt and evidence records, the STOP latch and recovery, the TOCTOU limits, and `production_execution_disabled`.
- **Production blockers:**
  - the owner acts in the provisioning document;
  - a reviewed change that calls the producer from the publication runner *(AR7c-8, below, in simulation)*;
  - the other gates AR7c-5 lists;
  - path B's own identity contract.

**AR7c-8 status: `execute` makes the runner's report for the attempt it runs (#1071, #738).** Simulation only. `Production` carries no runner credentials, no workflow or command runs `execute`, and production stays denied.

- **What was missing.** Nothing on the publication path called AR7c-7's `produce_report`. An attempt's `ProtectionOffer` held only what its caller put there, and the attempt id is derived inside `execute`, under the workspace lock, so a runner could not reliably answer the challenge of the attempt that would run. RED on `cbe0bfca` (main after #1131, with the tests and the unwired module): 20 of 25 integration tests fail with `Simulation.__new__() got an unexpected keyword argument 'runner'`.
- **The real entry point.** `publication_execute.execute(request, environment)` is the only way to send. No CLI, workflow or other module calls it today, so there is no production runner process to wire, and none is invented here.
- **The seam** (`publication_runner_report.with_runner_report`): `execute` calls it under the workspace lock, after `_step` derives the attempt (`attempt_id_of(transaction_id, sequence)`), and before `authorize`.
  - It takes the attempt id from `_step`, the transaction id from the transaction, and the credentials from `Simulation.runner`. The runner loads them on its own host with `github_runner_report.load_runner_credentials`, which reads a `0600` regular key file.
  - It calls `produce_report(attempt_id, transaction_id, credentials)` and puts the report in the offer, beside the offered signed evidence and witness anchor. The runner's report replaces any report the caller offered.
  - The request it returns is the one `execute` goes on with, so authorization (`ar7_repository_settings`) and AR7c-6's recheck before A6 judge the same report, for the same attempt and challenge. Each is a new engine judgement.
  - **Only the execution path's own report is ever judged by `execute`** (review follow-up). On path A with an offer, a runner report the caller put there is never used:
    - with credentials, the runner's own report replaces it;
    - without credentials, it is dropped, keeping the evidence and anchor, so `runner_identity` stays `unknown` and AR7c-6 refuses before A6.

    RED on `f10a2efe`: an authentic report for the exact attempt, placed in the offer with `Simulation.runner=None`, published with one A6 post.
  - It changes nothing for path B (no runner App) or without an offer (no evidence to pair). `Production` has no `runner` field.
- **Failure by when it happens:**
  - **Before authorization** (no approval, no pinned trust root, an unusable key file, another App's key, a foreign, unbound, revoked or shared signing key, an unread page, a suspension): `produce_report` raises out of `execute`. No attempt record, no writer claim, no read by the engine, no post. The attempt id is not consumed.
  - **After `prepared_to_send`, before A6** (protection changed, GitHub unreachable, the report altered or answering another attempt, or the report or read expired at the boundary): AR7c-6 records `refused` with its reasons (`pre_mutation_recheck_refused` or `pre_mutation_recheck_expired`). No post, no latch, no `outcome_unknown`. The next `execute` is a new attempt with a new id, challenge and report.
  - **After an ambiguous A6:** `outcome_unknown` and the latch, as before. The next `execute` is `recovery_required`: no new report, no read, no second post.
- **Tests** (`test_forarbeider_ar7c8_runner_wiring.py`, 28 cases, offline). One engine build holds the execution rig and the AR7 world (`forarbeider_runner_wiring_support`): the union of both trust roots and both witness-log registries, pinned by `monkeypatch`. `judged` is wrapped only to observe it or to change GitHub or the offer at a named checkpoint; the engine's judgement is never replaced, and the `pre_mutation_recheck_passes` double is not used.
  - **Positive, path A:**
    - `execute` publishes once (`prepared_to_send`, `published`), with `ar7_repository_settings` `passed`;
    - the engine judged the same producer-made report at authorization and at the recheck, for `next_attempt_id`'s attempt, with that attempt's challenge;
    - the runner minted one token.
  - **New attempt after refusal:** a protection change at the first recheck gives `refused`; the next `execute` has a new attempt id, a new nonce and a second runner read, and publishes; no latch.
  - **Refused before authorization:** every case in the failure list above, plus a key file others can read and an expired approval.
  - **Refused at the recheck:** every case in the failure list above.
  - **Ambiguous:** `outcome_unknown`, then `recovery_required`, one post, one runner read.
  - **Path B:** with credentials, nothing is read or signed and nothing is pushed.
  - **Production:** denied, nothing read.
  - **No credentials:** refused at the recheck, nothing sent, including when the caller supplied a genuine report for the exact attempt (dropped, never judged).
  - **Credentials and a genuine caller report:** the caller's report is replaced by the producer's own, for the same challenge, and the attempt publishes.
  - **No offer:** no evidence is invented; refused with `repository_settings_unverified_ar7_pending`, and nothing is read.
- **Unchanged:**
  - AR7c-6's recheck and freshness guard, never waived;
  - the append-only, hash-linked attempt records, the writer claim, the STOP latch and recovery;
  - `production_execution_disabled`;
  - the TOCTOU, bypass-list and repository-list-completeness limits.
- **Production blockers:**
  - the owner acts in [`docs/forarbeider-ar7-provisioning.md`](../forarbeider-ar7-provisioning.md);
  - a production runner that loads its credentials and runs `execute`, once production is enabled;
  - the other gates AR7c-5 lists;
  - path B's own identity contract.

**AR7c-10 status: a sent transaction is `unchanged` only once A7 verified it (#738).** Simulation only; production stays denied.

- **The defect.** `execute._settled` returned `unchanged` for any transaction whose last attempt was `published`, and for any receipt whose integrity verified. But `published` on an attempt is A6's own judgement (an oid answered and `main` read as it, or a push landed), not A7. A7 is `publication_remote_recovery.recover`: it verifies the commit on the remote, writes the receipt, settles the ledger and makes A8 possible. So a transaction A7 had never verified, or had classified `published_authorization_unknown` or `published_unauthorized`, read as finished. RED on `345540e0` (main after #1138): 12 of 18 tests in `test_forarbeider_ar7c10_published_without_receipt.py` fail with `'unchanged' == 'verification_required'`.
- **The fix** (`publication_execute._settled`). It returns `unchanged` only when a `published_authorized` receipt for this transaction names a commit the attempts sent, or any such receipt when no attempt record remains. It returns `verification_required` (a new `ExecutionStatus`, `publication_execution_models`) when a commit was sent or a receipt shows a published commit, but nothing authorized verifies it. Otherwise nothing changes: `recovery_required` for `prepared_to_send` or `outcome_unknown`, and a new attempt for anything else.
- **Invariants:**
  - `verification_required` sends nothing, writes nothing, never touches the latch or the ledger, and never deletes or rewrites an attempt record;
  - the `published` attempt record keeps its meaning (A6's), and the verdict stays recovery's: a receipt is never made without reading the remote;
  - the ledger is settled only by `recover`, for a `published_authorized` receipt; A8 (`attest`) still refuses anything else;
  - a receipt for another transaction or another commit never stands in for the sent one, and a receipt chain that does not verify refuses (`corpus_tree_mismatch: receipts`).
- **Tests** (`test_forarbeider_ar7c10_published_without_receipt.py`, 18 cases, paths A and B where both apply): no receipt, repeated, reservation open and no attestation; authorized receipt, settled once, `unchanged` repeatedly; A7 failing midway, then completed; `published_authorization_unknown` and `published_unauthorized` receipts; receipts for another commit or transaction; a tampered chain; `outcome_unknown` and a dangling `prepared_to_send` still `recovery_required`. Seven earlier tests that asserted `unchanged` with no authorized receipt now assert `verification_required`; each still proves one send.
- **Not changed:** `production_execution_disabled`, `decide`, the AR1, FC7b, AR5 and AR7 gates, recovery, the ledger, attestation, STOP and RESUME. Nothing chains `execute` to `recover`: the caller runs A7.

**AR7c-11 status: production reads STOP and budget from durable state, not the caller (#738; AR7c-9 P0-10).** Production stays denied; this adds evidence, never a passing path.

- **The defect.** `execute` built the production `AuthorizationContext` without the request's workspace or durable ledger. So `stop_latch` read only the adapter's default `latched=False` and passed while the workspace's latch was set, and `budget` replayed `inputs.ledger`, the bytes the caller offers, and passed on them while the durable ledger held no reservation. `authorize` itself already read a workspace it was handed (a durable latch over `latched=False` failed), but production never handed it one. RED on `f6d09972` (main after #1145): 18 of 24 tests in `test_forarbeider_ar7c11_production_stop_budget.py` fail; the six that pass are that already-closed case, a caller claiming a STOP, and four simulation regressions.
- **The fix.** `publication_execute._context` passes `request.workspace` and `request.ledger` to production; `publication_authorize` reads them:
  - `stop_latch`: a latch in the workspace, or the adapter's claim of one, fails (`stop_latch_set`); a broken latch chain refuses (`corpus_tree_mismatch: stop_latch`) before anything is recorded. In production, an unset latch is `unavailable` (`stop_latch_unanchored_production_witness_ar7_pending`) and no workspace is `unavailable` (`stop_latch_workspace_missing`): no witness anchors the workspace there, so an absent latch is never read as a RESUME.
  - `budget`: production replays the durable ledger (`publication_ledger.entries`), never `inputs.ledger`; no durable ledger fails (`ledger:durable_ledger_missing`), an unreadable one fails (`ledger:unreadable`), and another release's open reservation fails (`ledger_settlement_pending`), as in simulation. A reading that would pass is `unavailable` (`budget_ledger_unanchored_production_witness_ar7_pending`): the repository and the head are bound only by the AR5 witness, which production does not have yet.
- **Trust boundary.** Production's workspace and ledger are paths in the caller's `ExecutionRequest`. Until AR7 provides a production witness they are not authority: they can only deny. Nothing they show makes a check pass.
- **Not changed:** `production_execution_disabled`, `decide`, the AR1, FC7b, AR5 and AR7 checks (the three `ar5_*` anchors stay `unavailable` in production with their reasons), simulation (the same checks, the same readings), the ledger's accounting and settlement, STOP and RESUME. Production execution writes nothing more than before: its `denied` attempt record, and the latch only for a revoked approval or an owner STOP in force.

**AR7c-12 status: a concrete runner-identity signer (#1071, #738).** Simulation only; production stays denied, and no key is generated, registered or rotated.

- **The gap.** `produce_report` signed through the abstract `github_runner_report.Signer`, and only the test-only `KeySigner` implemented it: no runner host could make a signature. RED on `d9560a0e` (main after #1147): `test_forarbeider_ar7c12_runner_signer.py` cannot import `lovspor.forarbeider.github_runner_signer`, and every `def sign(` in `src/` is a Protocol stub.
- **The signer** (`github_runner_signer.load_runner_signer`, `RunnerKeySigner`). It writes the armored Ed25519 SSHSIG (OpenSSH `PROTOCOL.sshsig`, SHA-512 message hash) in `lovspor-forarbeider-runner-identity` over the exact report bytes: what `policy_trust.check_signature` already verifies with `ssh-keygen -Y verify`. Ed25519 is deterministic, and the tests prove the signer's bytes equal `ssh-keygen -Y sign`'s for every test key and for empty, binary and 70 KB payloads, and pass `check_signature` and `approved_report` unchanged. There is no new format and no second verifier; verification stays OpenSSH's.
- **Signing in-process (review findings F1, F2).** The first version ran `ssh-keygen -Y sign -f <key file>` itself. Review found two holes, both reproduced on `b606842d`: (F1) the program was found through the inherited `PATH`, so an `ssh-keygen` placed first on it ran with the key's path and could read the key; (F2) the key was checked, then reopened by name by `ssh-keygen`, so a file swapped in between was the key that signed (only the final envelope check kept that signature from being returned). Passing the checked descriptor to `ssh-keygen` (`/dev/fd/N`) is not portable: `ssh-keygen` opens the key file several times, and on macOS `/dev/fd/N` shares one offset, so the second read fails. The signer therefore starts no process: it signs with `cryptography` (already a core dependency through `pyjwt[crypto]`, the App key's JWT signer) from the bytes read through one checked descriptor. No executable is chosen, so `PATH` plays no part (F1). No pathname is reopened after the check, and the bytes that were checked are the bytes that sign (F2).
- **Key custody.** The key file comes from the runner's own configuration. Each load and each signature opens it once: the name is `lstat`ed (regular file, not a symlink), opened `O_NOFOLLOW | O_NONBLOCK`, and the open descriptor is `fstat`ed (the same inode, owned by the runner's user, no group or other mode bits). It must be at most 4 KiB and hold one unencrypted OpenSSH Ed25519 private key whose secret is the key its header names; the App's PEM key never qualifies, so the two credentials are separate files. A signature also needs the same inode and the same key as at loading. It signs only in the runner-identity namespace; no agent takes part. Refusals are fixed strings (`runner_signer: ...`). The key bytes and the loaded key live for one call only; none is kept, logged or shown.
- **Remaining assumptions.** Whoever can write the key file's directory or the file itself as the runner's user can replace the runner's key; the checks make such a replacement fail closed (`key file changed since it was loaded`) but cannot stop it. Directories above the key file are not checked for symlinks; their integrity is the runner host's. Python cannot wipe the key's bytes from memory after the call. `ssh_verify` still finds `ssh-keygen` on `PATH`; that is the verifier's own question, outside this change.
- **What the engine still decides.** The key's binding to `runner-app-<id>`, revocation, and exclusivity of the namespace (#1129) stay the engine's, at authorization and at the AR7c-6 recheck. The tests run them against the concrete signer: a foreign, unbound, stranger, revoked, publication-shared or bot key is refused before authorization; an altered report or another attempt's challenge is refused at the recheck, with no post.
- **Integration.** `execute` in simulation with `RunnerCredentials` loaded as a runner host loads them (`load_runner_credentials(app key file, load_runner_signer(signing key file))`) publishes once: one report for the attempt, judged at authorization and at the recheck, one A6 post; a second `execute` posts nothing. Path B stays blocked and production stays denied.
- **Not changed:** `production_execution_disabled`, `decide`, the AR1, FC7b, AR5 and AR7 gates, the verifier, the report format, credentials, trust pins, Apps, workflows and transports.

**AR7c-13 status: the SSHSIG verifier runs only the system's `ssh-keygen` (#1153).** Production stays denied; nothing else changes.

- **The hole.** `lovspor.ssh_signature.ssh_verify`, the one OpenSSH call behind every `policy_trust.check_signature` (owner policy, bot execution, anchor witness, protection observer, runner identity), ran `"ssh-keygen"` from the inherited `PATH`, with the inherited environment. Reproduced on `db61e17b`: an `ssh-keygen` placed first on `PATH` received the verification argv and printed a forged `Good "<namespace>" signature for <principal> with ED25519 key <fingerprint>` line. `check_signature` then answered `signature_verified` for an altered message, and for a genuine signature over an unrelated message. The fingerprint is public (it is in the trust root), so the forgery needs no secret. The Python checks before the call (envelope, namespace, trust-root entry, role, revocation, validity window) still applied, but the cryptographic verdict was the fake's.
- **The policy.** `ssh_verify` runs exactly `TRUSTED_SSH_KEYGEN`, `/usr/bin/ssh-keygen`, which is OpenSSH's system location on macOS and on the Ubuntu CI runners. It runs it only if `trusted_executable` holds. Every path is `lstat`ed, so a symlink is refused as itself. The program must be a regular file with an execute bit, owned by root, and not writable by group or others. `/`, `/usr` and `/usr/bin` must each be a real directory, owned by root, and not writable by group or others (a sticky world-writable directory is refused too).
- **Failure.** There is no search and no fallback. An untrusted or missing program is "cannot run" (`None`), which `check_signature` reports as `signature_unverifiable`, as it already did for a program that could not start or timed out. A Homebrew or user-installed `ssh-keygen` is never used.
- **Environment.** The program runs with an empty environment, so `PATH`, an agent socket and the locale cannot steer it.
- **Unchanged.** The argv (only `argv[0]` is now absolute), stdin, timeout, temporary files and output contract are the same, and the trust-root semantics are untouched.
- **Residual assumptions.** Root, and whoever can write `/usr/bin` as root, decides what `/usr/bin/ssh-keygen` is; the check runs just before the exec, so a swap in that window needs root. A host without `/usr/bin/ssh-keygen` verifies nothing (every signature is `signature_unverifiable`). `crosswalk.approval` had the same `PATH` pattern (#1167); it now runs its `ssh-keygen -Y find-principals` and `verify` through the same policy, via `ssh_signature.run_trusted_ssh_keygen`.

**#1040 status: cryptographic integrity of a past publication versus its authorization.** Production stays denied; no live gate changes.

- **The contradiction.** Recovery's path B `signature_class` was documented as judging a key revoked since "as if not revoked", because a revocation in the trust root carries no time. It emptied `revoked_blobs` but still handed `root.revoked` to `ssh-keygen -Y verify -r`, so a revoked bot key failed integrity (`bot_signature:signature_invalid`). AR6a's recovery `manifest_signature_check` failed it too (`manifest_signature:signer_key_revoked`). Reproduced on `0cac6584` with throwaway keys, on both paths: publish, then recover with a root that revokes the bot key. The result was `integrity_failed` (`ar6_release_manifest_signature`) and `halted_integrity_failed`. The `untimed_key_revocation` authorization verdict was recorded but never decided anything, because integrity is judged first.
- **Decided semantics** (owner goal for #1040, option (b)):
  - A mathematically valid historical signature is not made invalid by a later, untimed revocation.
  - An untimed revocation never establishes authorization. Any revoked key leaves the authorization `authorization_unknown` (`untimed_key_revocation`), so the publication is `published_authorization_unknown`: latched, `not_attestable`, settlement withheld, and `execute` answers `verification_required`.
  - Live execution still refuses a revoked key.
- **The primitive.** `policy_trust.check_historical_signature` is `check_signature` on the same root with no revocation, neither `revoked_blobs` nor the `-r` list. The listed key, its role and namespace, its validity window at the publication's time and OpenSSH's verdict still decide. An altered message is still `signature_invalid`, junk is `signature_malformed`, and a stranger, the wrong role, the wrong namespace or a time outside the window are refused.
- **Where it is used.** Only in recovery's integrity checks of a publication that already happened:
  - path B `signature_class` (`publication_remote._signature_reasons`, at the commit's stated time);
  - `manifest_signature_check` (`verify_published_manifest_signature`, at the `prepared_to_send` time).

  Path A's `signature_class` is GitHub's verification and never involved the trust root. A test pins the importers (`publication_remote`, `publication_manifest_signature`) and the single caller of `verify_published_manifest_signature` (`publication_integrity`).
- **Live gates unchanged.** These keep `check_signature` and refuse a revoked key: the authorization's `ar6_release_manifest_signature`, `_still_current` before the send, path B's `verify_commit`, `_publisher`, the policy and control records, attesting, the runner report, the observer and witness checks. A revoked bot key is still `denied`, latched, with nothing sent, on both paths.
- **Recovery attestation.** For a publication that is not `published_authorized`, recovery now asks only whether an attestation exists: none is `not_attestable`, one is `invalid` (latched). It no longer re-derives the facts through the reader, which judges keys at recovery's time and would call a publication with a key revoked since an invalid proof when no attestation exists. `published_authorized` is unchanged.
- **Unchanged and fail-closed.**
  - The reader (`verify_publication`), `attest` and the AR6c auditor still judge keys at their own time with the full revocation list. A key revoked since is an `invalid` proof or `release_invalid`, never `attested` or `verified_window`.
  - A receipt is immutable. A key revoked after a `published_authorized` receipt makes its re-derivation differ, so recovery refuses with `receipt_conflict` and sets the latch; the receipt is not rewritten.
  - A key *expired* since is judged at the publication's time in recovery (as before) and at their own time by the reader and auditor (as before).
- **Not here:** timed revocations of keys (a signed revocation time that could make a past publication `authorized` or `unauthorized`), and the reader's and auditor's vocabulary for unknown authorization. Both are AR8 questions.

**FC1b and FC2 status (#738, D4; §3.2, §3.3).** Roadmap M5. FC1b compares HTML evidence by its nonce-normalized digest. FC2 adds `terms_basis: none_identified`, with an owner-confirmed terms search and the terms locus.

- **Where it compares:**
  - `policy_source.source_faults`: the signed terms copy against the terms page a current fetch run read;
  - `batch_clearance`: a staged chapter's page against the pages the proof run fetched (`PAGE_NOT_FETCHED`).
- **The rule:** a raw match still matches. Otherwise the two normalized digests must be equal under the current rule (`regjeringen-csp-nonce/1`, FC1a):
  - on the policy side, the digest is computed only from signed bytes that still hash to the policy's raw digest;
  - on the chapter side, only from saved page bytes that hash to the staged `source_sha256`;
  - on the run side, it is **recomputed from the run's verified stored bytes**, never taken from the record (review finding P1). A page whose recorded `normalized_sha256` is not its bytes' refuses the whole proof (`release_record_corrupt: source_proof source_proof_inconsistent: normalized_mismatch`). A chapter page whose stored bytes are missing, not private or not the recorded ones gets no normalized entry, so it can never establish equality. This checks the record's consistency only; it does not prove what regjeringen.no served, and the owner-only staging directory stays the trust boundary.
- **Fail-closed and unchanged:** any byte change outside the nonce values, or a nonce outside the grammar, still denies (`terms_changed`, `page_not_fetched`). robots.txt is always compared raw. A schema 2 run record has no normalized digest and is compared raw, as before. Pages stay stored and named by their raw digest, and no record schema changes.
- **FC2, the record.** `TermsSearchRecord`, stored under `terms_searches/` by digest and confirmed by the owner with a typed phrase (`policy terms-search --request`). It holds:
  - the terms locus and the digest of the owner's locus copy;
  - the pages searched with their read dates (the locus among them, none read after the search);
  - the method;
  - the finding `no_text_reuse_terms_identified`;
  - `grants_licence: false` and `rights_basis: åndsverkloven § 14`;
  - an expiry at most 30 days after the search, or up to 90 with a recorded `extended_validity_decision`.
- **FC2, the policy.** `policy sign-none-identified` writes a schema 2 policy (`terms_basis: none_identified`, `terms_search_sha256`). Its `terms_url` is the search's locus, and its `terms_page` evidence must be the locus copy the search hashed. The search may neither outlive the policy nor be decided after it. Schema 1 (page basis) records serialize byte for byte as before.
- **FC2, the clearance.** Every evaluation re-reads the search. Faults:
  - `terms_search_expired` at or after the expiry;
  - `terms_search_invalid` if the search contradicts the policy;
  - `terms_locus_changed` when the current proof's locus differs from the signed copy beyond its nonces, or comes from another URL.

  A missing or edited search refuses.

**FC9 status, withdrawal v2, slice 1 of 3 (#738; §3.6, §9.7).** Roadmap M6. Slice 1 prepares one forward-only withdrawal as exact bytes from an owner-signed instruction, and stops withdrawn material from coming back through a later release. Nothing is published: the preparation is pure (`withdrawal_proposal.prepare_withdrawal`), and production stays denied.

- **The instruction** (`WithdrawalInstruction`), an owner record in `lovspor-forarbeider-policy`, with its own record type and domain (`lovspor.forarbeider.withdrawal.v2`).
  - It names the repository, the document, the published version and the exact bytes of its file as published now (`published_sha256`).
  - It names the release manifest that published that version, the FC6 manifest and the policy.
  - It names one or more scopes: `version`, `part` (id and raw page digest), `span` (part, id and text digest) or `attachment` (raw digest). There is no wildcard. A version scope stands alone, a span inside a withdrawn part is refused, and scopes are sorted and unique.
  - It carries a reason code, never free text, and holds for at most seven days.
  - A `WithdrawalRevocation`, also owner-signed, revokes it by the digest of its bytes.
- **Refused** (`withdrawal_refused: <detail>`):
  - unsigned, forged, tampered, bot-signed or wrong-namespace instructions (`instruction_invalid:<reasons>`);
  - signed after the check time, expired (`instruction_expired`) or naming another repository (`instruction_foreign`);
  - revoked (`instruction_revoked`). A revocation that does not verify refuses too (`revocation_invalid`): unverifiable is wrong;
  - an instruction whose release manifest is missing, not under its own digest or not canonical, or which did not publish this version from this FC6 manifest under this policy (`material_mismatch:release`);
  - evidence that is missing or does not reproduce (`material_mismatch:evidence`);
  - a catalogue entry or file other than the one named (`material_mismatch:published`);
  - a published file that is not exactly the version's rendering with the tombstones already registered (`material_mismatch:rendering`);
  - a scope naming content the published version lacks, including an annex part, which is never published (`scope_invalid:<scope>`);
  - a scope another instruction already withdrew (`scope_already_withdrawn`), or a withdrawal only partly present (`partially_applied`).
- **Tombstones** (`Tombstone`) are deterministic: `tombstone_id` is the digest of the content.
  - The content keeps the provenance: the version, the release manifest, the FC6 manifest, the policy, the instruction's digest and the file digest before the withdrawal.
  - It records, by digest only, every span text, part page and attachment the scope covers.
  - It states `history_erased: false` and `prior_copies: retained_outside_control`.
- **The proposal** writes the register `withdrawals.json` (every tombstone, only ever growing). It removes the file (version scope) or re-renders it with one fixed marker line per withdrawn part or span and a `withdrawals` count in the front matter. It updates the catalogue entry's digest and size or removes the entry. It writes `INDEX.md`, which lists withdrawn versions and counts tombstones. It writes the withdrawal manifest `withdrawals/<sha256>.json`, which carries the instruction's exact record so a reader holding the trust root can check what was asked against what was done. Every other document's bytes are untouched.
  - The publication tree grammar admits the two new roles, `register` and `withdrawal_manifest`. `publication_stage.base_files` reads them.
  - A release proposal never writes them.
- **Idempotency.** Tombstones are computed from the instruction and the evidence only, so an instruction already in the register is reported `already_withdrawn` and proposes nothing.
- **No silent reappearance.** A release proposal carries the register unchanged and keeps the index listing it. A batch document matching a tombstone of its document halts the transaction (`prepare:withdrawn_material`). It matches if it is the withdrawn version itself, or if it holds a withdrawn span text, part page or captured attachment, matched by digest so renumbered ids still match. The match is document-scoped and conservative: a version tombstone also blocks later versions that keep any of its text, until an owner decision lifts it. That decision is not designed here.
- **The register agrees with the manifests** (`withdrawal_register.read_register`). The register is checked against the withdrawal manifests in the same base tree, so a lost or shortened register cannot let withdrawn material back in. A release halts (`prepare:base_tree_inconsistent`) and a withdrawal refuses (`base_tree_inconsistent`) when:
  - the register is not its canonical bytes (`register_invalid`);
  - a manifest is not its canonical bytes, does not sit at the path its own digest names, carries an instruction whose canonical digest is not the one it states, or holds a tombstone of another instruction, version, release manifest, FC6 manifest, policy or reason (`manifest_invalid`);
  - a tombstone is in two manifests, the register holds fewer or more tombstones than the manifests together, or there are manifests without a register or a register without any manifest (`register_inconsistent`).
  - A tree with neither a register nor a manifest is a genuine pre-withdrawal repository and reads as no withdrawal. This is the consistency of one base tree, not historical authentication. A tree from which the register and every manifest were removed together still reads as never withdrawn; catching that needs the commit history and is slice 3's.
- **Unchanged in slice 1:** receipts, their authorization classifications and the ledger. A prepared withdrawal reserves no budget, writes no receipt and relabels nothing (slice 2 publishes it, below). The B1b `batch withdraw` of the manual corpus stays as it is.
**FC9 status, withdrawal v2, slice 2 of 3: controlled withdrawal publication (simulation only).** Owner decisions D-A to D-E (2026-12-09): a withdrawal is a remediation operation, path A only, with production denied. Each layer reuses the release pipeline's components; there is no second publishing or ledger system.

- **Transaction** (`publication_models.WithdrawalTransaction`). It binds:
  - the instruction digest and its owner signature's digest;
  - the owner `RemediationAuthorization` digest;
  - the proposal's files, removals included, and the withdrawal manifest;
  - the path and the base.

  Its validator refuses any other file: one document (the instruction's), `INDEX.md`, `catalogue.json`, `withdrawals.json` and one new manifest. A release manifest or a second document is refused.
- **AR4a journal** (`publication_stage`). An operation with no target removes its file. A rollback restores it from staging, and the read-back expects the deletion. A release journal serialises byte-identically.
- **Preparation** (`withdrawal_publication.prepare_withdrawal_publication`). It runs slice 1 over the clone's base tree, verifies the remediation and its bounds, keeps the owner signature as a create-only private record, and writes the journal. Crash recovery reconstructs or rolls back.
- **Remediation authorization** (`withdrawal_remediation`). An owner record in the policy namespace. It is single-use and bound to one instruction and to path A. It carries `max_files`, `max_bytes`, a validity of at most 7 days, and the conditions it may pass (`permits_under`: `owner_stop`, `withheld_halt`). To revoke it, the owner revokes its instruction.
- **Accounting** (`release_ledger_models.RemediationEntry`, `publication_ledger.remediate`). One `remediation` entry per authorization, kept apart from the ordinary books. A second spend is refused (`remediation_authorization_spent`), and an exact retry is `already_applied`. A successor ledger's genesis carries no spends (the M14 format is unchanged), so single use is read across the verified lineage: step 5 and the ledger write both read every predecessor's witnessed chain (`publication_lineage.predecessor_entries`), and an authorization spent before a succession stays spent after it, even when nothing was published. An exact retry (same transaction, instruction and amounts) stays allowed and is `already_applied` from the predecessor's own entry: the successor writes no second entry, so the whole lineage holds one spend per authorization. Any other spend under it is refused. A replay of a published withdrawal is also stopped by the register (`already_withdrawn`).
- **Step 5** (`withdrawal_authorize.authorize_withdrawal`, decided by the unchanged `decide`):
  - the prepared journal of exactly this transaction, equal to the one recomputed over the base. Every previous byte string the journal stages is proved against the base commit's own Git tree, never only against the journal's digests;
  - the instruction with the offered revocations, and its owner signature;
  - the remediation, its bounds and its single use;
  - publisher, trust root, remote head, path A identity and repository settings, as for a release;
  - the bot's AR6 signature on the withdrawal manifest (`lovspor-forarbeider-release`, with its own record type);
  - the STOP, latch and ledger-halt rules of §9.3 step 5.

  Ordinary publication stays denied: release authorization is unchanged.
- **Send** (`withdrawal_execute.execute_withdrawal`). In order:
  1. a re-check under the locks;
  2. the proposal bytes re-hashed;
  3. the authorization spent once in the ledger;
  4. `prepared_to_send`;
  5. the pre-mutation gate;
  6. the instruction's and the remediation authorization's `valid_until`, read on the engine clock immediately before the mutation: either one expired refuses the send;
  7. one `createCommitOnBranch` with `expectedHeadOid` = base: the written files, both signatures, and a deletion per removal.

  A lost response is `outcome_unknown`, latched and never re-sent. The public entry point with evidence in hand (`publish_withdrawal_authorized`) keeps the same rule: a transaction already sent, or with an attempt pending or of unknown outcome, is never sent again. Path B is refused. A withdrawal never clears a latch.
- **Integrity, receipts and recovery** (`withdrawal_integrity`, `withdrawal_recovery`). The commit class of §9.3a 2a. A key revoked since is judged as for a release (#1040), and the revocation then decides the authorization. Recovery writes one receipt and never re-sends or accounts twice. It halts with the latch on a foreign or invalid commit, and never relabels an earlier receipt. Release recovery passes over a withdrawal commit only when a `published_authorized` withdrawal receipt in the **witnessed** receipt chain names it **and** the commit, re-derived from the remote, is that withdrawal: path A, verified by GitHub for the App, on the manifest's base, changing exactly the manifest's files, the manifest and both signatures, with the bot's signature on the manifest and the owner's on its instruction. The receipt's classification is not proof on its own: recovery settles a crash-pending receipt (AR5b) before reading the chain, and anchoring proves continuity, not authorization. So the budget ledger's witnessed lineage must also hold the `remediation` spend for the receipt's transaction, naming the instruction the commit's manifest carries, and that transaction's witnessed attempts chain must hold a `prepared_to_send` naming this commit's manifest on its parent (the spend binds a transaction, the attempt binds the commit to it). Only the **last** `prepared_to_send` counts, the receipt must name exactly it (attempt id and time), and no record may refuse or deny that attempt. A pending ledger entry or attempt record does not count. Withdrawal recovery closes a `prepared_to_send` the witness never held as `refused` (`recovered_not_sent`) right after settling it, since the send runs only once the witness holds that record. So a late anchor never reads as a send. The witness holds one pending record at a time, so before settling, recovery first keeps this disposition durably beside the chain (`withdrawal_unsent/<record digest>.json`). Every run syncs the mark's directory entries, the folder's in the workspace and the mark's in the folder, before settling: the witness keeps the anchor through a power loss, so the mark must too, also when an earlier interrupted run created it unsynced. A recovery interrupted between settling and closing then closes the attempt on its next run. The mark can only refuse, never admit. Withdrawal recovery's own classification applies the same rule: a commit judged against an attempt that a record refuses or denies is `published_unauthorized` (`attempt_failed`), with the latch set. Without a witness or a ledger, nothing is passed over.
- **Known limits, carried to slice 3 or a later decision:**
  - The unsent mark (`withdrawal_unsent/`) is local and not anchored. A targeted removal or restore of the workspace that drops the mark but keeps an attempt the witness already anchored is not detected. This is the limit of any local folder: AR5 anchors heads, not side marks.
  - Revocation evidence is what the runner is handed: the instruction is re-checked against it at step 5 and again at send, and both checks record the revocation digests. Proving that the set is complete needs an anchored revocation source, which does not exist yet. Production stays denied.
  - A key revoked after receipting turns a re-run of recovery into `receipt_conflict` with the latch. This fails closed, as for releases.
  - ~~The auditor classes a withdrawal commit as `foreign_commit`.~~ Closed by slice 3a: the auditor verifies a withdrawal commit and the register's history across its window (AR6c above). Authorization at publication stays runner-only, as for releases.
- **Remaining, finite:**
  - **slice 3, independent verification:** B2 reader and auditor checks of a withdrawal commit against its manifest's instruction, the trust root and the register.
    - The auditor half is slice 3a (AR6c).
    - The `independently_verified` record is slice 3b (`withdrawal_independent`, verifier `withdrawal-independent/1`). It holds a commit only when the remote facts of 3a hold at the check time **and** slice 1's preparation, re-run on the instruction the commit carries, produces exactly the commit. That re-run is checked as of the instruction's own `signed_at`, over the reader's own base tree at the commit's parent and the reader's own artifacts.
    - Any offered revocation that verifies and names the instruction refuses (`instruction_revoked`).
    - A commit that the bot signed and that carries its manifest's bytes exactly, but that the instruction does not produce, is refused (`rederivation_differs:<path>`).
    - The record states the commit, the base, the manifest and instruction digests, the tombstone ids, the register digest after the commit, `rederived_at` and `verified_at`.
    - The record claims neither `authorization_at_publication` (runner-only, AR8) nor erasure.
    - The reader supplies the base tree and the artifacts. Nothing here reads a receipt or the runner's workspace.
  - **Deferred by owner decision (2026-12-11):** carrying v2 (B1b) withdrawals over as document-scope tombstones. A v2 withdrawal is a manifest member marked `withdrawn` plus unsigned local records (`identity_authenticated=False`), with no instruction, signer, `version_id` or span digests. So it cannot become a v3 tombstone without a new signed record or tombstone schema. No release has happened yet [O], so nothing published needs carrying over; it is designed when the first v2 withdrawal needs it. Until then, `withdrawn_in` does not see a v2 withdrawal.
  - **Tombstone lift (owner decision 2026-12-11, option A):** a tombstone is lifted by an owner-signed `TombstoneLift` (`lovspor-forarbeider-policy`, domain `lovspor.forarbeider.tombstone-lift.v1`), never by the runner.
    - The lift names one tombstone, the instruction that wrote it and its document, with a reason (`withdrawn_in_error` | `basis_resolved`). It holds for at most seven days.
    - It is published as `withdrawals/lifts/<sha256>.json`, with the owner's signature in `withdrawals/lifts/<sha256>.sig`.
    - The register never removes a tombstone: a lifted one stays listed. A lift only stops that tombstone blocking a later release, and never re-publishes anything by itself.
    - Slice 3c-2a adds the record and its check (`withdrawal_lift.verify_lift`). The check requires the owner's signature as of the check time, this repository, not expired, and a tombstone in the register for the same document and instruction.
    - **Slice 3c-2b-i:** a lift and its signature are publication files (roles `tombstone_lift` and `tombstone_lift_signature`), so a base tree holding them is read, not refused. `withdrawal_lift.read_lifts` holds each published lift at the check time, as a live gate. It never uses the historical check that only recovery's integrity may use (#1040), so a key revoked or expired since makes the lift fail, and the base with it: fail-closed. Only `valid_until` is not checked again, since the lift was already published. The base is refused (`lift_invalid:<path>:<reason>`) for a lift that is misnamed, unsigned, not the owner's, foreign, or naming no tombstone in the register. It is also refused for a signature without its lift (`lift_orphan_signature`) or for two lifts of one tombstone (`lift_repeated`).
    - **Slice 3c-2b-ii (the gate, owner-approved 2026-12-11):** a preparation may be given a `Lifting` (trust root, check time, offered lifts; `release_lifts`).
      - A tombstone stops halting the release (`prepare:withdrawn_material`) only for a lift that holds. That is either one published in the base tree, or one the owner offers that verifies at the check time; the release then carries the offered lift and its signature as new files.
      - Without a `Lifting`, nothing is lifted.
      - An offered lift that does not verify halts the preparation (`prepare:lift_invalid`).
      - So does a lift that is already published or lifts an already lifted tombstone (`prepare:lift_repeated`), and one that re-admits nothing this release publishes (`prepare:lift_unused`).
      - `TransactionContent` admits exactly the carried lifts with their signatures beside the documents, index, catalogue and manifest.
      - The index still counts and lists a lifted tombstone: the register is append-only.
    - **Slice 3c-2b-iii (send, attestation, audit):**
      - The path A payload and the path B commit publish every file of the transaction, so a carried lift and its signature are sent with the release. Integrity and recovery compare the commit with the same file list.
      - `derive_facts`, which both the release attestation and the auditor use, admits exactly the lift files a release lists in its bot-signed manifest. `release_touches_withdrawals` still refuses the register and anything else under `withdrawals/`.
      - Each carried lift must be added with its signature and be the owner's at the check time, judged live (`lift_invalid:<path>:<reason>`, `lift_not_published:<path>`). A key revoked since makes the release invalid: fail-closed.
    - **Slice 3c-2b-iv (audit):** each carried lift must name a tombstone of the register at its release's parent. That register is the one written by the nearest older withdrawal in the window, since releases never change it.
      - A lift naming none is an anomaly (`lift_names_no_tombstone:<commit>`).
      - With no older withdrawal in the window, the register lies before the boundary. That is a gap (`lift_register_outside_window:<commit>`), never a verified fact.
      - The report schema is unchanged (`publication-history-audit/2`): only new anomaly and gap strings are added.
  - **Slice 3 is complete** except 3c-1, which the owner deferred.

**M14 integration contract (for review; not implemented).** A consumed withheld publication halts the shared ledger (`ledger_withheld_unresolved`) until a separate owner-signed resolution (§9.3a). A completed forward-only withdrawal can later be **evidence** for that resolution. It never resolves anything by itself.

- **Four stages, never inferred from one another** (`WithdrawalStage`):
  - `requested`: an instruction that verifies;
  - `prepared`: the exact proposal over a stated base, from slice 1;
  - `published`: the pipeline's withdrawal commit on `main`, with its receipt;
  - `independently_verified`: a reader other than the runner re-derived the commit from the instruction, the trust root and the base, from slice 3 (3b: `WithdrawalVerification`, cited by its digest).
- **The minimal evidence a resolution would cite**, each by digest:
  - the withheld receipt's digest, its classification as recorded and its commit;
  - the complete set of withdrawal instructions, by digest. One instruction covers one document, so a withheld commit that published several documents needs one per document. Each `release_manifest_sha256` must be the withheld commit's release manifest, and together their scopes must cover every document version that commit published. A partial set is not evidence for that commit;
  - for each instruction, its withdrawal commit (a fast-forward descendant of the withheld commit) with its manifest digest and receipt;
  - for each withdrawal commit, the independent verification record, with every tombstone's id and the register digest after the commit.
  - An attachment tombstone is prepared evidence only. Slice 1 records the attachment's digest and blocks its reappearance in a release; the published tree does not hold attachment bytes as files, so no withdrawal claims that published attachment bytes were removed.
- **What it would not do:** relabel the withheld receipt's classification (fact B), close or re-open its reservation (fact C, already `consume`d or still open), or clear the latch, STOP or the ledger halt by itself (fact D). Lifting the halt stays a separate owner-signed decision that cites this evidence. Its design, acknowledge, any ledger change and any new RESUME semantics are M14's, after review.
- **What it never claims:** that withdrawn bytes are gone. Every clone, fork, mirror, cache and earlier commit keeps them.

**Migration:** the manual B1b path stays for exceptions and for the period before AR1–AR8 land. No release has happened yet [O], so nothing published needs migrating.

**Rollback:** the stop file, then revoking the policy, then revoking the credential. Published commits are withdrawn forward only (§9.7).
