"""FC5 for an Innst. L: the committee's own text (#1373).

Real Storting XML from ``tests/fixtures/stortinget``; the hearing quotations
are constructed, inserted into a real document, because no sample quotes a
hearing submission. The Prop. L path is pinned by the digests it had before
this path existed (measured on ab4d9d0c), so nothing there moved.
"""

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from lovspor.forarbeider.document_extract import extract_document
from lovspor.forarbeider.document_models import DocumentExtraction, Span
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.publication_policy import (
    PolicyProvenance,
    PublicationPolicyV2,
    RightsRuleV2,
)
from lovspor.forarbeider.span_assessment import assess_document, assess_document_v2, assessment_text
from lovspor.forarbeider.span_assessment_innst import (
    COMMITTEE_SPAN_RULES,
    InnstillingAssessment,
    assess_innstilling,
    committee_authorship,
)
from lovspor.forarbeider.span_assessment_models import (
    AUTHORSHIP_RULE_COMMITTEE,
    DocumentAuthorship,
    EntryAssessment,
    Evidence,
    RightsClass,
    SpanAssessment,
    SpanAssessmentV2,
)
from lovspor.forarbeider.stortinget_extract import extract_innstilling
from tests.unit.forarbeider_version_support import evidence, pages, with_body

FIXTURES = Path(__file__).parents[1] / "fixtures" / "stortinget"
WHEN = datetime(2026, 12, 18, 12, tzinfo=UTC)
SAMPLES = ("inns-202425-142l", "inns-202425-106l", "inns-201617-004l")
COMMITTEE = (RightsClass.OFFICIAL_TEXT, Evidence.COMMITTEE_AUTHORSHIP)
STATUTE = (RightsClass.STATUTE_TEXT, Evidence.STRUCTURE)
NEVER_CLEARED = {RightsClass.UNKNOWN, RightsClass.THIRD_PARTY_WORK}

#: Prop. L assessments measured on ab4d9d0c, before the Innst. L path: v1 and v2 of the
#: invented Prop. 901 L, plain and with a fraction-like remark in chapter 2.
PROP_PINS = {
    ("plain", 1): "c84953ac45965bfe4e4992dcbe3ee06ccb588e96970b4e0a1fa497e95db70eba",
    ("plain", 2): "7d3014c648d1b052845dd685b71b79e1124b5dbd5752832642a590d12dd33dff",
    ("remark", 1): "18047c1046cef17e8b4474f529af62d256611e2c1a628bca515aa2a326a47f61",
    ("remark", 2): "0333fb77dceb6858f25c92534fb20c91edb9fe4060bc5ea60476f10fa9b07ff5",
}
PROP_REMARK = (
    "<p>Departementet foreslår at fristen forlenges.</p>"
    "<p>Komiteens flertall, medlemmene fra A og B, mener noe.</p>"
)
MERKNADER = "<Tittel>Komiteens merknader</Tittel>"


def payload(publication_id: str) -> bytes:
    return (FIXTURES / f"doc-{publication_id}.xml").read_bytes()


def extract(
    publication_id: str = "inns-202425-142l", raw: bytes | None = None
) -> DocumentExtraction:
    return extract_innstilling(raw or payload(publication_id), publication_id, WHEN)


def assessed(publication_id: str = "inns-202425-142l") -> dict[str, tuple[Span, EntryAssessment]]:
    return paired(extract(publication_id))


def paired(extraction: DocumentExtraction) -> dict[str, tuple[Span, EntryAssessment]]:
    """Each span by its id, with its assessment."""
    found = {item.entry_id: item for item in assess_innstilling(extraction).entries}
    return {
        entry.id: (entry, found[entry.id])
        for part in extraction.parts
        for entry in part.entries
        if isinstance(entry, Span)
    }


def verdict(item: EntryAssessment) -> tuple[RightsClass, Evidence]:
    return item.rights, item.evidence


def by_text(
    pairs: dict[str, tuple[Span, EntryAssessment]], start: str
) -> tuple[Span, EntryAssessment]:
    (only,) = [pair for pair in pairs.values() if pair[0].text.startswith(start)]
    return only


