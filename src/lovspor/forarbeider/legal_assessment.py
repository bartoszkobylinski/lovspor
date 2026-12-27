"""M11 / #1257 A3: the D10 legal assessment, verified fail-closed beside FC7b (#1260 §3.4).

:func:`verify_authorization_v2` verifies the schema 2 records of one
``PublicationPolicyV2``: the policy approval, the automated-publication
approval (schema 2, naming the assessment by digest), the signed
``LegalAssessment`` and revocations. Each record goes through the same
signature path as schema 1: canonical bytes, the owner's policy namespace, a
key the trust root lists for that role, inside the record's window at the time
it states, and unrevoked.

The constant ``d10_legal_assessment_not_verifiable`` is replaced, only here,
by evidence-driven blockers:
- ``legal_assessment_missing`` (no record, or no signature);
- ``legal_assessment_invalid`` (a failed check);
- ``legal_assessment_unresolved:<question>`` (an answer left open);
- ``legal_assessment_policy_mismatch`` (the policy's ``legal_assessment_sha256``
  is not the digest of these exact bytes);
- ``legal_assessment_reference_mismatch`` (the automated-publication approval
  names another digest).

A verified assessment lifts none of the other blockers: D6 and D11 stay
proposed, release integration does not exist, so ``authorized`` and
``release_eligible`` stay ``False``.

:func:`authorization_gate_v2` adds the coverage check against the FC7 v2
decision: the assessment must name the decision's source and family, a
``documents`` scope must hold the decision's ``(document_id, version_id)`` pair
(and, when it names one, the FC5 assessment digest), and every allowed entry's
``(rights_class, evidence)`` must be covered. The family and the classes are
read from the evidence's own family: an Innst. L's API body (#1373) through
its committee reading, a Prop.'s pages through theirs.

Schema 1 (:mod:`policy_authorization`) is unchanged and keeps its constant.
"""

from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha256
from typing import NamedTuple, TypedDict

from lovspor.forarbeider.document_models import text_digest
from lovspor.forarbeider.legal_assessment_models import (
    AuthorizationGateV2,
    AutomatedPublicationApprovalV2,
    LegalAssessment,
    PolicyAuthorizationV2,
)
from lovspor.forarbeider.policy_authorization import (
    SignedRecord,
    _approval,
    _approval_reasons,
    _binding_reasons,
    _Checked,
    _Context,
    _rejected,
    _revocation,
    _revoked_ids,
    _signed,
    _signed_by,
    _status,
    _utc,
)
from lovspor.forarbeider.policy_authorization_models import RecordCheck
from lovspor.forarbeider.policy_evaluation import (
    REFERENCE_RULE,
    PolicyDecisionV2,
    assessment_v2,
    decision_text,
    evaluate_policy_v2,
    evidence_document_type,
)
from lovspor.forarbeider.policy_evaluation import AnyEvidence as SourceEvidence
from lovspor.forarbeider.policy_trust import Origin, TrustRoot
from lovspor.forarbeider.publication_policy import (
    PublicationPolicyV2,
    parse_policy_v2,
    policy_digest,
)
from lovspor.forarbeider.version_models import canonical_text

#: Blockers no signature can lift under schema 2: D10 is no longer among them.
ALWAYS_BLOCKING_V2 = (
    "d6_signatures_not_accepted",
    "d11_automated_publication_not_accepted",
    "release_integration_not_implemented",
)


@dataclass(frozen=True)
class AuthorizationRequestV2:
    """Everything a caller offers under schema 2; none of it is trusted until verified."""

    policy: bytes
    checked_at: datetime
    policy_approval: SignedRecord | None = None
    automated_publication: SignedRecord | None = None
    legal_assessment: SignedRecord | None = None
    revocations: tuple[SignedRecord, ...] = field(default=())


class _Legal(NamedTuple):
    checked: _Checked
    digest: str | None


def assessment_digest(raw: bytes) -> str:
    """The name a policy and an approval bind: the SHA-256 of the exact signed bytes."""
    return sha256(raw).hexdigest()


def verify_authorization_v2(
    request: AuthorizationRequestV2, root: TrustRoot
) -> PolicyAuthorizationV2:
    """The schema 2 verdict for the policy in ``request``; never an authorization.

    Raises:
        ForarbeiderRefusedError: ``schema_invalid``: the policy bytes are not a
            canonical schema 2 policy; ``invalid_timestamp``: not UTC.
    """
    ctx = _Context(root, parse_policy_v2(request.policy), _utc(request.checked_at))
    revocations = tuple(_revocation(ctx, item) for item in request.revocations)
    revoked = _revoked_ids(revocations)
    approval = _approval(ctx, request.policy_approval, revoked)
    automated = _automated_v2(ctx, request, approval, revoked)
    legal = _legal(ctx.root, ctx.at, request.legal_assessment, revoked)
    return _verdict(ctx, (approval, automated, legal), revocations)


