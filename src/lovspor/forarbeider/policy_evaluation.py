"""FC7: a fail-closed evaluation of one version against one proposed policy (#738).

:func:`evaluate_policy` takes the raw evidence of a version and a policy
definition. It rebuilds the FC6 manifest and the FC5 assessment itself, so it
binds to the exact version id, assessment digest, raw page digests and
policy digest, and it takes no decision, label or flag from the caller.

Each entry and each attachment gets ``allow``, ``deny`` or ``unresolved``,
with every reason that applies (the strongest decides):

- **deny**: conflicting evidence; a third-party work; an embedded figure; an
  attachment discovered but not captured, captured in an unsupported format,
  or captured twice differently;
- **unresolved**: an extraction gap; unknown rights; a privacy hit or an
  unresolved privacy state; a class or attachment kind the policy does not
  cover; FC5's ``default_rule`` (not evidence of reuse rights); evidence the
  policy's rule does not accept; a document type outside the policy;
- **allow**: the policy covers the class with the evidence it rests on and
  the detectors were silent. Silence is still residual risk, and is recorded
  as such. Under schema 2 a captured attachment (``attachment`` kind) is
  allowed as a reference only (``attachment:reference``, #1311 decision B):
  its number, title and link are published, its content never is.

The document is evaluated from all of them, the FC6 source state and the
attachment discovery. ``rules_satisfied`` says whether the proposed rules
would pass everything. It is never an authorization: no verifiable mechanism
exists for the owner's signature (D6), the approval of automatic publication
(D11) or the legal assessment (D10), so ``authorization`` is ``pending`` and
``eligible`` has the single value ``False``.

Schema 2 (:func:`evaluate_policy_v2`, ``policy-eval/2``, #1257 A2) evaluates a
:class:`PublicationPolicyV2` against FC5's ``span-assessment/2``, so a rule may
match ``official_document_authorship``, and the decision echoes the policy's
``legal_assessment_sha256``. It still authorizes nothing: authorization against
the signed D10 assessment is M11's. :func:`evaluate_policy` and its bytes are
unchanged.

An Innst. L (#1373) is evaluated under schema 2 only, from its
:class:`~lovspor.forarbeider.version_manifest.StortingetEvidence`: the evidence
type names the provider, so FC5 is the committee reading
(:func:`~lovspor.forarbeider.span_assessment_innst.assess_innstilling_v2`) and
FC6 the Storting manifest, never chosen by reading the bytes. A policy applies
only to a document type it lists from the provider it names; anything else is
``policy_not_applicable``. The decision record is the same model.
"""

from collections import Counter
from collections.abc import Iterator
from typing import Annotated, Literal, NamedTuple, TypedDict

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from lovspor.forarbeider.corpus_models import _loaded
from lovspor.forarbeider.document_extract import extract_document
from lovspor.forarbeider.document_models import text_digest
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.identity import SourceProvider
from lovspor.forarbeider.publication_policy import (
    PublicationPolicy,
    PublicationPolicyV2,
    policy_digest,
)
from lovspor.forarbeider.span_assessment import (
    assess_document,
    assess_document_v2,
    assessment_text,
)
from lovspor.forarbeider.span_assessment_innst import assess_innstilling_v2
from lovspor.forarbeider.span_assessment_models import (
    EntryAssessment,
    Evidence,
    PrivacyState,
    RightsClass,
    SpanAssessment,
    SpanAssessmentV2,
)
from lovspor.forarbeider.version_manifest import Evidence as SourceEvidence
from lovspor.forarbeider.version_manifest import (
    StortingetEvidence,
    build_version_manifest,
    innstilling_extraction,
)
from lovspor.forarbeider.version_models import (
    AttachmentState,
    SourceState,
    VersionAttachment,
    VersionManifest,
    canonical_text,
)

