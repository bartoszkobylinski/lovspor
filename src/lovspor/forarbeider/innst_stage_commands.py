"""Stage one Innst. L for ``lovspor ops forarbeider-publish``, offline (#1373).

The supported path from the bodies ``lovspor ops stortinget-fetch`` stored to
the staged directory ``forarbeider-publish`` reads, so no staged file is ever
written by hand (CLAUDE.md: a new field is not shipped until an operator can
reach it):

- ``forarbeider-innst-stage``: one stored Innst. L body, the fetch run record
  that names its URL and retrieval time, and optionally the official PDF link
  the API's listing gives, become ``pages/<sha256>.xml`` and the FC6 version
  manifest ``manifest.json``. It prints the version, the FC5 digest and the
  ``(rights_class, evidence)`` pairs FC5 reads, which the owner's D10 request
  names;
- ``forarbeider-innst-link``: stored ``sak``, ``voteringer`` and Lovvedtak
  bodies go under ``linking/cases``, ``linking/votes`` and
  ``linking/lovvedtak``, each folder chosen by the URL the fetch run recorded
  for the body, never by the operator; it prints the link they give;
- ``forarbeider-innst-quotations``: the lovverk sources the paragraphs before
  the document's quotations name, read from committed versions of a lovverk
  checkout only, become ``quotations.json`` (#1391), which FC5 checks the
  quotations against every time it is rebuilt;
- ``forarbeider-innst-announcements``
  (:mod:`lovspor.forarbeider.innst_announcement_commands`): the provisions of
  the named acts as the pinned Lovtidend avd. I archive (2001-2025) announced
  them become ``announcements.json`` (#1391 variant D), which FC5 checks a
  statute quotation's announced wording against when its wording in force is
  not proved;
- ``forarbeider-innst-policy``: the ``innst-l`` publication policy (schema 2)
  for ``data.stortinget.no``, naming the digest of the signed D10 record;
- ``forarbeider-decide``: the FC7 v2 decision of the staged version under that
  policy, with the policy copied beside it as ``policy.json``.

Nothing here signs, fetches, commits or publishes. The policy is not signed:
on the simple path (``docs/decisions.md`` §22) it rests on the owner-signed D10
record it names, and the owner's policy approval (D6) stays paused. Every
record is reproduced again from the raw body when ``forarbeider-publish`` runs.
"""

import hashlib
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import date
from pathlib import Path
from typing import Annotated, Final, Literal, NamedTuple

import typer
from pydantic import BaseModel, ConfigDict, ValidationError

from lovspor.atomic_io import atomic_write_bytes
from lovspor.forarbeider.commands import MAX_HTML_BYTES
from lovspor.forarbeider.document_extract import SourcePage
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.innst_publication import LinkingInput, innstilling_link
from lovspor.forarbeider.legal_assessment import assessment_digest
from lovspor.forarbeider.legal_assessment_models import LegalAssessment
from lovspor.forarbeider.policy_evaluation import AnyEvidence, decision_text, evaluate_policy_v2
from lovspor.forarbeider.publication_policy import (
    PublicationPolicyV2,
    RightsRuleV2,
    parse_policy_v2,
    policy_digest,
    policy_text,
)
from lovspor.forarbeider.quotation_corpus import gather_sources
from lovspor.forarbeider.quotation_models import sources_text
from lovspor.forarbeider.release_commands import forbidden_trees
from lovspor.forarbeider.simple_publish import rebuilt_evidence
from lovspor.forarbeider.simple_publish_commands import (
    LINKING,
    LINKING_FOLDERS,
    PAGES,
    QUOTATIONS,
    staged_announcements,
    staged_linking,
    staged_quotations,
    staged_sources,
)
from lovspor.forarbeider.span_assessment import assessment_text
from lovspor.forarbeider.span_assessment_innst import assess_innstilling_v2
from lovspor.forarbeider.span_assessment_models import Evidence, RightsClass, SpanAssessmentV2
from lovspor.forarbeider.staging import (
    checked_directory,
    checked_output,
    ensure_private_directory,
    read_private,
    require_replaceable,
    write_observation,
    write_observation_bytes,
)
from lovspor.forarbeider.stortinget_identity import publication_url
from lovspor.forarbeider.version_manifest import (
    StortingetEvidence,
    build_version_manifest,
    innstilling_extraction,
    manifest_text,
    parse_version_manifest,
)
from lovspor.ops.commands import ops_app
from lovspor.stortinget_fetch.models import FetchRecord, FetchRun

