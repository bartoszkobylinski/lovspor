"""The bodies of ``lovspor ops forarbeider-release policy privacy-clearance-*`` (#1373).

Owner decision 2026-12-19: a privacy detector's false alarm is cleared by the
owner's signed record for that hit of that version, never by changing the
detector (:mod:`lovspor.forarbeider.privacy_clearance`).

**Prepare** reads one staged document directory, reproduces its records from
the raw evidence and lists every current privacy hit of that version in an
unsigned ``forarbeider_privacy_clearance`` record with the owner's reason. It
is stored in the release workspace under its digest. The engine never signs it
and never holds a key. The owner reads it, then signs it offline with the owner
key, in the policy namespace:

    ssh-keygen -Y sign -f <owner key> -n lovspor-forarbeider-policy <record>.json

and copies the record and its ``.sig`` into the staged directory as
``privacy-clearance.json`` and ``privacy-clearance.json.sig``, where
``lovspor ops forarbeider-publish`` reads them.

**Verify** checks the signed pair against the engine's pinned trust root at a
stated time and prints the verdict. It is never a publication: only the
publish command checks the hits against the version.

Printed: digests, codes, counts, principals and fingerprints; never a term,
the reason or a path outside the workspace.
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Final, NamedTuple

from lovspor.forarbeider.commands import aware_moment
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_trust import (
    MAX_SIGNATURE_BYTES,
    POLICY_NAMESPACE,
    load_trust_root,
)
from lovspor.forarbeider.privacy_clearance import (
    ClearanceOffer,
    PrivacyClearance,
    VerifiedClearance,
    verify_clearance,
)
from lovspor.forarbeider.release_commands import (
    ReleaseScope,
    digest_option,
    forbidden_trees,
    open_release_workspace,
    validated,
)
from lovspor.forarbeider.release_store import MAX_EVIDENCE_BYTES, read_file, write_record
from lovspor.forarbeider.simple_publish import privacy_subject
from lovspor.forarbeider.simple_publish_commands import PRIVACY_CLEARANCE as STAGED_NAME
from lovspor.forarbeider.simple_publish_commands import read_staged

FOLDER: Final = "privacy_clearances"


class ClearanceRequest(NamedTuple):
    """The staged document, the owner's reason and the time the record states it is signed."""

    document: Path
    reason: str
    signed_at: str | None = None


def privacy_clearance_prepare_impl(scope: ReleaseScope, request: ClearanceRequest) -> str:
    """Store the unsigned clearance of every current hit; nothing is signed here.

    Raises:
        ForarbeiderRefusedError: records not reproduced from the evidence, no hit
            to clear, or a record the schema refuses; nothing was written.
    """
    subject = privacy_subject(read_staged(request.document))
    if not subject.hits:
        raise ForarbeiderRefusedError(RefusalReason.RELEASE_INVALID, "no_privacy_hit")
    signed_at = _signed_at(request.signed_at)
    fields: dict[str, object] = {
        **subject._asdict(),
        "reason": request.reason,
        "decided_on": signed_at.date(),
        "signed_at": signed_at,
    }
    record = validated(PrivacyClearance, fields)
    stored = write_record(open_release_workspace(scope), FOLDER, record)
    return (
        f"privacy_clearance {stored}: unsigned; {record.document_id} {record.version_id}; "
        f"hits {len(record.hits)}; read it, then sign offline: ssh-keygen -Y sign -f "
        f"<owner key> -n {POLICY_NAMESPACE} {FOLDER}/{stored}.json; copy it and its .sig "
        f"into the staged directory as {STAGED_NAME} and {STAGED_NAME}.sig"
    )


def _signed_at(text: str | None) -> datetime:
    if text is None:
        return datetime.now(UTC).replace(microsecond=0)
    return aware_moment(text)


def privacy_clearance_verify_impl(scope: ReleaseScope, record: str, at: str) -> str:
    """The signed clearance's verdict against the engine's trust root; never a publication.

    Raises:
        ForarbeiderRefusedError: an unreadable record, or a time without an offset.
    """
    digest_option(record, "record")
    moment = aware_moment(at)
    directory = open_release_workspace(scope) / FOLDER
    raw = read_file(directory / f"{record}.json", forbidden_trees(), MAX_EVIDENCE_BYTES)
    if raw is None:
        raise ForarbeiderRefusedError(RefusalReason.INPUT_UNREADABLE, record)
    signature = read_file(directory / f"{record}.json.sig", forbidden_trees(), MAX_SIGNATURE_BYTES)
    offer = ClearanceOffer(SignedRecord(raw, signature), load_trust_root(), moment)
    try:
        verified = verify_clearance(offer)
    except ForarbeiderRefusedError as error:
        return f"privacy_clearance {record}: invalid ({error.detail}); not a publication"
    return f"privacy_clearance {record}: {_summary(verified)}"


def _summary(verified: VerifiedClearance) -> str:
    record, signer = verified.clearance, verified.signer
    return (
        f"verified; signer {signer.principal} {signer.fingerprint}; "
        f"{record.document_id} {record.version_id}; hits {len(record.hits)}; "
        "covers that version's listed hits only; not a publication"
    )