def authorization_v2_text(authorization: PolicyAuthorizationV2) -> str:
    return canonical_text(authorization)


def authorization_gate_v2(
    evidence: SourceEvidence, request: AuthorizationRequestV2, root: TrustRoot
) -> AuthorizationGateV2:
    """The FC7 v2 decision beside the verdict and the assessment's coverage; nothing eligible."""
    policy = parse_policy_v2(request.policy)
    decision = evaluate_policy_v2(evidence, policy)
    authorization = verify_authorization_v2(request, root)
    assessment = _verified_assessment(request.legal_assessment, authorization)
    coverage = _coverage(evidence, policy, decision, assessment)
    return AuthorizationGateV2(
        document_id=decision.document_id,
        version_id=decision.version_id,
        policy_sha256=decision.policy_sha256,
        policy_decision_sha256=text_digest(decision_text(decision)),
        authorization_sha256=text_digest(authorization_v2_text(authorization)),
        legal_assessment_sha256=authorization.legal_assessment_sha256,
        rules_satisfied=decision.document.rules_satisfied,
        policy_blockers=decision.document.blockers,
        authorization_status=authorization.status,
        authorization_blockers=authorization.blockers,
        coverage_blockers=coverage,
    )


# --- the records ----------------------------------------------------------------------


def _automated_v2(
    ctx: _Context, request: AuthorizationRequestV2, approval: _Checked, revoked: frozenset[str]
) -> _Checked:
    offered = request.automated_publication
    checked = _signed(
        ctx, "automated_publication_approval", offered, AutomatedPublicationApprovalV2
    )
    record = checked.record
    if not isinstance(record, AutomatedPublicationApprovalV2):
        return checked
    reasons = _approval_reasons(ctx, record, revoked)
    reasons += _binding_reasons(record, request.policy_approval, approval.check)
    if reasons == ["bound_policy_approval_missing"]:
        check = checked.check.model_copy(update={"status": "missing", "reasons": tuple(reasons)})
        return _Checked(check, None)
    return _rejected(checked, reasons)


def check_legal_assessment(offered: SignedRecord, root: TrustRoot, at: datetime) -> RecordCheck:
    """The signed assessment alone, against ``root`` at ``at``: no policy, no authorization.

    Raises:
        ForarbeiderRefusedError: ``invalid_timestamp`` when ``at`` is not UTC.
    """
    return _legal(root, _utc(at), offered, frozenset()).checked.check


def _legal(
    root: TrustRoot, at: datetime, offered: SignedRecord | None, revoked: frozenset[str]
) -> _Legal:
    checked = _signed_by(root, "legal_assessment", offered, LegalAssessment)
    record = checked.record
    if not isinstance(record, LegalAssessment) or offered is None:
        return _Legal(checked, None)
    reasons = []
    if record.signed_at > at:
        reasons.append("signed_after_check_time")
    if at < record.valid_from:
        reasons.append("assessment_not_yet_valid")
    if at >= record.valid_until:
        reasons.append("assessment_expired")
    if record.assessment_id in revoked:
        reasons.append("assessment_revoked")
    return _Legal(_rejected(checked, reasons), assessment_digest(offered.record))


# --- verdict --------------------------------------------------------------------------


def _verdict(
    ctx: _Context, records: tuple[_Checked, _Checked, _Legal], revocations: tuple[_Checked, ...]
) -> PolicyAuthorizationV2:
    approval, automated, legal = records
    checks = (approval.check, automated.check, legal.checked.check)
    every = (*checks, *(item.check for item in revocations))
    assessment = legal.checked.record
    verified = assessment if isinstance(assessment, LegalAssessment) else None
    return PolicyAuthorizationV2(
        **_header(ctx),
        policy_approval=checks[0],
        automated_publication=checks[1],
        legal_assessment=checks[2],
        revocations=tuple(item.check for item in revocations),
        legal_assessment_sha256=legal.digest if verified else None,
        unresolved_questions=verified.unresolved if verified else (),
        status=_status(every),
        blockers=_blockers(ctx, (approval, automated), legal, every),
    )


