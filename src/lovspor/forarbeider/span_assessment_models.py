"""The FC5 span assessment record: rights class and privacy state per entry (#738; §3.4, §3.5).

Private ingestion only. An assessment states, for every span and gap of one
version, which rights class the source structure and its stated attribution
support, and what the privacy detectors found, each with the rule, the
reasons and the entries that are its evidence. It is a prompt for the policy
(FC7) and for review, never a legal opinion, a clearance or a release
decision: ``cleared``, ``automatic_release_eligible`` and ``legal_opinion``
have the single value ``False``.

Confidence is never a probability. ``evidence`` names what the class rests on
(markup, a stated attribution, a textual marker, the chapter or section
context, the default for unmarked government prose), or that the signals
were insufficient or conflicting, in which case the class is ``unknown``.

Schema 2 (``span-assessment/2``, #1257 A1) adds ``official_document_authorship``:
government prose of a document whose issuing ministry both page sources
prove, whose every attribution resolves to that ministry or is neutral. It
also adds the document-level ``authorship`` block those facts come from.
Schema 1 records keep their exact bytes and can never carry that evidence.

``committee_authorship`` (#1373) is the Innst. L twin: text of a Storting
committee's recommendation, the committee (or the presidentskap) proved by the
document's own front matter, ``Doktit`` and ``Ingress`` naming the same body
(:data:`AUTHORSHIP_RULE_COMMITTEE`). Its authorship block names the committee and
``data.stortinget.no``; a regjeringen.no block keeps its fields and its bytes.

``verified_quotation`` (#1391) is a quotation in an Innst. L found word for word
in its stated source: a statute as in force on the signature date
(``statute_text``), or a forarbeid lovverk publishes (``official_text``). Its entry
carries the :class:`~lovspor.forarbeider.quotation_models.QuotationProof`, or for
a statute quotation proved by its announced wording only (``verified-quotation/2``,
#1391 variant D) the
:class:`~lovspor.forarbeider.quotation_announcement_models.AnnouncementProof`,
also ``statute_text``; no other entry carries one, and an entry without one leaves
the field out of its written form, so every earlier record keeps its bytes. It
rests on the committee rule like ``committee_authorship``, and means neither that nor ``structure``.

No matched personal data is stored: a privacy reason names the detector, not
what it matched.
"""

from enum import StrEnum
from typing import Annotated, Any, Final, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)

from lovspor.forarbeider.document_classify import PrivacyCandidate, RightsCandidate
from lovspor.forarbeider.identity import DocumentType, SourceProvider
from lovspor.forarbeider.quotation_announcement_models import AnnouncementProof
from lovspor.forarbeider.quotation_models import QuotationProof

ASSESSMENT_VERSION = "span-assessment/1"
ASSESSMENT_VERSION_V2 = "span-assessment/2"
AUTHORSHIP_RULE: Final = "regjeringen-proposition-authorship/1"
#: The Innst. L rule (#1373): a change to it is the D10 re-assessment trigger R5.
AUTHORSHIP_RULE_COMMITTEE: Final = "stortinget-committee-authorship/1"
AuthorshipRule = Literal[
    "regjeringen-proposition-authorship/1", "stortinget-committee-authorship/1"
]

_Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
_Text = Annotated[str, Field(pattern=r"\S")]


class RightsClass(StrEnum):
    """The architecture's span rights classes (§3.4), plus reported speech."""

    OFFICIAL_TEXT = "official_text"
    STATUTE_TEXT = "statute_text"
    PUBLIC_STATEMENT = "public_statement"
    THIRD_PARTY_QUOTE = "third_party_quote"
    ATTRIBUTED_STATEMENT = "attributed_statement"
    THIRD_PARTY_WORK = "third_party_work"
    UNKNOWN = "unknown"


class Evidence(StrEnum):
    """What a rights class rests on. Not a probability, and never a clearance."""

    STRUCTURE = "structure"
    STRUCTURE_AND_ATTRIBUTION = "structure_and_attribution"
    STRUCTURE_AND_CONTEXT = "structure_and_context"
    STATED_ATTRIBUTION = "stated_attribution"
    TEXTUAL_MARKER = "textual_marker"
    CHAPTER_CONTEXT = "chapter_context"
    OFFICIAL_DOCUMENT_AUTHORSHIP = "official_document_authorship"
    COMMITTEE_AUTHORSHIP = "committee_authorship"
    VERIFIED_QUOTATION = "verified_quotation"
    DEFAULT_RULE = "default_rule"
    INSUFFICIENT = "insufficient"
    CONFLICTING = "conflicting"


