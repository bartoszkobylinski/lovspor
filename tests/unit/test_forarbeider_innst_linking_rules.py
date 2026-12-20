"""The C5 adoption rules, the Innst. to case binding and the readers' refusals (#1373)."""

from collections.abc import Callable, Sequence
from hashlib import sha256
from pathlib import Path

import pytest

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.innst_case_reader import read_case, read_votes
from lovspor.forarbeider.innst_link_models import (
    Adoption,
    CaseRecord,
    CaseVotes,
    InnstillingLink,
    LawDecisionRef,
    LinkSource,
    LovvedtakText,
    PublicationReference,
    RecordEvidence,
    VoteRecord,
)
from lovspor.forarbeider.innst_linking import adoption, link_innstilling
from lovspor.forarbeider.innst_lovvedtak import amended_acts, read_lovvedtak

FIXTURES = Path(__file__).parents[1] / "fixtures" / "stortinget"
SAK_78 = (FIXTURES / "constructed" / "sak-100678.xml").read_bytes()
VOTES_78 = (FIXTURES / "constructed" / "voteringer-100678.xml").read_bytes()
TILRADING = "Innstillingens tilråding."
LAW = "Lovens overskrift og loven i sin helhet."
CASE_DIGEST = "c" * 64
VOTES_DIGEST = "d" * 64
LOVVEDTAK_28 = LawDecisionRef(
    export_id="vedtak-202425-028", citation="Lovvedtak 28 (2024\u20132025)"
)


def _vote(votering_id: int, tema: str, vedtatt: bool) -> VoteRecord:
    return VoteRecord(
        votering_id=votering_id,
        tema=tema,
        vedtatt=vedtatt,
        antall_for=-1,
        antall_mot=-1,
        tid="2024-12-13T13:21:49.763",
        result=None,
    )


def _record(text: str | None = None, *laws: LawDecisionRef) -> CaseRecord:
    return CaseRecord(
        sak_id=1,
        sha256=CASE_DIGEST,
        session="2024-2025",
        committee=None,
        decision_text=text,
        references=(),
        law_decisions=laws,
    )


def _rule(case: CaseRecord, votes: Sequence[VoteRecord]) -> Adoption:
    """The C5 state and its summary fields; the evidence lists are tested on their own."""
    record = CaseVotes(sak_id=1, sha256=VOTES_DIGEST, votes=tuple(votes))
    return adoption(case, record).model_copy(update={"votes": (), "record": ()})


# --- C5 ---


def test_both_decisive_votes_and_a_lovvedtak_mean_adopted() -> None:
    votes = (_vote(1, TILRADING, True), _vote(2, LAW, True))
    assert _rule(_record(None, LOVVEDTAK_28), votes) == Adoption(
        state="vedtatt", vote_ids=(1, 2), references=("vedtak-202425-028",)
    )


def test_the_plural_law_vote_counts_as_the_law_vote() -> None:
    """Innst. 4 L (2016-2017) votes on "Lovenes overskrift og loven i sin helhet."."""
    votes = (_vote(8399, "Lovenes overskrift og loven i sin helhet.", True),)
    assert _rule(_record(None, LOVVEDTAK_28), votes).state == "vedtatt"


def test_adopted_votes_without_a_lovvedtak_are_not_determined() -> None:
    votes = (_vote(1, TILRADING, True), _vote(2, LAW, True))
    assert _rule(_record(), votes) == Adoption(state="ikke fastslått", vote_ids=(1, 2))


def test_a_lovvedtak_without_a_decisive_vote_is_not_determined() -> None:
    votes = (_vote(1, "Forslag nr. 1 på vegne av A.", True),)
    assert _rule(_record(None, LOVVEDTAK_28), votes) == Adoption(
        state="ikke fastslått", references=("vedtak-202425-028",)
    )


def test_a_rejected_tilrading_without_a_lovvedtak_is_not_followed() -> None:
    assert _rule(_record(), (_vote(7, TILRADING, False),)) == Adoption(
        state="ikke fulgt", vote_ids=(7,)
    )


