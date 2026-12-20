"""An Innst. L through the simple publication path (#1373, D10 Innst. L draft C2-C7, C10, Q1, Q6).

Real Storting XML from ``tests/fixtures/stortinget``: Innst. 142 L (2024-2025),
its vedlegg in the PDF only, linked by the served case 100890, its votes and
Lovvedtak 34; Innst. 4 L (2016-2017), whose remarks a privacy detector hits.
The policy and every D10 binding are made up (``synthetic``); no key is real.
The rejected case is constructed from the served 100890 bodies by turning the
law vote and the Lovvedtak reference off: no such Storting record exists.
"""

import hashlib
import json
import re
from typing import Any

import pytest

from lovspor.forarbeider.corpus_render import NOT_LAW, _inline
from lovspor.forarbeider.document_models import Span
from lovspor.forarbeider.errors import RefusalReason
from lovspor.forarbeider.innst_publication import LinkingInput
from lovspor.forarbeider.policy_evaluation import (
    decision_text,
    evaluate_policy_v2,
    verify_decision_v2,
)
from lovspor.forarbeider.publication_policy import (
    PublicationPolicyV2,
    RightsRuleV2,
    policy_text,
)
from lovspor.forarbeider.publication_render import PUBLISHED_RENDERER, render_published
from lovspor.forarbeider.publication_render_innst import NOT_IN_CORPUS, SOURCE_TERMS
from lovspor.forarbeider.simple_publish import (
    D10Binding,
    Publishable,
    StagedDocument,
    check_publishable,
    render,
)
from lovspor.forarbeider.span_assessment import assessment_text
from lovspor.forarbeider.span_assessment_innst import assess_innstilling_v2
from lovspor.forarbeider.span_assessment_models import Evidence, RightsClass
from lovspor.forarbeider.stortinget_identity import publication_url
from lovspor.forarbeider.version_manifest import (
    StortingetEvidence,
    build_version_manifest,
    manifest_text,
)
from lovspor.forarbeider.version_release_models import PolicyReference
from lovspor.status_labels import INNST_NOT_FOLLOWED, INNST_NOTICE, is_notice, label_of, quoted
from tests.unit.test_forarbeider_innst_l_fc5 import committee_policy
from tests.unit.test_forarbeider_innst_l_fc6 import FIXTURES, OFFICIAL_PDF, given, sha
from tests.unit.test_forarbeider_policy_v2 import policy_v2
from tests.unit.test_forarbeider_simple_publish import RECORD, fake, refused_with

ID = "inns-202425-142l"
DOCUMENT = f"stortinget-{ID}"
TEXT = "e" * 64
API = publication_url(ID)
#: The case's typed reference gives the page scheme-relative; the file states it with https.
PAGE = (
    "https://www.stortinget.no/no/Saker-og-publikasjoner/Publikasjoner/Innstillinger"
    f"/Stortinget/2024-2025/{ID}/"
)
POLICY = PolicyReference(policy_id="p", policy_version=1, policy_sha256="f" * 64)
LINKING = LinkingInput(
    ((FIXTURES / "sak-100890.xml").read_bytes(),),
    ((FIXTURES / "voteringer-100890.xml").read_bytes(),),
    ((FIXTURES / "doc-vedtak-202425-034.xml").read_bytes(),),
)
_LAW_DECISION = re.compile(
    rb"\s*<publikasjon_referanse>(?:(?!</publikasjon_referanse>).)*?"
    rb"<type>lovvedtak</type>.*?</publikasjon_referanse>",
    re.DOTALL,
)
_LAW_VOTE = re.compile(rb"<vedtatt>true</vedtatt>(\s*<votering_id>24171</votering_id>)")


def innst_policy(**changes: Any) -> PublicationPolicyV2:
    """The committee's text and the draft law text of the tilråding, on the Storting source."""
    committee = committee_policy().rights_rules
    statute = RightsRuleV2(
        rights_class=RightsClass.STATUTE_TEXT, accepted_evidence=(Evidence.STRUCTURE,)
    )
    fields = {"rights_rules": (*committee, statute), "legal_assessment_sha256": RECORD}
    return committee_policy(**{**fields, **changes})


