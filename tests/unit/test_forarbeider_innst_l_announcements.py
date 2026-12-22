"""Rule verified-quotation/2: a statute quotation proved by its announced wording only (#1391, D).

The Innst. are the real Innst. 257 L (2016-2017) and 296 L (2019-2020) from
``tests/fixtures/stortinget``. The Lovtidend members are constructed in the
archive's shape (``tests/fixtures/lovtidend-quotations``, README there) and
packed into an archive of the pinned name in each test. lovverk's versions are
the constructed ones of ``tests/fixtures/lovverk-quotations``: none covers the
signature date unless a test says so, so rule 1 fails and rule 2 is asked.
"""

import hashlib
import io
import re
import tarfile
from datetime import date
from pathlib import Path

import pytest

import lovspor.forarbeider.quotation_announcements as reader
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.innst_stage_commands import INNST_RULES_V2
from lovspor.forarbeider.policy_evaluation import evaluate_policy_v2
from lovspor.forarbeider.quotation_announcement_models import (
    ARCHIVE_NAME,
    ORIGIN_RULE,
    AnnouncedUnit,
    AnnouncementProof,
    AnnouncementSources,
    announcements_text,
    parse_announcements,
)
from lovspor.forarbeider.quotation_announcements import (
    AnnouncementRequest,
    ArchivePin,
    gather_announcements,
)
from lovspor.forarbeider.quotation_models import QuotationProof, QuotationSources
from lovspor.forarbeider.quotation_verify import quote_context, verify_quotation
from lovspor.forarbeider.span_assessment_innst import assess_innstilling
from lovspor.forarbeider.span_assessment_models import EntryAssessment, Evidence, RightsClass
from lovspor.forarbeider.version_manifest import StortingetEvidence, build_version_manifest
from lovspor.legaltime.archive import INDEX_VERSION
from lovspor.mcp_forarbeider_innst import ORIGIN_RULE as SERVED_ORIGIN_RULE
from lovspor.status_labels import announcement_citation, origin_label, origin_label_of
from tests.unit.test_forarbeider_innst_l_fc5 import extract
from tests.unit.test_forarbeider_innst_l_fc6 import body
from tests.unit.test_forarbeider_innst_l_quotations import (
    DOCUMENT,
    ID,
    MISTYPED_QUOTE,
    STATUTE_QUOTE,
    _policy,
    sources,
    version,
)

MEMBERS = Path(__file__).parents[1] / "fixtures" / "lovtidend-quotations"
NML, BIOTL = "lov/2009-06-19-100", "lov/2003-12-05-100"
NML_MEMBER, BIOTL_MEMBER = "lti/2009/nl-20090619-100.xml", "lti/2003/nl-20031205-100.xml"
#: Naturmangfoldloven § 5 first ledd, quoted after "naturmangfoldloven § 5 som sier:".
SECTION_5_QUOTE = f"{DOCUMENT}-ch3/region/27"
BIOTL_ID = "inns-201920-296l"
BIOTL_QUOTE = f"stortinget-{BIOTL_ID}-ch2/region/43"
NML_LABEL = (
    "Sitatets ordlyd er verifisert mot lovteksten kunngjort i Norsk Lovtidend"
    " (lov 19. juni 2009 nr. 100). Det er ikke verifisert at denne ordlyden var gjeldende"
    " på tidspunktet for innstillingen."
)
STATUTE = (RightsClass.STATUTE_TEXT, Evidence.VERIFIED_QUOTATION)
UNKNOWN = (RightsClass.UNKNOWN, Evidence.INSUFFICIENT)


def member(name: str) -> bytes:
    return (MEMBERS / Path(name).name).read_bytes()


def packed(path: Path, members: dict[str, bytes]) -> ArchivePin:
    """An archive at ``path`` holding ``members``, pinned to its own sha256."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(path, "w:bz2") as tar:
        for name, payload in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
    return ArchivePin(path, hashlib.sha256(path.read_bytes()).hexdigest())


def fixture_members(**extra: bytes) -> dict[str, bytes]:
    return {NML_MEMBER: member(NML_MEMBER), BIOTL_MEMBER: member(BIOTL_MEMBER), **extra}


def announced(
    tmp_path: Path,
    members: dict[str, bytes] | None = None,
    wanted: tuple[tuple[str, frozenset[str]], ...] = ((NML, frozenset({"5", "18"})),),
    document_id: str = DOCUMENT,
) -> AnnouncementSources:
    pin = packed(tmp_path / "pins" / ARCHIVE_NAME, members or fixture_members())
    return gather_announcements(AnnouncementRequest(document_id, wanted, pin, tmp_path / "cache"))


def read(
    given: QuotationSources, announcements: AnnouncementSources | None, publication: str = ID
) -> dict[str, EntryAssessment]:
    found = assess_innstilling(extract(publication), given, announcements)
    return {item.entry_id: item for item in found.entries}


def pair(item: EntryAssessment) -> tuple[RightsClass, Evidence]:
    return item.rights, item.evidence


def later() -> QuotationSources:
    """lovverk's nml version in force from 2017-06-16 only: rule 1 cannot prove 2017-04-19."""
    return sources(version("nml-2017.md"))