EVALUATOR_VERSION = "policy-eval/1"
#: What must exist, and be verifiable, before any document could be authorized.
MISSING_FOR_AUTHORIZATION = (
    "owner_policy_signature:D6",
    "automated_publication_approval:D11",
    "legal_assessment:D10",
    "privacy_residual_risk_acceptance",
)

_Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
_Text = Annotated[str, Field(pattern=r"\S")]
Decision = Literal["allow", "deny", "unresolved"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class EntryDecision(_Frozen):
    """One span or gap: its decision, the rule that decided it, the evidence and every reason."""

    entry_id: _Text
    part_id: str | None
    source_sha256: _Digest | None
    decision: Decision
    rule: _Text
    evidence_entries: tuple[str, ...]
    reasons: tuple[str, ...] = Field(min_length=1)


class AttachmentDecision(_Frozen):
    """One discovered attachment, decided apart from the spans."""

    url: _Text
    kind: str
    raw_sha256: _Digest | None
    decision: Decision
    rule: _Text
    reasons: tuple[str, ...] = Field(min_length=1)


class DocumentDecision(_Frozen):
    """The whole document: what blocks it, and the authorization nothing here can give."""

    rules_satisfied: bool
    blockers: tuple[str, ...]
    authorization: Literal["pending_no_verifiable_mechanism"] = "pending_no_verifiable_mechanism"
    missing_for_authorization: tuple[str, ...] = MISSING_FOR_AUTHORIZATION
    eligible: Literal[False] = False


class _DecisionBase(_Frozen):
    """The fields both decision schemas share."""

    record_type: Literal["forarbeider_policy_decision"] = "forarbeider_policy_decision"
    release_state: Literal["private_ingestion"] = "private_ingestion"
    document_id: _Text
    version_id: _Digest
    assessment_sha256: _Digest
    source_sha256s: tuple[_Digest, ...]
    policy_id: _Text
    policy_version: int = Field(ge=1)
    policy_sha256: _Digest
    policy_status: Literal["proposed"] = "proposed"
    source_state: SourceState
    attachment_discovery: Literal["verified", "unverified"]
    entries: tuple[EntryDecision, ...]
    attachments: tuple[AttachmentDecision, ...]
    document: DocumentDecision
    published: Literal[False] = False


class PolicyDecision(_DecisionBase):
    """Every decision for one version under one policy, bound to the exact evidence."""

    schema_version: Literal[1] = 1
    evaluator_version: Literal["policy-eval/1"] = "policy-eval/1"


class PolicyDecisionV2(_DecisionBase):
    """Schema 2: under a v2 policy and FC5 schema 2; echoes the D10 assessment the policy names."""

    schema_version: Literal[2] = 2
    evaluator_version: Literal["policy-eval/2"] = "policy-eval/2"
    legal_assessment_sha256: _Digest | None


class _Fields(TypedDict):
    document_id: str
    version_id: str
    assessment_sha256: str
    source_sha256s: tuple[str, ...]
    policy_id: str
    policy_version: int
    policy_sha256: str
    source_state: SourceState
    attachment_discovery: Literal["verified", "unverified"]
    entries: tuple[EntryDecision, ...]
    attachments: tuple[AttachmentDecision, ...]
    document: DocumentDecision


class _Finding(NamedTuple):
    decision: Decision
    rule: str
    reason: str


_RANK = {"deny": 2, "unresolved": 1, "allow": 0}
_Policy = PublicationPolicy | PublicationPolicyV2
#: The raw evidence of either family: a Prop.'s pages or an Innst. L's API body.
AnyEvidence = SourceEvidence | StortingetEvidence


def evaluate_policy(evidence: SourceEvidence, policy: PublicationPolicy) -> PolicyDecision:
    """The decisions for the version ``evidence`` shows, under ``policy``; never an authorization.

    Raises:
        ForarbeiderRefusedError: the refusals of FC3, FC5 and FC6; ``schema_invalid`` for a
            policy of another schema.
    """
    _require(policy, PublicationPolicy)
    return PolicyDecision(**_fields(evidence, policy, assess_document(evidence)))


def evaluate_policy_v2(evidence: AnyEvidence, policy: PublicationPolicyV2) -> PolicyDecisionV2:
    """Schema 2: ``policy`` against FC5 schema 2; never an authorization (#1257 A2).

    Raises:
        ForarbeiderRefusedError: the refusals of FC3, FC5 and FC6, or of the Innst. L
            extractor; ``schema_invalid`` for a policy of another schema.
    """
    _require(policy, PublicationPolicyV2)
    fields = _fields(evidence, policy, assessment_v2(evidence))
    return PolicyDecisionV2(**fields, legal_assessment_sha256=policy.legal_assessment_sha256)


def assessment_v2(evidence: AnyEvidence) -> SpanAssessmentV2:
    """FC5 schema 2 of the evidence's family: an Innst. L's committee reading, else a Prop.'s."""
    if isinstance(evidence, StortingetEvidence):
        return assess_innstilling_v2(evidence)
    return assess_document_v2(evidence)


def evidence_provider(evidence: AnyEvidence) -> SourceProvider:
    """The provider the evidence type names; a policy for another provider does not apply."""
    return "data.stortinget.no" if isinstance(evidence, StortingetEvidence) else "regjeringen.no"


def evidence_document_type(evidence: AnyEvidence) -> str:
    """The document type the evidence's own extraction states."""
    if isinstance(evidence, StortingetEvidence):
        return innstilling_extraction(evidence).document_type
    return extract_document(evidence.pages).document_type


def _require(policy: object, model: type[_Policy]) -> None:
    # Each schema evaluates only its own policy: a v2 policy under v1 would stamp a
    # policy-eval/1 record with a v2 digest, a v1 policy under v2 has no assessment binding.
    if type(policy) is not model:
        raise ForarbeiderRefusedError(RefusalReason.SCHEMA_INVALID, "policy schema")


def _fields(
    evidence: AnyEvidence,
    policy: PublicationPolicy | PublicationPolicyV2,
    assessment: SpanAssessment | SpanAssessmentV2,
) -> _Fields:
    manifest = build_version_manifest(evidence)
    applicable = _applies(policy, manifest, evidence_provider(evidence))
    entries = tuple(_entry(item, policy, applicable=applicable) for item in assessment.entries)
    attachments = tuple(_attachment(i, policy) for i in manifest.content.attachments.attachments)
    return _Fields(
        document_id=assessment.document_id,
        version_id=manifest.version_id,
        assessment_sha256=text_digest(assessment_text(assessment)),
        source_sha256s=assessment.source_sha256s,
        policy_id=policy.policy_id,
        policy_version=policy.policy_version,
        policy_sha256=policy_digest(policy),
        source_state=manifest.source.state,
        attachment_discovery=manifest.content.attachments.discovery,
        entries=entries,
        attachments=attachments,
        document=_document(manifest, assessment, (entries, attachments), applicable=applicable),
    )


def _applies(policy: _Policy, manifest: VersionManifest, provider: SourceProvider) -> bool:
    """A policy applies to a document type it lists, from the provider it names."""
    listed = manifest.content.document.document_type in policy.document_types
    return listed and provider == policy.source_provider


def decision_text(decision: PolicyDecision | PolicyDecisionV2) -> str:
    return canonical_text(decision)


def parse_decision(raw: bytes) -> PolicyDecision:
    """The decision record in ``raw``, which must be its canonical bytes.

    Raises:
        ForarbeiderRefusedError: ``schema_invalid`` for anything else, including
            a record claiming eligibility, authorization or publication.
    """
    return _parsed(raw, PolicyDecision)


def parse_decision_v2(raw: bytes) -> PolicyDecisionV2:
    """The schema 2 decision record in ``raw``, which must be its canonical bytes.

    Raises:
        ForarbeiderRefusedError: ``schema_invalid`` for anything else, schema 1 included.
    """
    return _parsed(raw, PolicyDecisionV2)


def _parsed[D: (PolicyDecision, PolicyDecisionV2)](raw: bytes, model: type[D]) -> D:
    try:
        decision = model.model_validate(_loaded(raw))
    except (ValidationError, ForarbeiderRefusedError) as error:
        raise ForarbeiderRefusedError(RefusalReason.SCHEMA_INVALID, "policy decision") from error
    if decision_text(decision).encode() != raw:
        raise ForarbeiderRefusedError(RefusalReason.SCHEMA_INVALID, "policy decision")
    return decision


def verify_decision(
    raw: bytes, evidence: SourceEvidence, policy: PublicationPolicy
) -> PolicyDecision:
    """The record in ``raw``, when ``evidence`` and ``policy`` reproduce exactly those bytes.

    Raises:
        ForarbeiderRefusedError: ``schema_invalid`` when they do not.
    """
    decision = parse_decision(raw)
    if decision_text(evaluate_policy(evidence, policy)).encode() != raw:
        raise ForarbeiderRefusedError(RefusalReason.SCHEMA_INVALID, "decision not reproduced")
    return decision


def verify_decision_v2(
    raw: bytes, evidence: AnyEvidence, policy: PublicationPolicyV2
) -> PolicyDecisionV2:
    """The schema 2 record in ``raw``, when ``evidence`` and ``policy`` reproduce it exactly.

    Raises:
        ForarbeiderRefusedError: ``schema_invalid`` when they do not.
    """
    decision = parse_decision_v2(raw)
    if decision_text(evaluate_policy_v2(evidence, policy)).encode() != raw:
        raise ForarbeiderRefusedError(RefusalReason.SCHEMA_INVALID, "decision not reproduced")
    return decision


# --- entries -----------------------------------------------------------------------


def _entry(item: EntryAssessment, policy: _Policy, *, applicable: bool) -> EntryDecision:
    findings = list(_findings(item, policy, applicable=applicable))
    decision, rule = _decided(findings)
    return EntryDecision(
        entry_id=item.entry_id,
        part_id=item.part_id,
        source_sha256=item.source_sha256,
        decision=decision,
        rule=rule,
        evidence_entries=item.evidence_entries,
        reasons=tuple(finding.reason for finding in findings),
    )


def _decided(findings: list[_Finding]) -> tuple[Decision, str]:
    """The strongest finding decides; its rule is the one recorded."""
    strongest = max(findings, key=lambda finding: _RANK[finding.decision])
    return strongest.decision, strongest.rule


def _findings(item: EntryAssessment, policy: _Policy, *, applicable: bool) -> Iterator[_Finding]:
    if not applicable:
        yield _Finding("unresolved", "policy_scope", "policy_not_applicable")
    yield from _rights_findings(item, policy)
    yield from _privacy_findings(item)


def _rights_findings(item: EntryAssessment, policy: _Policy) -> Iterator[_Finding]:
    """The rights side: gaps, unknown and conflicting evidence, coverage, accepted evidence."""
    if item.entry == "gap":
        yield _Finding("unresolved", "extraction_gap", item.rights_reasons[0])
    elif item.evidence is Evidence.CONFLICTING:
        yield _Finding("deny", "conflicting_evidence", "conflicting_evidence")
    elif item.rights is RightsClass.UNKNOWN:
        yield _Finding("unresolved", "unknown_rights", "rights_unknown")
    elif item.rights is RightsClass.THIRD_PARTY_WORK:
        yield _Finding("deny", "third_party_work", "third_party_work_never_cleared")
    else:
        yield _coverage(item, policy)


def _coverage(item: EntryAssessment, policy: _Policy) -> _Finding:
    rule = next((r for r in policy.rights_rules if r.rights_class is item.rights), None)
    name = f"rights:{item.rights.value}"
    if rule is None:
        return _Finding("unresolved", name, "class_not_covered")
    if item.evidence is Evidence.DEFAULT_RULE:
        return _Finding("unresolved", name, "default_rule_not_evidence")
    if item.evidence not in rule.accepted_evidence:
        return _Finding("unresolved", name, f"evidence_not_accepted:{item.evidence.value}")
    return _Finding("allow", name, f"rule_matched:{item.evidence.value}")


def _privacy_findings(item: EntryAssessment) -> Iterator[_Finding]:
    if item.privacy is PrivacyState.REVIEW_REQUIRED:
        yield _Finding("unresolved", "privacy", "privacy_review_required")
    elif item.privacy is PrivacyState.UNRESOLVED:
        yield _Finding("unresolved", "privacy", "privacy_unresolved")
    else:
        yield _Finding("allow", "privacy", "privacy_residual_risk_unaccepted")


# --- attachments -------------------------------------------------------------------


#: #1311 decision B (2026-12-14): under schema 2 a captured attachment is published as a
#: reference only (number, title, link), never its content, so no policy rule clears it.
REFERENCE_RULE = "attachment:reference"
REFERENCE_ONLY = "reference_only"

_NOT_CAPTURED = {
    AttachmentState.NOT_CAPTURED: "attachment_not_captured",
    AttachmentState.UNSUPPORTED: "attachment_unsupported",
    AttachmentState.CONFLICTING: "attachment_capture_conflicting",
}


def _attachment(item: VersionAttachment, policy: _Policy) -> AttachmentDecision:
    findings = list(_attachment_findings(item, policy))
    decision, rule = _decided(findings)
    return AttachmentDecision(
        url=item.url,
        kind=item.kind,
        raw_sha256=item.raw_sha256,
        decision=decision,
        rule=rule,
        reasons=tuple(finding.reason for finding in findings),
    )


def _attachment_findings(item: VersionAttachment, policy: _Policy) -> Iterator[_Finding]:
    rule = f"attachment:{item.kind}"
    if item.state in _NOT_CAPTURED:
        yield _Finding("deny", rule, _NOT_CAPTURED[item.state])
    if item.kind == "embedded":
        yield _Finding("deny", rule, "third_party_work_never_cleared")
    elif isinstance(policy, PublicationPolicyV2) and item.kind == "attachment":
        yield _Finding("allow", REFERENCE_RULE, REFERENCE_ONLY)
    elif not any(entry.kind == item.kind for entry in policy.attachment_rules):
        yield _Finding("unresolved", rule, "attachment_kind_not_covered")
    else:
        yield _Finding("allow", rule, "rule_matched:captured")


# --- document ----------------------------------------------------------------------


def _document(
    manifest: VersionManifest,
    assessment: SpanAssessment | SpanAssessmentV2,
    decided: tuple[tuple[EntryDecision, ...], tuple[AttachmentDecision, ...]],
    *,
    applicable: bool,
) -> DocumentDecision:
    """Blockers from every entry, attachment, the source state and the discovery."""
    entries, attachments = decided
    blockers = list(_counted("entries", (item.decision for item in entries)))
    blockers += _counted("attachments", (item.decision for item in attachments))
    if manifest.source.state is not SourceState.SOURCE_COMPLETE:
        blockers.append(f"source_state:{manifest.source.state.value}")
    if manifest.content.attachments.discovery != "verified":
        blockers.append("attachment_discovery_unverified")
    if not applicable:
        blockers.append("policy_not_applicable")
    if not assessment.entries:
        blockers.append("no_entries")
    return DocumentDecision(rules_satisfied=not blockers, blockers=tuple(sorted(blockers)))


_BLOCKING: tuple[Decision, ...] = ("deny", "unresolved")


def _counted(scope: str, decisions: Iterator[Decision]) -> list[str]:
    counts = Counter(decisions)
    return [f"{scope}_{name}:{counts[name]}" for name in _BLOCKING if counts[name]]
