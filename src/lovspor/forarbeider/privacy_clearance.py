"""#1373: the owner's signed privacy clearance of specific hits of one version.

Owner decision 2026-12-19 (``docs/decisions.md`` §22). The privacy detectors
(:mod:`lovspor.forarbeider.span_privacy`) stay as they are and still refuse
any hit; this record is the one way past a hit the owner judged a false alarm,
and it is auditable:

- it names one document version (``document_id``, ``version_id``, FC6), never
  a family or a word;
- it lists every hit it clears, each by its entry, its detector, the exact
  substrings the detector matched (:func:`~lovspor.forarbeider.span_privacy.matched_terms`)
  and the SHA-256 of the entry's text, so a changed text, a new term or a new
  hit is not covered;
- the owner signs its canonical bytes offline with the policy key, in the
  policy namespace, as the D10 record (``docs/forarbeider-owner-signing-key.md``);
  its own ``domain`` keeps those bytes from verifying as another kind.

The simple path takes a clearance only when it covers the version's hits
exactly: a hit it does not list, or one it lists that is not there, refuses.
A clearance never removes or changes text; the published front matter names
its digest (``privacy_clearance_sha256``).
"""

from collections.abc import Iterable
from datetime import date, datetime
from hashlib import sha256
from typing import Annotated, Literal, NamedTuple, Self

from pydantic import Field, ValidationError, model_validator

from lovspor.forarbeider.document_models import DocumentExtraction, text_digest
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_authorization_models import Instant, _Digest, _Frozen
from lovspor.forarbeider.policy_trust import (
    POLICY_NAMESPACE,
    SignedBytes,
    SignerEntry,
    TrustRoot,
    check_signature,
)
from lovspor.forarbeider.span_privacy import matched_terms
from lovspor.forarbeider.version_models import canonical_text

Detector = Literal[
    "email_address",
    "phone_number",
    "bank_account_number",
    "street_address",
    "national_id_number",
    "national_id_like_number",
    "special_category_term",
]
_Term = Annotated[str, Field(min_length=1, max_length=200)]
_EntryId = Annotated[str, Field(pattern=r"\S", max_length=300)]


class ClearedHit(_Frozen):
    """One detector's hit on one entry's exact text."""

    entry_id: _EntryId
    detector: Detector
    terms: tuple[_Term, ...] = Field(min_length=1)
    text_sha256: _Digest

    @model_validator(mode="after")
    def _sorted_terms(self) -> Self:
        if list(self.terms) != sorted(set(self.terms)):
            raise ValueError("terms are listed sorted, once each")
        return self