def amending(refid: str, changes: str, payload: str, published: str = "2016-01-15 14:00") -> bytes:
    """A constructed amending law: ``Endrer`` lists ``changes``, part I holds ``payload``."""
    text = member(NML_MEMBER).decode()
    head, _, _ = text.partition('<main class="documentBody"')
    head = re.sub(r"lov/2009-06-19-100", refid, head)
    head = re.sub(r"LOV-2009-06-19-100", f"LOV-{refid.removeprefix('lov/')}", head)
    head = re.sub(r'<dd class="changesToDocuments"><ul>.*?</ul>', changes, head)
    head = head.replace("2009-06-19 16:45", published)
    main = (
        '<main class="documentBody" id="dokument"><h1>Konstruert endringslov</h1>'
        '<section class="section"><h2>I</h2><article class="defaultP">I lov 19. juni 2009 nr.'
        " 100 gjøres følgende endring:</article>"
        f'<article class="change">{payload}</article></section></main></body></html>'
    )
    return (head + main).encode()


def future(label: str, heading: str, *ledd: str) -> str:
    """A whole provision as an amending law prints it, "§ N skal lyde:"."""
    paragraphs = "".join(f'<article class="legalP">{text}</article>' for text in ledd)
    return (
        f'<article class="futureLegalArticle" data-name="§{label}"><h4 class="legalArticleHeader">'
        f'<span class="legalArticleValue">§ {label}</span>. <span class="legalArticleTitle">'
        f"{heading}</span></h4>{paragraphs}</article>"
    )


def changes(*acts: str) -> str:
    items = "".join(f"<li>{act}</li>" for act in acts)
    return f'<dd class="changesToDocuments"><ul>{items}</ul>'


SECTION_5_FIRST = (
    "Målet er at artene og deres genetiske mangfold ivaretas på lang sikt og at artene "
    "forekommer i levedyktige bestander i sine naturlige utbredelsesområder. Så langt det er "
    "nødvendig for å nå dette målet ivaretas også artenes økologiske funksjonsområder og de "
    "øvrige økologiske betingelsene som de er avhengige av."
)


# --- the reader over legal time's archive index ----------------------------------------


def test_the_reader_takes_each_provision_as_its_one_announcement_prints_it(
    tmp_path: Path,
) -> None:
    found = announced(tmp_path)
    assert found.archive == ARCHIVE_NAME
    assert found.index_version == INDEX_VERSION
    assert [(u.section, u.role, u.member, u.announcement) for u in found.units] == [
        ("18", "enacting", NML_MEMBER, NML),
        ("5", "enacting", NML_MEMBER, NML),
    ]
    section_18 = found.units[0]
    assert section_18.member_sha256 == hashlib.sha256(member(NML_MEMBER)).hexdigest()
    assert section_18.published_on == date(2009, 6, 19)
    assert section_18.text.split("\n")[0] == (
        "§ 18. (annet uttak av vilt og lakse- og innlandsfisk etter vurdering av myndighetene)"
    )
    assert len(section_18.text.split("\n")) == 5
    assert parse_announcements(announcements_text(found).encode()) == found


def test_units_are_cached_per_archive_index_and_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = announced(tmp_path)
    cached = sorted(p.relative_to(tmp_path / "cache") for p in (tmp_path / "cache").rglob("*.json"))
    assert Path(first.archive_sha256, INDEX_VERSION, "quotation-announcements-1",
                "lov_2009-06-19-100.json") in cached  # fmt: skip

    def unread(*_: object) -> None:
        raise AssertionError("a cached act was read again")

    monkeypatch.setattr(reader, "read_members", unread)
    assert announced(tmp_path) == first


def test_a_member_amending_the_act_alone_gives_its_whole_provisions(tmp_path: Path) -> None:
    payload = future("19", "(konstruert)", "Konstruert ny paragraf som endringsloven gir.")
    law = amending("lov/2016-01-15-1", changes(NML), payload)
    found = announced(
        tmp_path,
        fixture_members(**{"lti/2016/nl-20160115-001.xml": law}),
        ((NML, frozenset({"19"})),),
    )
    ((unit,),) = [found.units]
    assert (unit.role, unit.announcement, unit.section) == ("amending", "lov/2016-01-15-1", "19")


