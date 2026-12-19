"""FC6 for an Innst. L: a version manifest from one stored API body (#1373).

Real Storting XML from ``tests/fixtures/stortinget``: 142l states its vedlegg
is in the PDF only, 201617-004l carries two vedlegg inline, 106l has none.
The Prop. L path is pinned by the bytes it had before this path existed
(measured on f350be01), so nothing there moved.
"""

import hashlib
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from lovspor.forarbeider.document_extract import SourcePage
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.span_assessment import assess_document_v2, assessment_text
from lovspor.forarbeider.span_assessment_innst import assess_innstilling_v2
from lovspor.forarbeider.span_assessment_models import Evidence, SpanAssessmentV2
from lovspor.forarbeider.stortinget_identity import publication_url
from lovspor.forarbeider.stortinget_vedlegg import VEDLEGG_READER
from lovspor.forarbeider.version_manifest import (
    Evidence as PropEvidence,
)
from lovspor.forarbeider.version_manifest import (
    StortingetEvidence,
    build_version_manifest,
    manifest_text,
    parse_version_manifest,
    verify_version_manifest,
)
from lovspor.forarbeider.version_models import (
    AttachmentState,
    SourceState,
    VersionAttachments,
    VersionManifest,
    canonical_text,
)
from tests.unit.forarbeider_version_support import PDF, PDF_URL, capture, evidence, pages, with_body

FIXTURES = Path(__file__).parents[1] / "fixtures" / "stortinget"
WHEN = datetime(2026, 12, 18, 12, tzinfo=UTC)
LATER = datetime(2026, 12, 19, 8, tzinfo=UTC)
SAMPLES = ("inns-202425-142l", "inns-202425-106l", "inns-201617-004l")
OFFICIAL_PDF = (
    "https://www.stortinget.no/globalassets/pdf/innstillinger/stortinget/2024-2025/"
    "inns-202425-142l.pdf"
)

#: Prop. L manifests measured on f350be01, before this path: (version_id, manifest sha256).
PROP_PINS = {
    "plain": (
        "e4aaa5fe02213c7bd29b466864ca5a96aed7c2196ed920cf46edd7ff6d2476bd",
        "71aaef231fc96ce85c0887619a90ab26ffb73d102e0e36fa5bff88ab6def4414",
    ),
    "no_landing": (
        "ab6002d3f0c98bd694ea4c1abb9d5891b65e9f0d009d229b93deabdf208bf243",
        "19a465a964430430622137f707f42a5b15c081c34d168e3f43b9ef8b06a69f1d",
    ),
    "captured_pdf": (
        "351ae28482d2777cf81925af817122b62ee13d2971981d987c1c3fe3876d01f3",
        "d9d6daa9a51a363622423c0f029b88b885d134f75a4b307ac8decd87e86cfa96",
    ),
    "not_captured": (
        "ea8b043dd93a499448e3138ad133e7b8dd561f08b4f7fdcb7bd387659e290e46",
        "85f019fe9e9317e2176d16a4b9f41f17d79602df0e47da6d844cc2fd2d05d8fe",
    ),
}
#: The v2 assessment of the plain Prop. 901 L on f350be01.
PROP_V2_SHA256 = "7d3014c648d1b052845dd685b71b79e1124b5dbd5752832642a590d12dd33dff"


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def body(publication_id: str, raw: bytes | None = None, when: datetime = WHEN) -> SourcePage:
    payload = raw if raw is not None else (FIXTURES / f"doc-{publication_id}.xml").read_bytes()
    return SourcePage(payload=payload, url=publication_url(publication_id), retrieved_at=when)


def given(
    publication_id: str = "inns-202425-142l", pdf_url: str | None = None
) -> StortingetEvidence:
    return StortingetEvidence(body(publication_id), publication_id, pdf_url)


def built(publication_id: str = "inns-202425-142l", pdf_url: str | None = None) -> VersionManifest:
    return build_version_manifest(given(publication_id, pdf_url))


def raw_of(manifest: VersionManifest) -> bytes:
    return manifest_text(manifest).encode()


