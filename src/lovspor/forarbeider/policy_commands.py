"""The bodies of ``lovspor ops forarbeider-release policy`` (#738, contract Amendment 1).

Sign, revoke and show the standing release policy. Records go to the same
owner-only workspace as every release record, named by digest and never
replaced. Nothing here reads a chapter or writes a corpus. Printed: digests,
kinds, codes and moments. Never evidence paths, evidence text or handles.

Sign prints every bound digest and the digest of the exact record it will
store before it asks, and the typed phrase carries that record digest, so a
changed byte in any bound file changes what the owner must type. It refuses
while an overlapping policy is unrevoked: at most one is ever effective.
"""

import re
from datetime import datetime
from pathlib import Path

import typer
from pydantic import BaseModel, ConfigDict

from lovspor.forarbeider.commands import aware_moment
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.policy_models import (
    PolicyEvidence,
    PolicyEvidenceKind,
    PolicyFault,
    PolicyObservation,
    PolicyRevocation,
    RegisteredPolicy,
    SearchedPage,
    StandingPolicy,
    TermsBasis,
    TermsSearchRecord,
    overlaps,
    policy_faults,
    suppresses,
)
from lovspor.forarbeider.policy_source import (
    CurrentSource,
    SourceFault,
    read_source_proof,
    source_faults,
)
from lovspor.forarbeider.release_commands import (
    ReleaseScope,
    actor,
    digest_option,
    forbidden_trees,
    interval,
    open_release_workspace,
    require_a_person,
    stored_record,
    validated,
)
from lovspor.forarbeider.release_models import digest, record_text
from lovspor.forarbeider.release_store import (
    MAX_EVIDENCE_BYTES,
    read_file,
    read_model,
    read_named,
    refused_as,
    write_record,
)
from lovspor.forarbeider.staging import private_directory_exists
from lovspor.regjeringen_fetch.normalize import normalized_sha256

_EVIDENCE = re.compile(r"(?P<kind>[a-z_]+)=(?P<path>/.+)")
_RECORD_NAME = re.compile(r"[0-9a-f]{64}\.json")
_SCOPE = "flagged chapters still need their own review"


class PolicyGrant(BaseModel):
    """The evidence, the owner and the window a policy is signed for."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    evidence: tuple[str, ...]
    terms_url: str
    decided: str
    valid: str
    terms_basis: TermsBasis = "page"
    terms_search: str | None = None


class TermsSearchRequest(BaseModel):
    """The owner's terms search as written in a private file for ``policy terms-search`` (FC2).

    ``locus_copy`` is the absolute path of the locus page as the owner read it;
    its digest, not its path, goes into the record.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    locus_url: str
    locus_copy: str
    pages: tuple[SearchedPage, ...]
    method: str
    expires_at: datetime
    extended_validity_decision: str | None = None


