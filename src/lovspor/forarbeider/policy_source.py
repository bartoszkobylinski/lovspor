"""The current source proof a standing policy is compared against (#738, Amendment 1 point 8).

A policy binds the robots.txt and terms bytes the owner read. Whether those
are still what regjeringen.no publishes is a separate question, answered only
by a ``forarbeider-fetch`` run: its record names the pages it read, and the
bytes it stored must re-hash to that record. This module reads such a run and
says, page by page, why it does not match a policy. It makes no request.

Evidence that is intact on disk is not current: a policy whose local files all
hash to their signed digests still clears nothing without a matching proof.

**FC1b (D4; architecture §3.3).** The terms page is compared by its
nonce-normalized digest when both sides have one under the current rule: the
normalized digest of the signed copy, taken only from bytes that still hash to
the policy's raw digest, against the run's ``normalized_sha256``. A raw match
still matches. A run record from before schema 3 has no normalized digest and
is compared raw, as before. robots.txt is always compared raw. The same rule
lets a staged chapter's page match the page a proof run fetched
(:attr:`SourceRun.fetched_normalized`).

Integrity, not authentication. A proof that passes here is a record a fetch
run could have written, whose stored pages are still its bytes. Nothing in it
is signed by regjeringen.no, so it cannot prove the server sent those bytes;
anyone able to write the owner-only staging directory can write one. That
directory, and the owner running the fetch, are the trust boundary.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import NamedTuple

from pydantic import AwareDatetime, BaseModel, ConfigDict, ValidationError

from lovspor.errors import RegjeringenFetchError
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.policy_models import PolicyEvidenceKind, StandingPolicy
from lovspor.forarbeider.release_commands import forbidden_trees
from lovspor.forarbeider.release_models import digest
from lovspor.forarbeider.release_store import MAX_EVIDENCE_BYTES, read_file, refused_as
from lovspor.regjeringen_fetch.fetch import (
    check_source_proof,
    verified_page_bytes,
    verified_source_bytes,
)
from lovspor.regjeringen_fetch.models import (
    FetchOutcome,
    FetchRecord,
    FetchRun,
    SourceEvidence,
    SourceState,
)
from lovspor.regjeringen_fetch.normalize import NORMALIZATION_RULE, normalized_sha256

SOURCE_PROOF_MAX_AGE = timedelta(hours=24)


class SourceFault(StrEnum):
    """Why the current source proof does not let a policy clear. Any one denies."""

    ROBOTS_CHANGED = "robots_changed"
    ROBOTS_NOT_PUBLISHED = "robots_not_published"
    SOURCE_PROOF_MISSING = "source_proof_missing"
    SOURCE_PROOF_STALE = "source_proof_stale"
    TERMS_CHANGED = "terms_changed"
    TERMS_LOCUS_CHANGED = "terms_locus_changed"
    TERMS_NOT_PUBLISHED = "terms_not_published"
    TERMS_URL_CHANGED = "terms_url_changed"


class CurrentSource(BaseModel):
    """robots.txt and terms as one fetch run read them, their stored bytes verified."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_started_at: AwareDatetime
    robots: SourceEvidence
    terms: SourceEvidence | None


class SourceRun(NamedTuple):
    """One fetch run as a batch reads it: the proof, the pages it stored, its record's digest.

    ``fetched`` holds ``(url, sha256)`` of every listed URL the run stored;
    any other outcome stored nothing and proves no page. ``fetched_normalized``
    holds ``(url, normalized_sha256)`` of those that carry a normalized digest
    under the current rule (FC1b); a schema 2 run lists none.
    """

    source: CurrentSource
    fetched: frozenset[tuple[str, str]]
    sha256: str
    fetched_normalized: frozenset[tuple[str, str]] = frozenset()


def read_source_proof(run_file: Path) -> CurrentSource:
    """A fetch run record and the stored pages beside it, every digest re-checked.

    Raises:
        ForarbeiderRefusedError: the record is unsafe, unreadable or malformed, or a
            stored page is missing or no longer the bytes its record names.
    """
    return read_source_run(run_file).source


def read_source_run(run_file: Path) -> SourceRun:
    """:func:`read_source_proof`, with the pages the run fetched and the record's digest.

    Raises:
        ForarbeiderRefusedError: as :func:`read_source_proof`.
    """
    with refused_as("source_proof"):
        payload = read_file(run_file, forbidden_trees(), MAX_EVIDENCE_BYTES)
    if payload is None:
        raise ForarbeiderRefusedError(RefusalReason.INPUT_UNREADABLE, "source_proof")
    try:
        run = FetchRun.model_validate_json(payload)
    except ValidationError as error:
        raise ForarbeiderRefusedError(RefusalReason.RELEASE_INVALID, "source_proof") from error
    try:
        _consistent(run, run_file.parent)
        fetched, normalized = _fetched_pages(run, run_file.parent)
    except RegjeringenFetchError as error:
        detail = f"source_proof {error}"
        raise ForarbeiderRefusedError(RefusalReason.RELEASE_RECORD_CORRUPT, detail) from error
    source = CurrentSource(run_started_at=run.started_at, robots=run.robots, terms=run.terms)
    return SourceRun(source, fetched, digest(payload), normalized)