def prop_evidence(case: str) -> PropEvidence:
    """The invented Prop. 901 L of each pinned case, built as on f350be01."""
    if case == "plain":
        return evidence()
    if case == "no_landing":
        return evidence(landing_page=None)
    link = f'<p>Se <a href="{PDF_URL.removeprefix("https://www.regjeringen.no")}">vedlegg</a> .</p>'
    linked = [*pages(1, 3, 4), with_body(2, link)]
    captures = (capture(PDF_URL, PDF),) if case == "captured_pdf" else ()
    return evidence(linked, captures=captures)


# --- Prop. L bytes unchanged -----------------------------------------------------------


@pytest.mark.parametrize("case", sorted(PROP_PINS))
def test_prop_manifests_keep_their_bytes(case: str) -> None:
    manifest = build_version_manifest(prop_evidence(case))
    assert (manifest.version_id, sha(raw_of(manifest))) == PROP_PINS[case]
    assert manifest.content.attachments.reader == "regjeringen-attachments/1"
    assert verify_version_manifest(raw_of(manifest), prop_evidence(case)) == manifest


def test_prop_v2_assessment_keeps_its_bytes() -> None:
    assert sha(assessment_text(assess_document_v2(evidence())).encode()) == PROP_V2_SHA256


# --- the manifest of one API body ------------------------------------------------------


@pytest.mark.parametrize("publication_id", SAMPLES)
def test_the_manifest_is_deterministic_and_rebuilds(publication_id: str) -> None:
    manifest = built(publication_id)
    raw = raw_of(manifest)
    assert raw == raw_of(built(publication_id))
    assert manifest.version_id == sha(canonical_text(manifest.content).encode())
    assert parse_version_manifest(raw) == manifest
    assert verify_version_manifest(raw, given(publication_id)) == manifest
    assert manifest.schema_version == 3


@pytest.mark.parametrize("publication_id", SAMPLES)
def test_the_content_names_the_storting_reader_and_extractor(publication_id: str) -> None:
    content = built(publication_id).content
    assert content.extractor_version == "stortinget-innst/1"
    assert content.attachments.reader == VEDLEGG_READER == "stortinget-vedlegg/1"
    assert content.document.document_type == "innst-l"
    assert content.document.source_document_id is None
    assert content.document.source_url == publication_url(publication_id)


@pytest.mark.parametrize("publication_id", SAMPLES)
def test_one_complete_body_is_a_verified_discovery(publication_id: str) -> None:
    attachments = built(publication_id).content.attachments
    digest = sha(body(publication_id).payload)
    assert attachments.discovery == "verified"
    assert [(p.role, p.chapter_number) for p in attachments.pages_required] == [
        ("api_document", None)
    ]
    assert [(p.role, p.raw_sha256) for p in attachments.pages_scanned] == [("api_document", digest)]
    assert attachments.gaps == () and attachments.renditions == ()


def test_provenance_records_the_body_url_digest_and_time() -> None:
    manifest = built()
    page = body("inns-202425-142l")
    assert {(p.url, p.raw_sha256, p.retrieved_at) for p in manifest.provenance.pages} == {
        (page.url, sha(page.payload), WHEN)
    }
    assert manifest.provenance.supporting == ()


def test_the_retrieval_time_is_outside_the_version_id() -> None:
    later = build_version_manifest(
        StortingetEvidence(body("inns-202425-142l", when=LATER), "inns-202425-142l")
    )
    assert later.version_id == built().version_id
    assert raw_of(later) != raw_of(built())


def test_a_changed_byte_changes_the_version_and_fails_verify() -> None:
    original = built()
    raw = body("inns-202425-142l").payload
    changed = raw.replace(b"justiskomiteen", b"justiskomiteeN", 1)
    assert changed != raw
    edited = StortingetEvidence(body("inns-202425-142l", changed), "inns-202425-142l")
    assert build_version_manifest(edited).version_id != original.version_id
    with pytest.raises(ForarbeiderRefusedError, match=RefusalReason.MANIFEST_INVALID.value):
        verify_version_manifest(raw_of(original), edited)


def test_a_body_whose_url_names_another_publication_is_refused() -> None:
    wrong = body("inns-202425-142l")._replace(url=publication_url("inns-202425-106l"))
    with pytest.raises(ForarbeiderRefusedError, match=RefusalReason.CONFLICTING_IDENTITY.value):
        build_version_manifest(StortingetEvidence(wrong, "inns-202425-142l"))


# --- vedlegg ---------------------------------------------------------------------------