def test_a_rejected_tilrading_with_a_lovvedtak_is_contradictory() -> None:
    votes = (_vote(7, TILRADING, False),)
    assert _rule(_record(None, LOVVEDTAK_28), votes).state == "ikke fastslått"


def test_a_rejected_tilrading_on_a_case_decided_in_line_with_it_is_contradictory() -> None:
    record = _record("Vedtak i samsvar med innstillingen")
    assert _rule(record, (_vote(7, TILRADING, False),)).state == "ikke fastslått"


def test_decisive_votes_that_disagree_are_not_determined() -> None:
    votes = (_vote(1, TILRADING, True), _vote(2, LAW, False))
    assert _rule(_record(None, LOVVEDTAK_28), votes) == Adoption(
        state="ikke fastslått", vote_ids=(1, 2), references=("vedtak-202425-028",)
    )


def test_stated_departures_without_a_decisive_vote_stay_not_determined() -> None:
    """Innst. 37 L: "med avvik/tillegg", no tilråding vote, no Lovvedtak."""
    record = _record("Vedtak i samsvar med innstillingen med avvik/tillegg")
    votes = (_vote(26463, "Forslag nr. 2 på vegne av A.", True),)
    assert _rule(record, votes) == Adoption(state="ikke fastslått", departure_stated=True)


def test_a_lovanmerkning_makes_an_adopted_law_partly_adopted() -> None:
    record = _record(None, LOVVEDTAK_28).model_copy(
        update={
            "references": (
                PublicationReference(
                    type="lovanmerkning",
                    subtype=None,
                    export_id="anmerk-201617-003",
                    text="Lovanmerkning 3 (2016-2017)",
                    url=None,
                ),
            )
        }
    )
    votes = (_vote(1, TILRADING, True), _vote(2, LAW, True))
    assert _rule(record, votes) == Adoption(
        state="delvis vedtatt",
        vote_ids=(1, 2),
        references=("vedtak-202425-028", "anmerk-201617-003"),
    )


def test_an_adopted_proposal_alone_makes_an_adopted_law_partly_adopted() -> None:
    """No departure phrase, no Lovanmerkning: the adopted proposal is the departure."""
    votes = (_vote(5, "Forslag nr. 6 på vegne av R.", True), _vote(6, LAW, True))
    assert _rule(_record(None, LOVVEDTAK_28), votes).state == "delvis vedtatt"


def test_a_rejected_proposal_is_no_departure() -> None:
    votes = (_vote(5, "Forslag nr. 6 på vegne av R.", False), _vote(6, LAW, True))
    assert _rule(_record(None, LOVVEDTAK_28), votes).state == "vedtatt"


def test_an_alternative_vote_naming_a_proposal_is_not_a_proposal_vote() -> None:
    """ "Alternativ votering ... og forslag 4 fra Sp" does not say which side won."""
    tema = "Alternativ votering mellom innstillingens § 2-6 og forslag 4 fra Sp"
    votes = (_vote(5, tema, True), _vote(6, LAW, True))
    assert _rule(_record(None, LOVVEDTAK_28), votes).state == "vedtatt"


def test_every_vote_is_listed_with_how_it_counted_and_its_source() -> None:
    votes = (
        _vote(1, "Forslag nr. 1 på vegne av A.", False),
        _vote(2, "Forslag nr. 2 på vegne av B.", True),
        _vote(3, "Romertall III.", True),
        _vote(4, LAW, True),
    )
    evidence = adoption(
        _record(None, LOVVEDTAK_28), CaseVotes(sak_id=1, sha256=VOTES_DIGEST, votes=votes)
    )
    assert [(e.votering_id, e.role, e.vedtatt, e.source) for e in evidence.votes] == [
        (1, "rejected proposal", False, VOTES_DIGEST),
        (2, "adopted proposal", True, VOTES_DIGEST),
        (3, "not decisive", True, VOTES_DIGEST),
        (4, "decisive", True, VOTES_DIGEST),
    ]
    assert evidence.votes[1].tema == "Forslag nr. 2 på vegne av B."