def with_remarks(xml: str) -> dict[str, tuple[Span, EntryAssessment]]:
    """The 142l assessment with ``xml`` inserted at the start of "Komiteens merknader"."""
    raw = payload("inns-202425-142l").decode()
    assert MERKNADER in raw
    return paired(extract(raw=raw.replace(MERKNADER, MERKNADER + xml, 1).encode()))


# --- authorship ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("publication_id", "body"),
    [
        ("inns-202425-142l", "justiskomiteen"),
        ("inns-202425-106l", "Stortingets presidentskap"),
        ("inns-201617-004l", "finanskomiteen"),
    ],
)
def test_the_committee_is_proved_by_doktit_and_ingress(publication_id: str, body: str) -> None:
    authorship = committee_authorship(extract(publication_id))
    assert authorship is not None
    assert authorship.model_dump() == {
        "family": "innst-l",
        "source_provider": "data.stortinget.no",
        "committee": body,
        "proved_by": ("doktit", "ingress"),
        "rule": AUTHORSHIP_RULE_COMMITTEE,
    }
    assert AUTHORSHIP_RULE_COMMITTEE == "stortinget-committee-authorship/1"


def test_an_ingress_naming_another_body_proves_no_committee() -> None:
    raw = (
        payload("inns-202425-142l")
        .decode()
        .replace("Innstilling fra justiskomiteen om", "Innstilling fra finanskomiteen om", 1)
    )
    extraction = extract(raw=raw.encode())
    assert committee_authorship(extraction) is None
    entries = assess_innstilling(extraction).entries
    assert {item.rights for item in entries} == {RightsClass.UNKNOWN}
    assert any("committee_unproved" in item.rights_reasons for item in entries)


def test_a_doktit_without_a_committee_proves_none() -> None:
    raw = payload("inns-202425-142l").decode()
    assert "\nfra justiskomiteen</Doktit>" in raw
    raw = raw.replace("\nfra justiskomiteen</Doktit>", "</Doktit>", 1)
    assert committee_authorship(extract(raw=raw.encode())) is None


def test_a_prop_extraction_is_refused_and_has_no_committee() -> None:
    prop = extract_document(pages(1, 2, 3, 4))
    assert committee_authorship(prop) is None
    with pytest.raises(ForarbeiderRefusedError) as caught:
        assess_innstilling(prop)
    assert caught.value.reason is RefusalReason.UNSUPPORTED_DOCUMENT_TYPE


@pytest.mark.parametrize(
    "fields",
    [
        {"source_provider": "data.stortinget.no", "ministry": "Testdepartementet"},
        {"committee": "justiskomiteen"},
        {"family": "prop-l", "source_provider": "data.stortinget.no", "committee": "x"},
        {
            "source_provider": "data.stortinget.no",
            "committee": "x",
            "rule": "regjeringen-proposition-authorship/1",
        },
    ],
)
def test_an_authorship_block_fits_exactly_one_provider(fields: dict[str, Any]) -> None:
    base: dict[str, Any] = {"family": "innst-l", "proved_by": ("doktit", "ingress")}
    base |= {"rule": AUTHORSHIP_RULE_COMMITTEE} if "rule" not in fields else {}
    with pytest.raises(ValidationError):
        DocumentAuthorship.model_validate({**base, **fields})


# --- committee text ------------------------------------------------------------------


def test_a_fraction_remark_is_the_committees_text_with_its_speaker_words_intact() -> None:
    span, item = by_text(assessed(), "Komiteens flertall, medlemmene fra Arbeiderpartiet")
    assert verdict(item) == COMMITTEE
    assert item.rights_reasons == ("committee_text", "marked_speaker")
    assert span.speaker is not None and span.text.startswith(span.speaker)
    assert item.text_sha256 == hashlib.sha256(span.text.encode()).hexdigest()


@pytest.mark.parametrize(
    "speaker",
    ["Komiteen", "Flertallet", "Komiteens medlemmer fra Høyre og Senterpartiet", "Disse medlemmer"],
)
def test_every_marked_speaker_is_the_committees_text(speaker: str) -> None:
    found = [(s, i) for s, i in assessed().values() if s.speaker == speaker]
    assert found
    assert {verdict(item) for _, item in found} == {COMMITTEE}
    assert all(span.text.startswith(speaker) for span, _ in found)


