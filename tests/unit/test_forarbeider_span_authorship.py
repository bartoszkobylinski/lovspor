"""FC5 A1: positive evidence of official document authorship (#1257).

Synthetic pages only: the invented Prop. 901 L, whose ministry both page
sources state as "Testdepartementet". Every sentence below is invented.
``default_rule`` stays non-evidence; the new evidence is given only where
rules 1-7 did not decide, for a verified issuing ministry, and only to spans
whose every attribution resolves to that ministry or is neutral.
"""

import hashlib

import pytest
from pydantic import ValidationError

from lovspor.forarbeider.document_extract import SourcePage, extract_document
from lovspor.forarbeider.document_models import Span
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.span_assessment import (
    assess_document,
    assess_document_v2,
    assessment_text,
    parse_assessment,
    parse_assessment_v2,
    verify_assessment,
    verify_assessment_v2,
)
from lovspor.forarbeider.span_assessment_models import (
    EntryAssessment,
    Evidence,
    RightsClass,
    SpanAssessment,
    SpanAssessmentV2,
)
from lovspor.forarbeider.span_authorship import heading_kind
from lovspor.forarbeider.version_manifest import build_version_manifest
from tests.unit.forarbeider_version_support import evidence, pages, with_body

AUTHORED = (RightsClass.OFFICIAL_TEXT, Evidence.OFFICIAL_DOCUMENT_AUTHORSHIP)
DEFAULT = (RightsClass.OFFICIAL_TEXT, Evidence.DEFAULT_RULE)

#: v1 bytes on unchanged main (6c8faf92 line, before A1): pinned, never moved by A1.
V1_ASSESSMENT_SHA256 = "c84953ac45965bfe4e4992dcbe3ee06ccb588e96970b4e0a1fa497e95db70eba"
VERSION_ID = "e4aaa5fe02213c7bd29b466864ca5a96aed7c2196ed920cf46edd7ff6d2476bd"
EXTRACTION_SHA256 = "cfe5c799e6eedd49a267db3dfd1c1f0eb3cb393383ba232705106e476fabb6f7"
CLASSIFICATION_SHA256 = "613457d0e472b9ebb2845029099b29e2b3801b7720b5e984abae75556b70cc79"


def edited(page: SourcePage, old: str, new: str) -> SourcePage:
    text = page.payload.decode()
    assert old in text
    return page._replace(payload=text.replace(old, new).encode())


def chapter_two(body: str, edit: tuple[str, str] | None = None) -> dict[str, EntryAssessment]:
    """The v2 assessment of chapter 2's spans, keyed by their (invented) text."""
    given = [*pages(1, 3, 4), with_body(2, body)]
    if edit is not None:
        given = [edited(page, *edit) for page in given]
    texts = {
        entry.id: entry.text
        for part in extract_document(given).parts
        for entry in part.entries
        if isinstance(entry, Span)
    }
    assessment = assess_document_v2(evidence(given))
    return {texts[i.entry_id]: i for i in assessment.entries if i.entry_id in texts}


def verdict_of(body: str, edit: tuple[str, str] | None = None) -> tuple[RightsClass, Evidence]:
    found = chapter_two(f"<p>{body}</p>", edit)
    return found[body].rights, found[body].evidence


# --- own authority, neutral description -> official_document_authorship ----------


@pytest.mark.parametrize(
    "sentence",
    [
        "Departementet foreslår at fristen forlenges.",
        "For bakgrunnen viser departementet til Prop. 900 L (2099-2100).",
        "Testdepartementet foreslår at fristen forlenges.",
        "Regjeringen har foreslått at fristen forlenges.",
        "Lovforslaget har ikke vært på høring fordi dette anses åpenbart unødvendig.",
        "At Deres Majestet godkjenner og skriver under et framlagt forslag.",
        "Stortinget vedtok ordningen i desember 2099.",
        "Testdepartementet satte ned en arbeidsgruppe med medlemmer fra Testtilsynet.",
        "Testdepartementet tilrår at forslaget fremmes.",
        "Det foreslås at fristen forlenges.",
        "tilrår:",
        "Stortinget blir bedt om å gjøre vedtak til lov.",
        "Departementet vurderer det som lite sannsynlig at fristen blir for kort.",
        "Noen endringer er ment å bidra til å klargjøre loven.",
        "Formålet er at bestemmelsene i større grad støtter opp om lovens formål.",
        "Videre mener departementet at fristen bør forlenges.",
        "Oppdiktet Samvirkelag SA",
    ],
)
def test_the_verified_ministry_or_a_neutral_description_is_official_authorship(
    sentence: str,
) -> None:
    assert verdict_of(sentence) == AUTHORED