def test_without_a_vote_record_no_vote_is_evidence() -> None:
    evidence = adoption(_record("Vedtak i samsvar med innstillingen", LOVVEDTAK_28), None)
    assert (evidence.state, evidence.votes) == ("ikke fastslått", ())
    assert [(e.kind, e.value) for e in evidence.record] == [
        ("vedtakstekst", "Vedtak i samsvar med innstillingen"),
        ("lovvedtak", "vedtak-202425-028"),
    ]


def test_a_lovvedtak_is_cited_with_the_digest_of_every_text_read_for_it() -> None:
    texts = [
        LovvedtakText(export_id="vedtak-202425-028", sha256="f" * 64, amended_acts=()),
        LovvedtakText(export_id="vedtak-202425-028", sha256="e" * 64, amended_acts=()),
        LovvedtakText(export_id="vedtak-202425-034", sha256="a" * 64, amended_acts=()),
    ]
    evidence = adoption(_record(None, LOVVEDTAK_28), None, texts)
    assert evidence.record == (
        RecordEvidence(
            kind="lovvedtak",
            value="vedtak-202425-028",
            source=CASE_DIGEST,
            text_sources=("e" * 64, "f" * 64),
        ),
    )


def test_the_readers_carry_the_digest_of_the_bytes_they_parsed() -> None:
    respaced = SAK_78.replace(b"<id>100678</id>", b"<id>100678</id> ")
    assert read_case(SAK_78).sha256 == sha256(SAK_78).hexdigest()
    assert read_case(respaced).sha256 == sha256(respaced).hexdigest() != read_case(SAK_78).sha256
    assert read_votes(VOTES_78).sha256 == sha256(VOTES_78).hexdigest()


def test_the_sources_are_sorted_unique_and_name_only_lovvedtak_the_case_names() -> None:
    texts = [
        LovvedtakText(export_id="vedtak-202425-034", sha256="a" * 64, amended_acts=()),
        LovvedtakText(export_id="vedtak-202425-028", sha256="f" * 64, amended_acts=()),
        LovvedtakText(export_id="vedtak-202425-028", sha256="f" * 64, amended_acts=()),
    ]
    votes = read_votes(VOTES_78)
    link = link_innstilling("inns-202425-078l", [read_case(SAK_78)], [votes], texts[::-1])
    assert link.sources == (
        LinkSource(kind="sak", identifier="100678", sha256=sha256(SAK_78).hexdigest()),
        LinkSource(kind="voteringer", identifier="100678", sha256=votes.sha256),
        LinkSource(kind="lovvedtak", identifier="vedtak-202425-028", sha256="f" * 64),
    )


def test_an_unbound_innstilling_names_no_source() -> None:
    assert link_innstilling("inns-202425-079l", [read_case(SAK_78)], [], []).sources == ()


def test_no_votes_at_all_are_not_determined() -> None:
    assert _rule(_record(None, LOVVEDTAK_28), ()).state == "ikke fastslått"


def test_the_case_status_alone_never_decides() -> None:
    assert _rule(_record("Vedtak i samsvar med innstillingen"), ()).state == "ikke fastslått"


# --- the Innst. to case binding ---


def test_no_case_gives_an_empty_link_that_does_not_block() -> None:
    assert link_innstilling("inns-202425-078l", [], [], []) == InnstillingLink(
        publication_id="inns-202425-078l", case_binding="no_case"
    )


def test_a_case_naming_another_innstilling_is_not_bound() -> None:
    link = link_innstilling("inns-202425-079l", [read_case(SAK_78)], [read_votes(VOTES_78)], [])
    assert link.case_binding == "no_case"
    assert link.adoption == Adoption(state="ikke fastslått")


def test_henvisning_alone_never_binds_a_case() -> None:
    untyped = SAK_78.replace(b"<eksport_id>inns-202425-078l</eksport_id>", b"<eksport_id/>")
    assert b"Innst. 78 L (2024-2025)" in untyped
    link = link_innstilling("inns-202425-078l", [read_case(untyped)], [], [])
    assert link.case_binding == "no_case"