class LocusGrant(BaseModel):
    """A ``none_identified`` policy: the evidence, its terms search, the owner and the window."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    evidence: tuple[str, ...]
    terms_search: str
    decided: str
    valid: str


def _evidence_bytes(path: Path, kind: str) -> bytes | None:
    with refused_as(f"evidence {kind}"):
        return read_file(path, forbidden_trees(), MAX_EVIDENCE_BYTES)


def _artifact(text: str) -> PolicyEvidence:
    """``KIND=/absolute/path``; the digest and size are read from the file itself.

    Raises:
        ForarbeiderRefusedError: a malformed option, or a file missing, empty or unsafe.
    """
    match = _EVIDENCE.fullmatch(text)
    if match is None or match["kind"] not in set(PolicyEvidenceKind):
        raise ForarbeiderRefusedError(RefusalReason.RELEASE_INVALID, "evidence")
    payload = _evidence_bytes(Path(match["path"]), match["kind"])
    if not payload:
        raise ForarbeiderRefusedError(RefusalReason.INPUT_UNREADABLE, "evidence")
    return PolicyEvidence(
        kind=PolicyEvidenceKind(match["kind"]),
        path=match["path"],
        sha256=digest(payload),
        size_bytes=len(payload),
    )


def _policy(grant: PolicyGrant) -> StandingPolicy:
    """The policy as declared; ``release_invalid`` names the fields that are wrong.

    Raises:
        ForarbeiderRefusedError: a malformed option or an incomplete policy.
    """
    artifacts = sorted((_artifact(item) for item in grant.evidence), key=_order)
    owner, moment = actor(grant.decided)
    start, end = interval(grant.valid)
    fields = {
        "schema_version": 1,
        "record_type": "forarbeider_standing_policy",
        "source_provider": "regjeringen.no",
        "document_types": ("prop-l", "prop-ls"),
        "evidence": tuple(artifacts),
        "owner": owner,
        "decided_at": moment,
        "valid_from": start,
        "valid_until": end,
        "terms_url": grant.terms_url,
        **_FIXED_POLICY,
    }
    return validated(StandingPolicy, fields | _basis_fields(grant))


def _basis_fields(grant: PolicyGrant) -> dict[str, object]:
    """Nothing for the page basis (schema 1); schema 2 fields for ``none_identified``."""
    if grant.terms_basis == "page" and grant.terms_search is None:
        return {}
    search = (
        None if grant.terms_search is None else digest_option(grant.terms_search, "terms_search")
    )
    return {"schema_version": 2, "terms_basis": grant.terms_basis, "terms_search_sha256": search}


#: What the record says of itself. No acceptance is here: each is an owner file.
_FIXED_POLICY: dict[str, object] = {
    "clears": "unflagged_chapters",
    "legal_sufficiency_decided_by_code": False,
    "identity_authenticated": False,
}


def _order(artifact: PolicyEvidence) -> int:
    return list(PolicyEvidenceKind).index(artifact.kind)


def _types(policy: StandingPolicy) -> str:
    return ",".join(policy.document_types)


def _preview(policy: StandingPolicy, sha: str) -> str:
    window = f"{policy.valid_from.isoformat()}/{policy.valid_until.isoformat()}"
    lines = [f"policy {sha[:12]} source {policy.source_provider} types {_types(policy)}"]
    lines.append(f"valid {window}")
    lines.append(f"terms_url {policy.terms_url}")
    if policy.terms_search_sha256 is not None:  # schema 1 previews are unchanged
        lines.append(f"terms_basis {policy.terms_basis}")
        lines.append(f"terms_search {policy.terms_search_sha256[:12]}")
    lines += [f"evidence {item.kind.value} {item.sha256[:12]}" for item in policy.evidence]
    return "\n".join(lines)


def policy_sign_impl(scope: ReleaseScope, grant: PolicyGrant) -> str:
    """Record the standing policy, at a terminal, and return the line that reports it.

    Raises:
        ForarbeiderRefusedError: any check failed; nothing was written.
    """
    policy = _policy(grant)
    sha = digest(record_text(policy).encode())
    workspace = open_release_workspace(scope)
    _require_no_overlap(workspace, policy, sha)
    _require_search_binds(workspace, policy)
    scope_text = f"{policy.source_provider} {_types(policy)} until {policy.valid_until.isoformat()}"
    typer.echo(_preview(policy, sha))
    require_a_person(f"sign standing policy {sha[:12]} {scope_text}", "policy")
    stored = write_record(workspace, "policies", policy)
    return (
        f"policy {stored} {scope_text}: "
        f"clears unflagged chapters through a batch only, not permission to publish "
        f"a flagged chapter ({_SCOPE})"
    )


def _require_no_overlap(workspace: Path, policy: StandingPolicy, sha: str) -> None:
    """Refuse while an overlapping policy is unrevoked, or was revoked after this decision.

    Raises:
        ForarbeiderRefusedError: ``policy_overlap``, ``release_already_revoked`` or
            ``release_out_of_order``, naming the stored policy in the way.
    """
    for entry in register(workspace):
        if not overlaps(entry.policy, policy):
            continue
        if entry.revocation is None:
            raise ForarbeiderRefusedError(RefusalReason.POLICY_OVERLAP, entry.sha256)
        if entry.sha256 == sha:
            raise ForarbeiderRefusedError(RefusalReason.RELEASE_ALREADY_REVOKED, sha)
        if suppresses(entry, policy):
            raise ForarbeiderRefusedError(RefusalReason.RELEASE_OUT_OF_ORDER, entry.sha256)


def _require_search_binds(workspace: Path, policy: StandingPolicy) -> None:
    """A ``none_identified`` policy's search must be stored and agree with it (FC2).

    Raises:
        ForarbeiderRefusedError: ``release_record_missing`` for an unknown search,
            ``release_invalid`` naming what contradicts the policy.
    """
    if policy.terms_search_sha256 is None:
        return
    search = stored_record(
        workspace, "terms_searches", policy.terms_search_sha256, TermsSearchRecord
    )
    contradiction = search_contradiction(policy, search)
    if contradiction is not None:
        raise ForarbeiderRefusedError(RefusalReason.RELEASE_INVALID, contradiction)


def search_contradiction(policy: StandingPolicy, search: TermsSearchRecord) -> str | None:
    """Why ``search`` cannot support ``policy``, or ``None`` when it can."""
    terms_copy = next(e for e in policy.evidence if e.kind is PolicyEvidenceKind.TERMS_PAGE)
    if search.locus_url != policy.terms_url:
        return "terms_search_locus_mismatch"
    if search.locus_sha256 != terms_copy.sha256:
        return "terms_search_copy_mismatch"
    if search.expires_at > policy.valid_until:
        return "terms_search_outlives_policy"
    if search.searched_at > policy.decided_at:
        return "terms_search_after_policy"
    return None


def terms_search_impl(scope: ReleaseScope, request: Path, decided: str) -> str:
    """Record the owner's terms search, at a terminal, and return the line that reports it.

    Raises:
        ForarbeiderRefusedError: an unreadable or malformed request, an unreadable
            locus copy, or a record outside §3.2 (validity, pages, locus); nothing
            was written.
    """
    record = _terms_search(read_model(request, forbidden_trees(), TermsSearchRequest), decided)
    sha = digest(record_text(record).encode())
    workspace = open_release_workspace(scope)
    until = record.expires_at.isoformat()
    typer.echo(f"terms_search {sha[:12]} locus {record.locus_url} until {until}")
    # The expiry is printed above; the typed phrase names the act and the record (#1278).
    require_a_person(f"record terms search {sha[:12]}", "terms_search")
    stored = write_record(workspace, "terms_searches", record)
    return (
        f"terms_search {stored}: no text-reuse terms identified; "
        "this is no licence, the rights basis stays åndsverkloven § 14"
    )


def _terms_search(request: TermsSearchRequest, decided: str) -> TermsSearchRecord:
    """The record ``request`` describes, the locus copy read and hashed now.

    Raises:
        ForarbeiderRefusedError: an unreadable locus copy or an invalid record.
    """
    owner, moment = actor(decided)
    copy = _evidence_bytes(Path(request.locus_copy), "locus_copy")
    if not copy:
        raise ForarbeiderRefusedError(RefusalReason.INPUT_UNREADABLE, "locus_copy")
    fields = request.model_dump(exclude={"locus_copy"}) | {
        "schema_version": 1,
        "record_type": "forarbeider_terms_search",
        "source_provider": "regjeringen.no",
        "locus_sha256": digest(copy),
        "finding": "no_text_reuse_terms_identified",
        "grants_licence": False,
        "rights_basis": "åndsverkloven § 14",
        "owner": owner,
        "searched_at": moment,
    }
    return validated(TermsSearchRecord, fields)


def policy_sign_none_identified_impl(scope: ReleaseScope, grant: LocusGrant) -> str:
    """Sign a ``none_identified`` policy whose terms locus is its stored search's (FC2).

    Raises:
        ForarbeiderRefusedError: an unknown or edited search, or any check of
            :func:`policy_sign_impl`; nothing was written.
    """
    workspace = open_release_workspace(scope)
    sha = digest_option(grant.terms_search, "terms_search")
    search = stored_record(workspace, "terms_searches", sha, TermsSearchRecord)
    policy = PolicyGrant(
        evidence=grant.evidence,
        terms_url=search.locus_url,
        decided=grant.decided,
        valid=grant.valid,
        terms_basis="none_identified",
        terms_search=sha,
    )
    return policy_sign_impl(scope, policy)


def policy_revoke_impl(scope: ReleaseScope, policy: str, decided: str) -> str:
    """Record that the owner withdrew the policy. A second revocation is refused.

    Raises:
        ForarbeiderRefusedError: an unknown policy, one already revoked, or a
            revocation dated before the policy was decided.
    """
    workspace = open_release_workspace(scope)
    sha = digest_option(policy, "policy")
    record = stored_record(workspace, "policies", sha, StandingPolicy)
    if _revocation(workspace, sha) is not None:
        raise ForarbeiderRefusedError(RefusalReason.RELEASE_ALREADY_REVOKED, sha)
    owner, moment = actor(decided)
    if moment < record.decided_at:
        raise ForarbeiderRefusedError(RefusalReason.RELEASE_OUT_OF_ORDER, sha)
    revocation = PolicyRevocation(
        schema_version=1,
        record_type="forarbeider_standing_policy_revocation",
        policy_sha256=sha,
        owner=owner,
        revoked_at=moment,
    )
    write_record(workspace, "policy_revocations", revocation, sha)
    return f"revoked policy {sha}"


def _revocation(workspace: Path, sha: str) -> PolicyRevocation | None:
    revocation = read_named(workspace, "policy_revocations", sha, PolicyRevocation)
    if revocation is not None and revocation.policy_sha256 != sha:
        raise ForarbeiderRefusedError(RefusalReason.RELEASE_RECORD_CORRUPT, sha)
    return revocation


def register(workspace: Path) -> tuple[RegisteredPolicy, ...]:
    """Every stored policy with its revocation. A file not named by a digest is corrupt.

    Raises:
        ForarbeiderRefusedError: an edited or misnamed record, or an unsafe folder.
    """
    directory = workspace / "policies"
    with refused_as("policies"):
        if not private_directory_exists(directory):
            return ()
    names = sorted(path.name for path in directory.iterdir() if not path.name.startswith("."))
    if any(_RECORD_NAME.fullmatch(name) is None for name in names):
        raise ForarbeiderRefusedError(RefusalReason.RELEASE_RECORD_CORRUPT, "policies")
    return tuple(_registered(workspace, name.removesuffix(".json")) for name in names)


def _registered(workspace: Path, sha: str) -> RegisteredPolicy:
    policy = stored_record(workspace, "policies", sha, StandingPolicy)
    return RegisteredPolicy(sha256=sha, policy=policy, revocation=_revocation(workspace, sha))


def _actual(item: PolicyEvidence) -> str | None:
    payload = _evidence_bytes(Path(item.path), item.kind.value)
    return None if payload is None else digest(payload)


def policy_state(
    workspace: Path, sha: str, at: datetime
) -> tuple[StandingPolicy, tuple[PolicyFault, ...]]:
    """The stored policy and every fault it has at ``at``, its evidence and the register read now.

    Every stored policy is read too: an overlapping unrevoked one makes this
    ambiguous, and a later revocation of an overlapping one suppresses it.

    Raises:
        ForarbeiderRefusedError: the policy is not stored, or was edited.
    """
    entry = _registered(workspace, sha)
    evidence = {item.path: _actual(item) for item in entry.policy.evidence}
    observed = PolicyObservation(evidence=evidence, policies=register(workspace))
    faults = (*policy_faults(entry, observed, at), *_search_faults(workspace, entry.policy, at))
    return entry.policy, tuple(sorted(faults))


def _search_faults(
    workspace: Path, policy: StandingPolicy, at: datetime
) -> tuple[PolicyFault, ...]:
    """An expired or contradictory terms search (FC2). A missing or edited one refuses."""
    if policy.terms_search_sha256 is None:
        return ()
    search = stored_record(
        workspace, "terms_searches", policy.terms_search_sha256, TermsSearchRecord
    )
    faults = [PolicyFault.TERMS_SEARCH_EXPIRED] if at >= search.expires_at else []
    if search_contradiction(policy, search) is not None:
        faults.append(PolicyFault.TERMS_SEARCH_INVALID)
    return tuple(faults)


def policy_clearance(
    workspace: Path, sha: str, source: CurrentSource | None, at: datetime
) -> tuple[StandingPolicy, tuple[PolicyFault, ...], tuple[SourceFault, ...]]:
    """The policy, its record faults (local evidence, window, register) and its source faults.

    It clears automatically only when both are empty: intact local evidence is
    not proof of what the source publishes now (Amendment 1 point 8).

    Raises:
        ForarbeiderRefusedError: the policy is not stored, or was edited.
    """
    record, faults = policy_state(workspace, sha, at)
    return record, faults, source_faults(record, source, at, _signed_terms_normalized(record))


def _signed_terms_normalized(policy: StandingPolicy) -> str | None:
    """The signed terms copy's normalized digest, while its bytes are the signed ones (FC1b)."""
    item = next((e for e in policy.evidence if e.kind is PolicyEvidenceKind.TERMS_PAGE), None)
    if item is None:
        return None
    payload = _evidence_bytes(Path(item.path), item.kind.value)
    if payload is None or digest(payload) != item.sha256:
        return None
    return normalized_sha256(payload)


