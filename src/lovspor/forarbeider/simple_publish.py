"""#1311: the simple publication path's gate and its bytes, without a ceremony object.

The owner decision of 2026-12-12 (#1311, ``docs/decisions.md`` §22) publishes
forarbeider into lovverk's ``forarbeider/`` folder, committed by the operator,
with no witness, pin, ledger, attestation or daily limit. The content checks
stay, and every one of them is computed here from the raw evidence, never
read off a staged verdict:

- **source completeness**: the version manifest is rebuilt from the raw
  pages; its source axis must be ``source_complete`` (no extraction gap, every
  attachment captured). The manifest's publication axis is not read: it is never
  ``publication_complete`` before an authorization exists
  (``version_completeness``), and this path has none;
- **D10**: the record is verified behind a seam (:data:`D10Verifier`), asked
  about the version the evidence reproduces; the command wires the A3 verifier
  (:mod:`lovspor.forarbeider.simple_d10`, #1257). Whatever the verifier, the
  FC7 v2 decision must name the digest of that signed record, and the
  record's scope must hold this exact document version;
- **privacy**: every entry's privacy detectors were silent; an entry with a
  hit or an unresolved privacy state is refused by name of the check. Only
  spans are rendered: gaps, annexes, figures, tables and footnotes never are;
- **rights**: the FC7 v2 decision, reproduced from the evidence and the
  policy, allows every entry and attachment and has no blocker;
- **attachments** (#1311 decision B, 2026-12-14): each attachment the decision
  allows as a reference only is listed after the main text and in the front
  matter (``attachments``) with its number, title and URL; no attachment
  content is ever rendered (:mod:`lovspor.forarbeider.attachment_references`);
- **historical marking** (optional): staged structured facts for the
  historical label, checked against their source, this version and the D10
  text the record binds (:mod:`lovspor.forarbeider.simple_historical`).

Nothing here writes, commits or reads a clock: the same inputs give the same
bytes.
"""

from collections.abc import Callable, Mapping
from typing import NamedTuple

from lovspor import __version__
from lovspor.forarbeider.attachment_references import AttachmentReference, attachment_references
from lovspor.forarbeider.document_extract import SourcePage, extract_document
from lovspor.forarbeider.document_models import DocumentExtraction, text_digest
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.identity import citation
from lovspor.forarbeider.policy_evaluation import (
    PolicyDecisionV2,
    decision_text,
    verify_decision_v2,
)
from lovspor.forarbeider.publication_policy import parse_policy_v2
from lovspor.forarbeider.publication_render import render_published
from lovspor.forarbeider.simple_historical import (
    Marking,
    MarkingSubject,
    checked_marking,
    historical_fields,
)
from lovspor.forarbeider.version_manifest import (
    Evidence,
    manifest_text,
    parse_version_manifest,
    verify_version_manifest,
)
from lovspor.forarbeider.version_models import (
    PageProvenance,
    Provenance,
    SourceState,
    SupportingProvenance,
    VersionManifest,
)
from lovspor.forarbeider.version_release_models import PolicyReference

PUBLICATION_PATH = "simple/1"
#: The one privacy reason an allowed entry carries: the detectors ran and were silent.
PRIVACY_SILENT = "privacy_residual_risk_unaccepted"


class D10Binding(NamedTuple):
    """What a verified D10 record binds: its digest, its text's digest, the versions in scope."""

    record_sha256: str
    assessment_text_sha256: str
    documents: tuple[tuple[str, str], ...]


class D10Request(NamedTuple):
    """What the D10 verifier is asked about: the record, and the version it must cover.

    The evidence, the policy and the decision are already reproduced from the
    raw pages when the verifier is asked, so it checks its own coverage rules
    (document version, FC5 digest, rights classes, attachments) against them.
    """

    record_sha256: str
    evidence: Evidence
    policy: bytes
    decision: PolicyDecisionV2


#: The seam to the D10 record verifier (:mod:`lovspor.forarbeider.simple_d10`): a request
#: in, the verified binding out, or a ``ForarbeiderRefusedError``.
D10Verifier = Callable[[D10Request], D10Binding]


def verified_binding(verifier: D10Verifier, request: D10Request) -> D10Binding:
    """The binding ``verifier`` gives for the request's record, which must be that record's.

    Raises:
        ForarbeiderRefusedError: ``d10_unverified`` from the verifier, or when it
            answers for another record.
    """
    binding = verifier(request)
    if binding.record_sha256 != request.record_sha256:
        raise ForarbeiderRefusedError(RefusalReason.D10_UNVERIFIED, "verifier answered another")
    return binding


class StagedDocument(NamedTuple):
    """One staged document: the canonical records, every raw source by its sha256, and
    the optional historical marking with its supporting source."""

    manifest: bytes
    policy: bytes
    decision: bytes
    sources: Mapping[str, bytes]
    historical: tuple[bytes, bytes] | None = None


class Publishable(NamedTuple):
    extraction: DocumentExtraction
    manifest: VersionManifest
    decision: PolicyDecisionV2
    binding: D10Binding
    historical: Marking | None = None
    references: tuple[AttachmentReference, ...] = ()