MANIFEST: Final = "manifest.json"
POLICY: Final = "policy.json"
DECISION: Final = "decision.json"
#: The export each linking folder holds, by the query the fetch run recorded for the body.
LINK_QUERIES: Final = dict(
    zip(
        LINKING_FOLDERS,
        ("/eksport/sak?sakid=", "/eksport/voteringer?sakid=", "?publikasjonid=vedtak-"),
        strict=True,
    )
)
_EXPORT = "https://data.stortinget.no"
_PRIVATE = 0o600
#: D10 Innst. L: the committee's own text, and the draft law text of the tilråding.
INNST_RULES: Final = (
    RightsRuleV2(
        rights_class=RightsClass.OFFICIAL_TEXT,
        accepted_evidence=(Evidence.COMMITTEE_AUTHORSHIP,),
        legal_basis="aandsverkloven_14_1",
    ),
    RightsRuleV2(rights_class=RightsClass.STATUTE_TEXT, accepted_evidence=(Evidence.STRUCTURE,)),
)
#: Policy version 2 (#1391): the v1 rules, each also accepting a quotation FC5 verified
#: against its source. Written only on a D10 record that covers both pairs it adds.
INNST_RULES_V2: Final = (
    RightsRuleV2(
        rights_class=RightsClass.OFFICIAL_TEXT,
        accepted_evidence=(Evidence.COMMITTEE_AUTHORSHIP, Evidence.VERIFIED_QUOTATION),
        legal_basis="aandsverkloven_14_1",
    ),
    RightsRuleV2(
        rights_class=RightsClass.STATUTE_TEXT,
        accepted_evidence=(Evidence.STRUCTURE, Evidence.VERIFIED_QUOTATION),
    ),
)
#: The policy version that writes :data:`INNST_RULES_V2`.
QUOTATION_VERSION: Final = 2
#: The pairs version 2 adds, which its D10 record must cover.
QUOTATION_PAIRS: Final = frozenset(
    {
        (RightsClass.STATUTE_TEXT, Evidence.VERIFIED_QUOTATION),
        (RightsClass.OFFICIAL_TEXT, Evidence.VERIFIED_QUOTATION),
    }
)
#: The only pairs a D10 Innst. L ``covers``: those the policy can clear. A class the
#: policy never allows (``unknown``, ``third_party_work``) is omitted, never covered.
_CLEARABLE: Final = frozenset(
    f"{rule.rights_class.value}/{evidence.value}"
    for rule in INNST_RULES_V2
    for evidence in rule.accepted_evidence
)


class StageRequest(NamedTuple):
    """One stored Innst. L body, the run that fetched it, the target and the listing's PDF."""

    body: Path
    run: Path
    out: Path
    pdf_url: str | None = None