def test_a_flertallet_back_reference_is_the_committees_text() -> None:
    span, item = by_text(assessed(), "Flertallet viser videre til brev")
    assert (span.speaker, verdict(item)) == ("Flertallet", COMMITTEE)


def test_a_speaker_named_in_plain_text_is_the_committees_text() -> None:
    span, item = by_text(assessed("inns-202425-106l"), "På denne bakgrunn fremmer dette medlem")
    assert span.speaker is None
    assert verdict(item) == COMMITTEE
    assert item.rights_reasons == ("committee_text", "chapter_text")


def test_the_front_matter_summary_and_headings_are_the_committees_text() -> None:
    pairs = assessed()
    for start, place in [
        ("Innstilling til Stortinget fra justiskomiteen", "front_matter"),
        ("Innstilling fra justiskomiteen om", "front_matter"),
        ("Sammendrag", "heading"),
        ("Regjeringen har opprettet en permanent kommisjon", "chapter_text"),
    ]:
        _, item = by_text(pairs, start)
        assert (verdict(item), item.rights_reasons) == (COMMITTEE, ("committee_text", place))


def test_minority_proposals_and_their_fra_are_the_committees_text() -> None:
    pairs = assessed()
    for start, place in [
        ("Sosialistisk Venstreparti, Venstre", "proposers"),
        ("Forslag fra Sosialistisk Venstreparti og Venstre:", "minority_proposal"),
        ("Stortinget ber regjeringen utvide mandatet", "minority_proposal"),
    ]:
        _, item = by_text(pairs, start)
        assert (verdict(item), item.rights_reasons) == (COMMITTEE, ("committee_text", place))


def test_a_fractions_quoted_proposal_is_the_committees_text() -> None:
    _, item = by_text(assessed(), "«Stortinget ber regjeringen utvide mandatet")
    assert verdict(item) == COMMITTEE


def test_the_tilraading_is_the_committees_text_and_its_law_text_statute() -> None:
    pairs = assessed()
    _, recommendation = by_text(pairs, "Komiteens tilråding fremmes av en samlet komité")
    assert verdict(recommendation) == COMMITTEE
    assert recommendation.rights_reasons == ("committee_text", "tilraading")
    law = [(s, i) for s, i in pairs.values() if "VedtakTilLov[" in s.locator]
    assert len(law) > 40
    assert {verdict(item) for _, item in law} == {STATUTE}
    assert {item.rights_reasons for _, item in law} == {("draft_decision_law_text",)}
    # The majority's proposal in its remarks quotes the same law text: there it is its own.
    same = [(s, i) for s, i in pairs.values() if s.text.startswith("Enhver kan uten hinder")]
    in_law = {"VedtakTilLov[" in span.locator: verdict(item) for span, item in same}
    assert in_law == {True: STATUTE, False: COMMITTEE}


@pytest.mark.parametrize("publication_id", SAMPLES)
def test_no_real_span_is_third_party_and_law_text_is_statute(publication_id: str) -> None:
    pairs = assessed(publication_id)
    classes = {verdict(item) for _, item in pairs.values()}
    assert RightsClass.THIRD_PARTY_WORK not in {rights for rights, _ in classes}
    for span, item in pairs.values():
        assert ("VedtakTilLov[" in span.locator) == (verdict(item) == STATUTE)


def test_a_sitat_of_unproved_origin_is_unknown() -> None:
    span, item = by_text(assessed(), "«En full informasjonstilgang")
    assert span.quote_group is not None
    assert verdict(item) == (RightsClass.UNKNOWN, Evidence.INSUFFICIENT)
    assert item.rights_reasons == ("quotation_origin_unproved",)
    assert len(item.evidence_entries) == 1


# --- hearing submissions and other quotations ----------------------------------------