def check_publishable(
    staged: StagedDocument, record_sha256: str, verifier: D10Verifier
) -> Publishable:
    """``staged`` when every check of the simple path passes, with what rendering needs.

    The D10 record is verified last, against the version the evidence reproduces.

    Raises:
        ForarbeiderRefusedError: the first check that fails; see the module docstring.
    """
    manifest = parse_version_manifest(staged.manifest)
    evidence = _evidence(manifest.provenance, staged.sources)
    verify_version_manifest(staged.manifest, evidence)
    _require_source_complete(manifest)
    decision = verify_decision_v2(staged.decision, evidence, parse_policy_v2(staged.policy))
    _require_privacy(decision)
    _require_allowed(decision)
    request = D10Request(record_sha256, evidence, staged.policy, decision)
    binding = verified_binding(verifier, request)
    _require_bound(decision, binding)
    extraction = extract_document(evidence.pages)
    marking = _marking(staged, extraction, manifest.version_id, binding)
    references = attachment_references(evidence, extraction, decision)
    return Publishable(extraction, manifest, decision, binding, marking, references)


def render(publishable: Publishable) -> bytes:
    """The published Markdown, its front matter carrying what a later attestation re-checks."""
    decision, binding = publishable.decision, publishable.binding
    policy = PolicyReference(
        policy_id=decision.policy_id,
        policy_version=decision.policy_version,
        policy_sha256=decision.policy_sha256,
    )
    provenance: dict[str, object] = {
        "d10_assessment_text_sha256": binding.assessment_text_sha256,
        "d10_record_sha256": binding.record_sha256,
        "decision_sha256": text_digest(decision_text(decision)),
        "engine_version": __version__,
        "manifest_sha256": text_digest(manifest_text(publishable.manifest)),
        "publication_path": PUBLICATION_PATH,
        "source_sha256s": list(decision.source_sha256s),
    }
    provenance.update(_labels(publishable))
    version_id = publishable.manifest.version_id
    return render_published(publishable.extraction, version_id, policy, provenance)


def _labels(publishable: Publishable) -> dict[str, object]:
    """The optional front matter: the historical marking and the attachment references."""
    labels: dict[str, object] = {}
    if publishable.historical is not None:
        labels.update(historical_fields(publishable.historical))
    if publishable.references:
        labels["attachments"] = [item.model_dump() for item in publishable.references]
    return labels


def _evidence(provenance: Provenance, sources: Mapping[str, bytes]) -> Evidence:
    def page(item: PageProvenance | SupportingProvenance) -> SourcePage:
        if item.raw_sha256 not in sources:
            raise ForarbeiderRefusedError(RefusalReason.INPUT_UNREADABLE, item.raw_sha256)
        return SourcePage(sources[item.raw_sha256], item.url, item.retrieved_at)

    landing = [page(s) for s in provenance.supporting if s.role == "landing"]
    if len(landing) > 1:
        raise ForarbeiderRefusedError(RefusalReason.MANIFEST_INVALID, "landing records")
    captures = tuple(page(s) for s in provenance.supporting if s.role == "capture")
    pages = tuple(page(p) for p in provenance.pages)
    return Evidence(pages, landing[0] if landing else None, captures)


def _refused(check: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.NOT_PUBLISHABLE, check)


def _require_source_complete(manifest: VersionManifest) -> None:
    """The source axis alone: every listed chapter extracted whole, no gap, every attachment
    captured. FC3's rights candidates (the publication axis's release gaps) are not read:
    FC7 v2 decides rights from FC5's evidence, and refuses what it cannot clear."""
    state = manifest.source.state
    if state is not SourceState.SOURCE_COMPLETE:
        raise _refused(f"source_state:{state.value}")


def _marking(
    staged: StagedDocument, extraction: DocumentExtraction, version_id: str, binding: D10Binding
) -> Marking | None:
    if staged.historical is None:
        return None
    named = citation(extraction.document_type, extraction.session, extraction.proposition_number)
    subject = MarkingSubject(
        extraction.document_id, version_id, named, binding.assessment_text_sha256
    )
    return checked_marking(staged.historical, subject)


def _require_bound(decision: PolicyDecisionV2, binding: D10Binding) -> None:
    if decision.legal_assessment_sha256 != binding.record_sha256:
        raise ForarbeiderRefusedError(RefusalReason.D10_MISMATCH, "legal_assessment_sha256")
    if (decision.document_id, decision.version_id) not in binding.documents:
        raise ForarbeiderRefusedError(RefusalReason.D10_OUT_OF_SCOPE, decision.document_id)


def _require_privacy(decision: PolicyDecisionV2) -> None:
    if any(PRIVACY_SILENT not in entry.reasons for entry in decision.entries):
        raise _refused("privacy")


def _require_allowed(decision: PolicyDecisionV2) -> None:
    """No blocker: FC7 counts every entry and attachment not ``allow`` as one, and the source."""
    if decision.document.blockers:
        raise _refused("fc7:" + ",".join(decision.document.blockers))
