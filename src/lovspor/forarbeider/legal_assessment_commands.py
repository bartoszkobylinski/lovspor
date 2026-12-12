"""The bodies of ``lovspor ops forarbeider-release policy legal-assessment-*`` (#1257 A3, M11).

**Prepare** builds the canonical ``forarbeider_legal_assessment`` record from
the owner's private request and the exact assessment text. The record binds
the text's SHA-256, never its words. It is stored in the release workspace
under its digest, unsigned. The engine never signs it and never holds a key.
The owner signs it offline with the owner key, in the policy namespace:

    ssh-keygen -Y sign -f <owner key> -n lovspor-forarbeider-policy <record>.json

``ssh-keygen`` writes ``<record>.json.sig`` beside it.

**Verify** checks that pair against the engine's pinned trust root, at a
stated time: canonical bytes, a listed owner key in the policy namespace,
window, and every question answered or named as open. It prints the verdict,
the open questions and that revocations are not checked here (the full schema 2
verifier checks them), and never an authorization. Until the owner's key is registered (roadmap M7,
M7b), every signature is refused.

Printed: digests, codes, principals and fingerprints. Never the assessment
text or a path outside the workspace.
"""

from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, ValidationError

from lovspor.forarbeider.commands import aware_moment
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.legal_assessment import check_legal_assessment
from lovspor.forarbeider.legal_assessment_models import (
    AssessmentScope,
    LegalAnswer,
    LegalAssessment,
)
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_authorization_models import RecordCheck
from lovspor.forarbeider.policy_trust import POLICY_NAMESPACE, load_trust_root
from lovspor.forarbeider.release_commands import (
    ReleaseScope,
    digest_option,
    forbidden_trees,
    open_release_workspace,
    validated,
)
from lovspor.forarbeider.release_store import (
    MAX_EVIDENCE_BYTES,
    read_file,
    read_model,
    write_record,
)

FOLDER: Final = "legal_assessments"
_SIGNATURE_LIMIT = 64 * 1024


class AssessmentRequest(BaseModel):
    """The owner's private request: every record field except the text digest."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    assessment_id: str
    decided_on: date
    signed_at: datetime
    valid_from: datetime
    valid_until: datetime
    scope: AssessmentScope
    answers: tuple[LegalAnswer, ...]


def legal_assessment_prepare_impl(scope: ReleaseScope, request: Path, text: Path) -> str:
    """Store the unsigned record and say how the owner signs it; nothing is signed here.

    Raises:
        ForarbeiderRefusedError: an unreadable or malformed request or text, or a
            record the schema refuses; nothing was written.
    """
    fields = read_model(request, forbidden_trees(), AssessmentRequest)
    payload = read_file(text, forbidden_trees(), MAX_EVIDENCE_BYTES)
    if not payload:
        raise ForarbeiderRefusedError(RefusalReason.INPUT_UNREADABLE, "assessment text")
    text_sha = sha256(payload).hexdigest()
    record = validated(LegalAssessment, {**fields.model_dump(), "assessment_text_sha256": text_sha})
    stored = write_record(open_release_workspace(scope), FOLDER, record)
    return (
        f"legal_assessment {stored}: unsigned; text {text_sha}; "
        f"sign offline: ssh-keygen -Y sign -f <owner key> -n {POLICY_NAMESPACE} "
        f"{FOLDER}/{stored}.json"
    )


def legal_assessment_verify_impl(scope: ReleaseScope, record: str, at: str) -> str:
    """The signed assessment's verdict against the engine's trust root; never an authorization.

    Raises:
        ForarbeiderRefusedError: an unreadable record, or a time that is not UTC.
    """
    digest_option(record, "record")
    directory = open_release_workspace(scope) / FOLDER
    raw = read_file(directory / f"{record}.json", forbidden_trees(), MAX_EVIDENCE_BYTES)
    if raw is None:
        raise ForarbeiderRefusedError(RefusalReason.INPUT_UNREADABLE, record)
    signature = read_file(directory / f"{record}.json.sig", forbidden_trees(), _SIGNATURE_LIMIT)
    check = check_legal_assessment(
        SignedRecord(raw, signature), load_trust_root(), aware_moment(at)
    )
    return f"legal_assessment {record}: {_summary(raw, check)}"


def _summary(raw: bytes, check: RecordCheck) -> str:
    """Status, reasons, signer and open questions; revocations are the full verifier's."""
    signer = check.signature
    who = f"{signer.principal} {signer.key_fingerprint}" if signer and signer.principal else "none"
    try:
        open_questions = ",".join(LegalAssessment.model_validate_json(raw).unresolved) or "none"
    except ValidationError:
        open_questions = "unreadable"
    return (
        f"{check.status} ({','.join(check.reasons)}); signer {who}; "
        f"unresolved {open_questions}; revocations not checked here; not an authorization"
    )