def innst_staged(
    source: StortingetEvidence,
    linking: LinkingInput | None = LINKING,
    policy: PublicationPolicyV2 | None = None,
) -> StagedDocument:
    chosen = policy or innst_policy()
    payload = source.body.payload
    return StagedDocument(
        manifest_text(build_version_manifest(source)).encode(),
        policy_text(chosen).encode(),
        decision_text(evaluate_policy_v2(source, chosen)).encode(),
        {sha(payload): payload},
        linking=linking,
    )


def innst_binding(source: StortingetEvidence) -> D10Binding:
    version = build_version_manifest(source).version_id
    document = f"stortinget-{source.publication_id}"
    return D10Binding(RECORD, TEXT, ((document, version),))


def checked(source: StortingetEvidence, linking: LinkingInput | None = LINKING) -> Publishable:
    return check_publishable(innst_staged(source, linking), RECORD, fake(innst_binding(source)))


def published(linking: LinkingInput | None = LINKING, pdf_url: str | None = OFFICIAL_PDF) -> str:
    return render(checked(given(ID, pdf_url), linking)).decode()


def front(text: str) -> dict[str, Any]:
    block = text.split("---\n")[1]
    pairs = (line.partition(": ") for line in block.strip().split("\n"))
    return {key: json.loads(value) for key, _, value in pairs}


def body_of(text: str) -> str:
    return text.split("\n---\n", 1)[1]


def rejected() -> LinkingInput:
    """100890 as if the law vote failed and no Lovvedtak existed: constructed, never served."""
    case, votes = LINKING.cases[0], LINKING.votes[0]
    assert _LAW_VOTE.search(votes) and _LAW_DECISION.search(case)
    failed = _LAW_VOTE.sub(rb"<vedtatt>false</vedtatt>\1", votes)
    return LinkingInput((_LAW_DECISION.sub(b"", case),), (failed,), ())


# --- FC7 reads an Innst. --------------------------------------------------------------


def test_fc7_reads_the_innst_through_the_committee_reading_and_its_manifest() -> None:
    source = given(ID, OFFICIAL_PDF)
    decision = evaluate_policy_v2(source, innst_policy())
    assessment = assess_innstilling_v2(source)
    assert decision.document_id == DOCUMENT
    assert decision.version_id == build_version_manifest(source).version_id
    assert (
        decision.assessment_sha256
        == hashlib.sha256(assessment_text(assessment).encode()).hexdigest()
    )
    assert decision.legal_assessment_sha256 == RECORD
    assert all(b.startswith(("entries_", "source_state:")) for b in decision.document.blockers)
    allowed = {e.entry_id for e in decision.entries if e.decision == "allow"}
    committee = {
        e.entry_id for e in assessment.entries if e.evidence is Evidence.COMMITTEE_AUTHORSHIP
    }
    assert committee and committee <= allowed
    (vedlegg,) = decision.attachments
    assert (vedlegg.url, vedlegg.decision, vedlegg.rule) == (
        OFFICIAL_PDF,
        "allow",
        "attachment:reference",
    )


def test_the_decision_record_is_reproduced_from_the_stored_body() -> None:
    staged = innst_staged(given(ID))
    decision = verify_decision_v2(staged.decision, given(ID), innst_policy())
    assert decision_text(decision).encode() == staged.decision


@pytest.mark.parametrize(
    "policy",
    [
        policy_v2(document_types=("innst-l",)),
        innst_policy(document_types=("prop-l",)),
    ],
    ids=["regjeringen-policy", "other-family"],
)
def test_a_policy_for_another_provider_or_family_does_not_apply(
    policy: PublicationPolicyV2,
) -> None:
    decision = evaluate_policy_v2(given(ID), policy)
    assert "policy_not_applicable" in decision.document.blockers
    with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
        check_publishable(
            innst_staged(given(ID), policy=policy), RECORD, fake(innst_binding(given(ID)))
        )
    assert "policy_not_applicable" in raised.value.detail


# --- the gate --------------------------------------------------------------------------


def test_a_privacy_hit_refuses_an_innst() -> None:
    source = given("inns-201617-004l")
    with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
        checked(source, None)
    assert raised.value.detail == "privacy"


def test_a_version_outside_the_d10_scope_is_refused() -> None:
    source = given(ID)
    other = D10Binding(RECORD, TEXT, ((DOCUMENT, "d" * 64),))
    with refused_with(RefusalReason.D10_OUT_OF_SCOPE):
        check_publishable(innst_staged(source), RECORD, fake(other))


