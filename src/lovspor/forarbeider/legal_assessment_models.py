"""M11 / #1257 A3: the signed D10 legal assessment record and the schema 2 approval.

``LegalAssessment`` (``forarbeider_legal_assessment``, schema 1) is signed by a
trust-root owner key in the owner's policy namespace, like ``PolicyApproval``.
Its own ``domain`` keeps its bytes from ever verifying as another kind.

It binds **upstream only** (proposal #1260 §3.4a): the exact assessment text,
and for a ``documents`` scope each assessed ``(document_id, version_id)`` pair
with, optionally, the FC5 assessment digest that was read. It has no field for
a policy, policy decision, approval or release digest: those come downstream
and name this record's digest, so the digest graph stays acyclic. Extra fields
are refused, so none can be added by hand.

``AutomatedPublicationApprovalV2`` is ``AutomatedPublicationApproval`` with its
free-text ``legal_assessment_reference`` replaced by ``legal_assessment_sha256``,
the digest of the exact signed assessment bytes. Schema 1 is unchanged.
"""

from datetime import date
from typing import Literal, Self

from pydantic import Field, model_validator

from lovspor.forarbeider.identity import DocumentType, SourceProvider
from lovspor.forarbeider.policy_authorization_models import (
    ApprovalScope,
    AuthorizationStatus,
    Instant,
    RecordCheck,
    _Digest,
    _Frozen,
    _Id,
    _Window,
)
from lovspor.forarbeider.policy_trust import Origin
from lovspor.forarbeider.release_contract_models import LEGAL_QUESTIONS
from lovspor.forarbeider.span_assessment_models import Evidence, RightsClass

LegalQuestion = Literal[
    "attachments",
    "privacy",
    "quotations",
    "rights_section_14",
    "rights_section_24",
    "rights_section_29",
]
LegalAnswerValue = Literal["answered", "not_applicable_to_scope", "unresolved"]


class CoveredPair(_Frozen):
    """One ``(rights_class, evidence)`` pair the assessment answers for."""

    rights_class: RightsClass
    evidence: Evidence


class AssessedVersion(_Frozen):
    """One assessed document version; a version id never stands alone."""

    document_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,80}$")
    version_id: _Digest
    assessment_sha256: _Digest | None = None


class AssessmentScope(_Frozen):
    """Exactly what the assessment covers: a bounded set of versions, or a whole family."""

    kind: Literal["documents", "family"]
    source_provider: SourceProvider = "regjeringen.no"
    document_types: tuple[DocumentType, ...] = Field(min_length=1)
    covers: tuple[CoveredPair, ...] = Field(min_length=1)
    documents: tuple[AssessedVersion, ...] = ()

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if self.kind == "documents" and not self.documents:
            raise ValueError("a documents scope names at least one version")
        if self.kind == "family" and self.documents:
            raise ValueError("a family scope names no documents")
        pairs = [(item.document_id, item.version_id) for item in self.documents]
        if len(set(pairs)) != len(pairs) or len(set(self.covers)) != len(self.covers):
            raise ValueError("documents and covers are listed once each")
        return self


class LegalAnswer(_Frozen):
    """The assessment's answer to one D10 question."""

    question: LegalQuestion
    answer: LegalAnswerValue


class LegalAssessment(_Window):
    """The owner's signed D10 assessment (#1260 §3.4). Never an authorization by itself."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_legal_assessment"] = "forarbeider_legal_assessment"
    domain: Literal["lovspor.forarbeider.legal-assessment.v1"] = (
        "lovspor.forarbeider.legal-assessment.v1"
    )
    assessment_id: _Id
    assessment_text_sha256: _Digest
    decided_on: date
    scope: AssessmentScope
    answers: tuple[LegalAnswer, ...]

    @model_validator(mode="after")
    def _every_question_once(self) -> Self:
        if tuple(item.question for item in self.answers) != LEGAL_QUESTIONS:
            raise ValueError("one answer per D10 question, in the contract's order")
        return self

    @property
    def unresolved(self) -> tuple[LegalQuestion, ...]:
        return tuple(item.question for item in self.answers if item.answer == "unresolved")


class AutomatedPublicationApprovalV2(_Window):
    """Schema 2 of the D11 approval: it names the legal assessment by digest (#1257 A3)."""

    schema_version: Literal[2] = 2
    record_type: Literal["forarbeider_automated_publication_approval"] = (
        "forarbeider_automated_publication_approval"
    )
    domain: Literal["lovspor.forarbeider.automated-publication-approval.v2"] = (
        "lovspor.forarbeider.automated-publication-approval.v2"
    )
    approval_id: _Id
    scope: ApprovalScope
    policy_approval_sha256: _Digest
    automated_publication: Literal[True] = True
    max_documents_per_batch: int = Field(ge=1, le=100)
    legal_assessment_sha256: _Digest


class GovernanceV2(_Frozen):
    """The owner decisions as the engine knows them under schema 2; none is accepted."""

    d6_signatures: Literal["proposed_not_accepted"] = "proposed_not_accepted"
    d10_legal_assessment: Literal["signed_record_required"] = "signed_record_required"
    d11_automated_publication: Literal["proposed_not_accepted"] = "proposed_not_accepted"


class PolicyAuthorizationV2(_Frozen):
    """Schema 2 verdict: D10 is a verified signed record or a named blocker. Never authorizes."""

    schema_version: Literal[2] = 2
    record_type: Literal["forarbeider_policy_authorization"] = "forarbeider_policy_authorization"
    verifier_version: Literal["policy-auth/2"] = "policy-auth/2"
    policy_id: str
    policy_version: int = Field(ge=1)
    policy_sha256: _Digest
    policy_status: Literal["proposed"] = "proposed"
    checked_at: Instant
    trust_root_sha256: _Digest
    trust_root_origin: Origin
    trust_root_signers: int = Field(ge=0)
    signature_meaning: Literal["listed_key_signed_exact_bytes_only"] = (
        "listed_key_signed_exact_bytes_only"
    )
    policy_approval: RecordCheck
    automated_publication: RecordCheck
    legal_assessment: RecordCheck
    revocations: tuple[RecordCheck, ...]
    legal_assessment_sha256: _Digest | None
    unresolved_questions: tuple[LegalQuestion, ...]
    governance: GovernanceV2 = GovernanceV2()
    status: AuthorizationStatus
    blockers: tuple[str, ...] = Field(min_length=1)
    authorized: Literal[False] = False
    release_eligible: Literal[False] = False


class AuthorizationGateV2(_Frozen):
    """An FC7 v2 decision, its verdict and the assessment's coverage of it; nothing eligible."""

    schema_version: Literal[2] = 2
    record_type: Literal["forarbeider_authorization_gate"] = "forarbeider_authorization_gate"
    document_id: str
    version_id: _Digest
    policy_sha256: _Digest
    policy_decision_sha256: _Digest
    authorization_sha256: _Digest
    legal_assessment_sha256: _Digest | None
    rules_satisfied: bool
    policy_blockers: tuple[str, ...]
    authorization_status: AuthorizationStatus
    authorization_blockers: tuple[str, ...] = Field(min_length=1)
    coverage_blockers: tuple[str, ...]
    release_eligible: Literal[False] = False
    published: Literal[False] = False
