"""An Innst. L linked to its case, proposal, votes and Lovvedtak (#1373, D10 C5/C6/C10).

The real chains: Innst. 78 L (2024-2025) for Prop. 9 L, sak 100678, Lovvedtak 28;
Innst. 296 L (2019-2020), a minority proposal adopted; Innst. 257 L (2016-2017),
the Prop.'s law not adopted; Innst. 37 L (2025-2026), the tilråding replaced from
the floor; Innst. 142 L (2024-2025) served as XML; Innst. 144 L (2024-2025) on a
Dokument 8. Fixtures under ``constructed/`` are minimal XML built from the
Storting's JSON answers (see the fixture README), the others are served bytes.
"""

from hashlib import sha256
from pathlib import Path

import pytest

from lovspor.forarbeider.innst_case_reader import read_case, read_votes
from lovspor.forarbeider.innst_link_models import (
    Adoption,
    CaseRecord,
    CaseVotes,
    Committee,
    InnstillingLink,
    LawDecisionRef,
    ProposalRef,
    VoteRecord,
)
from lovspor.forarbeider.innst_linking import link_innstilling
from lovspor.forarbeider.innst_lovvedtak import read_lovvedtak

FIXTURES = Path(__file__).parents[1] / "fixtures" / "stortinget"
CONSTRUCTED = FIXTURES / "constructed"


def _bytes(name: str) -> bytes:
    served = FIXTURES / name
    return (served if served.exists() else CONSTRUCTED / name).read_bytes()


def _case(sak_id: int) -> CaseRecord:
    return read_case(_bytes(f"sak-{sak_id}.xml"))


def _votes(sak_id: int) -> CaseVotes:
    return read_votes(_bytes(f"voteringer-{sak_id}.xml"))


def _link(publication_id: str, sak_id: int, *lovvedtak: str) -> InnstillingLink:
    texts = [read_lovvedtak(_bytes(f"doc-{export_id}.xml")) for export_id in lovvedtak]
    return link_innstilling(publication_id, [_case(sak_id)], [_votes(sak_id)], texts)


# --- Innst. 78 L (2024-2025): the worked chain of Prop. 9 L ---


def test_innst_78_l_links_to_its_case_proposal_and_lovvedtak() -> None:
    link = _link("inns-202425-078l", 100678, "vedtak-202425-028")
    assert link.case_binding == "bound"
    assert link.parliamentary_case == 100678
    assert link.committee == Committee(id="ENERGI", name="Energi- og miljøkomiteen")
    assert link.proposals == (
        ProposalRef(
            kind="proposisjon",
            citation="Prop. 9 L (2024\u20132025)",
            url="http://www.regjeringen.no/id/PRP202420250009000DDDEPIS",
            export_id=None,
        ),
    )
    assert link.law_decisions == (
        LawDecisionRef(export_id="vedtak-202425-028", citation="Lovvedtak 28 (2024\u20132025)"),
    )
    assert link.law_remarks == ()


def test_innst_78_l_names_the_amended_act_only_as_a_candidate_from_the_text() -> None:
    """ "I midlertidig lov 22. desember 2021 nr. 170 ... gjøres følgende endringer"."""
    assert _link("inns-202425-078l", 100678, "vedtak-202425-028").amended_acts == (
        "LOV-2021-12-22-170",
    )


def test_innst_78_l_is_partly_adopted_because_the_decision_states_departures() -> None:
    """Both decisive votes passed and Lovvedtak 28 exists, but the vedtakstekst reads
    "Vedtak i samsvar med innstillingen med avvik/tillegg": plenary Forslag nr. 6 (R)
    was adopted on top of the tilråding."""
    assert _link("inns-202425-078l", 100678).adoption == Adoption(
        state="delvis vedtatt",
        vote_ids=(23815, 23816),
        references=("vedtak-202425-028",),
        departure_stated=True,
    )


def test_innst_78_l_keeps_every_vote_in_record_order() -> None:
    votes = _link("inns-202425-078l", 100678).votes
    assert [vote.votering_id for vote in votes] == [23811, 23812, 23813, 23814, 23815, 23816]
    assert votes[0] == VoteRecord(
        votering_id=23811,
        tema="Forslag nr. 4 på vegne av R.",
        vedtatt=False,
        antall_for=4,
        antall_mot=95,
        tid="2024-12-13T13:20:32.633",
        result=None,
    )


def test_a_plenary_proposal_adopted_stays_a_vote_and_is_never_mapped_by_number() -> None:
    """78 L nr. 6 R was made in the chamber, not printed in the Innst. (first-10 finding)."""
    forslag_6 = next(v for v in _link("inns-202425-078l", 100678).votes if v.votering_id == 23814)
    assert forslag_6 == VoteRecord(
        votering_id=23814,
        tema="Forslag nr. 6 på vegne av R.",
        vedtatt=True,
        antall_for=-1,
        antall_mot=-1,
        tid="2024-12-13T13:21:31.793",
        result="Enstemmig vedtatt",
    )
    assert set(VoteRecord.model_fields) == {
        "votering_id",
        "tema",
        "vedtatt",
        "antall_for",
        "antall_mot",
        "tid",
        "result",
    }


# --- the other real cases ---