def test_a_member_amending_several_acts_is_never_read_for_a_unit(tmp_path: Path) -> None:
    payload = future("19", "(konstruert)", "Konstruert ny paragraf som endringsloven gir.")
    law = amending("lov/2016-01-15-1", changes(NML, BIOTL), payload)
    found = announced(
        tmp_path,
        fixture_members(**{"lti/2016/nl-20160115-001.xml": law}),
        ((NML, frozenset({"19"})),),
    )
    assert found.units == ()


def test_the_current_year_archive_is_refused(tmp_path: Path) -> None:
    pin = packed(tmp_path / "lovtidend-avd1-2026.tar.bz2", fixture_members())
    request = AnnouncementRequest(DOCUMENT, ((NML, frozenset({"18"})),), pin, tmp_path / "c")
    with pytest.raises(ForarbeiderRefusedError) as raised:
        gather_announcements(request)
    assert raised.value.reason is RefusalReason.INPUT_UNREADABLE


def test_an_archive_holding_a_member_of_2026_is_refused(tmp_path: Path) -> None:
    members = fixture_members(**{"lti/2026/nl-20260101-001.xml": member(NML_MEMBER)})
    with pytest.raises(ForarbeiderRefusedError, match="outside 2001-2025"):
        announced(tmp_path, members)


def test_an_archive_that_is_not_the_pinned_one_is_refused(tmp_path: Path) -> None:
    pin = packed(tmp_path / ARCHIVE_NAME, fixture_members())
    request = AnnouncementRequest(
        DOCUMENT, ((NML, frozenset({"18"})),), pin._replace(sha256="0" * 64), tmp_path / "c"
    )
    with pytest.raises(ForarbeiderRefusedError) as raised:
        gather_announcements(request)
    assert raised.value.reason is RefusalReason.CONFLICTING_IDENTITY


# --- the rule: the analysis's results reproduced --------------------------------------


def test_nml_18_first_to_third_ledd_is_proved_by_its_announced_wording(tmp_path: Path) -> None:
    """Innst. 257 L chapter 2: lovverk has no version of 2017-04-19, the enactment has it."""
    found = read(later(), announced(tmp_path))
    assert {pair(found[i]) for i in STATUTE_QUOTE} == {STATUTE}
    proof = found[STATUTE_QUOTE[0]].quotation
    assert isinstance(proof, AnnouncementProof)
    assert proof.model_dump(mode="json") == {
        "rule": ORIGIN_RULE,
        "kind": "statute_announcement",
        "source_document_id": "nl-20090619-100",
        "locator": "§ 18",
        "announcement": NML,
        "role": "enacting",
        "archive": ARCHIVE_NAME,
        "archive_sha256": proof.archive_sha256,
        "member": NML_MEMBER,
        "member_sha256": hashlib.sha256(member(NML_MEMBER)).hexdigest(),
        "index_version": INDEX_VERSION,
        "reader_version": "quotation-announcements/1",
        "source_text_sha256": proof.source_text_sha256,
        "valid_on": None,
        "in_force_claim": False,
        "match": "partial",
        "attribution": {
            "source": "Norsk Lovtidend avd. I",
            "provider": "Lovdata",
            "licence": "NLOD 2.0",
        },
    }
    assert found[STATUTE_QUOTE[0]].rights_reasons == ("quotation", "verified_statute_announcement")
    assert {found[i].quotation for i in STATUTE_QUOTE} == {proof}


def test_nml_18_quoted_with_another_wording_stays_omitted(tmp_path: Path) -> None:
    """Group 3: "innfangning", "nødvendigskje": not the announced wording under any rule."""
    assert pair(read(later(), announced(tmp_path))[MISTYPED_QUOTE]) == UNKNOWN


def test_nml_5_in_the_remarks_is_proved_by_its_announced_wording(tmp_path: Path) -> None:
    item = read(later(), announced(tmp_path))[SECTION_5_QUOTE]
    assert pair(item) == STATUTE
    assert item.quotation is not None and item.quotation.locator == "§ 5"