def test_two_cases_naming_the_innstilling_refuse_the_link() -> None:
    twin = SAK_78.replace(b"<id>100678</id>", b"<id>100679</id>")
    link = link_innstilling(
        "inns-202425-078l", [read_case(SAK_78), read_case(twin)], [read_votes(VOTES_78)], []
    )
    assert link == InnstillingLink(publication_id="inns-202425-078l", case_binding="several_cases")


def test_the_same_case_offered_twice_is_one_case() -> None:
    link = link_innstilling(
        "inns-202425-078l", [read_case(SAK_78), read_case(SAK_78)], [read_votes(VOTES_78)], []
    )
    assert link.parliamentary_case == 100678


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (b"/2024-2025/inns-202425-078l/", b"/2024-2025/inns-202425-079l/"),
        (b"<lenke_tekst>Innst. 78 L", b"<lenke_tekst>Innst. 79 L"),
    ],
)
def test_an_innstilling_reference_that_contradicts_itself_refuses_the_link(
    old: bytes, new: bytes
) -> None:
    link = link_innstilling("inns-202425-078l", [read_case(SAK_78.replace(old, new))], [], [])
    assert link == InnstillingLink(
        publication_id="inns-202425-078l", case_binding="inconsistent_reference"
    )


def test_votes_of_another_case_are_not_read() -> None:
    other = CaseVotes(sak_id=1, sha256=VOTES_DIGEST, votes=(_vote(1, TILRADING, False),))
    link = link_innstilling("inns-202425-078l", [read_case(SAK_78)], [other], [])
    assert link.votes == ()
    assert link.adoption.state == "ikke fastslått"


def test_two_vote_records_for_the_case_are_not_chosen_between() -> None:
    votes = read_votes(VOTES_78)
    other = CaseVotes(sak_id=100678, sha256=VOTES_DIGEST, votes=votes.votes[:1])
    link = link_innstilling("inns-202425-078l", [read_case(SAK_78)], [votes, other], [])
    assert link.votes == ()


def test_a_lovvedtak_the_case_does_not_name_adds_no_act() -> None:
    stray = LovvedtakText(
        export_id="vedtak-202425-034", sha256="e" * 64, amended_acts=("LOV-1981-05-22-25",)
    )
    link = link_innstilling("inns-202425-078l", [read_case(SAK_78)], [], [stray])
    assert link.amended_acts == ()


def test_a_lovvedtak_reference_whose_url_names_another_decision_is_dropped() -> None:
    sak = SAK_78.replace(b"/2024-2025/vedtak-202425-028/", b"/2024-2025/vedtak-202425-029/")
    assert read_case(sak).law_decisions == ()


def test_a_lovvedtak_reference_whose_export_id_disagrees_is_dropped() -> None:
    sak = SAK_78.replace(b"<eksport_id>vedtak-202425-028<", b"<eksport_id>vedtak-202425-029<")
    assert read_case(sak).law_decisions == ()


def test_an_invalid_publication_id_is_refused() -> None:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        link_innstilling("inns-200910-356", [], [], [])
    assert raised.value.reason is RefusalReason.UNSUPPORTED_DOCUMENT_TYPE


# --- amended acts ---


def test_amended_acts_are_read_across_line_breaks_sorted_and_unique() -> None:
    text = (
        "I lov 19. mai 2006\nnr. 16 om x og lov 22. mai 1981 nr. 25 om y "
        "gjøres endringer; lov 19. mai 2006 nr. 16 igjen."
    )
    assert amended_acts(text) == ("LOV-1981-05-22-25", "LOV-2006-05-19-16")


@pytest.mark.parametrize(
    "text",
    [
        "lov 31. februar 2006 nr. 16",  # no such day
        "lov 1. mars 2006",  # no number
        "lov av 1. mars 2006 nr. 16",  # not the pattern
        "forskrift 1. mars 2006 nr. 16",
        "lov 1. marts 2006 nr. 16",
    ],
)
def test_text_that_is_not_an_act_reference_names_no_act(text: str) -> None:
    assert amended_acts(text) == ()


