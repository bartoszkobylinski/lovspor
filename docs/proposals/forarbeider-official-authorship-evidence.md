# Forarbeider: positive evidence of official authorship for government prose (#1257)

**Status:** PROPOSED design. It authorizes no code, signature, policy, publication or production GO.
**State read:** `main` at `6c8faf92` (2026-12-10). **Revision 2** (2026-12-10) applies the owner's review of `8f5a407d`: §3.1 condition 5 and the walkthrough (§3.1a), §3.4 scope binding, and §3.6 compatibility. **Revision 3** (2026-12-10) applies the owner's review of `8c84050f`: the issuing ministry in condition 5, and the acyclic digest graph (§3.7). **A1 review** (2026-12-10): §3.1b records how the implementation, after an independent review, makes the span-level evidence positive. Where §3.1b differs from §3.1, §3.1b holds.
**Tracking:** [#1257](https://github.com/bartoszkobylinski/lovspor/issues/1257), [#738](https://github.com/bartoszkobylinski/lovspor/issues/738); roadmap M2, M2a and M11 ([FC10 roadmap](forarbeider-fc10-roadmap.md)).

**Owner direction (2026-12-10).** Introduce positive, evidence-bound clearance of official government prose under åndsverkloven § 14 first paragraph. `default_rule` is **never** accepted as evidence. The mechanism must be reusable, bound to the verified source, family, document and version identity, the actual span bytes and an applicable signed legal policy. Silence of the classifiers is not enough on its own. Third-party content, ambiguous provenance, privacy and attachment findings keep precedence. Nothing is hard-coded for a document, and no per-document manual approval is added. There is no parallel authorization framework.

## 1. The gap (evidence)

The FC10 candidate Prop. 9 L (2024–2025), id3072988, was staged privately on 2026-12-10. FC6 builds a `source_complete` manifest: 6 of 6 parts, 0 gaps, attachment discovery `verified`, version id `bba6a0cf…5e5e`. FC5 assesses its 36 spans as:

| Count | Class | Evidence | Rule |
|---|---|---|---|
| 11 | `statute_text` | `chapter_context` | 4, draft-law chapter |
| 5 | `official_text` | `structure` | 6, heading |
| 20 | `official_text` | `default_rule` | 8, everything else |

FC7 refuses `default_rule` for every rule (`publication_policy.py` `NOT_EVIDENCE`; `policy_evaluation.py` `_coverage`, `default_rule_not_evidence`). Rule 8 catches every ordinary paragraph of ministry prose, so no real Prop. L can satisfy any policy. A dry run under the most permissive rules the model admits gave `rules_satisfied: False`, `entries_unresolved:20`.

## 2. Existing contracts this builds on (unchanged in their guarantees)

- **FC5** (`span_assessment.py`) assigns each span one rights class and the evidence it rests on, by fixed rules in a fixed order: the first rule that applies decides. Rules 1–7 already handle unproved parts, third-party markers, quotations by their introduction, draft-law chapters, annexes, headings and named speakers. Privacy is screened separately (`span_privacy`).
- **FC6** (`version_manifest.py`) gives the version id. It covers FC3 extraction and the `span-candidates/1` labels, **not** FC5's evidence, so a change confined to FC5 leaves version ids unchanged.
- **FC7** (`publication_policy.py`, `policy_evaluation.py`) is a `proposed` definition and a fail-closed evaluator. It never authorizes: `authorization` is `pending`, `eligible` is `False`. `NEVER_CLEARED` (`unknown`, `third_party_work`) and `NOT_EVIDENCE` (`default_rule`, `insufficient`, `conflicting`) bind every policy.
- **FC7b / M11** (`policy_authorization.py`) verifies the owner-signed `PolicyApproval` and `AutomatedPublicationApproval` against the trust root. The automated approval already carries `legal_assessment_reference`, today recorded "as stated", and `ALWAYS_BLOCKING` holds `d10_legal_assessment_not_verifiable`. The roadmap gives M11 the job of replacing that constant with "D10 only on a signed assessment binding". `release_contract_models.py` names the same binding (`implemented_by="D10 decision, then a signed assessment binding"`).

## 3. Design

### 3.1 FC5: a new evidence kind, `official_document_authorship`

Rule 8 is split. A span that reaches rule 8 gets `official_text` / **`official_document_authorship`** when **every** condition below holds. Otherwise it keeps `official_text` / `default_rule` exactly as today, which still clears nothing.

Document conditions, from facts the page bytes prove:
1. The family is one whose author is a public authority **by the document's own type**. Only `prop-l` and `prop-ls` from `regjeringen.no` qualify: a government proposition to the Storting, recommended by a ministry and approved in the Council of State. Every other family needs its own authorship rule (D9); NOU, for example, is authored by a publicly appointed committee and gets a separate rule and assessment.
2. The issuing ministry is proved. FC3's `_ministry` already refuses a conflict between the content-owner link (`div[data-nav='content-owner-link']`) and `DC.Creator`. This rule additionally requires **both** to be present and equal on every chapter page. FC5 reads that from the raw pages it is already given; FC3's records and extraction bytes are not changed (§3.6).
3. The part is a proved chapter of that document: no gap and no unproved boundary (rule 1 has already excluded these), and not an annex (rule 5).

Span conditions, which keep provenance conservative:
4. The span is a heading-free paragraph or list item, outside any quotation and outside any consultation section (FC5's existing context).
5. Every attribution in the span is resolved, and none points away from the issuing authority. Each clause with a verb of saying (FC5's `_VERB`, in straight or inverted word order: "Departementet foreslår", "… viser departementet til") is classified by its subject:
   - **the issuing authority's own statement:** the subject is the **verified issuing ministry** of this document, or one of the self-references that can only mean it or its Government, in any case and anywhere in the clause. The clause passes. Concretely, one of:
     - the exact name proved by condition 2 (for example "Energidepartementet" when both page sources say so);
     - the definite singular "departementet";
     - "regjeringen";
     - "proposisjonen".

     A generic ministry-name pattern is **not** enough. A clause whose subject is **another** ministry by name ("Finansdepartementet mener" in an Energidepartementet proposition) is attribution to another authority, so the span fails closed. The plural "departementene" is ambiguous and also fails. FC5's `_GOVERNMENT` pattern only *finds* candidate subjects; the comparison with the verified ministry decides.
   - **attribution to a third party:** a named party or public body other than the issuing authority (FC5's `_NAME`, `_PUBLIC`). The span fails.
   - **ambiguous attribution:** a group or quantifier subject ("Høringsinstansene", "Flere", "Mange", "Noen", "Enkelte", "Andre", "Samtlige", "Alle", "Ingen"), a personal pronoun ("han", "hun", "de"), or a subject the rule cannot resolve. The span fails closed.
   
   A clause without a verb of saying is a **neutral description**, including a procedural statement such as "Lovforslaget har ikke vært på høring …". The bare word *høring* is not a marker, as already in FC5. "Skriver under" (to sign) is not a verb of saying.
   
   Independently of attribution, a span fails if it has:
   - a consultation term (FC5's `_CONSULTATION`: høringsinstans, høringsuttalelse, høringsinnspill);
   - a guillemet-quoted passage of 60 characters or more;
   - a third-party marker.
   
   A failing span keeps `default_rule`. Detector silence alone never passes a span: condition 5 asks for each clause's subject to be resolved, and conditions 1–4 hold independently.

Binding: every entry already carries its part's `source_sha256` and its own `text_sha256`, and the assessment carries the version id. The new assessment format (`schema_version` 2, `span-assessment/2`) adds one document-level block, `authorship: {family, source_provider, ministry, proved_by: [content_owner, dc_creator], rule: "regjeringen-proposition-authorship/1"}`. Each entry that gets the new evidence also lists the clause classifications it passed (`own_authority`, `neutral`). The evidence therefore names the exact span bytes, the page bytes, the version and the rule that produced it.

### 3.1a Walkthrough: every span of the staged FC10 candidate

The candidate is Prop. 9 L (2024–2025), `regjeringen-3072988`, version `bba6a0cfc71be45d4df7d56cbc9219d6c1f272fbdc2f2614da0e7cfe895e5e5e`, fetch run of 2026-12-10. The corrected rule was run as a private scratch evaluation over FC5's own entries and regular expressions; no engine code was changed. Nothing in the rule names the candidate.

Document conditions:
1. The family is `prop-l` on regjeringen.no.
2. The content-owner link and `DC.Creator` both read "Energidepartementet" on all 7 pages.
3. There are 6 proved parts, no annex and no gap.

All three hold.

| Entries | FC5 today | Under the rule | Why |
|---|---|---|---|
| ch1/1, ch2/1, ch3/1, ch4/1, ch5/1 (5 headings) | `official_text` / `structure` | not reached (rule 6) | unchanged |
| ch6/1–11 (draft law) | `statute_text` / `chapter_context` | not reached (rule 4) | unchanged |
| ch1/2 | `default_rule` | **pass** | own authority: "Departementet foreslår" |
| ch1/3 | `default_rule` | **pass** | neutral: no attribution clause, no marker |
| ch2/2 | `default_rule` | **pass** | own authority: "… og departementet viser til Prop. 44 L" |
| ch2/3 | `default_rule` | **pass** | neutral |
| ch2/4 | `default_rule` | **pass** | own authority, inverted word order: "viser departementet til Prop. 116 L" |
| ch2/5, ch2/6 | `default_rule` | **pass** | neutral |
| ch3/2 | `default_rule` | **pass** | own authority: "Departementet foreslår" |
| ch3/3 | `default_rule` | **pass** | neutral |
| ch3/4 | `default_rule` | **pass** | neutral procedural statement: "har ikke vært på høring …" (bare *høring*, no `_CONSULTATION` term) |
| ch3/5 | `default_rule` | **pass** | neutral |
| ch4/2–4 | `default_rule` | **pass** | neutral |
| ch5/2–3, ch5/5–7 (Tilråding) | `default_rule` | **pass** | neutral: constitutional formula, no verb of saying |
| ch5/4 | `default_rule` | **pass** | neutral: "godkjenner og skriver under" is signing, not a verb of saying |

The result is 20 of 20 rule-8 spans pass; 16 spans are decided earlier, by rules 4 and 6. Revision 3's issuing-ministry check leaves this unchanged: every own-authority subject here is "departementet", and the document's verified ministry is Energidepartementet. No other ministry is the subject of a verb of saying.

**What the walkthrough corrected.** A first pass, with subject detection limited to capitalised names, failed two spans closed:
- ch2/2: the lower-case `departementet` inside a clause;
- ch5/4: "skriver under".

That is why condition 5 states case-insensitive, in-clause and inverted subject detection, and excludes "skriver under". The privacy state of each span is not changed by this rule. ch5/5 names the King in his constitutional function, which is a privacy matter for D10, not a rights matter.

### 3.1b A1 review: section evidence is positive, attribution is a filter

An independent review of the first A1 implementation found that condition 5 as written in §3.1 is a deny-list. A span in which no verb of saying is detected passes, which is clearance from detector silence. The review showed 19 ordinary sentences that pass while attributing a view to someone else:
- coordination: "X og departementet mener";
- a self-word that is not the subject: "… til departementet uttalt", "Som departementet mener X";
- a qualified self-reference: "den svenske regjeringen";
- attribution without a verb: "Ifølge X", "Xs syn er";
- verbs missing from the list;
- quotation marks other than «».

The implementation therefore replaces condition 5 with two layers.

1. **Positive section evidence.** The span's open heading chain must hold a heading that is structurally the ministry's own: "Hovedinnholdet i proposisjonen", "Bakgrunn", "Gjeldende rett", "Departementets vurdering/forslag", "Økonomiske og administrative konsekvenser", "Merknader til …", "Tilråding", "Innledning", "Ikrafttredelse" and similar. It must hold no reported heading: a consultation heading, a reporting body, or a genitive with a reporting noun, such as "Lovutvalgets forslag" or "Datatilsynets syn". A chain of topical headings only gives no evidence.
2. **Attribution filter.** A span fails on any of these:
   - a consultation term;
   - a quotation of 40 characters or more in any quotation marks;
   - "ifølge";
   - a genitive with a reporting noun;
   - a sentence opening with a reporting body;
   - a verb of reporting (present, past, perfect, phrasal) whose subject phrase is not exactly the verified ministry or a single self-word at a clause edge.

   Coordination with any other party fails. A self-word after a qualifier or a preposition, or inside a fronted adverbial, is not the subject.

A second independent review closed the remaining gaps, which were all third-party views paraphrased under ministry headings:
- **Own headings** are an exact list in two classes:
  - *evaluative* headings pass "own" on to topical sub-headings: Departementets vurdering/forslag, Merknader til …, konsekvenser, Hovedinnholdet, Tilråding;
  - *expository* headings count only as the nearest heading: Bakgrunn, Gjeldende rett, Innledning.
- **Passives:** a passive with an agent ("støttes av X") is attribution. A span naming the report or a reporting body together with any verb of reporting fails. An agentless passive ("Det foreslås at …") in the ministry's own section remains its own voice.
- **Vocabulary:** further verbs and reporting nouns, a genitive reaching over up to three modifiers, and a "Name:" label opening a span.

Measured on the private staging, with counts only:
- **Prop. 9 L (the FC10 candidate):** all 20 rule-8 spans still pass.
- **Prop. 31 L:** 70 spans are authored, all inside own sections; none is in a working-group or consultation section.
- **Prop. 112 L (chapters 1, 9 and 10):** 42 spans authored and 3 fail closed.

Recall is lower than precision by design: a span that only *mentions* another party's view fails closed.

**Third review round, closed in #1275.** The owner accepted the round-3 residuals for the A1 merge only, not for production clearance, and required them closed before FC10 and the final D10 signing. An independent review of the first fix probed close variants of each family; those are closed too. Each form now gives the view to its subject, and only the verified ministry or a single self-word is own authority:
- **Passives:** an s-passive or a participle of a verb of reporting with any agent but the ministry, "ikke" allowed between ("støttes ikke av politiet", "ble varslet av politiet"). An "av" phrase after any other word is not an agent ("er av betydning", "omfattes av loven").
- **Backing and objection nouns:** støtte, tilslutning, oppslutning, godkjennelse, aksept, motstand, gehør, kritikk, innvending(er) and anslag from ("fra", "hos", "av") any other party. "anslag" and "innvending" are also reporting nouns after a genitive ("Kommunenes anslag").
- **Verbs and phrases:** "stiller seg bak/kritisk/skeptisk", "gir sin tilslutning/støtte/godkjennelse/oppslutning/aksept", "er imot/mot/skeptisk", "går mot", "tar avstand", "motsetter seg", "protesterer", "deler synet", "slår fast", "har innvendinger", "møtte motstand", "varsler", "tviler på", "savner", "anslår", "vil/ville heller/helst ha".
- **Agentless passives keep their neutral reading:** "er anslått til", "er varslet", "er savnet", "vil heller ikke".
- **Heading:** "Departementets/Regjeringens vurdering(er) og forslag" is evaluative.
- **A second probe round** closed one more step in each family: definite and plural nouns ("støtten fra", "kritikken fra"), up to two words between the passive and "av" ("støttes også av"), every party in a coordinated agent ("av departementet og politiet"), "er for/ikke mot/motstander av/tilhenger av", "har en innvending", "har møtt motstand" and "stemte mot". Only participles of plain verbs of reporting take an agent: a particle verb's participle ("tatt med av pedagogiske hensyn") does not.

Re-measured on the same staging: not one span changes on Prop. 9 L, Prop. 31 L or Prop. 112 L (20, 70 and 42 authored). None of the closed forms occurs in those texts.

**The limit that remains.** The sentence layer is still a list. A sentence with no listed verb, noun or marker reads as neutral, so a reporting paraphrase outside the lists can still pass inside an own section. The section layer bounds this, since reported and consultation sections never get the evidence. Closing the lists removes the named families; it cannot close every paraphrase. A fresh probe set should be run against the lists before FC10, and the D10 assessment should name this limit.

### 3.2 Precedence (unchanged order)

The new evidence exists only where rules 1–7 did not decide, so it never overrides them:
- third-party markers (rule 2) and quotations (rule 3);
- unknown or ambiguous provenance (rules 1, 5, and conditions 4–5 above);
- named speakers (rule 7).

FC7 still treats `conflicting` as deny and `unknown` as unresolved. Privacy findings and attachment decisions are separate findings in FC7, and the strongest finding decides, so a privacy hit or an uncaptured attachment still blocks a span or document that is officially authored.

### 3.3 FC7: the rule that accepts it must name a legal basis and an assessment

`PublicationPolicy` gains schema version 2, and v1 stays readable:
- `legal_assessment_sha256`: the digest of the D10 assessment record (§3.4) on which the policy rests. Optional in general, but **required** if any rule accepts `official_document_authorship`. The model validator refuses such a rule without it.
- `RightsRule.legal_basis`: for `official_text` accepting `official_document_authorship`, the fixed value `aandsverkloven_14_1`.

The evaluator is unchanged except that it reports `rule_matched:official_document_authorship` and echoes `legal_assessment_sha256` in the `PolicyDecision`. It still authorizes nothing. `default_rule` stays in `NOT_EVIDENCE`.

### 3.4 M11: the D10 assessment as a signed record, verified by the existing verifier

There is no new framework. M11 adds one record kind to the FC7b verifier, beside `PolicyApproval` and `AutomatedPublicationApproval`:
- `forarbeider_legal_assessment` (canonical JSON, schema 1), signed in the owner's policy namespace by a trust-root owner key. It contains: `assessment_id`; `assessment_text_sha256` (the signed Markdown text); `decided_on`; `valid` window; `source_provider`; `scope`; and `answers`, one per `LEGAL_QUESTIONS` entry: `answered`, `not_applicable_to_scope` or `unresolved`.
- `scope` names exactly what the assessment covers, and every field is checked:
  - `source_provider`: `regjeringen.no`.
  - `document_types`, for example `["prop-l"]`.
  - `covers`: the `(rights_class, evidence)` pairs it answers for, for example `[["official_text", "official_document_authorship"], ["official_text", "structure"], ["statute_text", "chapter_context"]]`.
  - `kind`, which is one of two values:
    - `documents` (bounded pilot): `documents` is a list of explicit `{document_id, version_id}` **pairs**. A version id never stands alone, and a document id never covers another version.
    - `family` (corpus): no document list. Every document of the listed types from the listed source is covered.

`verify_authorization` then:
1. verifies the record's signature, window and revocation the way it verifies the other records;
2. requires `policy.legal_assessment_sha256` to equal the verified record's digest, and `AutomatedPublicationApproval.legal_assessment_reference` to equal it too (turning today's free-text reference into a digest);
3. replaces the constant `d10_legal_assessment_not_verifiable` with evidence-driven reasons: `legal_assessment_missing`, `legal_assessment_invalid`, `legal_assessment_unresolved:<question>`, `legal_assessment_policy_mismatch`.

`authorization_gate` adds the coverage check, against the FC7 decision it already holds. It fails with its own reason when:
- the decision's source is not the assessment's source (`legal_assessment_source_mismatch`);
- the document type is not covered (`legal_assessment_family_not_covered`);
- a `documents` scope holds no pair equal to the decision's `(document_id, version_id)` (`legal_assessment_out_of_scope`);
- an entry the decision allows has a `(rights_class, evidence)` the assessment does not cover (`legal_assessment_class_not_covered:<class>/<evidence>`).

A `family` scope needs no per-document record, so policy-driven publication of the whole family stays automatic once its family assessment is signed.

The pilot is therefore bounded by its assessment, and corpus publication needs a family-scope assessment, not per-document approvals. A bounded pilot assessment can never stand in for mass-extraction clearance (§ 24): it simply does not cover other documents.

**A3 implementation (#1257, roadmap M11).**
- **Record and verifier:** `legal_assessment_models.py` and `legal_assessment.py` implement this section beside schema 1: `LegalAssessment`, `AutomatedPublicationApprovalV2`, `verify_authorization_v2` and `authorization_gate_v2`. The schema 1 verifier, its records and its constant blocker are unchanged.
- **Owner commands:** `policy legal-assessment-prepare` and `legal-assessment-verify` ([operations](../operations.md)).
- **Tests:** throwaway keys only. The shipped trust root is untouched. Under #1311 the owner registered one key with one small PR ([owner signing key](../forarbeider-owner-signing-key.md)); the M7/M7b ceremony is paused.
- **One addition:** `legal_assessment_evidence_mismatch`, when a `documents` pair names an FC5 assessment digest other than the decision's.

### 3.4a Two bindings, kept apart

- **Assessment evidence binding.** The D10 record points *upstream*, at the evidence it assessed. A `documents` scope names, per `{document_id, version_id}` pair, the FC6 version id and, optionally, the FC5 assessment digest it read. A `family` scope names source, families and `covers` only. The record contains **no** policy digest, no policy-decision digest, no approval digest and no release digest.
- **Downstream release binding.** Records made *after* the assessment point back at it, by its digest:
  - the v2 policy (`legal_assessment_sha256`);
  - the policy decision, which echoes that digest;
  - the `AutomatedPublicationApproval` (`legal_assessment_reference`);
  - the authorization gate;
  - the release manifest's binding.

  None of them is ever written into the assessment.

### 3.5 What does not change

- `default_rule` is never evidence. `NEVER_CLEARED` and `NOT_EVIDENCE` are unchanged.
- Silence of the detectors is still only residual privacy risk (`privacy_residual_risk_unaccepted`), which the owner accepts in the policy evidence; it is never treated as clearance.
- No per-document approval is added: clearance follows from the signed policy, the signed assessment and the evidence.

### 3.6 Compatibility

**Canonical v1 records keep their bytes, digests and signatures.** Every change is a new version beside the old one, never a rewrite:

| Record | Today | After A1/A2 | v1 records |
|---|---|---|---|
| FC5 span assessment | schema 1, `span-assessment/1` | schema 2, `span-assessment/2` | parsed and verified as before. `verify_assessment` rebuilds v1 bytes with the v1 rules; a v1 record never carries the new evidence |
| FC7 publication policy | schema 1 | schema 2 (`legal_assessment_sha256`, `RightsRule.legal_basis`) | byte for byte, same digest |
| FC7 policy decision | `policy-eval/1` | `policy-eval/2` for a v2 policy | a v1 policy is evaluated by the v1 evaluator to the same bytes |
| FC7b records (`PolicyApproval`, `AutomatedPublicationApproval`, revocations) | schema 1, signed | unchanged by A1/A2. A3 adds one record kind and reads `legal_assessment_reference` as a digest only in a new approval schema | existing signatures stay valid over unchanged bytes |

**FC6 version identities are unchanged.** FC6 hashes FC3 extraction and the `span-candidates/1` labels, never FC5 evidence. A1 touches neither: ministry agreement is read by FC5 from the raw pages, so `extraction_sha256`, `classification_sha256` and every `version_id` stay as they are. A test pins the staged candidate's three digests across A1.

**Digests that change, and must be regenerated after A1/A2:**
- the FC5 assessment digest of every assessed version (for the candidate, `60ee361b…` is replaced);
- the FC7 `policy_sha256` of any v2 policy (new bytes);
- the FC7 decision digest (`policy_decision_sha256`), and with it `AuthorizationGate.policy_decision_sha256`;
- the release binding's `assessment_sha256` and `policy_decision_sha256` (`publication_models.py`, `release_attribution.py`).

No released or signed real record holds any of these today, so regeneration touches staging only. **A D10 assessment that names the old FC5 digest is stale and must not be signed;** it is re-bound to the regenerated digests first.

### 3.7 Digest dependency graph (acyclic)

Each arrow reads "is hashed into" or "is named by". Every record is built only from records upstream of it, so no digest can depend on itself:

```
raw page bytes (source_sha256) ─> FC3 extraction (extraction_sha256)
                                   ├─> span-candidates labels (classification_sha256)
                                   └─> FC6 version manifest (version_id) <─ labels
FC3 extraction + raw pages ─> FC5 span assessment (assessment_sha256, binds version_id)
FC6 version_id, FC5 assessment_sha256 ─> D10 assessment record (scope pairs) ─> D10 digest
D10 digest ─> FC7 policy v2 (policy_sha256)
FC6 + FC5 + policy ─> FC7 policy decision (policy_decision_sha256, echoes D10 digest)
policy_sha256 ─> PolicyApproval (signed) ─> AutomatedPublicationApproval (signed, names D10 digest)
decision + approvals + D10 record ─> AuthorizationGate ─> release manifest binding ─> publication
```

Rules that keep it acyclic:
1. The D10 record names only nodes **upstream** of it: version ids, FC5 assessment digests, source and families. It never names `policy_sha256`, `policy_decision_sha256`, an approval or a release digest. Its model refuses such a field.
2. A policy names exactly one D10 digest, and the D10 record cannot name the policy. A new policy therefore never invalidates a signed assessment, and a new assessment requires a new policy version.
3. FC5 and FC6 never read policy, D10 or authorization records. That already holds today (`version_manifest.py`, `span_assessment.py`), and A1 keeps it.
4. Re-binding after A1/A2 (§3.6) moves only the FC5 digest, which is upstream of D10. D10 is then re-drafted to the new FC5 digest, and everything downstream is rebuilt from it.

## 4. Slices and dependencies

| Slice | Content | Depends on | Size |
|---|---|---|---|
| **A1** FC5 | `official_document_authorship` with conditions 1–5 (ministry agreement read from the raw pages); authorship block; assessment schema 2 beside schema 1 | none (independent of M11) | S |
| **A2** FC7 policy v2 | `legal_assessment_sha256`, `RightsRule.legal_basis`, validator, decision echo | A1; the D10 record format (this proposal §3.4, M2) | S |
| **A3** = part of **M11** | signed `forarbeider_legal_assessment` record kind in `policy_authorization`; digest binding to the policy and the automated approval; scope check in `authorization_gate`; `d10_legal_assessment_not_verifiable` removed from `ALWAYS_BLOCKING` in the same change | A2, M7b (real keys; tests use test keys), M2 (signed text) | M |

A1 and A2 can land before M11. After them the Prop. 9 L dry run is expected to show `rules_satisfied: True` [A], while authorization stays blocked by `ALWAYS_BLOCKING` until A3/M11 and the owner's signatures exist. A3 is not a separate stream: it is the D10 half of M11, and it leaves `release_integration_not_implemented` to M10 as the roadmap says.

## 5. Acceptance (RED first)

- A government paragraph in a proved Prop. L chapter gets `official_document_authorship`. The same paragraph:
  - in an annex, a quotation, a consultation section, or with "Høringsinstansene mener …" stays `default_rule` or its earlier class;
  - in a Prop. S, a NOU or an unknown family stays `default_rule`.
- A page whose ministry is stated by one source only gives `default_rule`; conflicting sources refuse as today.
- A policy v2 rule accepting `official_document_authorship` without `legal_assessment_sha256` is refused by the model, and no rule can accept `default_rule`.
- FC7 with a matching rule allows the span, but a privacy hit, a third-party marker or an uncaptured attachment in the same document still blocks.
- The D10 record model refuses any policy, decision, approval or release digest field (§3.7 rule 1).
- M11: a missing, unsigned, revoked, expired, mismatched or out-of-scope assessment each fails with its own reason. A `documents` scope never clears another document, and a valid family scope clears without any per-document record.
- Version ids, `extraction_sha256` and `classification_sha256` of existing manifests are unchanged by A1 (pinned on a fixture).
- Attribution cases, each a fixture:
  - in a proposition whose verified ministry is Energidepartementet, all of these pass:
    - "Departementet foreslår";
    - "… viser departementet til";
    - "Energidepartementet foreslår";
    - "Regjeringen har foreslått";
  - in the same proposition, each of these fails closed:
    - "Finansdepartementet mener" (another ministry);
    - "Nærings- og fiskeridepartementet påpeker" (another ministry);
    - "Departementene mener" (plural, ambiguous);
  - a proposition whose ministry is stated by only one page source never reaches own-authority attribution (condition 2);
  - "Finans Norge mener", "Konkurransetilsynet påpeker", "Høringsinstansene mener", "Flere støtter", "De mener" and an unresolvable subject each fail;
  - "har ikke vært på høring" passes;
  - "skriver under" is not a verb of saying.
- Compatibility:
  - a v1 assessment, a v1 policy and a v1 decision parse and re-verify to the same bytes;
  - an existing signed v1 approval still verifies.
- M11 coverage:
  - a `documents` scope with the right document id but another version id is out of scope;
  - an allowed `(class, evidence)` missing from `covers` fails;
  - a source or family mismatch fails.

## 6. Open points for review

- The attribution rule (condition 5) fails closed by design. Its precision on the earlier staged pilots (Prop. 31 L, 112 L), which do contain consultation material, is measured as part of A1's review, not in this design round.
- Whether the Tilråding's constitutional formula needs its own class is left to D10. It is government text; its personal-data point is handled by privacy, not rights.
