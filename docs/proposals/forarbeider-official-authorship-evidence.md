# Forarbeider: positive evidence of official authorship for government prose (#1257)

**Status:** PROPOSED design. It authorizes no code, signature, policy, publication or production GO.
**State read:** `main` at `6c8faf92` (2026-12-10).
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

Document conditions, from FC3 facts proved by the page bytes:
1. The family is one whose author is a public authority **by the document's own type**. Only `prop-l` and `prop-ls` from `regjeringen.no` qualify: a government proposition to the Storting, recommended by a ministry and approved in the Council of State. Every other family needs its own authorship rule (D9); NOU, for example, is authored by a publicly appointed committee and gets a separate rule and assessment.
2. The issuing ministry is proved. FC3's `_ministry` already refuses a conflict between the content-owner link and `DC.Creator`; this rule additionally requires **both** to be present and equal. That is a small FC3 addition: record which sources agreed.
3. The part is a proved chapter of that document: no gap and no unproved boundary (rule 1 has already excluded these), and not an annex (rule 5).

Span conditions, which keep provenance conservative:
4. The span is a heading-free paragraph or list item, outside any quotation and outside any consultation section (FC5's existing context).
5. It carries no reported-speech or consultation marker, **whatever its subject**: no `_VERB` of saying with any subject (including the generic openers rule 7 skips, such as "Høringsinstansene mener", "Flere … støtter"), no `_CONSULTATION` term, and no guillemet-quoted passage beyond a short title. A span that fails this keeps `default_rule`, because its authorship is ambiguous.

Binding: every entry already carries its part's `source_sha256` and its own `text_sha256`, and the assessment carries the version id. The assessment gains one document-level block, `authorship: {family, ministry, proved_by: [content_owner, dc_creator], rule: "regjeringen-proposition-authorship/1"}`. The evidence therefore names the exact span bytes, page bytes, version and the rule that produced it. The FC5 assessment format version is bumped; v1 assessments still read and never carry the new evidence.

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
- `scope` is either `{kind: "documents", document_ids: [...], version_ids: [...]}` (bounded pilot) or `{kind: "family", document_types: [...]}` (corpus). It also names the rights classes and evidence kinds the assessment covers.

`verify_authorization` then:
1. verifies the record's signature, window and revocation the way it verifies the other records;
2. requires `policy.legal_assessment_sha256` to equal the verified record's digest, and `AutomatedPublicationApproval.legal_assessment_reference` to equal it too (turning today's free-text reference into a digest);
3. replaces the constant `d10_legal_assessment_not_verifiable` with evidence-driven reasons: `legal_assessment_missing`, `legal_assessment_invalid`, `legal_assessment_unresolved:<question>`, `legal_assessment_policy_mismatch`.

`authorization_gate` adds the scope check:
- a `documents` scope clears only the listed document and version ids (`legal_assessment_out_of_scope` otherwise);
- a `family` scope clears every document of that family that the policy evaluates.

The pilot is therefore bounded by its assessment, and corpus publication needs a family-scope assessment, not per-document approvals. A bounded pilot assessment can never stand in for mass-extraction clearance (§ 24): it simply does not cover other documents.

### 3.5 What does not change

- `default_rule` is never evidence. `NEVER_CLEARED` and `NOT_EVIDENCE` are unchanged.
- Silence of the detectors is still only residual privacy risk (`privacy_residual_risk_unaccepted`), which the owner accepts in the policy evidence; it is never treated as clearance.
- No per-document approval is added: clearance follows from the signed policy, the signed assessment and the evidence.

## 4. Slices and dependencies

| Slice | Content | Depends on | Size |
|---|---|---|---|
| **A1** FC3+FC5 | `ministry` proved by both sources; `official_document_authorship` with conditions 1–5; authorship block; assessment format bump | none (independent of M11) | S |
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
- M11: a missing, unsigned, revoked, expired, mismatched or out-of-scope assessment each fails with its own reason. A `documents` scope never clears another document, and a valid family scope clears without any per-document record.
- Version ids of existing manifests are unchanged by A1 (FC6 does not read FC5 evidence).

## 6. Open points for review

- The exact reported-speech and quotation exclusion (condition 5) is conservative by design; its precision is measured on the staged pilots (Prop. 31 L, 112 L) before A1 merges.
- Whether the Tilråding's constitutional formula needs its own class is left to D10. It is government text; its personal-data point is handled by privacy, not rights.
