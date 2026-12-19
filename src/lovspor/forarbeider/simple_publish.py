"""#1311: the simple publication path's gate and its bytes, without a ceremony object.

The owner decision of 2026-12-12 (#1311, ``docs/decisions.md`` §22) publishes
forarbeider into lovverk's ``forarbeider/`` folder, committed by the operator,
with no witness, pin, ledger, attestation or daily limit. The content checks
stay, and every one of them is computed here from the raw evidence, never
read off a staged verdict:

- **source completeness**: the version manifest is rebuilt from the raw
  pages; its source axis may hold no reason but an extraction gap inside a
  fetched part (``fetch_reasons``): every listed page fetched as the one its
  chapter names, its region and coverage proved, every attachment read. An
  extraction gap is omitted with a marker instead (owner decision 2026-12-15,
  C12.2). The manifest's publication axis is not read: it is never
  ``publication_complete`` before an authorization exists
  (``version_completeness``), and this path has none. An Innst. L (#1373) is
  rebuilt from its one stored API body instead
  (:class:`~lovspor.forarbeider.version_manifest.StortingetEvidence`), the PDF
  link of its vedlegg read off the manifest, which the rebuild then proves;
- **D10**: the record is verified behind a seam (:data:`D10Verifier`), asked
  about the version the evidence reproduces; the command wires the A3 verifier
  (:mod:`lovspor.forarbeider.simple_d10`, #1257). Whatever the verifier, the
  FC7 v2 decision must name the digest of that signed record, and the
  record's scope must hold this exact document version;
- **privacy**: every span's privacy detectors were silent, and no detector hit
  any gap's text; anything else is refused by name of the check, never omitted.
  A gap's unscreened text is never published, so its unresolved state is no hit;
- **rights**: the FC7 v2 decision, reproduced from the evidence and the
  policy, allows every attachment and has no blocker but its entries and the
  source state checked above. A span it does not allow (``deny``,
  ``unresolved``) is omitted with a rights marker (C11), as is an annex part;
- **completeness** (C11.3, C11.5): every omission, by part, location, reason
  and size, and the omitted share of the main text, with a coverage warning
  above 30 %, in the front matter (:mod:`lovspor.forarbeider.publication_omissions`);
- **attachments** (#1311 decision B, 2026-12-14): each attachment the decision
  allows as a reference only is listed after the main text and in the front
  matter (``attachments``) with its number, title and URL; no attachment
  content is ever rendered (:mod:`lovspor.forarbeider.attachment_references`);
- **historical marking** (optional): staged structured facts for the
  historical label, checked against their source, this version and the D10
  text the record binds (:mod:`lovspor.forarbeider.simple_historical`). An
  Innst. L takes none yet: its own outcome is the C5 adoption state;
- **Innst. L** (#1373): FC7 reads it through the committee's FC5 and the
  Storting manifest, so every check above is the same. Beside its text it
  carries its link to the case, votes and Lovvedtak, from the optional staged
  linking bodies, and its vedlegg as references only
  (:mod:`lovspor.forarbeider.innst_publication`). No link is no refusal: the
  adoption is then ``ikke fastslått`` (C10).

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
from lovspor.forarbeider.innst_link_models import InnstillingLink
from lovspor.forarbeider.innst_publication import (
    LinkingInput,
    innstilling_link,
    link_fields,
    vedlegg_references,
)
from lovspor.forarbeider.policy_evaluation import (
    AnyEvidence,
    EntryDecision,
    PolicyDecisionV2,
    decision_text,
    verify_decision_v2,
)
from lovspor.forarbeider.publication_omissions import Completeness, document_completeness
from lovspor.forarbeider.publication_policy import parse_policy_v2
from lovspor.forarbeider.publication_render import render_published
from lovspor.forarbeider.simple_historical import (
    Marking,
    MarkingSubject,
    checked_marking,
    historical_fields,
)
from lovspor.forarbeider.stortinget_identity import publication_url
from lovspor.forarbeider.version_completeness import fetch_reasons
from lovspor.forarbeider.version_manifest import (
    Evidence,
    StortingetEvidence,
    innstilling_extraction,
    manifest_text,
    parse_version_manifest,
    verify_version_manifest,
)
from lovspor.forarbeider.version_models import (
    PageProvenance,
    Provenance,
    SupportingProvenance,
    VersionManifest,
)
from lovspor.forarbeider.version_release_models import PolicyReference

PUBLICATION_PATH = "simple/1"
#: The one privacy reason an allowed entry carries: the detectors ran and were silent.
PRIVACY_SILENT = "privacy_residual_risk_unaccepted"
#: The one privacy reason that is a detector's hit; on a gap it refuses as on a span.
PRIVACY_HIT = "privacy_review_required"
#: FC5's rights reason for a gap, ``extraction_gap:<code>``, which FC7 keeps.
_GAP_REASON = "extraction_gap:"
#: Blockers the gate has already read entry by entry or reason by reason.
_OMITTED_BLOCKERS = ("entries_deny:", "entries_unresolved:", "source_state:")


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
    evidence: AnyEvidence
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
    """One staged document: the canonical records, every raw source by its sha256, the
    optional historical marking with its supporting source, and for an Innst. L the
    optional stored linking bodies."""

    manifest: bytes
    policy: bytes
    decision: bytes
    sources: Mapping[str, bytes]
    historical: tuple[bytes, bytes] | None = None
    linking: LinkingInput | None = None


class Publishable(NamedTuple):
    extraction: DocumentExtraction
    manifest: VersionManifest
    decision: PolicyDecisionV2
    binding: D10Binding
    completeness: Completeness
    historical: Marking | None = None
    references: tuple[AttachmentReference, ...] = ()
    link: InnstillingLink | None = None


def check_publishable(
    staged: StagedDocument, record_sha256: str, verifier: D10Verifier
) -> Publishable:
    """``staged`` when every check of the simple path passes, with what rendering needs.

    The D10 record is verified last, against the version the evidence reproduces.

    Raises:
        ForarbeiderRefusedError: the first check that fails; see the module docstring.
    """
    manifest = parse_version_manifest(staged.manifest)
    evidence = _verified_evidence(staged, manifest)
    decision = verify_decision_v2(staged.decision, evidence, parse_policy_v2(staged.policy))
    _require_privacy(decision)
    _require_allowed(decision)
    request = D10Request(record_sha256, evidence, staged.policy, decision)
    binding = verified_binding(verifier, request)
    _require_bound(decision, binding)
    if isinstance(evidence, StortingetEvidence):
        return _innstilling(staged, evidence, (manifest, decision, binding))
    extraction = extract_document(evidence.pages)
    marking = _marking(staged, extraction, manifest.version_id, binding)
    references = attachment_references(evidence, extraction, decision)
    completeness = document_completeness(extraction, _allowed(decision))
    return Publishable(extraction, manifest, decision, binding, completeness, marking, references)


def _innstilling(
    staged: StagedDocument,
    evidence: StortingetEvidence,
    checked: tuple[VersionManifest, PolicyDecisionV2, D10Binding],
) -> Publishable:
    """An Innst. L's publishable: its link, its vedlegg as references, no historical marking.

    Raises:
        ForarbeiderRefusedError: ``historical:innst-l`` for a staged marking; the
            refusals of the linking readers.
    """
    manifest, decision, binding = checked
    if staged.historical is not None:
        raise _refused("historical:innst-l")
    extraction = innstilling_extraction(evidence)
    link = innstilling_link(evidence.publication_id, staged.linking)
    completeness = document_completeness(extraction, _allowed(decision))
    references = vedlegg_references(decision)
    return Publishable(
        extraction, manifest, decision, binding, completeness, None, references, link
    )


def _verified_evidence(staged: StagedDocument, manifest: VersionManifest) -> AnyEvidence:
    """The evidence the manifest is rebuilt from, every listed page fetched (C12.1).

    Raises:
        ForarbeiderRefusedError: the manifest is not rebuilt, or a page is missing.
    """
    if manifest.content.document.document_type == "innst-l":
        storting = _storting_evidence(manifest, staged.sources)
        verify_version_manifest(staged.manifest, storting)
        _require_fetched(manifest)
        return storting
    evidence = _evidence(manifest.provenance, staged.sources)
    verify_version_manifest(staged.manifest, evidence)
    _require_fetched(manifest)
    return evidence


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
        "completeness": publishable.completeness.model_dump(mode="json"),
    }
    provenance.update(_labels(publishable))
    version_id = publishable.manifest.version_id
    return render_published(publishable.extraction, version_id, policy, provenance)


def _labels(publishable: Publishable) -> dict[str, object]:
    """The optional front matter: the historical marking, the attachment references and,
    for an Innst. L, its link."""
    labels: dict[str, object] = {}
    if publishable.historical is not None:
        labels.update(historical_fields(publishable.historical))
    if publishable.references:
        labels["attachments"] = [item.model_dump() for item in publishable.references]
    if publishable.link is not None:
        labels.update(link_fields(publishable.link, publishable.extraction))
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


def _storting_evidence(
    manifest: VersionManifest, sources: Mapping[str, bytes]
) -> StortingetEvidence:
    """An Innst. L's one API body, its id and the PDF link its vedlegg reference names.

    Read off the manifest; a wrong reading is caught when the manifest is rebuilt.
    """
    digests = {page.raw_sha256 for page in manifest.provenance.pages}
    if len(digests) != 1 or manifest.provenance.supporting:
        raise ForarbeiderRefusedError(RefusalReason.MANIFEST_INVALID, "innst-l provenance")
    publication_id = manifest.content.document.document_id.removeprefix("stortinget-")
    api = publication_url(publication_id)
    (raw,) = digests
    if raw not in sources:
        raise ForarbeiderRefusedError(RefusalReason.INPUT_UNREADABLE, raw)
    body = SourcePage(sources[raw], api, manifest.provenance.pages[0].retrieved_at)
    urls = [item.url for item in manifest.content.attachments.attachments if item.url != api]
    return StortingetEvidence(body, publication_id, urls[0] if urls else None)


def _refused(check: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.NOT_PUBLISHABLE, check)


def _require_fetched(manifest: VersionManifest) -> None:
    """The source axis, but for extraction gaps inside a part, which are omitted (C12.2):
    every listed page fetched, its region and coverage proved, every attachment read.
    FC3's rights candidates (the publication axis's release gaps) are not read: FC7 v2
    decides rights from FC5's evidence, and what it does not allow is omitted."""
    if fetch_reasons(manifest.source):
        raise _refused(f"source_state:{manifest.source.state.value}")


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
    """No detector hit anywhere, and every span screened silent; a gap is never screened as
    text, and its unscreened text is never published, so only a hit on it refuses."""
    for entry in decision.entries:
        silent = PRIVACY_SILENT in entry.reasons or _is_gap(entry)
        if PRIVACY_HIT in entry.reasons or not silent:
            raise _refused("privacy")


def _is_gap(entry: EntryDecision) -> bool:
    return any(reason.startswith(_GAP_REASON) for reason in entry.reasons)


def _require_allowed(decision: PolicyDecisionV2) -> None:
    """No blocker but the entries, omitted one by one, and the source state, read above:
    every attachment allowed, discovery verified, the policy applicable, some entry."""
    left = [b for b in decision.document.blockers if not b.startswith(_OMITTED_BLOCKERS)]
    if left:
        raise _refused("fc7:" + ",".join(left))


def _allowed(decision: PolicyDecisionV2) -> frozenset[str]:
    return frozenset(entry.entry_id for entry in decision.entries if entry.decision == "allow")
