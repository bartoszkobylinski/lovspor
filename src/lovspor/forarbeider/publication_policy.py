"""A publication policy definition, apart from any authorization of it (#738, FC7; §3.1, §3.4).

A ``PublicationPolicy`` says which rights classes, resting on which evidence,
a policy *would* clear for one source and its document families, and which
attachment kinds. It is a definition only. Nothing in it states, or can
state, that the owner approved it or that the legal assessment (D10) accepts
it: its ``status`` has the single value ``proposed``, it has no field for an
approval, a signature or a flag, and the evaluator records every decision
under it as ``pending`` authorization. Owner signatures are FC7's signing
half (D6), not this module.

Some limits hold for every policy, whatever its author writes:

- ``unknown`` and ``third_party_work`` can never be cleared (§3.4);
- FC5's ``default_rule`` is not evidence of reuse rights, and ``insufficient``
  or ``conflicting`` evidence is no evidence, so no rule may accept them;
- a privacy hit or an unresolved privacy state is never allowed, and silence
  is accepted only as residual risk that a later authorization must accept;
- an embedded figure or image is never cleared; another attachment only when
  captured;
- the source must be ``source_complete`` and attachment discovery verified.

Policies are named by the SHA-256 of their canonical bytes.

Schema 2 (:class:`PublicationPolicyV2`, #1257 A2) may accept FC5's
``official_document_authorship``, but only for ``official_text``, only on the
legal basis ``aandsverkloven_14_1``, and only when the policy names the digest
of the D10 assessment it rests on (``legal_assessment_sha256``). The policy
names the assessment, never the reverse (the acyclic digest graph of
``docs/proposals/forarbeider-official-authorship-evidence.md`` §3.7). Schema 1
keeps its exact bytes and can never accept that evidence.

FC5's ``committee_authorship`` (an Innst. L's committee text, #1373) is held
to the same limits, and is accepted only by a policy for the
``data.stortinget.no`` source.

FC5's ``verified_quotation`` (#1391, a quotation found word for word in its
source) is accepted only by schema 2, only for ``statute_text`` or
``official_text``, only for ``data.stortinget.no`` and only by a policy naming
its D10 assessment. A policy that does not list it, such as ``innst-l`` v1,
leaves every such span unresolved, so it is omitted.
"""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from lovspor.forarbeider.attachment_discovery import AttachmentKind
from lovspor.forarbeider.corpus_models import _loaded
from lovspor.forarbeider.document_models import text_digest
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.identity import DocumentType, SourceProvider
from lovspor.forarbeider.span_assessment_models import Evidence, RightsClass
from lovspor.forarbeider.version_models import canonical_text

_Text = Annotated[str, Field(pattern=r"\S")]
NEVER_CLEARED = frozenset({RightsClass.UNKNOWN, RightsClass.THIRD_PARTY_WORK})
NOT_EVIDENCE = frozenset({Evidence.DEFAULT_RULE, Evidence.INSUFFICIENT, Evidence.CONFLICTING})
#: Evidence that a span is its issuer's own text: official_text only, on its legal basis.
AUTHORSHIP_EVIDENCE = (Evidence.OFFICIAL_DOCUMENT_AUTHORSHIP, Evidence.COMMITTEE_AUTHORSHIP)
#: The classes a verified quotation can be: a statute's text or an official document's.
QUOTATION_CLASSES = frozenset({RightsClass.STATUTE_TEXT, RightsClass.OFFICIAL_TEXT})


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RightsRule(_Frozen):
    """One rights class the policy would clear, and the FC5 evidence it accepts for it."""

    rights_class: RightsClass
    accepted_evidence: tuple[Evidence, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _clearable(self) -> Self:
        if self.rights_class in NEVER_CLEARED:
            raise ValueError(f"{self.rights_class.value} can never be cleared by a policy")
        if set(self.accepted_evidence) & NOT_EVIDENCE:
            raise ValueError("default_rule, insufficient and conflicting are not evidence")
        if len(set(self.accepted_evidence)) != len(self.accepted_evidence):
            raise ValueError("evidence is listed twice")
        return self


class AttachmentRule(_Frozen):
    """One attachment kind the policy would clear once captured."""

    kind: AttachmentKind

    @model_validator(mode="after")
    def _clearable(self) -> Self:
        if self.kind == "embedded":
            raise ValueError("an embedded figure or image can never be cleared by a policy")
        return self


class PolicyProvenance(_Frozen):
    """Who drafted the definition and on what basis, as stated: a label, not an identity."""

    drafted_by: _Text
    drafted_on: date
    basis: tuple[_Text, ...] = Field(min_length=1)


class RightsRuleV2(RightsRule):
    """A schema 2 rule: authorship evidence only for official text, on its stated legal basis."""

    legal_basis: Literal["aandsverkloven_14_1"] | None = None

    @model_validator(mode="after")
    def _authorship_on_its_basis(self) -> Self:
        accepted = _authorship_accepted(self)
        if accepted and self.rights_class is not RightsClass.OFFICIAL_TEXT:
            raise ValueError(f"{accepted} is evidence for official_text only")
        if bool(accepted) != (self.legal_basis is not None):
            named = accepted or "authorship evidence"
            raise ValueError(f"{named} rests on legal_basis aandsverkloven_14_1")
        return self


class _PolicyBase(_Frozen):
    """The fields and checks both schemas share."""

    record_type: Literal["forarbeider_publication_policy"] = "forarbeider_publication_policy"
    policy_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,62}$")
    policy_version: int = Field(ge=1)
    status: Literal["proposed"] = "proposed"
    source_provider: SourceProvider = "regjeringen.no"
    document_types: tuple[DocumentType, ...] = Field(min_length=1)
    attachment_rules: tuple[AttachmentRule, ...]
    privacy: Literal["no_detector_hit_required"] = "no_detector_hit_required"
    unknown_rights: Literal["unresolved"] = "unresolved"
    conflicting_evidence: Literal["deny"] = "deny"
    requires_source_complete: Literal[True] = True
    requires_verified_attachment_discovery: Literal[True] = True
    provenance: PolicyProvenance
    rights_rules: tuple[RightsRule, ...]

    @model_validator(mode="after")
    def _each_once(self) -> Self:
        if len(set(self.document_types)) != len(self.document_types):
            raise ValueError("a document type is listed twice")
        if len({rule.rights_class for rule in self.rights_rules}) != len(self.rights_rules):
            raise ValueError("a rights class has two rules")
        if len({rule.kind for rule in self.attachment_rules}) != len(self.attachment_rules):
            raise ValueError("an attachment kind has two rules")
        return self