def test_a_historical_marking_is_refused_for_an_innst() -> None:
    staged = innst_staged(given(ID))._replace(historical=(b"{}", b""))
    with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
        check_publishable(staged, RECORD, fake(innst_binding(given(ID))))
    assert raised.value.detail == "historical:innst-l"


def test_an_unreadable_linking_body_refuses_the_document() -> None:
    with refused_with(RefusalReason.INPUT_UNREADABLE):
        checked(given(ID), LinkingInput((b"<not-a-case/>",)))


@pytest.mark.parametrize("field", ["votes", "lovvedtak"])
def test_an_unreadable_staged_vote_or_lovvedtak_refuses_the_document(field: str) -> None:
    linking = LINKING._replace(**{field: (b"<broken",)})
    with refused_with(RefusalReason.INPUT_UNREADABLE):
        checked(given(ID), linking)


# --- the front matter ------------------------------------------------------------------


def test_the_front_matter_states_the_basis_the_terms_and_the_link() -> None:
    fields = front(published())
    assert (fields["basis"], fields["source_license"]) == ("åndsverkloven § 14", None)
    assert fields["source_terms"] == SOURCE_TERMS
    assert fields["source_terms"]["attribution"] == "Kilde: Stortinget"
    assert (fields["document_id"], fields["document_type"]) == (DOCUMENT, "innst-l")
    assert (fields["source_url"], fields["renderer"]) == (API, PUBLISHED_RENDERER)
    assert fields["parliamentary_case"] == 100890
    assert fields["committee"] == "justiskomiteen"
    assert fields["proposals"] and all(
        set(p) == {"kind", "citation", "url"} for p in fields["proposals"]
    )
    assert fields["law_decisions"] == [
        {"export_id": "vedtak-202425-034", "citation": "Lovvedtak 34 (2024\u20132025)"}
    ]
    adoption = fields["adoption"]
    assert {key: adoption[key] for key in ("state", "vote_ids", "references")} == {
        "state": "vedtatt",
        "vote_ids": [24171],
        "references": ["vedtak-202425-034"],
    }
    digests = {source["sha256"] for source in fields["link_sources"]}
    assert [source["kind"] for source in fields["link_sources"]] == [
        "sak",
        "voteringer",
        "lovvedtak",
    ]
    assert all(vote["source"] in digests for vote in adoption["votes"])
    assert all(entry["source"] in digests for entry in adoption["record"])
    assert not any("foedselsdato" in str(value) for value in fields.values())
    assert fields["amended_acts"] == ["LOV-1981-05-22-25", "LOV-2006-05-19-16"]
    assert fields["stortinget_page_url"] == PAGE
    assert fields["attachments"] == [{"number": 1, "title": None, "url": OFFICIAL_PDF}]
    assert fields["completeness"]["omissions"]


def test_nlod_is_never_the_basis_or_the_licence() -> None:
    for text in (published(), published(None)):
        fields = front(text)
        assert "NLOD" not in json.dumps([fields["basis"], fields["source_license"]])
        assert "NLOD" in fields["source_terms"]["terms"]
        assert [k for k, v in fields.items() if "NLOD" in json.dumps(v, ensure_ascii=False)] == [
            "source_terms"
        ]


def test_provenance_can_never_replace_the_source_terms() -> None:
    publishable = checked(given(ID))
    provenance = {
        "source_terms": "forged",
        "adoption": {"state": "vedtatt"},
        "completeness": publishable.completeness.model_dump(mode="json"),
    }
    text = render_published(publishable.extraction, "a" * 64, POLICY, provenance).decode()
    assert front(text)["source_terms"] == SOURCE_TERMS
    assert "forged" not in text


def test_an_innst_without_an_adoption_state_is_not_rendered() -> None:
    publishable = checked(given(ID))
    provenance = {"completeness": publishable.completeness.model_dump(mode="json")}
    for adoption in ({}, {"adoption": {"state": "adopted"}}, {"adoption": "vedtatt"}):
        with refused_with(RefusalReason.RENDER_UNSAFE):
            render_published(publishable.extraction, "a" * 64, POLICY, {**provenance, **adoption})