def test_a_quoted_hearing_submission_is_third_party_work() -> None:
    pairs = with_remarks(
        "<A>Komiteen viser til høringsinnspillet fra Eksempelforeningen, som skriver:</A>"
        "<A>«Vi mener at fristen er altfor kort for de fleste av våre medlemmer.</A>"
        "<A>Den bør derfor forlenges til minst seks måneder.»</A>"
        "<A>Komiteen deler ikke dette synet.</A>"
    )
    intro, intro_item = by_text(pairs, "Komiteen viser til høringsinnspillet")
    assert verdict(intro_item) == COMMITTEE
    for start in ("«Vi mener at fristen", "Den bør derfor forlenges"):
        _, item = by_text(pairs, start)
        assert verdict(item) == (RightsClass.THIRD_PARTY_WORK, Evidence.STATED_ATTRIBUTION)
        assert item.evidence_entries == (intro.id,)
    _, after = by_text(pairs, "Komiteen deler ikke dette synet.")
    assert verdict(after) == COMMITTEE


def test_straight_quoted_hearing_submission_carries_across_paragraphs() -> None:
    pairs = with_remarks(
        "<A>Eksempelforeningen skriver i sitt høringssvar:</A>"
        '<A>"Vi mener at fristen er for kort.</A>'
        '<A>Den bør derfor forlenges."</A>'
        "<A>Komiteen deler ikke dette synet.</A>"
    )
    intro, _ = by_text(pairs, "Eksempelforeningen skriver i sitt høringssvar:")
    for start in ('"Vi mener at fristen', "Den bør derfor forlenges"):
        _, item = by_text(pairs, start)
        assert verdict(item) == (RightsClass.THIRD_PARTY_WORK, Evidence.STATED_ATTRIBUTION)
        assert item.evidence_entries == (intro.id,)
    _, after = by_text(pairs, "Komiteen deler ikke dette synet.")
    assert verdict(after) == COMMITTEE


def test_a_sitat_from_a_hearing_answer_is_third_party_work() -> None:
    pairs = with_remarks(
        "<A>Eksempelforeningen skriver i sitt høringssvar:</A>"
        "<Sitat><A>«Forslaget vil gi store kostnader for små virksomheter.»</A></Sitat>"
    )
    _, item = by_text(pairs, "«Forslaget vil gi store kostnader")
    assert verdict(item) == (RightsClass.THIRD_PARTY_WORK, Evidence.STATED_ATTRIBUTION)
    assert item.rights_reasons == ("quotation", "hearing_submission")


def test_an_inline_hearing_quotation_is_third_party_work() -> None:
    pairs = with_remarks(
        "<A>Disse medlemmer merker seg at Eksempelforeningen i høringssvaret skriver at "
        "«forslaget vil gi store kostnader for små virksomheter i hele landet».</A>"
    )
    _, item = by_text(pairs, "Disse medlemmer merker seg at Eksempelforeningen")
    assert verdict(item) == (RightsClass.THIRD_PARTY_WORK, Evidence.TEXTUAL_MARKER)


@pytest.mark.parametrize(
    "xml",
    [
        "<A>Disse medlemmer viser til at Eksempelforeningen skriver "
        "«forslaget vil gi store kostnader for små virksomheter i hele landet».</A>",
        "<A>Eksempelforeningen skrev i et brev til komiteen:</A>"
        "<A>«Forslaget vil gi store kostnader for små virksomheter.»</A>",
    ],
)
def test_a_quotation_of_a_named_writer_is_unknown(xml: str) -> None:
    pairs = with_remarks(xml)
    quoted = [i for s, i in pairs.values() if "kostnader for små" in s.text]
    assert quoted
    assert {verdict(item) for item in quoted} == {(RightsClass.UNKNOWN, Evidence.INSUFFICIENT)}


def test_a_paraphrased_hearing_answer_stays_the_committees_text() -> None:
    _, item = by_text(assessed(), "Disse medlemmer viser til høringssvaret fra Politijuristene")
    assert verdict(item) == COMMITTEE


@pytest.mark.parametrize("publication_id", SAMPLES)
def test_gaps_are_unknown(publication_id: str) -> None:
    extraction = extract(publication_id)
    spans = {e.id for part in extraction.parts for e in part.entries if isinstance(e, Span)}
    gaps = [i for i in assess_innstilling(extraction).entries if i.entry_id not in spans]
    assert gaps
    assert all(item.entry == "gap" and item.rights is RightsClass.UNKNOWN for item in gaps)


# --- the record, the schema and the policy -------------------------------------------