def test_biotl_1_1_is_proved_by_its_announced_wording(tmp_path: Path) -> None:
    lovverk = version("nml-2017.md").model_copy(
        update={
            "act_id": "nl-20031205-100",
            "ref_id": BIOTL,
            "names": ("bioteknologiloven",),
            "provisions": (),
        }
    )
    document = f"stortinget-{BIOTL_ID}"
    given = QuotationSources(document_id=document, statutes=(lovverk,), documents=())
    found = announced(tmp_path, wanted=((BIOTL, frozenset({"1-1"})),), document_id=document)
    item = read(given, found, BIOTL_ID)[BIOTL_QUOTE]
    assert pair(item) == STATUTE
    assert isinstance(item.quotation, AnnouncementProof)
    assert (item.quotation.locator, item.quotation.member) == ("§ 1-1", BIOTL_MEMBER)


def test_the_wording_in_force_is_tried_first_and_its_proof_keeps_its_bytes(
    tmp_path: Path,
) -> None:
    """lovverk's 2016 version covers 2017-04-19: rule 1 proves it, rule 2 is never asked."""
    in_force = sources(version(), version("nml-2017.md", "b" * 40))
    alone, both = read(in_force, None), read(in_force, announced(tmp_path))
    for entry in STATUTE_QUOTE:
        assert isinstance(both[entry].quotation, QuotationProof)
        assert both[entry].model_dump_json() == alone[entry].model_dump_json()


def _context(tmp_path: Path, given: QuotationSources | None = None) -> object:
    return quote_context(extract(ID), given or later(), announced(tmp_path))


def _quote(entries: tuple[str, ...] = STATUTE_QUOTE) -> list[str]:
    spans = {s.id: s.text for p in extract(ID).parts for s in p.entries if s.id in entries}
    return [spans[entry] for entry in entries]


def test_a_quotation_said_to_be_another_provision_is_not_proved(tmp_path: Path) -> None:
    context = _context(tmp_path)
    before = "Naturmangfoldloven § 5 første til tredje ledd lyder:"
    assert verify_quotation(_quote(), before, context) is None  # type: ignore[arg-type]


def test_a_quotation_two_announcements_would_hold_together_is_not_proved(
    tmp_path: Path,
) -> None:
    """§ 5 first ledd is the enactment's; the sentence after it only the amendment's."""
    added = "Konstruert punktum som bare endringsloven kunngjør."
    payload = future("5", "(forvaltningsmål for arter)", added)
    law = amending("lov/2016-01-15-1", changes(NML), payload)
    found = announced(tmp_path, fixture_members(**{"lti/2016/nl-20160115-001.xml": law}))
    context = quote_context(extract(ID), later(), found)
    before = "naturmangfoldloven § 5 som sier:"
    assert verify_quotation([SECTION_5_FIRST, added], before, context) is None
    assert verify_quotation([added], before, context) is not None


def test_a_wording_two_announcements_both_print_is_ambiguous(tmp_path: Path) -> None:
    payload = future("5", "(forvaltningsmål for arter)", SECTION_5_FIRST)
    law = amending("lov/2016-01-15-1", changes(NML), payload)
    found = announced(tmp_path, fixture_members(**{"lti/2016/nl-20160115-001.xml": law}))
    assert pair(read(later(), found)[SECTION_5_QUOTE]) == UNKNOWN


def test_an_announcement_after_the_signature_date_is_not_the_origin(tmp_path: Path) -> None:
    late = member(NML_MEMBER).replace(b"2009-06-19 16:45", b"2017-04-20 12:00")
    found = announced(tmp_path, fixture_members(**{NML_MEMBER: late}))
    assert pair(read(later(), found)[STATUTE_QUOTE[0]]) == UNKNOWN


def test_an_announcement_on_the_signature_date_is_an_origin(tmp_path: Path) -> None:
    same_day = member(NML_MEMBER).replace(b"2009-06-19 16:45", b"2017-04-19 12:00")
    found = announced(tmp_path, fixture_members(**{NML_MEMBER: same_day}))
    item = read(later(), found)[STATUTE_QUOTE[0]]
    assert pair(item) == STATUTE
    assert isinstance(item.quotation, AnnouncementProof)
    assert item.quotation.member == NML_MEMBER


def test_a_later_duplicate_does_not_make_an_earlier_origin_ambiguous(tmp_path: Path) -> None:
    payload = future("5", "(forvaltningsmål for arter)", SECTION_5_FIRST)
    law = amending("lov/2017-04-20-1", changes(NML), payload, "2017-04-20 12:00")
    found = announced(tmp_path, fixture_members(**{"lti/2017/nl-20170420-001.xml": law}))
    item = read(later(), found)[SECTION_5_QUOTE]
    assert pair(item) == STATUTE
    assert isinstance(item.quotation, AnnouncementProof)
    assert item.quotation.member == NML_MEMBER