class _Header(TypedDict):
    policy_id: str
    policy_version: int
    policy_sha256: str
    checked_at: datetime
    trust_root_sha256: str
    trust_root_origin: Origin
    trust_root_signers: int


def _header(ctx: _Context) -> _Header:
    """The policy and trust root the verdict speaks for, as schema 1 states them."""
    return _Header(
        policy_id=ctx.policy.policy_id,
        policy_version=ctx.policy.policy_version,
        policy_sha256=policy_digest(ctx.policy),
        checked_at=ctx.at,
        trust_root_sha256=ctx.root.sha256,
        trust_root_origin=ctx.root.origin,
        trust_root_signers=len(ctx.root.entries),
    )


def _blockers(
    ctx: _Context,
    approvals: tuple[_Checked, _Checked],
    legal: _Legal,
    every: tuple[RecordCheck, ...],
) -> tuple[str, ...]:
    found = list(ALWAYS_BLOCKING_V2)
    if ctx.root.origin != "engine_pinned":
        found.append("trust_root_not_engine_pinned")
    found += [f"{c.check.kind}_{c.check.status}" for c in approvals if c.check.status != "verified"]
    if any(c.kind == "revocation" and c.status != "verified" for c in every):
        found.append("revocation_not_verified")
    return (*found, *_legal_blockers(ctx, approvals[1], legal))


def _legal_blockers(ctx: _Context, automated: _Checked, legal: _Legal) -> list[str]:
    check, record = legal.checked.check, legal.checked.record
    if check.status == "missing":
        return ["legal_assessment_missing"]
    if not isinstance(record, LegalAssessment):
        return ["legal_assessment_invalid"]
    found = [f"legal_assessment_unresolved:{question}" for question in record.unresolved]
    policy = ctx.policy
    if (
        not isinstance(policy, PublicationPolicyV2)
        or policy.legal_assessment_sha256 != legal.digest
    ):
        found.append("legal_assessment_policy_mismatch")
    bound = automated.record
    if isinstance(bound, AutomatedPublicationApprovalV2) and (
        bound.legal_assessment_sha256 != legal.digest
    ):
        found.append("legal_assessment_reference_mismatch")
    return found


# --- coverage -------------------------------------------------------------------------


def _verified_assessment(
    offered: SignedRecord | None, authorization: PolicyAuthorizationV2
) -> LegalAssessment | None:
    if offered is None or authorization.legal_assessment.status != "verified":
        return None
    return LegalAssessment.model_validate_json(offered.record)


def _coverage(
    evidence: SourceEvidence,
    policy: PublicationPolicyV2,
    decision: PolicyDecisionV2,
    record: LegalAssessment | None,
) -> tuple[str, ...]:
    if record is None:
        return ("legal_assessment_not_verified",)
    scope = record.scope
    found = []
    if scope.source_provider != policy.source_provider:
        found.append("legal_assessment_source_mismatch")
    if evidence_document_type(evidence) not in scope.document_types:
        found.append("legal_assessment_family_not_covered")
    found += _version_reasons(record, decision)
    found += _class_reasons(evidence, record, decision)
    # The scope names no attachment kind, so an allowed attachment is never covered; one
    # published only as a reference (#1311 decision B) has no content to cover.
    published = (a for a in decision.attachments if a.rule != REFERENCE_RULE)
    kinds = sorted({a.kind for a in published if a.decision == "allow"})
    found += [f"legal_assessment_attachment_not_covered:{kind}" for kind in kinds]
    return tuple(found)


def _version_reasons(record: LegalAssessment, decision: PolicyDecisionV2) -> list[str]:
    if record.scope.kind == "family":
        return []
    pairs = {(item.document_id, item.version_id): item for item in record.scope.documents}
    item = pairs.get((decision.document_id, decision.version_id))
    if item is None:
        return ["legal_assessment_out_of_scope"]
    read = item.assessment_sha256
    return (
        [] if read in (None, decision.assessment_sha256) else ["legal_assessment_evidence_mismatch"]
    )


def _class_reasons(
    evidence: SourceEvidence, record: LegalAssessment, decision: PolicyDecisionV2
) -> list[str]:
    covered = {(pair.rights_class, pair.evidence) for pair in record.scope.covers}
    classes = {e.entry_id: (e.rights, e.evidence) for e in assessment_v2(evidence).entries}
    allowed = (e.entry_id for e in decision.entries if e.decision == "allow")
    missing = sorted({classes[entry] for entry in allowed if classes[entry] not in covered})
    return [f"legal_assessment_class_not_covered:{r.value}/{e.value}" for r, e in missing]
