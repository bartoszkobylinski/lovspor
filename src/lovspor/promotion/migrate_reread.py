"""Re-reading a promoted document the running extractor reads as another text (#1349).

An extractor bump can read the same archived bytes as a different text: pypdf
7 joins words pypdf 6 split (``sannsyn ligheten``). That is not a new version
of the regulation — nothing was amended, and the observatory saw the bytes
once, so a "version 2" would have to follow version 1 at the instant version
1 was first observed — and it is not a migration of the same text either.
``promote migrate`` refused it and pointed to ``backfill``, which refuses any
version not extracted at the running extractor, and to ``local``, which
orders a version only after the current one: no supported command reached
the state (#1349).

Owner decision 2026-12-15 (docs/decisions.md §19): such a document is
re-read in place. The version keeps its number, its provenance and its
observations; its text, ``content_hash``, Markdown, evidence sidecar and
manifest record move to what the running extractor reads, and its audit
carries the owner's fresh approval of that text. It is allowed only

* for one named document (``--authority`` and ``--slug``), never inside a
  run over every document, so a text change is never one line of a batch;
* when the owner approved exactly the new text at the running extractor
  (``promote preview``, then ``promote approve``); a carried approval names
  the old text and cannot stand for it;
* for a document with one promoted version, at one primary URL, which the
  log reproduces at the running extractor with the new text, first observed
  at the same instant.

The commit is ``migration(lokal-forskrift): re-read …``, which the history
derivation reads as no event: the regulation did not change.
"""

from __future__ import annotations

from lovspor.errors import PromotionRefusedError
from lovspor.promotion.archive import read_artifact
from lovspor.promotion.carry import VersionApproval, audit_at_running_extractor
from lovspor.promotion.decisions import ArtifactKey
from lovspor.promotion.evidence import evidence_path
from lovspor.promotion.extract import EXTRACTOR_VERSION, extract_regulation
from lovspor.promotion.intervals import reproduction
from lovspor.promotion.migrate import (
    Migration,
    MigrationInputs,
    Published,
    _primary_url,
    _published_source,
    _source_key,
    extracted_document,
    render_published,
    same_identity,
)
from lovspor.promotion.models import Authority
from lovspor.promotion.plan import Prepared, require_approval
from lovspor.promotion.versions import read_primary
from lovspor.promotion.withdraw import refuse_withdrawn
from lovspor.promotion.writer import VersionObservations, evidence_text, observations_text


def plan_reread(inputs: MigrationInputs, document: Published, authority: Authority) -> Migration:
    """``document`` re-read in place by the running extractor, or a refusal saying why not."""
    entry = _only_version(document)
    key = _source_key(document)
    refuse_withdrawn(inputs.decisions, key, document.doc_id)
    prepared = _reread(inputs, document, key, authority)
    approval = _fresh_approval(inputs, key, prepared, document)
    renewed = entry.model_copy(update={"content_hash": prepared.identity.content_hash})
    _require_log_reads(inputs, document, renewed)
    observed = renewed.model_copy(
        update={"promotion": audit_at_running_extractor(entry.promotion, approval, inputs.now)}
    )
    return _migration(inputs, document, prepared, (approval, observed))


def _only_version(document: Published) -> VersionObservations:
    """The document's one promoted version, observed at one primary URL."""
    _primary_url(document)
    if document.record.version != 1:
        msg = (
            f"{document.doc_id}: only a document with one promoted version is re-read in "
            f"place; this one has {document.record.version}"
        )
        raise PromotionRefusedError(msg)
    [entry] = document.observations.versions
    if not isinstance(entry, VersionObservations):
        msg = f"{document.observations_path} holds a received version, which is not re-read"
        raise PromotionRefusedError(msg)
    return entry


def _reread(
    inputs: MigrationInputs, document: Published, key: ArtifactKey, authority: Authority
) -> Prepared:
    """The source as the running extractor reads it, rendered with the published provenance."""
    artifact = read_artifact(inputs.log, inputs.fetches(key.authority_id), key, None)
    regulation = extracted_document(
        document, extract_regulation(artifact.payload, artifact.content_type)
    )
    prepared = Prepared(
        identity=same_identity(inputs.corpus, document, regulation, authority),
        extracted=regulation,
        slug=document.record.slug,
        version=document.record.version,
        unchanged=False,
    )
    markdown = render_published(prepared, _published_source(document))
    return prepared.model_copy(update={"markdown": markdown})


def _fresh_approval(
    inputs: MigrationInputs, key: ArtifactKey, prepared: Prepared, document: Published
) -> VersionApproval:
    """The owner's approval of exactly the new text, given at the running extractor."""
    try:
        decision = require_approval(inputs.decisions.latest_decision(key), prepared, {})
    except PromotionRefusedError as exc:
        msg = (
            f"{document.doc_id}: extractor v{EXTRACTOR_VERSION} reads another text, and the "
            f"owner has not approved it ({exc}); read it with `lovspor promote preview`, "
            "then `lovspor promote approve`"
        )
        raise PromotionRefusedError(msg) from exc
    return VersionApproval(
        version=prepared.version,
        content_hash=prepared.identity.content_hash,
        decision=decision,
        carried=False,
    )


def _require_log_reads(
    inputs: MigrationInputs, document: Published, renewed: VersionObservations
) -> None:
    """Refuse unless the log, read at the running extractor, has ``renewed`` as its version."""
    fetches = inputs.fetches(document.record.authority_id)
    history = read_primary(inputs.log, fetches, renewed.primary_url, None)
    derived = {version.version: version for version in history.versions}
    problem = reproduction(renewed, derived.get(renewed.version))
    if problem is not None:
        msg = f"{document.doc_id} v{renewed.version} at extractor v{EXTRACTOR_VERSION}: {problem}"
        raise PromotionRefusedError(msg + "; it is not re-read")


def _migration(
    inputs: MigrationInputs,
    document: Published,
    prepared: Prepared,
    approved: tuple[VersionApproval, VersionObservations],
) -> Migration:
    approval, observed = approved
    record = document.record
    return Migration(
        doc_id=document.doc_id,
        key=approval.key,
        record=record.model_copy(
            update={
                "extractor_version": EXTRACTOR_VERSION,
                "content_hash": prepared.identity.content_hash,
            }
        ),
        from_version=record.extractor_version,
        approval=approval.decision,
        approvals=(approval,),
        files=_files(inputs, document, prepared, observed),
        reread=True,
    )


def _files(
    inputs: MigrationInputs, document: Published, prepared: Prepared, observed: VersionObservations
) -> dict[str, str]:
    """The re-read Markdown, observations and evidence sidecar, by corpus-relative path."""
    record = document.record
    observations = document.observations.model_copy(update={"versions": (observed,)})
    return {
        record.markdown_path: prepared.markdown,
        document.observations_path: observations_text(observations),
        evidence_path(record.authority_id, record.slug): evidence_text(inputs.corpus, prepared),
    }