class PrivacyClearance(_Frozen):
    """The owner's signed clearance of every privacy hit of one document version."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_privacy_clearance"] = "forarbeider_privacy_clearance"
    domain: Literal["lovspor.forarbeider.privacy-clearance.v1"] = (
        "lovspor.forarbeider.privacy-clearance.v1"
    )
    document_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,80}$")
    version_id: _Digest
    hits: tuple[ClearedHit, ...] = Field(min_length=1)
    reason: str = Field(pattern=r"\S", max_length=4000)
    decided_on: date
    signed_at: Instant

    @model_validator(mode="after")
    def _hits_once(self) -> Self:
        keys = [(hit.entry_id, hit.detector) for hit in self.hits]
        if keys != sorted(set(keys)):
            raise ValueError("hits are listed by entry and detector, sorted, once each")
        return self


class ClearanceSubject(NamedTuple):
    """What a clearance must name: the version and every hit it holds now."""

    document_id: str
    version_id: str
    hits: tuple[ClearedHit, ...]


class ClearanceOffer(NamedTuple):
    """The signed record, the trust root and the time it is checked at."""

    record: SignedRecord
    root: TrustRoot
    at: datetime


class VerifiedClearance(NamedTuple):
    """A clearance whose signature verified, with its digest and its signer."""

    record_sha256: str
    clearance: PrivacyClearance
    signer: SignerEntry


def clearance_text(record: PrivacyClearance) -> str:
    return canonical_text(record)


def privacy_hits(
    entry_ids: Iterable[str], extraction: DocumentExtraction
) -> tuple[ClearedHit, ...]:
    """Every detector's hit on the named entries, sorted as a clearance lists them.

    Raises:
        ForarbeiderRefusedError: ``not_publishable: privacy`` for an entry with no
            text or no hit to name: nothing a clearance could cover.
    """
    texts = _entry_texts(extraction)
    hits = [hit for entry_id in entry_ids for hit in _entry_hits(entry_id, texts.get(entry_id))]
    return tuple(sorted(hits, key=lambda hit: (hit.entry_id, hit.detector)))


def _entry_hits(entry_id: str, text: str | None) -> list[ClearedHit]:
    found = matched_terms(text or "")
    if text is None or not found:
        raise ForarbeiderRefusedError(RefusalReason.NOT_PUBLISHABLE, "privacy")
    digest = text_digest(text)
    return [
        ClearedHit.model_validate(
            {"entry_id": entry_id, "detector": name, "terms": terms, "text_sha256": digest}
        )
        for name, terms in found
    ]


def _entry_texts(extraction: DocumentExtraction) -> dict[str, str | None]:
    entries = [entry for part in extraction.parts for entry in part.entries]
    return {entry.id: entry.text for entry in (*entries, *extraction.gaps)}


def verify_clearance(offer: ClearanceOffer) -> VerifiedClearance:
    """The clearance in ``offer`` when a key the pinned root lists signed its exact bytes.

    The key must be listed, unrevoked and inside its window both when the record
    says it was signed and at the check time.

    Raises:
        ForarbeiderRefusedError: ``not_publishable: privacy_clearance:<reason>``.
    """
    record = _parsed(offer.record.record)
    if offer.root.origin != "engine_pinned":
        raise _refused("trust_root_not_engine_pinned")
    if record.signed_at > offer.at:
        raise _refused("signed_after_check_time")
    entry = _signer(offer)
    if not entry.valid_after <= record.signed_at:
        raise _refused("signer_key_outside_validity")
    return VerifiedClearance(sha256(offer.record.record).hexdigest(), record, entry)


def _signer(offer: ClearanceOffer) -> SignerEntry:
    """The listed owner key that signed, valid and unrevoked at the check time."""
    if offer.record.signature is None:
        raise _refused("signature_missing")
    signed = SignedBytes(offer.record.record, offer.record.signature)
    found = check_signature(offer.root, signed, POLICY_NAMESPACE, offer.at)
    if not found.verified or found.entry is None:
        raise _refused(found.reason)
    return found.entry


def _parsed(raw: bytes) -> PrivacyClearance:
    try:
        record = PrivacyClearance.model_validate_json(raw)
    except ValidationError as error:
        raise _refused("record_malformed") from error
    if clearance_text(record).encode() != raw:
        raise _refused("record_noncanonical")
    return record


def cleared_digest(offered: VerifiedClearance | None, subject: ClearanceSubject) -> str | None:
    """The clearance's digest when it covers exactly the subject's hits; ``None`` without one.

    Raises:
        ForarbeiderRefusedError: ``not_publishable: privacy`` for a hit and no
            clearance; ``privacy_clearance:document``, ``:version`` or ``:hits``
            for a clearance of another document, version or set of hits.
    """
    if offered is None:
        if subject.hits:
            raise ForarbeiderRefusedError(RefusalReason.NOT_PUBLISHABLE, "privacy")
        return None
    record = offered.clearance
    if record.document_id != subject.document_id:
        raise _refused("document")
    if record.version_id != subject.version_id:
        raise _refused("version")
    if record.hits != subject.hits:
        raise _refused("hits")
    return offered.record_sha256


def _refused(check: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.NOT_PUBLISHABLE, f"privacy_clearance:{check}")
