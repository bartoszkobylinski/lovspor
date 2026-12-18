"""#1311: the simple publication path's gate and bytes, behind the D10 seam.

Synthetic pages only (the invented Prop. 901 L). Every D10 binding here is
made up by a stand-in verifier: no key or signature is involved. The A3
verifier and the command are tested in ``test_forarbeider_simple_d10.py``.
"""

import hashlib
from typing import Any

import pytest

from lovspor import __version__
from lovspor.forarbeider.document_extract import SourcePage
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.policy_evaluation import decision_text, evaluate_policy_v2
from lovspor.forarbeider.publication_policy import PublicationPolicyV2, policy_text
from lovspor.forarbeider.publication_render import PUBLISHED_RENDERER, render_published
from lovspor.forarbeider.simple_publish import (
    PUBLICATION_PATH,
    D10Binding,
    D10Request,
    D10Verifier,
    StagedDocument,
    check_publishable,
    render,
)
from lovspor.forarbeider.version_manifest import Evidence, build_version_manifest, manifest_text
from lovspor.forarbeider.version_release_models import PolicyReference
from tests.unit.forarbeider_version_support import (
    PDF_URL,
    evidence,
    landing,
    pages,
    with_body,
)
from tests.unit.test_forarbeider_policy_evaluation import renamed
from tests.unit.test_forarbeider_policy_v2 import ASSESSMENT, policy_v2

RECORD = ASSESSMENT
TEXT = "e" * 64
DOCUMENT = "regjeringen-9000001"


def clean_evidence(given: list[SourcePage] | None = None) -> Evidence:
    """A version FC7 v2 allows whole: every chapter titled as a statute proposal."""
    chosen = [renamed(page) for page in (given or pages())]
    return evidence(chosen, landing_page=renamed(landing()))


def staged(source: Evidence, policy: PublicationPolicyV2 | None = None) -> StagedDocument:
    chosen = policy or policy_v2()
    decision = evaluate_policy_v2(source, chosen)
    raws = [page.payload for page in (*source.pages, *source.captures)]
    raws += [] if source.landing is None else [source.landing.payload]
    return StagedDocument(
        manifest_text(build_version_manifest(source)).encode(),
        policy_text(chosen).encode(),
        decision_text(decision).encode(),
        {hashlib.sha256(raw).hexdigest(): raw for raw in raws},
    )


def binding(source: Evidence, **changes: Any) -> D10Binding:
    version = build_version_manifest(source).version_id
    fields = {
        "record_sha256": RECORD,
        "assessment_text_sha256": TEXT,
        "documents": ((DOCUMENT, version),),
    }
    return D10Binding(**{**fields, **changes})


def fake(answer: D10Binding) -> D10Verifier:
    """A stand-in for the A3 verifier: it answers ``answer`` whatever it is asked."""
    return lambda _: answer


def refused_with(reason: RefusalReason) -> Any:
    return pytest.raises(ForarbeiderRefusedError, match=reason.value)


# --- the gate ---------------------------------------------------------------------


def test_a_complete_allowed_bound_version_is_publishable() -> None:
    source = clean_evidence()
    checked = check_publishable(staged(source), RECORD, fake(binding(source)))
    assert checked.decision.document_id == DOCUMENT
    assert checked.manifest.version_id == binding(source).documents[0][1]


def test_an_incomplete_source_is_refused() -> None:
    source = clean_evidence(pages(1, 2, 3))
    with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
        check_publishable(staged(source), RECORD, fake(binding(source)))
    assert raised.value.detail == "source_state:source_incomplete"


def test_a_decision_bound_to_another_assessment_is_refused() -> None:
    source = clean_evidence()
    other = fake(binding(source, record_sha256="c" * 64))
    with refused_with(RefusalReason.D10_MISMATCH):
        check_publishable(staged(source), "c" * 64, other)


def test_a_version_outside_the_d10_scope_is_refused() -> None:
    source = clean_evidence()
    for documents in (((DOCUMENT, "d" * 64),), (("regjeringen-1", "d" * 64),), ()):
        with refused_with(RefusalReason.D10_OUT_OF_SCOPE):
            check_publishable(staged(source), RECORD, fake(binding(source, documents=documents)))


def test_a_privacy_hit_is_refused_as_privacy() -> None:
    body = "<p>Departementet varsler oppdiktet@example.invalid.</p>"
    source = clean_evidence([*pages(1, 3, 4), with_body(2, body)])
    with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
        check_publishable(staged(source), RECORD, fake(binding(source)))
    assert raised.value.detail == "privacy"