def test_an_act_named_by_two_acts_is_not_resolved(tmp_path: Path) -> None:
    other = version("nml-2017.md").model_copy(
        update={"act_id": "nl-0", "ref_id": "lov/2000-01-01-1"}
    )
    found = read(sources(version("nml-2017.md"), other), announced(tmp_path))
    assert pair(found[STATUTE_QUOTE[0]]) == UNKNOWN


def test_a_quotation_mixing_statute_and_other_words_is_not_proved(tmp_path: Path) -> None:
    context = _context(tmp_path)
    mixed = [*_quote(), "Høringsinstansene mener at dette bør endres."]
    before = "Naturmangfoldloven § 18 første til tredje ledd lyder:"
    assert verify_quotation(mixed, before, context) is None  # type: ignore[arg-type]
    assert verify_quotation(_quote(), before, context) is not None  # type: ignore[arg-type]


def test_announcements_for_another_document_are_refused(tmp_path: Path) -> None:
    found = announced(tmp_path, document_id="stortinget-inns-201617-004l")
    with pytest.raises(ForarbeiderRefusedError) as raised:
        read(later(), found)
    assert raised.value.reason is RefusalReason.CONFLICTING_IDENTITY


def test_announcements_never_move_the_version(tmp_path: Path) -> None:
    evidence = StortingetEvidence(body(ID), ID, None, later())
    with_announcements = evidence._replace(announcements=announced(tmp_path))
    assert (
        build_version_manifest(evidence).version_id
        == build_version_manifest(with_announcements).version_id
    )


def test_the_v2_policy_rules_clear_an_origin_proof_as_statute_text(tmp_path: Path) -> None:
    evidence = StortingetEvidence(body(ID), ID, None, later(), announced(tmp_path))
    decision = evaluate_policy_v2(evidence, _policy(*INNST_RULES_V2))
    decided = {e.entry_id: e.decision for e in decision.entries}
    assert {decided[i] for i in STATUTE_QUOTE} == {"allow"}


# --- the records and the label ---------------------------------------------------------


def test_the_announcements_record_reads_back_only_as_canonical_bytes(tmp_path: Path) -> None:
    raw = announcements_text(announced(tmp_path)).encode()
    for broken in (raw + b"\n", raw.replace(b'"enacting"', b'"amending"', 1), b"{}"):
        with pytest.raises(ForarbeiderRefusedError) as raised:
            parse_announcements(broken)
        assert raised.value.reason is RefusalReason.SCHEMA_INVALID


def test_a_unit_outside_the_archive_years_is_no_unit() -> None:
    fields = {
        "act_ref_id": NML,
        "section": "18",
        "role": "enacting",
        "announcement": NML,
        "member": "lti/2026/nl-20260101-001.xml",
        "member_sha256": "0" * 64,
        "published_on": date(2026, 1, 1),
        "text": "§ 18. x",
    }
    with pytest.raises(ValueError, match="outside"):
        AnnouncedUnit.model_validate(fields)
    with pytest.raises(ValueError, match="own"):
        AnnouncedUnit.model_validate({**fields, "member": NML_MEMBER, "role": "amending"})


def test_an_origin_proof_can_never_claim_a_date_or_force() -> None:
    proof = {
        "source_document_id": "nl-20090619-100",
        "locator": "§ 18",
        "announcement": NML,
        "role": "enacting",
        "archive_sha256": "0" * 64,
        "member": NML_MEMBER,
        "member_sha256": "0" * 64,
        "index_version": INDEX_VERSION,
        "source_text_sha256": "0" * 64,
        "match": "partial",
    }
    AnnouncementProof.model_validate(proof)
    for claim in ({"valid_on": "2017-04-19"}, {"in_force_claim": True}, {"archive": "x"}):
        with pytest.raises(ValueError):
            AnnouncementProof.model_validate({**proof, **claim})


def test_the_label_names_the_announcement_and_says_what_is_not_proved() -> None:
    assert announcement_citation(NML) == "lov 19. juni 2009 nr. 100"
    assert announcement_citation("lov/2016-11-18-83") == "lov 18. november 2016 nr. 83"
    assert origin_label(NML) == NML_LABEL
    assert origin_label_of(f"*{NML_LABEL}*") == NML_LABEL
    assert origin_label_of(NML_LABEL) is None
    assert origin_label_of(f"> {NML_LABEL}") is None
    with pytest.raises(ValueError):
        announcement_citation("lov/1814-05-17")
    assert SERVED_ORIGIN_RULE == ORIGIN_RULE