class PublicationPolicy(_PolicyBase):
    """A proposed policy for one source and its families; never an authorization."""

    schema_version: Literal[1] = 1

    @model_validator(mode="after")
    def _no_authorship_evidence(self) -> Self:
        for rule in self.rights_rules:
            if accepted := _authorship_accepted(rule):
                raise ValueError(f"{accepted} needs a schema 2 policy")
            if Evidence.VERIFIED_QUOTATION in rule.accepted_evidence:
                raise ValueError("verified_quotation needs a schema 2 policy")
        return self


class PublicationPolicyV2(_PolicyBase):
    """Schema 2: may accept authorship evidence, resting on a named D10 assessment."""

    schema_version: Literal[2] = 2
    rights_rules: tuple[RightsRuleV2, ...]
    legal_assessment_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None

    @model_validator(mode="after")
    def _authorship_names_its_assessment(self) -> Self:
        accepted = {_authorship_accepted(rule) for rule in self.rights_rules} - {""}
        if accepted and self.legal_assessment_sha256 is None:
            raise ValueError(f"{', '.join(sorted(accepted))} needs legal_assessment_sha256")
        committee = any(
            Evidence.COMMITTEE_AUTHORSHIP in r.accepted_evidence for r in self.rights_rules
        )
        if committee and self.source_provider != "data.stortinget.no":
            raise ValueError("committee_authorship is evidence for data.stortinget.no only")
        return self

    @model_validator(mode="after")
    def _quotation_on_its_terms(self) -> Self:
        rules = [r for r in self.rights_rules if Evidence.VERIFIED_QUOTATION in r.accepted_evidence]
        if any(rule.rights_class not in QUOTATION_CLASSES for rule in rules):
            raise ValueError("verified_quotation is evidence for statute_text or official_text")
        if rules and self.source_provider != "data.stortinget.no":
            raise ValueError("verified_quotation is evidence for data.stortinget.no only")
        if rules and self.legal_assessment_sha256 is None:
            raise ValueError("verified_quotation needs legal_assessment_sha256")
        return self


def _authorship_accepted(rule: RightsRule) -> str:
    """The authorship evidence ``rule`` accepts, by value, comma-joined; empty for none."""
    return ", ".join(e.value for e in AUTHORSHIP_EVIDENCE if e in rule.accepted_evidence)


def policy_text(policy: PublicationPolicy | PublicationPolicyV2) -> str:
    return canonical_text(policy)


def policy_digest(policy: PublicationPolicy | PublicationPolicyV2) -> str:
    """The policy's name: the SHA-256 of its canonical bytes."""
    return text_digest(policy_text(policy))


def parse_policy(raw: bytes) -> PublicationPolicy:
    """The policy in ``raw``, which must be its canonical bytes and nothing more.

    Raises:
        ForarbeiderRefusedError: ``schema_invalid``: another shape, an extra
            field (an approval, a signature, a flag), or other bytes.
    """
    return _parsed(raw, PublicationPolicy)


def parse_policy_v2(raw: bytes) -> PublicationPolicyV2:
    """The schema 2 policy in ``raw``, which must be its canonical bytes and nothing more.

    Raises:
        ForarbeiderRefusedError: ``schema_invalid`` for anything else, schema 1 included.
    """
    return _parsed(raw, PublicationPolicyV2)


def _parsed[P: (PublicationPolicy, PublicationPolicyV2)](raw: bytes, model: type[P]) -> P:
    try:
        policy = model.model_validate(_loaded(raw))
    except (ValidationError, ForarbeiderRefusedError) as error:
        raise ForarbeiderRefusedError(RefusalReason.SCHEMA_INVALID, "policy") from error
    if policy_text(policy).encode() != raw:
        raise ForarbeiderRefusedError(RefusalReason.SCHEMA_INVALID, "policy")
    return policy