def policy_show_impl(scope: ReleaseScope, policy: str, at: str, proof: Path | None) -> str:
    """The policy's scope, window, evidence digests, state and clearance at ``at``.

    Never prints paths or handles. ``proof`` is a ``forarbeider-fetch`` run record.

    Raises:
        ForarbeiderRefusedError: an unknown or edited policy, a malformed option, or
            a source proof that is unreadable or whose stored pages changed.
    """
    workspace = open_release_workspace(scope)
    sha = digest_option(policy, "policy")
    with refused_as("at"):
        moment = aware_moment(at)
    source = None if proof is None else read_source_proof(proof)
    record, faults, sourced = policy_clearance(workspace, sha, source, moment)
    window = f"{record.valid_from.isoformat()}/{record.valid_until.isoformat()}"
    lines = [f"policy {sha} {record.source_provider} {_types(record)} valid {window}"]
    if record.terms_search_sha256 is not None:  # schema 1 output is unchanged
        lines.append(f"terms_basis {record.terms_basis}")
    lines += [f"evidence {item.kind.value} {item.sha256}" for item in record.evidence]
    state = f"faults {','.join(faults)}" if faults else "usable"
    lines += [f"state {state}; identity_authenticated=false", _source_line(source)]
    lines.append(f"source faults {','.join(sourced)}" if sourced else "source matches")
    verdict = "denied" if faults or sourced else "allowed"
    return "\n".join([*lines, f"automatic clearance {verdict}"])


def _source_line(source: CurrentSource | None) -> str:
    if source is None:
        return "source proof missing"
    pages = [source.robots] if source.terms is None else [source.robots, source.terms]
    seen = [f"{page.kind} {page.state} {page.sha256 or '-'}" for page in pages]
    return f"source proof run {source.run_started_at.isoformat()} " + " ".join(seen)