@pytest.mark.parametrize("publication_id", SAMPLES)
def test_the_assessment_is_deterministic_and_covers_every_entry(publication_id: str) -> None:
    first, second = (
        assess_innstilling(extract(publication_id)),
        assess_innstilling(extract(publication_id)),
    )
    assert isinstance(first, InnstillingAssessment)
    assert first == second
    assert first.rules == COMMITTEE_SPAN_RULES == "stortinget-committee-spans/1"
    extraction = extract(publication_id)
    ids = [e.id for part in extraction.parts for e in part.entries] + [
        g.id for g in extraction.gaps
    ]
    assert [item.entry_id for item in first.entries] == ids


def test_committee_evidence_exists_only_in_schema_2_with_the_committee_rule() -> None:
    result = assess_innstilling(extract())
    fields: dict[str, Any] = {
        "document_id": "stortinget-inns-202425-142l",
        "version_id": "0" * 64,
        "extraction_sha256": "1" * 64,
        "classification_sha256": "2" * 64,
        "source_sha256s": tuple({i.source_sha256 for i in result.entries if i.source_sha256}),
        "source_state": "unknown",
        "entries": result.entries,
    }
    assert SpanAssessmentV2(**fields, authorship=result.authorship).authorship == result.authorship
    with pytest.raises(ValidationError, match="committee_authorship"):
        SpanAssessment(**fields)
    with pytest.raises(ValidationError, match="committee_authorship"):
        SpanAssessmentV2(**fields, authorship=None)
    prop = assess_document_v2(evidence(pages(1, 2, 3, 4))).authorship
    with pytest.raises(ValidationError, match="another authorship rule"):
        SpanAssessmentV2(**fields, authorship=prop)


@pytest.mark.parametrize(
    "rights_class", [c for c in RightsClass if c is not RightsClass.OFFICIAL_TEXT]
)
def test_the_policy_refuses_committee_authorship_for_any_class_but_official_text(
    rights_class: RightsClass,
) -> None:
    with pytest.raises(ValidationError):
        RightsRuleV2(
            rights_class=rights_class,
            accepted_evidence=(Evidence.COMMITTEE_AUTHORSHIP,),
            legal_basis="aandsverkloven_14_1",
        )


def committee_policy(**changes: Any) -> PublicationPolicyV2:
    rule = RightsRuleV2(
        rights_class=RightsClass.OFFICIAL_TEXT,
        accepted_evidence=(Evidence.COMMITTEE_AUTHORSHIP,),
        legal_basis="aandsverkloven_14_1",
    )
    fields: dict[str, Any] = {
        "policy_id": "synthetic-innst",
        "policy_version": 1,
        "source_provider": "data.stortinget.no",
        "document_types": ("innst-l",),
        "rights_rules": (rule,),
        "attachment_rules": (),
        "legal_assessment_sha256": "a" * 64,
        "provenance": PolicyProvenance(
            drafted_by="synthetic test", drafted_on=datetime(2100, 1, 1).date(), basis=("#1373",)
        ),
    }
    return PublicationPolicyV2.model_validate({**fields, **changes})


def test_committee_authorship_needs_its_basis_its_assessment_and_the_storting_source() -> None:
    assert committee_policy().source_provider == "data.stortinget.no"
    with pytest.raises(ValidationError, match="aandsverkloven_14_1"):
        RightsRuleV2(
            rights_class=RightsClass.OFFICIAL_TEXT,
            accepted_evidence=(Evidence.COMMITTEE_AUTHORSHIP,),
        )
    with pytest.raises(ValidationError, match="legal_assessment_sha256"):
        committee_policy(legal_assessment_sha256=None)
    with pytest.raises(ValidationError, match="data.stortinget.no"):
        committee_policy(source_provider="regjeringen.no", document_types=("prop-l",))


def test_nothing_never_cleared_is_committee_text() -> None:
    for publication_id in SAMPLES:
        for item in assess_innstilling(extract(publication_id)).entries:
            if item.rights in NEVER_CLEARED:
                assert item.evidence is not Evidence.COMMITTEE_AUTHORSHIP


# --- Prop. L is untouched ------------------------------------------------------------