def test_innst_296_l_with_a_minority_proposal_adopted_is_partly_adopted() -> None:
    """No vote on the tilråding as a whole; the law vote passed, Lovvedtak 104 exists,
    the vedtakstekst states departures, and a Lovanmerkning followed."""
    link = _link("inns-201920-296l", 77395)
    assert link.parliamentary_case == 77395
    assert link.adoption == Adoption(
        state="delvis vedtatt",
        vote_ids=(14144,),
        references=("vedtak-201920-104", "anmerk-201920-001"),
        departure_stated=True,
    )
    assert link.law_remarks == ("anmerk-201920-001",)
    forslag_1 = next(vote for vote in link.votes if vote.votering_id == 14137)
    assert (forslag_1.tema, forslag_1.vedtatt, forslag_1.antall_for, forslag_1.antall_mot) == (
        "Forslag nr. 1 på vegne av FrP.",
        True,
        90,
        78,
    )


def test_innst_257_l_without_a_law_is_not_determined() -> None:
    """The record says "i samsvar med innstillingen", but there is no vote on the
    tilråding or on the law, and no Lovvedtak: the committee proposed no law. Nothing
    proves state 1 or state 3, so C5 gives state 4."""
    link = _link("inns-201617-257l", 68175)
    assert link.parliamentary_case == 68175
    assert link.adoption == Adoption(state="ikke fastslått")
    assert link.law_decisions == ()
    assert link.proposals[0].citation == "Prop. 63 L (2016\u20132017)"
    assert [vote.votering_id for vote in link.votes] == [8828, 8829, 8830, 8831, 8832, 8833]


def test_innst_37_l_with_a_replaced_tilrading_is_not_determined() -> None:
    """Its case belongs to the 2024-2025 session; only two plenary proposals were voted."""
    link = _link("inns-202526-037l", 103102)
    assert link.case_binding == "bound"
    assert link.parliamentary_case == 103102
    assert link.adoption == Adoption(state="ikke fastslått", departure_stated=True)
    assert link.law_decisions == ()
    assert link.proposals[0].citation == "Prop. 133 L (2024\u20132025)"
    assert [(v.votering_id, v.vedtatt) for v in link.votes] == [(26462, False), (26463, True)]


def test_innst_142_l_served_as_xml_is_adopted() -> None:
    """The law vote passed, Lovvedtak 34 exists, and no departure is stated."""
    link = _link("inns-202425-142l", 100890, "vedtak-202425-034")
    assert link.committee == Committee(id="JUSTIS", name="Justiskomiteen")
    assert link.adoption == Adoption(
        state="vedtatt", vote_ids=(24171,), references=("vedtak-202425-034",)
    )
    assert link.amended_acts == ("LOV-1981-05-22-25", "LOV-2006-05-19-16")
    assert link.votes[1].tid == "2025-03-04T15:02:12.647"


def test_innst_144_l_names_its_dokument_8_as_the_proposal() -> None:
    link = _link("inns-202425-144l", 101397)
    assert link.proposals == (
        ProposalRef(
            kind="representantforslag",
            citation="Dokument 8:44 L (2024\u20132025)",
            url=(
                "//www.stortinget.no/no/Saker-og-publikasjoner/Publikasjoner/"
                "Representantforslag/2024-2025/dok8-202425-044l/"
            ),
            export_id="dok8-202425-044l",
        ),
    )
    assert link.adoption == Adoption(
        state="vedtatt", vote_ids=(24187, 24188), references=("vedtak-202425-036",)
    )


# --- C6: no personal data ---


@pytest.mark.parametrize("value", ["1967-06-22", "Wold", "Morten", "MOW", "Buskerud", "mann"])
def test_no_member_data_of_the_served_votes_survives(value: str) -> None:
    """The served vote and case XML carry the president's and saksordfører's records."""
    assert value.encode() in _bytes("voteringer-100890.xml") + _bytes("sak-100890.xml")
    assert value not in _link("inns-202425-142l", 100890).model_dump_json()


# --- determinism ---


def test_the_same_record_gives_the_same_link() -> None:
    first = _link("inns-202425-078l", 100678, "vedtak-202425-028").model_dump_json()
    second = _link("inns-202425-078l", 100678, "vedtak-202425-028").model_dump_json()
    assert first == second


def test_the_order_of_the_candidate_cases_does_not_matter() -> None:
    cases = [_case(68175), _case(100678), _case(77395)]
    votes = [_votes(77395), _votes(100678)]
    forward = link_innstilling("inns-202425-078l", cases, votes, [])
    backward = link_innstilling("inns-202425-078l", cases[::-1], votes[::-1], [])
    assert forward == backward
    assert forward.parliamentary_case == 100678


SERVED = {
    "sak-100890.xml": "54aa724de89b23f15bee5cb8409d73bd19e7261e82c7440714e631b7983937fa",
    "voteringer-100890.xml": "758f4a221eb7b42fbf1876dea93359e854f67c3b2c427fc81e450e8ae170a8fe",
    "doc-vedtak-202425-034.xml": "c34eb1f0163faf2aa81de21d1fd6e321813ae3d2aa1628304bfd503a2ba4d48e",
    "doc-vedtak-202425-028.xml": "aa1377753493b4379281de45ee918cbd6351c2030d1d01f2e19c0553c5c55610",
}


@pytest.mark.parametrize(("name", "digest"), sorted(SERVED.items()))
def test_the_served_fixtures_are_the_bytes_as_served(name: str, digest: str) -> None:
    assert sha256((FIXTURES / name).read_bytes()).hexdigest() == digest