# --- other authorities, third parties, ambiguity -> default_rule (fail closed) ----


@pytest.mark.parametrize(
    "sentence",
    [
        "Videre mener Finansdepartementet at fristen bør forlenges.",
        "I tillegg påpeker Nærings- og fiskeridepartementet at fristen er kort.",
        "Både departementene mener at fristen er kort.",
        "Videre mener Finans Norge at fristen er kort.",
        "Arbeidsgruppen skrev at fristen var kort.",
        "Utvalget mente at fristen var kort.",
        "Høringsinstansene mener at fristen er kort.",
        "Flere støtter forslaget.",
        "De mener at fristen er kort.",
        "Det er kommet høringsuttalelser om fristen.",
        "Forslaget omtales som «en frist som er alt for kort for de fleste aktørene i markedet».",
        "Arbeidsgruppen la til grunn at fristen var kort.",
        "Når det gjaldt fristen, drøftet utvalget flere modeller.",
        "For det første pekte arbeidsgruppen på at fristen var kort.",
        "Departementet viser til at arbeidsgruppen sier at fristen er kort.",
        "Testforeningen har stilt spørsmål ved om fristen er lang nok.",
        "Medlemmene fra Testtilsynet hadde videre følgende merknad.",
        "Arbeidsgruppens øvrige medlemmer konkluderte ikke.",
        "Av utvalgets rapport gikk det fram at fristen var kort.",
        "Det er vurdert om fristen bør forlenges.",
        "For å belyse effektene ba arbeidsgruppen Testforeningen om bistand.",
        "Testforeningen har bedt om at fristen forlenges.",
        # independent review of fd0d770d: coordination and non-subject self-words
        "Testtilsynet og departementet mener at fristen er kort.",
        "Både Testforeningen og regjeringen mener at fristen er kort.",
        "Testtilsynet, som departementet, mener at fristen er kort.",
        "Som departementet mener Testtilsynet at fristen er kort.",
        "Videre mener departementet og Testtilsynet at fristen er kort.",
        "Testtilsynet har i sitt brev til departementet uttalt at fristen er kort.",
        # self-references with a qualifier are not this Government
        "Den svenske regjeringen har foreslått at fristen forlenges.",
        "Det svenske departementet mener at fristen er kort.",
        # attribution without a verb of saying, and unlisted verbs
        "Ifølge Testtilsynet bør fristen forlenges.",
        "Etter Testtilsynets vurdering bør fristen forlenges.",
        "Testtilsynets syn er at fristen er kort.",
        "Departementet deler Testtilsynets oppfatning om fristen.",
        "Departementet er enig i arbeidsgruppens forslag.",
        "Testtilsynet konstaterer at fristen er kort.",
        "Testforeningen går inn for at fristen forlenges.",
        "Testforeningen slutter seg til forslaget.",
        "Testforeningen er kritisk til fristen.",
        "Testforeningen tar til orde for en lengre frist.",
        "Det heter: \u201cReglene er uklare og bør endres for å sikre bedre vern for alle.\u201d",
        # independent re-review of ff50e79d: passives, verbs, nouns, labels
        "Forslaget støttes av Testtilsynet.",
        "Dette anbefales av Testforeningen.",
        "I utredningen foreslås det at fristen forlenges.",
        "Testtilsynet anser fristen som kort.",
        "Testforeningen frykter at fristen blir for kort.",
        "Testforeningen ønsker en lengre frist.",
        "Testtilsynet kritiserer fristen.",
        "Testforeningen etterspør en lengre frist.",
        "Testforeningen innvender at fristen er kort.",
        "Testforeningen har uttrykt bekymring for fristen.",
        "Testforeningen er bekymret for fristen.",
        "Testforeningen kom til at fristen er kort.",
        "Testforeningene er enige i at fristen er kort.",
        "Etter Testtilsynets mening bør fristen forlenges.",
        "Testtilsynets mer utførlige vurdering er at fristen er kort.",
        "Departementet viser til Testforeningens brev, der det heter at fristen er kort.",
        "Testtilsynet: reglene er uklare og bør endres.",
    ],
)
def test_attribution_away_from_the_verified_ministry_stays_default_rule(sentence: str) -> None:
    assert verdict_of(sentence) == DEFAULT