def test_an_annex_fc7_does_not_allow_is_omitted_not_refused() -> None:
    """Owner decision 2026-12-15 (C11): what FC7 does not allow is omitted with a marker;
    until then these two annex entries refused the document as ``fc7:entries_unresolved:2``."""
    source = evidence(pages(), landing_page=landing())
    checked = check_publishable(staged(source), RECORD, fake(binding(source)))
    assert checked.decision.document.blockers == ("entries_unresolved:2",)
    (annex,) = checked.completeness.omissions
    assert (annex.part, annex.location, annex.reason) == (f"{DOCUMENT}-ch4", "part", "rights")


def test_an_uncaptured_attachment_is_still_refused() -> None:
    link = f'<p>Se <a href="{PDF_URL.removeprefix("https://www.regjeringen.no")}">vedlegg</a>.</p>'
    source = clean_evidence([*pages(1, 3, 4), with_body(2, link)])
    with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
        check_publishable(staged(source), RECORD, fake(binding(source)))
    assert raised.value.detail == "source_state:source_incomplete"


def test_a_document_blocker_fc7_names_is_still_refused() -> None:
    source = clean_evidence()
    given = staged(source, policy_v2(document_types=("otprp",)))
    with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
        check_publishable(given, RECORD, fake(binding(source)))
    assert raised.value.detail == "fc7:policy_not_applicable"


def test_a_decision_not_reproduced_from_the_evidence_is_refused() -> None:
    source = clean_evidence()
    given = staged(source)
    other = policy_text(policy_v2(policy_id="other-policy")).encode()
    with refused_with(RefusalReason.SCHEMA_INVALID):
        check_publishable(given._replace(policy=other), RECORD, fake(binding(source)))


def test_a_missing_source_is_refused() -> None:
    source = clean_evidence()
    given = staged(source)
    kept = dict(list(given.sources.items())[1:])
    with refused_with(RefusalReason.INPUT_UNREADABLE):
        check_publishable(given._replace(sources=kept), RECORD, fake(binding(source)))


# --- the D10 seam -----------------------------------------------------------------


def test_a_verifier_answering_for_another_record_is_refused() -> None:
    source = clean_evidence()
    other = fake(binding(source, record_sha256="e" * 64))
    with refused_with(RefusalReason.D10_UNVERIFIED):
        check_publishable(staged(source), RECORD, other)


def test_the_verifier_is_asked_about_the_reproduced_version() -> None:
    source = clean_evidence()
    asked: list[D10Request] = []

    def verifier(request: D10Request) -> D10Binding:
        asked.append(request)
        return binding(source)

    checked = check_publishable(staged(source), RECORD, verifier)
    (request,) = asked
    assert request.record_sha256 == RECORD
    assert request.decision == checked.decision
    assert request.policy == staged(source).policy
    assert build_version_manifest(request.evidence) == checked.manifest


# --- the bytes --------------------------------------------------------------------


def test_front_matter_carries_what_a_later_attestation_rechecks() -> None:
    source = clean_evidence()
    checked = check_publishable(staged(source), RECORD, fake(binding(source)))
    text = render(checked).decode()
    front = text.split("---")[1]
    assert f'd10_record_sha256: "{RECORD}"' in front
    assert f'd10_assessment_text_sha256: "{TEXT}"' in front
    assert "d10_assessment_sha256" not in front
    assert "historical" not in front
    assert f'engine_version: "{__version__}"' in front
    assert f'publication_path: "{PUBLICATION_PATH}"' in front
    assert 'basis: "åndsverkloven § 14"' in front
    assert "source_license: null" in front
    sources = sorted(hashlib.sha256(page.payload).hexdigest() for page in source.pages)
    assert all(digest in front for digest in sources)
    assert "Forslag til lov om d" not in text


def test_rendering_is_deterministic() -> None:
    source = clean_evidence()
    first = render(check_publishable(staged(source), RECORD, fake(binding(source))))
    assert render(check_publishable(staged(source), RECORD, fake(binding(source)))) == first


def test_provenance_never_replaces_a_fixed_front_matter_field() -> None:
    checked = check_publishable(staged(clean_evidence()), RECORD, fake(binding(clean_evidence())))
    policy = PolicyReference(policy_id="p", policy_version=1, policy_sha256="f" * 64)
    completeness = checked.completeness.model_dump(mode="json")
    forged = {
        "basis": "forged",
        "source_license": "forged",
        "renderer": "forged",
        "extra": 1,
        "completeness": completeness,
    }
    text = render_published(checked.extraction, "a" * 64, policy, forged).decode()
    assert "forged" not in text
    assert "extra: 1" in text
    assert f'renderer: "{PUBLISHED_RENDERER}"' in text
    plain = render_published(checked.extraction, "a" * 64, policy, {"completeness": completeness})
    assert text.replace("extra: 1\n", "").encode() == plain