def test_the_lovvedtak_names_itself_from_its_own_heading() -> None:
    body = (FIXTURES / "doc-vedtak-202425-028.xml").read_bytes()
    assert read_lovvedtak(body) == LovvedtakText(
        export_id="vedtak-202425-028",
        sha256="aa1377753493b4379281de45ee918cbd6351c2030d1d01f2e19c0553c5c55610",
        amended_acts=("LOV-2021-12-22-170",),
    )


# --- the readers refuse what they cannot read ---


@pytest.mark.parametrize(
    "body",
    [
        b"<detaljert_sak",
        b'<!DOCTYPE x [<!ENTITY a "b">]><detaljert_sak xmlns="http://data.stortinget.no"/>',
        b'<sak xmlns="http://data.stortinget.no"><id>1</id></sak>',
        b'<detaljert_sak xmlns="http://data.stortinget.no"><id>x</id></detaljert_sak>',
        b'<detaljert_sak xmlns="http://data.stortinget.no"><id>1</id>'
        b"<sak_sesjon>2024</sak_sesjon></detaljert_sak>",
    ],
)
def test_an_unreadable_case_is_refused(body: bytes) -> None:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        read_case(body)
    assert raised.value.reason is RefusalReason.INPUT_UNREADABLE


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (b"<vedtatt>false</vedtatt>", b"<vedtatt>nei</vedtatt>"),
        (b"<antall_for>4</antall_for>", b"<antall_for>fire</antall_for>"),
        (b"<votering_id>23811</votering_id>", b""),
        (b"<sak_id>100678</sak_id>\n  <sak_votering_liste>", b"<sak_votering_liste>"),
        (b"<sak_votering_oversikt xmlns:i", b"<sak_votering_oversikt_x xmlns:i"),
    ],
)
def test_an_unreadable_vote_record_is_refused(old: bytes, new: bytes) -> None:
    body = VOTES_78.replace(old, new, 1)
    if new.startswith(b"<sak_votering_oversikt_x"):
        body = body.replace(b"</sak_votering_oversikt>", b"</sak_votering_oversikt_x>")
    with pytest.raises(ForarbeiderRefusedError) as raised:
        read_votes(body)
    assert raised.value.reason is RefusalReason.INPUT_UNREADABLE


@pytest.mark.parametrize(
    "body",
    [
        b"<Innstilling><Startseksjon><Navn>Innst. 78 L</Navn>"
        b"<Aar>(2024\xe2\x80\x932025)</Aar></Startseksjon></Innstilling>",
        b"<Innstilling><Startseksjon><Navn>Lovvedtak 28</Navn>"
        b"<Aar>(2024\xe2\x80\x932026)</Aar></Startseksjon></Innstilling>",
        b"<Vedtak/>",
        b"<Innstilling>",
    ],
)
def test_a_lovvedtak_that_does_not_name_itself_is_refused(body: bytes) -> None:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        read_lovvedtak(body)
    assert raised.value.reason is RefusalReason.INPUT_UNREADABLE


def test_a_dtd_past_the_byte_check_is_refused() -> None:
    body = '<!DOCTYPE d><detaljert_sak xmlns="http://data.stortinget.no"/>'.encode("utf-16")
    with pytest.raises(ForarbeiderRefusedError) as raised:
        read_case(body)
    assert raised.value.reason is RefusalReason.INPUT_UNREADABLE


def test_an_innstilling_reference_without_a_url_refuses_the_link() -> None:
    sak = SAK_78.replace(
        b"<lenke_url>//www.stortinget.no/no/Saker-og-publikasjoner/Publikasjoner/Innstillinger/"
        b"Stortinget/2024-2025/inns-202425-078l/</lenke_url>",
        b'<lenke_url i:nil="true" />',
    )
    link = link_innstilling("inns-202425-078l", [read_case(sak)], [], [])
    assert link.case_binding == "inconsistent_reference"


