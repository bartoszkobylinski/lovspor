"""#1311: the simple path's D10 verifier, on the A3 legal-assessment record (#1257).

The owner-signed ``LegalAssessment`` is checked in two steps, both A3's own:

1. :func:`~lovspor.forarbeider.legal_assessment.check_legal_assessment`, the
   signed record alone against the trust root: canonical bytes, the owner
   policy namespace, a key the root lists for that role, inside its window,
   and no revoked key (the root's ``revoked-keys``);
2. :func:`~lovspor.forarbeider.legal_assessment.authorization_gate_v2`, read
   only for what concerns D10: the assessment record checked with the offered
   revocation records (a revoked ``assessment_id`` is refused), its binding
   to the policy, unresolved questions, and its coverage of the reproduced
   FC7 v2 decision (source, family, ``(document_id, version_id)``, FC5 digest,
   rights classes, attachments). Its ``authorized`` flag is never read: D6 and
   D11 stay paused and keep it ``False`` by type.

The trust root must be the engine-pinned one; the owner's key was added to
the shipped root in an owner-merged change (#1318).
"""

from datetime import datetime
from hashlib import sha256
from typing import NamedTuple

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.legal_assessment import (
    AuthorizationRequestV2,
    authorization_gate_v2,
    check_legal_assessment,
)
from lovspor.forarbeider.legal_assessment_models import AuthorizationGateV2, LegalAssessment
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_trust import TrustRoot
from lovspor.forarbeider.simple_publish import D10Binding, D10Request, D10Verifier

#: Authorization blockers that concern the D10 record; every other one is D6/D11's.
D10_BLOCKERS = frozenset({"trust_root_not_engine_pinned", "revocation_not_verified"})


class D10Offer(NamedTuple):
    """The signed record, the revocation records offered with it, the root and the time."""

    record: SignedRecord
    revocations: tuple[SignedRecord, ...]
    root: TrustRoot
    at: datetime


def record_digest(offer: D10Offer) -> str:
    """The digest a policy binds and the front matter carries: of the exact signed bytes."""
    return sha256(offer.record.record).hexdigest()


def a3_verifier(offer: D10Offer) -> D10Verifier:
    """The :data:`~lovspor.forarbeider.simple_publish.D10Verifier` for ``offer``."""

    def verify(request: D10Request) -> D10Binding:
        _require_signed(offer)
        gate = authorization_gate_v2(request.evidence, _authorization(offer, request), offer.root)
        _require_d10(gate)
        documents = ((gate.document_id, gate.version_id),)
        return D10Binding(record_digest(offer), _text_digest(offer), documents)

    return verify


def _authorization(offer: D10Offer, request: D10Request) -> AuthorizationRequestV2:
    return AuthorizationRequestV2(
        policy=request.policy,
        checked_at=offer.at,
        legal_assessment=offer.record,
        revocations=offer.revocations,
    )


def _text_digest(offer: D10Offer) -> str:
    """The digest of the D10 text the verified record binds (``assessment_text_sha256``)."""
    return LegalAssessment.model_validate_json(offer.record.record).assessment_text_sha256


def _require_signed(offer: D10Offer) -> None:
    check = check_legal_assessment(offer.record, offer.root, offer.at)
    if check.status != "verified":
        detail = f"{check.status}: {','.join(check.reasons)}"
        raise ForarbeiderRefusedError(RefusalReason.D10_UNVERIFIED, detail)


def _require_d10(gate: AuthorizationGateV2) -> None:
    found = [
        item
        for item in gate.authorization_blockers
        if item in D10_BLOCKERS or item.startswith("legal_assessment")
    ]
    if found:
        raise ForarbeiderRefusedError(RefusalReason.D10_UNVERIFIED, ",".join(found))
    if gate.coverage_blockers:
        detail = ",".join(gate.coverage_blockers)
        raise ForarbeiderRefusedError(RefusalReason.D10_OUT_OF_SCOPE, detail)