def test_a_pdf_only_vedlegg_references_the_official_pdf_content_absent() -> None:
    manifest = built(pdf_url=OFFICIAL_PDF)
    (item,) = manifest.content.attachments.attachments
    assert item.url == OFFICIAL_PDF
    assert item.state is AttachmentState.CONTENT_NOT_IN_CORPUS
    assert item.state.value == "content_not_in_corpus"
    assert (item.raw_sha256, item.media_type) == (None, None)
    assert [(f.page_sha256, f.locator) for f in item.found_at] == [
        (sha(body("inns-202425-142l").payload), "Vedlegg[1]")
    ]
    assert manifest.source.attachments_expected == 1
    assert manifest.source.attachments_captured == 0
    assert all(r.detail != OFFICIAL_PDF for r in manifest.source.reasons)
    assert ("attachment_reference_only", "unknown", OFFICIAL_PDF) in {
        (r.code, r.effect.value, r.detail) for r in manifest.publication.reasons
    }
    assert verify_version_manifest(raw_of(manifest), given(pdf_url=OFFICIAL_PDF)) == manifest


def test_without_the_listing_pdf_the_reference_names_the_publication() -> None:
    (item,) = built().content.attachments.attachments
    assert item.url == publication_url("inns-202425-142l")
    assert item.state is AttachmentState.CONTENT_NOT_IN_CORPUS


def test_the_pdf_link_is_part_of_the_version() -> None:
    with_pdf = built(pdf_url=OFFICIAL_PDF)
    assert with_pdf.version_id != built().version_id
    with pytest.raises(ForarbeiderRefusedError, match=RefusalReason.MANIFEST_INVALID.value):
        verify_version_manifest(raw_of(with_pdf), given())


@pytest.mark.parametrize(
    "pdf_url",
    [
        OFFICIAL_PDF.replace("142l", "106l"),
        OFFICIAL_PDF.replace("https://www.stortinget.no", "https://example.org"),
        OFFICIAL_PDF.replace("https://", "http://"),
        OFFICIAL_PDF + "?x=1",
    ],
)
def test_a_pdf_link_not_of_this_innstilling_is_refused(pdf_url: str) -> None:
    with pytest.raises(ForarbeiderRefusedError, match=RefusalReason.INVALID_SOURCE_URL.value):
        built(pdf_url=pdf_url)


def test_inline_vedlegg_are_listed_their_content_not_published() -> None:
    manifest = built("inns-201617-004l")
    items = manifest.content.attachments.attachments
    assert [(i.url, i.state, i.found_at[0].locator) for i in items] == [
        (publication_url("inns-201617-004l"), AttachmentState.IN_SOURCE_NOT_PUBLISHED, loc)
        for loc in ("Vedlegg[1]", "Vedlegg[2]")
    ]
    assert manifest.source.attachments_expected == 2
    reasons = {(r.code, r.effect.value, r.detail) for r in manifest.publication.reasons}
    url = publication_url("inns-201617-004l")
    assert ("attachment_reference_only", "unknown", url) in reasons
    assert ("attachment_unpublishable", "incomplete", url) not in reasons


#: The one source reason every sample keeps: the signature block (``Signtab/Tbl``) is a
#: table gap, which blocks a Prop. L too. It is no vedlegg, and not decided here.
SIGNATURE_TABLE = {("table", "incomplete")}


@pytest.mark.parametrize("publication_id", SAMPLES)
def test_no_vedlegg_is_a_source_reason(publication_id: str) -> None:
    source = built(publication_id, OFFICIAL_PDF if "142l" in publication_id else None).source
    assert {(r.code, r.effect.value) for r in source.reasons} == SIGNATURE_TABLE
    assert [r.detail for r in source.reasons] == ["Sign[1]/Signtab[1]/Tbl[1]"]


def without_signature_table(publication_id: str) -> SourcePage:
    raw = body(publication_id).payload.decode()
    cut = re.sub(r"<Signtab[^>]*>.*?</Signtab>", "", raw, count=1, flags=re.S)
    assert cut != raw
    return body(publication_id, cut.encode())