@pytest.mark.parametrize(
    "page",
    [
        PAGE.replace("www.stortinget.no", "example.org"),
        PAGE.removeprefix("https:"),
        f"{PAGE}> [x](javascript:alert(1))",
        ["not", "a", "string"],
    ],
)
def test_a_page_that_is_not_a_storting_innstillinger_page_is_not_rendered(page: object) -> None:
    publishable = checked(given(ID))
    provenance = {
        "adoption": {"state": "vedtatt"},
        "completeness": publishable.completeness.model_dump(mode="json"),
        "stortinget_page_url": page,
    }
    with refused_with(RefusalReason.RENDER_UNSAFE):
        render_published(publishable.extraction, "a" * 64, POLICY, provenance)


@pytest.mark.parametrize(
    "value", ["1967-06-22", "Wold", "Morten", "MOW", "Buskerud", "mann", "antall_for"]
)
def test_no_member_data_reaches_the_file(value: str) -> None:
    assert value not in "\n".join(
        f"{k}: {v}" for k, v in front(published()).items() if k != "title"
    )


# --- the body --------------------------------------------------------------------------


def test_the_notice_comes_first_then_the_attribution() -> None:
    lines = body_of(published()).split("\n")
    assert lines[:5] == [
        "",
        quoted(INNST_NOTICE),
        "",
        quoted(f"Kilde: Stortinget (data.stortinget.no), <{API}>, <{PAGE}>"),
        "",
    ]
    assert lines[5] == NOT_LAW
    assert quoted(INNST_NOT_FOLLOWED) not in lines
    assert is_notice(lines[1]) and label_of(lines[1]) is None


def test_the_notice_is_the_owner_decided_text() -> None:
    assert INNST_NOTICE == (
        "Dette dokumentet er en innstilling fra en stortingskomité, ikke vedtatt lov. "
        "Merknader og forslag uttrykker standpunktene til komiteen eller de medlemmene som er "
        "angitt i teksten. Stortingets endelige standpunkt må fastslås på grunnlag av vedtakene."
    )


def test_a_fraction_remark_keeps_its_speaker_words_verbatim() -> None:
    extraction = checked(given(ID)).extraction
    remarks = [
        entry.text
        for part in extraction.parts
        for entry in part.entries
        if isinstance(entry, Span) and entry.text.startswith("Komiteens flertall, medlemmene fra")
    ]
    text = published()
    assert remarks
    assert all(f"\n{_inline(remark)}\n" in text for remark in remarks)


def test_the_signature_table_is_an_extraction_marker_linked_to_the_api() -> None:
    text = published()
    assert f"[\\[innhold ikke gjengitt — se kilden\\]](<{API}>)" in text
    assert "Source: <" + API + ">" in text


def test_the_pdf_only_vedlegg_is_a_reference_whose_content_is_not_here() -> None:
    text = published()
    assert text.endswith(f"\n## Vedlegg\n\n1. [Vedlegg 1](<{OFFICIAL_PDF}>): {NOT_IN_CORPUS}.\n")
    assert "Vedlegg finnes kun i PDF" not in text


def test_without_the_listing_pdf_the_vedlegg_points_at_the_api_body() -> None:
    text = published(pdf_url=None)
    assert text.endswith(f"1. [Vedlegg 1](<{API}>): {NOT_IN_CORPUS}.\n")


# --- adoption (C5, C10) ----------------------------------------------------------------


def test_without_linking_the_innst_is_published_undetermined() -> None:
    text = published(None)
    fields = front(text)
    assert fields["adoption"] == {
        "state": "ikke fastslått",
        "vote_ids": [],
        "references": [],
        "votes": [],
        "record": [],
    }
    assert fields["link_sources"] == []
    assert (fields["parliamentary_case"], fields["proposals"], fields["law_decisions"]) == (
        None,
        [],
        [],
    )
    assert fields["committee"] == "justiskomiteen"
    assert fields["stortinget_page_url"] is None
    assert quoted(INNST_NOT_FOLLOWED) not in text
    assert PAGE not in text


def test_a_rejected_recommendation_carries_the_not_followed_label() -> None:
    text = published(rejected())
    assert front(text)["adoption"]["state"] == "ikke fulgt"
    lines = body_of(text).split("\n")
    assert lines[:7] == [
        "",
        quoted(INNST_NOTICE),
        "",
        quoted(INNST_NOT_FOLLOWED),
        "",
        quoted(f"Kilde: Stortinget (data.stortinget.no), <{API}>, <{PAGE}>"),
        "",
    ]
    assert label_of(lines[3]) == INNST_NOT_FOLLOWED


def test_publishing_is_deterministic() -> None:
    assert published() == published()
    assert published(None) == published(None)