def test_rules_one_to_seven_keep_precedence() -> None:
    found = chapter_two(
        "<p>Departementet viser til uttalelsen:</p><blockquote><p>Sitert tekst.</p></blockquote>"
        "<p>Advokatforeningen mener forslaget går for langt.</p>"
        "<p>Foto: Oppdiktet Fotograf</p>"
    )
    assert found["Advokatforeningen mener forslaget går for langt."].rights is (
        RightsClass.ATTRIBUTED_STATEMENT
    )
    assert found["Foto: Oppdiktet Fotograf"].rights is RightsClass.THIRD_PARTY_WORK
    assert found["Sitert tekst."].evidence is not Evidence.OFFICIAL_DOCUMENT_AUTHORSHIP


def test_a_consultation_section_keeps_default_rule() -> None:
    found = chapter_two("<h2>2.2 Høringsinstansenes syn</h2><p>Forslaget får bred støtte.</p>")
    assert (
        found["Forslaget får bred støtte."].rights,
        found["Forslaget får bred støtte."].evidence,
    ) == DEFAULT


def test_a_section_reporting_a_body_keeps_default_rule_until_the_ministry_section() -> None:
    found = chapter_two(
        "<h2>2.1 Arbeidsgruppens utredning</h2><h3>2.1.1 Frister</h3>"
        "<p>Fristen bør være kort.</p>"
        "<h2>2.2 Departementets vurdering</h2><p>Fristen forlenges med ett år.</p>"
    )
    item, after = found["Fristen bør være kort."], found["Fristen forlenges med ett år."]
    assert (item.rights, item.evidence) == DEFAULT
    assert (after.rights, after.evidence) == AUTHORED


@pytest.mark.parametrize(
    ("heading", "kind"),
    [
        ("1 Hovedinnholdet i proposisjonen", "evaluative"),
        ("2 Bakgrunn for lovforslaget", "own"),
        ("3.2 Gjeldende rett", "own"),
        ("3.5 Departementets vurdering", "evaluative"),
        ("4 Økonomiske og administrative konsekvenser", "evaluative"),
        ("10 Merknader til de enkelte bestemmelsene", "evaluative"),
        ("Tilråding", "evaluative"),
        ("3.3 Arbeidsgruppens utredning", "reported"),
        ("3.4 Høringsinstansenes syn", "reported"),
        ("2.2 Høringen", "reported"),
        ("Høringssvarene", "reported"),
        ("Innspill i høringen", "reported"),
        ("Lovutvalgets forslag", "reported"),
        ("Kommisjonens vurdering", "reported"),
        ("Komiteens merknader", "reported"),
        ("Testtilsynets syn", "reported"),
        ("3 Bufferfond", "topical"),
        ("Departementets oppsummering av innspillene", "topical"),
        ("Regjeringens og partenes avtale", "topical"),
        ("Regjeringens samarbeid med partene", "topical"),
        ("4.2 Utredningens forslag", "reported"),
        ("3.3.1 Nedbygging av buffer", "topical"),
    ],
)
def test_heading_kinds(heading: str, kind: str) -> None:
    assert heading_kind(heading) == kind


def test_a_topic_under_an_expository_heading_gives_no_authorship() -> None:
    found = chapter_two("<h2>2.1 Innspill fra partene</h2><p>Fristen er kort.</p>")
    assert (found["Fristen er kort."].rights, found["Fristen er kort."].evidence) == DEFAULT


def test_a_topic_under_an_evaluative_heading_inherits_it() -> None:
    edit = ("2 Bakgrunn", "2 Departementets vurdering")
    found = chapter_two("<h2>2.1 Frister</h2><p>Fristen forlenges med ett år.</p>", edit)
    item = found["Fristen forlenges med ett år."]
    assert (item.rights, item.evidence) == AUTHORED


def test_a_topical_chapter_without_an_own_heading_gives_no_authorship() -> None:
    edit = ("2 Bakgrunn", "2 Frister")
    assert verdict_of("Fristen forlenges med ett år.", edit) == DEFAULT


# --- document conditions -----------------------------------------------------------


def test_a_ministry_stated_by_one_source_only_gives_no_authorship() -> None:
    edit = ('<meta name="DC.Creator" content="Testdepartementet">', "")
    assert verdict_of("Departementet foreslår at fristen forlenges.", edit) == DEFAULT