class PrivacyState(StrEnum):
    """What the detectors found. ``no_detector_hit`` is silence, not proof."""

    NO_DETECTOR_HIT = "no_detector_hit"
    REVIEW_REQUIRED = "review_required"
    UNRESOLVED = "unresolved"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


_UNSETTLED = frozenset({Evidence.INSUFFICIENT, Evidence.CONFLICTING})
#: The class each kind of verified quotation is.
_PROVED_CLASS = {
    "statute": RightsClass.STATUTE_TEXT,
    "statute_announcement": RightsClass.STATUTE_TEXT,
    "official_document": RightsClass.OFFICIAL_TEXT,
}
#: A verified quotation's proof, told apart by its rule.
AnyQuotationProof = Annotated[QuotationProof | AnnouncementProof, Field(discriminator="rule")]


class EntryAssessment(_Frozen):
    """One span or gap: its class and privacy state, with reasons and evidence entries.

    ``evidence_entries`` are the ids of the entries the class rests on besides
    this one (the sentence introducing a quotation, the heading that opens a
    consultation section). ``candidate_*`` are the FC3 labels, kept for
    comparison only.
    """

    entry_id: _Text
    entry: Literal["span", "gap"]
    part_id: str | None
    source_sha256: _Digest | None
    text_sha256: _Digest | None
    rights: RightsClass
    evidence: Evidence
    rights_reasons: tuple[str, ...] = Field(min_length=1)
    evidence_entries: tuple[str, ...]
    privacy: PrivacyState
    privacy_reasons: tuple[str, ...]
    candidate_rights: RightsCandidate
    candidate_privacy: PrivacyCandidate
    quotation: AnyQuotationProof | None = None

    @model_serializer(mode="wrap")
    def _without_absent_quotation(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        written: dict[str, Any] = handler(self)
        if written.get("quotation") is None:
            written.pop("quotation", None)
        return written

    @model_validator(mode="after")
    def _proof_exactly_when_verified(self) -> Self:
        verified = self.evidence is Evidence.VERIFIED_QUOTATION
        if verified != (self.quotation is not None):
            raise ValueError("a quotation proof is carried exactly by verified_quotation")
        if self.quotation is not None and self.rights is not _PROVED_CLASS[self.quotation.kind]:
            raise ValueError("a verified quotation is statute_text or official_text by its kind")
        return self

    @model_validator(mode="after")
    def _unknown_exactly_when_unsettled(self) -> Self:
        if (self.rights is RightsClass.UNKNOWN) != (self.evidence in _UNSETTLED):
            raise ValueError("a class is unknown exactly when its evidence is not settled")
        if (self.privacy is PrivacyState.NO_DETECTOR_HIT) == bool(self.privacy_reasons):
            raise ValueError("a privacy state other than no_detector_hit names its reasons")
        return self


_GOVERNMENT_PROOF: Final = ("content_owner", "dc_creator")
_COMMITTEE_PROOF: Final = ("doktit", "ingress")
#: Each provider's issuer field, proof and rule; a block from one never carries the other's.
_PROVIDER_SHAPE = {
    "regjeringen.no": ("ministry", _GOVERNMENT_PROOF, AUTHORSHIP_RULE),
    "data.stortinget.no": ("committee", _COMMITTEE_PROOF, AUTHORSHIP_RULE_COMMITTEE),
}


class DocumentAuthorship(_Frozen):
    """What the source bytes prove about who issued the document (schema 2 only).

    A regjeringen.no block names the ministry, proved by the content-owner
    link and ``DC.Creator``; a data.stortinget.no block (``innst-l``, #1373)
    names the committee, proved by ``Doktit`` and ``Ingress``. The issuer field
    a block does not use is left out of the written form, so a regjeringen.no
    block keeps its bytes.
    """

    family: DocumentType
    source_provider: SourceProvider = "regjeringen.no"
    ministry: _Text | None = None
    committee: _Text | None = None
    proved_by: (
        tuple[Literal["content_owner"], Literal["dc_creator"]]
        | tuple[Literal["doktit"], Literal["ingress"]]
    ) = _GOVERNMENT_PROOF
    rule: AuthorshipRule = AUTHORSHIP_RULE

    @model_serializer(mode="wrap")
    def _without_absent_issuer(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        written: dict[str, Any] = handler(self)
        return {key: value for key, value in written.items() if value is not None}

    @model_validator(mode="after")
    def _one_provider_shape(self) -> Self:
        issuer, proof, rule = _PROVIDER_SHAPE[self.source_provider]
        stated = {name for name in ("ministry", "committee") if getattr(self, name) is not None}
        if stated != {issuer} or self.proved_by != proof or self.rule != rule:
            raise ValueError("the issuer, proof and rule do not fit the source provider")
        if (self.family == "innst-l") != (self.source_provider == "data.stortinget.no"):
            raise ValueError("the family does not fit the source provider")
        return self


class _Assessment(_Frozen):
    """The fields and checks every schema shares."""

    record_type: Literal["forarbeid_span_assessment"] = "forarbeid_span_assessment"
    release_state: Literal["private_ingestion"] = "private_ingestion"
    document_id: _Text
    version_id: _Digest
    extraction_sha256: _Digest
    classification_sha256: _Digest
    source_sha256s: tuple[_Digest, ...]
    source_state: Literal["source_complete", "source_incomplete", "unknown"]
    cleared: Literal[False] = False
    automatic_release_eligible: Literal[False] = False
    legal_opinion: Literal[False] = False
    entries: tuple[EntryAssessment, ...]

    @model_validator(mode="after")
    def _once_each_from_these_pages(self) -> Self:
        ids = [item.entry_id for item in self.entries]
        if len(ids) != len(set(ids)):
            raise ValueError("an entry is assessed twice")
        pages = set(self.source_sha256s)
        if any(item.source_sha256 not in pages | {None} for item in self.entries):
            raise ValueError("an entry names a page outside the version")
        return self


class SpanAssessment(_Assessment):
    """Schema 1: every entry of one version, assessed; linked to the version and its raw pages."""

    schema_version: Literal[1] = 1
    assessment_version: Literal["span-assessment/1"] = "span-assessment/1"

    @model_validator(mode="after")
    def _no_authorship_evidence(self) -> Self:
        if any(i.evidence is Evidence.OFFICIAL_DOCUMENT_AUTHORSHIP for i in self.entries):
            raise ValueError("official_document_authorship exists only in span-assessment/2")
        if any(i.evidence is Evidence.COMMITTEE_AUTHORSHIP for i in self.entries):
            raise ValueError("committee_authorship exists only in span-assessment/2")
        if any(i.evidence is Evidence.VERIFIED_QUOTATION for i in self.entries):
            raise ValueError("verified_quotation exists only in span-assessment/2")
        return self


class SpanAssessmentV2(_Assessment):
    """Schema 2: schema 1 plus ``official_document_authorship`` and its authorship facts."""

    schema_version: Literal[2] = 2
    assessment_version: Literal["span-assessment/2"] = "span-assessment/2"
    authorship: DocumentAuthorship | None

    @model_validator(mode="after")
    def _authorship_evidence_needs_its_facts(self) -> Self:
        for evidence, rule in _EVIDENCE_RULE.items():
            if not any(i.evidence is evidence for i in self.entries):
                continue
            if self.authorship is None:
                raise ValueError(f"{evidence.value} without the document's authorship")
            if self.authorship.rule != rule:
                raise ValueError(f"{evidence.value} rests on another authorship rule")
        return self


#: The authorship rule each authorship evidence rests on.
_EVIDENCE_RULE = {
    Evidence.OFFICIAL_DOCUMENT_AUTHORSHIP: AUTHORSHIP_RULE,
    Evidence.COMMITTEE_AUTHORSHIP: AUTHORSHIP_RULE_COMMITTEE,
    Evidence.VERIFIED_QUOTATION: AUTHORSHIP_RULE_COMMITTEE,
}