@pytest.mark.parametrize("schema", [1, 2])
@pytest.mark.parametrize("body", ["plain", "remark"])
def test_prop_l_assessment_bytes_are_unchanged(body: str, schema: int) -> None:
    given = pages(1, 2, 3, 4) if body == "plain" else [*pages(1, 3, 4), with_body(2, PROP_REMARK)]
    assess = assess_document if schema == 1 else assess_document_v2
    raw = assessment_text(assess(evidence(given))).encode()
    assert hashlib.sha256(raw).hexdigest() == PROP_PINS[(body, schema)]
    assert Evidence.COMMITTEE_AUTHORSHIP.value not in raw.decode()
    assert '"committee"' not in raw.decode()


def test_a_fraction_remark_in_a_prop_is_still_not_the_ministrys() -> None:
    given = [*pages(1, 3, 4), with_body(2, PROP_REMARK)]
    texts = {
        e.id: e.text
        for part in extract_document(given).parts
        for e in part.entries
        if isinstance(e, Span)
    }
    (item,) = [
        i
        for i in assess_document_v2(evidence(given)).entries
        if texts.get(i.entry_id, "").startswith("Komiteens flertall")
    ]
    assert item.evidence not in {
        Evidence.OFFICIAL_DOCUMENT_AUTHORSHIP,
        Evidence.COMMITTEE_AUTHORSHIP,
    }


def test_a_straight_quotation_closed_in_its_paragraph_carries_nothing() -> None:
    pairs = with_remarks(
        "<A>Eksempelforeningen skriver i sitt høringssvar:</A>"
        '<A>"Vi mener at fristen er for kort."</A>'
        "<A>Komiteen deler ikke dette synet.</A>"
    )
    _, quoted = by_text(pairs, '"Vi mener at fristen')
    assert verdict(quoted) == (RightsClass.THIRD_PARTY_WORK, Evidence.STATED_ATTRIBUTION)
    _, after = by_text(pairs, "Komiteen deler ikke dette synet.")
    assert verdict(after) == COMMITTEE


@pytest.mark.parametrize(
    "body",
    [
        "energi- og miljøkomiteen",
        "kirke-, utdannings- og forskningskomiteen",
        "utenriks- og forsvarskomiteen",
        "næringskomiteen",
    ],
)
def test_a_committee_name_with_joined_parts_is_proved(body: str) -> None:
    raw = payload("inns-202425-142l").decode()
    raw = raw.replace("\nfra justiskomiteen</Doktit>", f"\nfra {body}</Doktit>", 1)
    raw = raw.replace("Innstilling fra justiskomiteen om", f"Innstilling fra {body} om", 1)
    authorship = committee_authorship(extract(raw=raw.encode()))
    assert authorship is not None
    assert authorship.committee == body


def test_a_majoritys_own_proposal_after_foreslar_is_the_committees_text() -> None:
    pairs = with_remarks(
        '<A><Uth Type="Sperret">Flertallet</Uth> foreslår:</A>'
        "<A>«Stortinget ber regjeringen utrede en ny ordning for eksempelfrister.»</A>"
    )
    _, item = by_text(pairs, "«Stortinget ber regjeringen utrede")
    assert verdict(item) == COMMITTEE


@pytest.mark.parametrize("hearing", ["komiteens høring", "åpen høring", "åpne høringen"])
def test_the_committees_own_hearing_does_not_make_a_quotation_third_party(hearing: str) -> None:
    pairs = with_remarks(
        f"<A>Komiteen viser til {hearing} og til proposisjonen, der det heter:</A>"
        "<Sitat><A>Departementet foreslår at fristen forlenges til seks måneder.</A></Sitat>"
    )
    _, item = by_text(pairs, "Departementet foreslår at fristen")
    assert item.rights is not RightsClass.THIRD_PARTY_WORK


def test_a_hearing_answer_is_still_third_party_work() -> None:
    pairs = with_remarks(
        "<A>Eksempelforeningen skriver i sitt høringssvar:</A>"
        "<Sitat><A>Vi mener at fristen er for kort og bør forlenges.</A></Sitat>"
    )
    _, item = by_text(pairs, "Vi mener at fristen er for kort")
    assert verdict(item) == (RightsClass.THIRD_PARTY_WORK, Evidence.STATED_ATTRIBUTION)