class InnstPolicyRequest(BaseModel):
    """The owner's private request: the policy's name and who drafted it, on what basis."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_id: str
    #: 1: the committee and draft-law rules; 2: plus verified quotations (#1391). No other.
    policy_version: Literal[1, 2]
    drafted_by: str
    drafted_on: date
    basis: tuple[str, ...]


def _refused(reason: RefusalReason, detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(reason, detail)


def read_run(path: Path) -> FetchRun:
    """A ``stortinget-fetch`` run record, private.

    Raises:
        ForarbeiderRefusedError: unreadable, shared, or not a run record.
    """
    raw = read_private(path, MAX_HTML_BYTES)
    try:
        return FetchRun.model_validate_json(raw)
    except ValidationError as error:
        raise _refused(RefusalReason.SCHEMA_INVALID, "fetch run") from error


def fetched_record(run: FetchRun, payload: bytes) -> FetchRecord:
    """The run's first record that stored exactly these bytes.

    Raises:
        ForarbeiderRefusedError: ``input_unreadable`` when the run stored no such body.
    """
    digest = hashlib.sha256(payload).hexdigest()
    for record in run.records:
        if record.sha256 == digest:
            return record
    raise _refused(RefusalReason.INPUT_UNREADABLE, f"not in the fetch run: {digest}")


def innst_evidence(payload: bytes, record: FetchRecord, pdf_url: str | None) -> StortingetEvidence:
    """The evidence of the Innst. L the record's URL names.

    Raises:
        ForarbeiderRefusedError: the URL is not an Innst. L publication export.
    """
    publication_id = record.url.partition("?publikasjonid=")[2]
    if not record.url.startswith(_EXPORT) or publication_url(publication_id) != record.url:
        raise _refused(RefusalReason.UNSUPPORTED_DOCUMENT_TYPE, record.url)
    page = SourcePage(payload, record.url, record.retrieved_at)
    return StortingetEvidence(page, publication_id, pdf_url)


def stage_impl(request: StageRequest) -> str:
    """Write ``pages/<sha256>.xml`` and ``manifest.json``; what the D10 request names.

    Raises:
        ForarbeiderRefusedError: an unsafe target, a body the run did not store, or
            any refusal of the Innst. L extractor; a file there with other bytes.
    """
    payload = read_private(request.body, MAX_HTML_BYTES)
    record = fetched_record(read_run(request.run), payload)
    evidence = innst_evidence(payload, record, request.pdf_url)
    manifest = build_version_manifest(evidence)
    target = private_directory(request.out)
    digest = hashlib.sha256(payload).hexdigest()
    ensure_private_directory(target / PAGES)
    write_observation_bytes(target / PAGES / f"{digest}.xml", payload)
    write_observation(target / MANIFEST, manifest_text(manifest))
    return _stage_report(evidence, manifest.version_id, target)


def _stage_report(evidence: StortingetEvidence, version_id: str, target: Path) -> str:
    assessment = assess_innstilling_v2(evidence)
    found = {f"{e.rights.value}/{e.evidence.value}" for e in assessment.entries}
    return "\n".join(
        [
            f"staged {assessment.document_id} version {version_id} into {target}",
            f"fc5 {assessment_digest(assessment_text(assessment).encode())}",
            f"classes {','.join(sorted(found))}",
            f"covers {','.join(sorted(found & _CLEARABLE))}",
        ]
    )


def private_directory(raw: Path) -> Path:
    path = checked_directory(raw, forbidden_trees())
    ensure_private_directory(path)
    return path


def link_folder(record: FetchRecord) -> str:
    """The linking folder of the export the record's URL names.

    Raises:
        ForarbeiderRefusedError: ``unsupported_document_type`` for any other export.
    """
    for folder, query in LINK_QUERIES.items():
        if record.url.startswith(_EXPORT) and query in record.url:
            return folder
    raise _refused(RefusalReason.UNSUPPORTED_DOCUMENT_TYPE, record.url)


def link_impl(staged: Path, run: Path, bodies: Iterable[Path]) -> str:
    """Copy each stored body into its linking folder; the link they now give.

    Raises:
        ForarbeiderRefusedError: an unsafe target, a body the run did not store or
            that is not a linking export, or one the linking readers refuse.
    """
    target = private_directory(staged)
    publication_id = _staged_publication(target)
    recorded = read_run(run)
    for body in bodies:
        payload = read_private(body, MAX_HTML_BYTES)
        folder = target / LINKING / link_folder(fetched_record(recorded, payload))
        ensure_private_directory(target / LINKING)
        ensure_private_directory(folder)
        write_observation_bytes(folder / f"{hashlib.sha256(payload).hexdigest()}.xml", payload)
    return _link_report(publication_id, _staged_linking(target / LINKING))


def _staged_publication(target: Path) -> str:
    manifest = parse_version_manifest(read_private(target / MANIFEST, MAX_HTML_BYTES))
    document = manifest.content.document
    if document.document_type != "innst-l":
        raise _refused(RefusalReason.UNSUPPORTED_DOCUMENT_TYPE, document.document_type)
    return document.document_id.removeprefix("stortinget-")


def _staged_linking(directory: Path) -> LinkingInput:
    return staged_linking(directory) or LinkingInput()


def _link_report(publication_id: str, linking: LinkingInput) -> str:
    link = innstilling_link(publication_id, linking)
    counts = " ".join(
        f"{name} {len(bodies)}" for name, bodies in zip(LINKING_FOLDERS, linking, strict=True)
    )
    return (
        f"linked {publication_id}: {counts}; case {link.parliamentary_case}; "
        f"adoption {link.adoption.state}; page {link.stortinget_page_url}"
    )


def innst_policy(request: InnstPolicyRequest, d10_sha256: str) -> PublicationPolicyV2:
    """The ``innst-l`` policy for ``data.stortinget.no``, resting on that D10 record.

    Raises:
        ForarbeiderRefusedError: ``release_invalid`` naming the fields the schema refuses.
    """
    provenance = {
        "drafted_by": request.drafted_by,
        "drafted_on": request.drafted_on,
        "basis": request.basis,
    }
    fields: dict[str, object] = {
        "policy_id": request.policy_id,
        "policy_version": request.policy_version,
        "source_provider": "data.stortinget.no",
        "document_types": ("innst-l",),
        "rights_rules": _rules(request.policy_version),
        "attachment_rules": (),
        "legal_assessment_sha256": d10_sha256,
        "provenance": provenance,
    }
    return _validated(PublicationPolicyV2, fields)


def _rules(version: int) -> tuple[RightsRuleV2, ...]:
    return INNST_RULES_V2 if version == QUOTATION_VERSION else INNST_RULES


def _validated[T: BaseModel](model: type[T], fields: dict[str, object]) -> T:
    try:
        return model.model_validate(fields)
    except ValidationError as error:
        names = sorted({str(entry["loc"][0]) for entry in error.errors() if entry["loc"]})
        raise _refused(RefusalReason.RELEASE_INVALID, ",".join(names) or "policy") from error


def policy_impl(request: Path, d10_record: Path, out: Path) -> str:
    """Write the canonical policy to ``out``; its digest and the D10 digest it names.

    Raises:
        ForarbeiderRefusedError: an unreadable request or record, an unsafe ``out``,
            or a policy the schema refuses.
    """
    raw = read_private(request, MAX_HTML_BYTES)
    try:
        fields = InnstPolicyRequest.model_validate_json(raw)
    except ValidationError as error:
        raise _refused(RefusalReason.SCHEMA_INVALID, "policy request") from error
    record = read_private(d10_record, MAX_HTML_BYTES)
    if fields.policy_version == QUOTATION_VERSION:
        _require_quotations_covered(record)
    d10 = hashlib.sha256(record).hexdigest()
    policy = innst_policy(fields, d10)
    target = checked_output(out, forbidden_trees())
    replace_private(target, policy_text(policy).encode())
    return f"policy {policy_digest(policy)} innst-l data.stortinget.no; d10 {d10}; unsigned"


def _require_quotations_covered(record: bytes) -> None:
    """A version 2 policy clears verified quotations: its D10 record must cover both pairs.

    Raises:
        ForarbeiderRefusedError: ``schema_invalid`` for a record that is not a D10
            assessment; ``release_invalid`` naming each pair it does not cover.
    """
    try:
        assessment = LegalAssessment.model_validate_json(record)
    except ValidationError as error:
        raise _refused(RefusalReason.SCHEMA_INVALID, "d10 record") from error
    covered = {(pair.rights_class, pair.evidence) for pair in assessment.scope.covers}
    missing = sorted(f"{r.value}/{e.value}" for r, e in QUOTATION_PAIRS - covered)
    if missing:
        raise _refused(RefusalReason.RELEASE_INVALID, f"d10 does not cover {','.join(missing)}")


def replace_private(target: Path, payload: bytes) -> None:
    try:
        require_replaceable(target)
        atomic_write_bytes(target, payload, mode=_PRIVATE)
    except OSError as error:
        raise _refused(RefusalReason.OUTPUT_WRITE_FAILED, str(target)) from error


def decide_impl(staged: Path, policy: Path) -> str:
    """Write ``policy.json`` and the FC7 v2 ``decision.json`` of the staged version.

    Raises:
        ForarbeiderRefusedError: an unsafe target, a manifest not rebuilt from the
            staged pages, or a policy that is not canonical schema 2.
    """
    target = private_directory(staged)
    raw_policy = read_private(policy, MAX_HTML_BYTES)
    parsed = parse_policy_v2(raw_policy)
    evidence = staged_evidence(target)
    decision = evaluate_policy_v2(evidence, parsed)
    replace_private(target / POLICY, raw_policy)
    replace_private(target / DECISION, decision_text(decision).encode())
    allowed = sum(entry.decision == "allow" for entry in decision.entries)
    return (
        f"decided {decision.document_id} version {decision.version_id} "
        f"policy {decision.policy_sha256}: allow {allowed} of {len(decision.entries)}; "
        f"blockers {','.join(decision.document.blockers) or 'none'}"
    )


def staged_evidence(target: Path) -> AnyEvidence:
    """The staged document's evidence with every staged quotation source, rebuilt.

    Raises:
        ForarbeiderRefusedError: the refusals of :func:`rebuilt_evidence`.
    """
    manifest = read_private(target / MANIFEST, MAX_HTML_BYTES)
    quotations, announcements = staged_quotations(target), staged_announcements(target)
    return rebuilt_evidence(manifest, staged_sources(target), quotations, announcements)


def staged_innstilling(target: Path) -> StortingetEvidence:
    """:func:`staged_evidence`, which must be an Innst. L's.

    Raises:
        ForarbeiderRefusedError: its refusals; ``unsupported_document_type`` for a Prop.
    """
    evidence = staged_evidence(target)
    if not isinstance(evidence, StortingetEvidence):
        raise _refused(RefusalReason.UNSUPPORTED_DOCUMENT_TYPE, "not an Innst. L")
    return evidence


def quotations_impl(staged: Path, lovverk: Path) -> str:
    """Write ``quotations.json``: the lovverk sources the staged Innst. L's quotations name.

    Raises:
        ForarbeiderRefusedError: an unsafe target, a manifest not rebuilt from the
            staged body or not an Innst. L, or a ``lovverk`` that is no Git checkout.
    """
    target = private_directory(staged)
    manifest = read_private(target / MANIFEST, MAX_HTML_BYTES)
    evidence = rebuilt_evidence(manifest, staged_sources(target))
    if not isinstance(evidence, StortingetEvidence):
        raise _refused(RefusalReason.UNSUPPORTED_DOCUMENT_TYPE, "quotations: not an Innst. L")
    if not (lovverk / ".git").exists():
        raise _refused(RefusalReason.INPUT_UNREADABLE, f"not a lovverk checkout: {lovverk}")
    sources = gather_sources(innstilling_extraction(evidence), lovverk)
    replace_private(target / QUOTATIONS, sources_text(sources).encode())
    assessment = assess_innstilling_v2(staged_innstilling(target))
    return (
        f"quotations {assessment.document_id}: {len(sources.statutes)} statute versions, "
        f"{len(sources.documents)} documents; {quotation_report(assessment)}"
    )


def quotation_report(assessment: SpanAssessmentV2) -> str:
    """The verified spans by rule, the FC5 digest and the pairs the D10 request covers."""
    rules = Counter(e.quotation.rule for e in assessment.entries if e.quotation is not None)
    verified = sum(rules.values())
    by_rule = ", ".join(f"{rule} {count}" for rule, count in sorted(rules.items()))
    found = {f"{e.rights.value}/{e.evidence.value}" for e in assessment.entries}
    return (
        f"verified {verified} spans{f' ({by_rule})' if by_rule else ''}; "
        f"fc5 {assessment_digest(assessment_text(assessment).encode())}\n"
        f"covers {','.join(sorted(found & _CLEARABLE))}"
    )


def run_reported(action: Callable[[], str]) -> None:
    try:
        typer.echo(action())
    except ForarbeiderRefusedError as error:
        typer.echo(f"refused: {error}", err=True)
        raise typer.Exit(code=1) from error


@ops_app.command("forarbeider-innst-stage")
def forarbeider_innst_stage(
    body: Annotated[
        Path, typer.Option("--body", help="A stored <sha256>.xml Innst. L body.", readable=False)
    ],
    run: Annotated[
        Path,
        typer.Option(
            "--run", help="The stortinget-fetch run record that stored it.", readable=False
        ),
    ],
    out: Annotated[Path, typer.Option("--out", help="The staged document directory, outside Git.")],
    pdf_url: Annotated[
        str | None,
        typer.Option("--pdf-url", help="The Innst.'s PDF on www.stortinget.no, as listed."),
    ] = None,
) -> None:
    """Stage one Innst. L body with its FC6 manifest; print what the D10 request names (#1373).

    Offline. Exit 1 is a typed refusal.
    """
    run_reported(lambda: stage_impl(StageRequest(body, run, out, pdf_url)))


@ops_app.command("forarbeider-innst-link")
def forarbeider_innst_link(
    staged: Annotated[
        Path, typer.Option("--staged", help="The staged Innst. L directory.", readable=False)
    ],
    run: Annotated[
        Path,
        typer.Option("--run", help="The stortinget-fetch run record that stored the bodies."),
    ],
    body: Annotated[
        list[Path],
        typer.Option("--body", help="A stored sak, voteringer or Lovvedtak body; repeatable."),
    ],
) -> None:
    """Stage the case, vote and Lovvedtak bodies an Innst. L's link is read from (#1373).

    Offline. Each body's folder is chosen by the URL the run recorded for it.
    """
    run_reported(lambda: link_impl(staged, run, body))


@ops_app.command("forarbeider-innst-quotations")
def forarbeider_innst_quotations(
    staged: Annotated[
        Path, typer.Option("--staged", help="The staged Innst. L directory.", readable=False)
    ],
    lovverk: Annotated[
        Path, typer.Option("--lovverk", help="A lovverk checkout, read only.", readable=False)
    ],
) -> None:
    """Stage the lovverk sources an Innst. L's quotations are checked against (#1391).

    Offline and read-only on lovverk: only committed versions are read. Run before
    forarbeider-decide; a decision made before it no longer reproduces.
    """
    run_reported(lambda: quotations_impl(staged, lovverk))


@ops_app.command("forarbeider-innst-policy")
def forarbeider_innst_policy(
    request: Annotated[
        Path,
        typer.Option(
            "--request",
            help="A private JSON file: policy_id, policy_version, drafted_by, drafted_on, basis.",
            readable=False,
        ),
    ],
    d10_record: Annotated[
        Path,
        typer.Option("--d10-record", help="The owner-signed D10 record.", readable=False),
    ],
    out: Annotated[Path, typer.Option("--out", help="The policy file to write, outside Git.")],
) -> None:
    """Write the innst-l publication policy that names the D10 record's digest (#1373).

    The policy is not signed: it rests on the signed D10 record it names.
    """
    run_reported(lambda: policy_impl(request, d10_record, out))


@ops_app.command("forarbeider-decide")
def forarbeider_decide(
    staged: Annotated[
        Path, typer.Option("--staged", help="The staged document directory.", readable=False)
    ],
    policy: Annotated[
        Path, typer.Option("--policy", help="The schema 2 policy file.", readable=False)
    ],
) -> None:
    """Write the staged version's FC7 v2 decision under the policy, and the policy beside it.

    Offline. Publishes nothing; forarbeider-publish reproduces both again.
    """
    run_reported(lambda: decide_impl(staged, policy))