@pytest.mark.parametrize(
    ("publication_id", "states"),
    [
        ("inns-202425-142l", [AttachmentState.CONTENT_NOT_IN_CORPUS]),
        ("inns-201617-004l", [AttachmentState.IN_SOURCE_NOT_PUBLISHED] * 2),
    ],
)
def test_vedlegg_never_keep_the_source_from_complete(
    publication_id: str, states: list[AttachmentState]
) -> None:
    manifest = build_version_manifest(
        StortingetEvidence(without_signature_table(publication_id), publication_id)
    )
    assert manifest.source.state is SourceState.SOURCE_COMPLETE
    assert manifest.source.reasons == ()
    assert [item.state for item in manifest.content.attachments.attachments] == states
    assert manifest.content.attachments.discovery == "verified"
    assert manifest.source.attachments_expected == len(states)


def test_an_attachment_gap_the_reader_does_not_list_still_counts() -> None:
    raw = without_signature_table("inns-202425-142l").payload.decode()
    marker = "</Kapittel>"
    nested = "<Vedlegg><VedlNr>Vedlegg</VedlNr><A>Oppdiktet.</A></Vedlegg>"
    changed = raw.replace(marker, nested + marker, 1).encode()
    manifest = build_version_manifest(
        StortingetEvidence(body("inns-202425-142l", changed), "inns-202425-142l")
    )
    assert manifest.source.state is not SourceState.SOURCE_COMPLETE


def test_an_innstilling_without_vedlegg_lists_none() -> None:
    manifest = built("inns-202425-106l")
    assert manifest.content.attachments.attachments == ()
    assert manifest.source.attachments_expected == 0


def test_a_vedlegg_below_the_top_level_leaves_discovery_unverified() -> None:
    raw = body("inns-202425-106l").payload.decode()
    marker = "</Kapittel>"
    assert marker in raw
    nested = "<Vedlegg><VedlNr>Vedlegg</VedlNr><A>Oppdiktet.</A></Vedlegg>"
    changed = raw.replace(marker, nested + marker, 1).encode()
    manifest = build_version_manifest(
        StortingetEvidence(body("inns-202425-106l", changed), "inns-202425-106l")
    )
    attachments = manifest.content.attachments
    assert attachments.discovery == "unverified"
    assert [g.code for g in attachments.gaps] == ["unknown_container"]
    assert manifest.source.attachments_expected is None
    assert manifest.source.state is not SourceState.SOURCE_COMPLETE


def test_storting_states_never_appear_under_the_government_reader() -> None:
    attachments = built().content.attachments.model_dump()
    with pytest.raises(ValidationError):
        VersionAttachments.model_validate({**attachments, "reader": "regjeringen-attachments/1"})


def test_a_government_capture_state_never_appears_under_the_storting_reader() -> None:
    attachments = built().content.attachments.model_dump()
    (item,) = attachments["attachments"]
    changed = {**attachments, "attachments": ({**item, "state": "not_captured"},)}
    with pytest.raises(ValidationError):
        VersionAttachments.model_validate(changed)


def test_the_reader_must_fit_the_extractor() -> None:
    manifest = built()
    content = manifest.content.model_dump()
    with pytest.raises(ValidationError):
        type(manifest.content).model_validate(
            {**content, "extractor_version": "regjeringen-span/1"}
        )


# --- FC5 bound to the version ----------------------------------------------------------


@pytest.mark.parametrize("publication_id", SAMPLES)
def test_the_assessment_is_a_v2_bound_to_the_version(publication_id: str) -> None:
    manifest = built(publication_id)
    assessment = assess_innstilling_v2(given(publication_id))
    assert isinstance(assessment, SpanAssessmentV2)
    assert assessment.version_id == manifest.version_id
    assert assessment.extraction_sha256 == manifest.provenance.extraction_sha256
    assert assessment.classification_sha256 == manifest.provenance.classification_sha256
    assert assessment.source_sha256s == (sha(body(publication_id).payload),)
    assert assessment.source_state == manifest.source.state.value
    assert assessment.authorship is not None
    assert assessment.authorship.source_provider == "data.stortinget.no"
    assert any(i.evidence is Evidence.COMMITTEE_AUTHORSHIP for i in assessment.entries)
    raw = assessment_text(assessment).encode()
    assert SpanAssessmentV2.model_validate_json(raw) == assessment
    assert raw == assessment_text(assess_innstilling_v2(given(publication_id))).encode()


def test_the_assessment_moves_with_the_pdf_link_version() -> None:
    assessment = assess_innstilling_v2(given(pdf_url=OFFICIAL_PDF))
    assert assessment.version_id == built(pdf_url=OFFICIAL_PDF).version_id