def _fetched_pages(
    run: FetchRun, out: Path
) -> tuple[frozenset[tuple[str, str]], frozenset[tuple[str, str]]]:
    """``(url, sha256)`` of every page the run recorded as stored, and ``(url, normalized)``
    of those whose stored bytes verify, the normalized digest recomputed from them.

    A page whose bytes are missing or not the recorded ones has no normalized
    entry: it never establishes normalized equality (review finding P1).

    Raises:
        RegjeringenFetchError: a page's recorded normalized digest is not its bytes'.
    """
    stored = [r for r in run.records if r.outcome is FetchOutcome.FETCHED and r.sha256 is not None]
    raw = frozenset((record.url, str(record.sha256)) for record in stored)
    normalized: set[tuple[str, str]] = set()
    for record in stored:
        if comparable_digest(record) is None:
            continue
        try:
            body = verified_page_bytes(out, record)
        except RegjeringenFetchError:
            continue
        normalized.add((record.url, _recomputed(record, body)))
    return raw, frozenset(normalized)


def _recomputed(page: SourceEvidence | FetchRecord, body: bytes) -> str:
    """The normalized digest of ``body``, which must be the one ``page`` records.

    Raises:
        RegjeringenFetchError: ``source_proof_inconsistent: normalized_mismatch``.
    """
    digest_now = normalized_sha256(body)
    if digest_now != page.normalized_sha256:
        raise RegjeringenFetchError("source_proof_inconsistent", "normalized_mismatch")
    return digest_now


def comparable_digest(page: SourceEvidence | FetchRecord) -> str | None:
    """A page's normalized digest if it was made by the rule this engine applies, else None."""
    if page.normalized_sha256 is None or page.normalization_rule != NORMALIZATION_RULE:
        return None
    return page.normalized_sha256


def _consistent(run: FetchRun, out: Path) -> None:
    """A story a fetch run could have written, and stored pages that are still its bytes."""
    check_source_proof(run)
    for page in (run.robots, run.terms):
        if page is not None and page.state is SourceState.PUBLISHED:
            body = verified_source_bytes(out, page)
            if comparable_digest(page) is not None:
                _recomputed(page, body)


def source_faults(
    policy: StandingPolicy,
    source: CurrentSource | None,
    at: datetime,
    signed_terms_normalized: str | None = None,
) -> tuple[SourceFault, ...]:
    """Every reason ``source`` does not let ``policy`` clear at ``at``; empty when it does.

    ``signed_terms_normalized`` is the normalized digest of the signed terms
    copy, from bytes that hash to the policy's raw digest; ``None`` compares raw.
    """
    if source is None:
        return (SourceFault.SOURCE_PROOF_MISSING,)
    signed = {item.kind: item.sha256 for item in policy.evidence}
    faults = _freshness(source, at)
    robots = (SourceFault.ROBOTS_NOT_PUBLISHED, SourceFault.ROBOTS_CHANGED)
    terms = (SourceFault.TERMS_NOT_PUBLISHED, SourceFault.TERMS_CHANGED)
    faults |= _page((signed.get(PolicyEvidenceKind.ROBOTS_TXT), None), source.robots, robots)
    signed_terms = (signed.get(PolicyEvidenceKind.TERMS_PAGE), signed_terms_normalized)
    faults |= _page(signed_terms, source.terms, terms)
    if source.terms is not None and source.terms.requested_url != policy.terms_url:
        faults.add(SourceFault.TERMS_URL_CHANGED)
    if policy.terms_basis == "none_identified":
        faults = _as_locus(faults)
    return tuple(sorted(faults))


def _as_locus(faults: set[SourceFault]) -> set[SourceFault]:
    """Under ``none_identified`` the terms page is the locus: any change of it is one fault."""
    changed = {SourceFault.TERMS_CHANGED, SourceFault.TERMS_URL_CHANGED}
    if faults & changed:
        return (faults - changed) | {SourceFault.TERMS_LOCUS_CHANGED}
    return faults


def _freshness(source: CurrentSource, at: datetime) -> set[SourceFault]:
    moments = [page.retrieved_at for page in (source.robots, source.terms) if page is not None]
    if max(moments) > at or at - min(moments) > SOURCE_PROOF_MAX_AGE:
        return {SourceFault.SOURCE_PROOF_STALE}
    return set()


def _page(
    signed: tuple[str | None, str | None],
    seen: SourceEvidence | None,
    faults: tuple[SourceFault, SourceFault],
) -> set[SourceFault]:
    """Raw equality, or (HTML evidence only) equal normalized digests under the current rule."""
    unpublished, changed = faults
    if seen is None or seen.state is not SourceState.PUBLISHED:
        return {unpublished}
    raw, normalized = signed
    if seen.sha256 == raw:
        return set()
    comparable = comparable_digest(seen)
    return set() if normalized is not None and comparable == normalized else {changed}