def test_a_case_without_a_committee_has_none() -> None:
    sak = SAK_78.replace(b"<id>ENERGI</id>", b"")
    assert read_case(sak).committee is None
    nil = SAK_78.split(b"<komite>")[0] + b'<komite i:nil="true" />' + SAK_78.split(b"</komite>")[1]
    assert read_case(nil).committee is None


def test_a_served_case_binds_its_innstilling() -> None:
    """sak 89016 as served: Innst. 386 L (2021-2022), Lovvedtak 85."""
    case = read_case((FIXTURES / "sak-89016.xml").read_bytes())
    link = link_innstilling("inns-202122-386l", [case], [], [])
    assert (link.case_binding, link.parliamentary_case) == ("bound", 89016)
    assert [decision.export_id for decision in link.law_decisions] == ["vedtak-202122-085"]
    assert link.adoption.state == "ikke fastslått"


# --- C2: the Innst.'s page on www.stortinget.no ---

PAGE_78 = (
    "//www.stortinget.no/no/Saker-og-publikasjoner/Publikasjoner/Innstillinger"
    "/Stortinget/2024-2025/inns-202425-078l/"
)


def _page(case: bytes) -> str | None:
    return link_innstilling("inns-202425-078l", [read_case(case)], [], []).stortinget_page_url


def test_the_page_is_the_typed_reference_s_link_with_https_added() -> None:
    assert PAGE_78.encode() in SAK_78
    assert _page(SAK_78) == f"https:{PAGE_78}"


def test_a_page_given_with_https_is_kept_as_given() -> None:
    assert _page(SAK_78.replace(PAGE_78.encode(), f"https:{PAGE_78}".encode())) == (
        f"https:{PAGE_78}"
    )


@pytest.mark.parametrize(
    "other",
    [
        PAGE_78.replace("//www.stortinget.no", "//example.org"),
        PAGE_78.replace("/Innstillinger/", "/Referater/"),
        PAGE_78.replace("/2024-2025/", "/2023-2024/"),
        "http:" + PAGE_78,
    ],
)
def test_a_link_that_is_not_this_innst_s_storting_page_gives_none(other: str) -> None:
    """The case still binds (the link names the id), but no page is built or guessed."""
    case = SAK_78.replace(PAGE_78.encode(), other.encode())
    link = link_innstilling("inns-202425-078l", [read_case(case)], [], [])
    assert link.case_binding == "bound"
    assert link.stortinget_page_url is None


def test_no_bound_case_gives_no_page() -> None:
    assert link_innstilling("inns-202425-078l", [], [], []).stortinget_page_url is None


def test_conflicting_duplicate_innstilling_references_never_bind() -> None:
    case = read_case(SAK_78)
    reference = next(ref for ref in case.references if ref.type == "innstilling")
    conflicting = PublicationReference(
        type=reference.type,
        subtype=reference.subtype,
        export_id=reference.export_id,
        text=reference.text,
        url="https://example.org/inns-202425-079l/",
    )
    for references in (case.references + (conflicting,), (conflicting,) + case.references):  # noqa: RUF005
        link = link_innstilling(
            "inns-202425-078l", [case.model_copy(update={"references": references})], [], []
        )
        assert link == InnstillingLink(
            publication_id="inns-202425-078l", case_binding="inconsistent_reference"
        )


@pytest.mark.parametrize("reader", [read_case, read_votes, read_lovvedtak])
def test_readers_refuse_nested_entity_expansion(reader: Callable[[bytes], object]) -> None:
    body = (
        b'<!DOCTYPE x [<!ENTITY a "1234567890"><!ENTITY b "&a;&a;&a;&a;">'
        b'<!ENTITY c "&b;&b;&b;&b;">]><x>&c;</x>'
    )
    with pytest.raises(ForarbeiderRefusedError) as raised:
        reader(body)
    assert raised.value.reason is RefusalReason.INPUT_UNREADABLE