def test_the_ministry_must_be_the_same_on_every_page() -> None:
    given = [*pages(1, 3, 4), with_body(2, "<p>Departementet foreslår endringer.</p>")]
    given[0] = edited(
        edited(given[0], 'content="Testdepartementet"', 'content="Annetdepartementet"'),
        ">Testdepartementet</a>",
        ">Annetdepartementet</a>",
    )
    assessment = assess_document_v2(evidence(given))
    assert assessment.authorship is None
    assert Evidence.OFFICIAL_DOCUMENT_AUTHORSHIP not in {i.evidence for i in assessment.entries}


def test_the_authorship_block_names_its_facts() -> None:
    assessment = assess_document_v2(evidence(pages(1, 2, 3, 4)))
    assert assessment.authorship is not None
    assert assessment.authorship.model_dump() == {
        "family": "prop-l",
        "source_provider": "regjeringen.no",
        "ministry": "Testdepartementet",
        "proved_by": ("content_owner", "dc_creator"),
        "rule": "regjeringen-proposition-authorship/1",
    }


def test_an_annex_part_never_gets_authorship() -> None:
    assessment = assess_document_v2(evidence(pages(1, 2, 3, 4)))
    annex = [i for i in assessment.entries if i.part_id and i.part_id.endswith("-ch4")]
    assert annex and all(i.evidence is not Evidence.OFFICIAL_DOCUMENT_AUTHORSHIP for i in annex)


# --- compatibility: v1 bytes, FC6 identities, parsing ------------------------------


def test_v1_assessment_bytes_are_unchanged() -> None:
    raw = assessment_text(assess_document(evidence(pages(1, 2, 3, 4)))).encode()
    assert hashlib.sha256(raw).hexdigest() == V1_ASSESSMENT_SHA256
    assert Evidence.OFFICIAL_DOCUMENT_AUTHORSHIP.value not in raw.decode()


def test_fc6_identities_are_unchanged_and_shared_by_both_versions() -> None:
    source = evidence(pages(1, 2, 3, 4))
    manifest = build_version_manifest(source)
    assert (
        manifest.version_id,
        manifest.provenance.extraction_sha256,
        manifest.provenance.classification_sha256,
    ) == (VERSION_ID, EXTRACTION_SHA256, CLASSIFICATION_SHA256)
    v2 = assess_document_v2(source)
    assert (v2.version_id, v2.extraction_sha256, v2.classification_sha256) == (
        VERSION_ID,
        EXTRACTION_SHA256,
        CLASSIFICATION_SHA256,
    )


def test_v2_round_trips_and_verifies_against_its_evidence() -> None:
    source = evidence(pages(1, 2, 3, 4))
    raw = assessment_text(assess_document_v2(source)).encode()
    parsed = parse_assessment_v2(raw)
    assert isinstance(parsed, SpanAssessmentV2)
    assert (parsed.schema_version, parsed.assessment_version) == (2, "span-assessment/2")
    assert verify_assessment_v2(raw, source) == parsed


def test_each_schema_has_its_own_parser() -> None:
    source = evidence(pages(1, 2, 3, 4))
    v1 = assessment_text(assess_document(source)).encode()
    v2 = assessment_text(assess_document_v2(source)).encode()
    for parse, other in ((parse_assessment, v2), (parse_assessment_v2, v1)):
        with pytest.raises(ForarbeiderRefusedError) as raised:
            parse(other)
        assert raised.value.reason is RefusalReason.SCHEMA_INVALID


def test_a_v1_record_is_never_verified_by_the_v2_rules() -> None:
    source = evidence(pages(1, 2, 3, 4))
    v1 = assessment_text(assess_document(source)).encode()
    with pytest.raises(ForarbeiderRefusedError):
        verify_assessment_v2(v1, source)


def test_v1_still_verifies_against_its_evidence() -> None:
    source = evidence(pages(1, 2, 3, 4))
    raw = assessment_text(assess_document(source)).encode()
    assert verify_assessment(raw, source).schema_version == 1


def test_a_v1_record_cannot_carry_the_new_evidence() -> None:
    v2 = assess_document_v2(evidence(pages(1, 2, 3, 4)))
    assert any(i.evidence is Evidence.OFFICIAL_DOCUMENT_AUTHORSHIP for i in v2.entries)
    fields = v2.model_dump(exclude={"authorship", "schema_version", "assessment_version"})
    with pytest.raises(ValidationError, match="span-assessment/2"):
        SpanAssessment.model_validate(fields)
