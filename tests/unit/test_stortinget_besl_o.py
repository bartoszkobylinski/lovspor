"""Besl. O. discovery from the official sources only (E18, P2-P4).

Identity: the act's own Lovtidend header (session + Besl. O. number).
Hint: an exact Innst. O. reference in a saker listing's henvisning; never a link.
Confirmation: the candidate sak's own typed `vedtak`/`odelsting` reference naming
exactly that decision; its lenke_url, when present, must name the same decision
(a consistency check on the same publisher, never an independent source).
Synthetic bytes in the real shapes; no real Stortinget or Lovdata body is committed.
"""

from datetime import UTC, datetime
from hashlib import sha256

import pytest

from lovspor.errors import ParseError
from lovspor.legislative_chain import LovtidendMember, cited_innst_o
from lovspor.stortinget_besl_o import (
    case_verdict,
    discover_besl_o,
    innst_o_candidates,
    link_names,
    typed_besl_o,
)
from lovspor.stortinget_case_source import CaseSnapshot, LawDecision
from lovspor.stortinget_discovery import SakHint
from tests.unit.crosswalk_support import NS, document

BESL = LawDecision("2001-2002", 45)
INNST = LawDecision("2001-2002", 30)
URL = (
    "//www.stortinget.no/no/Saker-og-publikasjoner/Vedtak/Beslutninger/Odelstinget"
    "/2001-2002/beso-200102-045/"
)


def _ref(text: str, url: str | None = URL, kind: str = "vedtak", sub: str = "odelsting") -> str:
    link = "" if url is None else f"<lenke_url>{url}</lenke_url>"
    return (
        f"<publikasjon_referanse><eksport_id /><lenke_tekst>{text}</lenke_tekst>{link}"
        f"<type>{kind}</type><undertype>{sub}</undertype></publikasjon_referanse>"
    )


def _sak(sak_id: int, *refs: str, session: str = "2001-2002") -> CaseSnapshot:
    body = (
        f"<detaljert_sak {NS}><id>{sak_id}</id><sak_sesjon>{session}</sak_sesjon>"
        f"<publikasjon_referanse_liste>{''.join(refs)}</publikasjon_referanse_liste>"
        "</detaljert_sak>"
    ).encode()
    return CaseSnapshot(
        sak_id,
        f"https://data.stortinget.no/eksport/sak?sakid={sak_id}",
        datetime(2026, 11, 29, tzinfo=UTC),
        "text/xml",
        sha256(body).hexdigest(),
        body,
    )


def _member(misc: str, law_id: str = "LOV-2002-06-07-18") -> LovtidendMember:
    body = document(law_id, misc)
    return LovtidendMember(law_id, "lti/2002/nl-20020607-018.xml", body, sha256(body).hexdigest())


# -- the header: Innst. O. references, read for hints only ---------------------------


def test_the_header_innst_o_references_are_read_exactly() -> None:
    member = _member(
        "Ot.prp.nr.35 (2001\u20132002), Innst.O.nr.30 (2001\u20132002) "
        "og Besl.O.nr.45 (2001\u20132002)."
    )
    assert cited_innst_o(member) == (INNST,)


def test_an_innst_o_without_its_own_session_is_not_read() -> None:
    member = _member(
        "Ot.prp.nr.1, Innst.O.nr.1, Besl.O.nr.9, Ot.meld.nr.1 og Ot.prp.nr.26 (2005\u20132006)."
    )
    assert cited_innst_o(member) == ()


def test_an_innst_s_is_not_an_innst_o() -> None:
    assert (
        cited_innst_o(_member("Innst.S.nr.30 (2001\u20132002), Besl.O.nr.45 (2001\u20132002)."))
        == ()
    )


def test_the_header_of_another_act_is_refused() -> None:
    member = _member("Innst.O.nr.30 (2001\u20132002).")
    wrong = LovtidendMember("LOV-2002-06-07-19", member.name, member.body, member.sha256)
    with pytest.raises(ParseError):
        cited_innst_o(wrong)


# -- the hint ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("henvisning", "hit"),
    [
        ("Ot.prp. nr. 35 (2001-2002), Innst. O. nr. 30 (2001-2002)", True),
        ("Ot.prp. nr. 35 (2001\u20132002), Innst.O.nr.30 (2001\u20132002)", True),
        ("Innst. O. nr. 300 (2001-2002)", False),
        ("Innst. O. nr. 30 (2002-2003)", False),
        ("Innst. S. nr. 30 (2001-2002)", False),
        ("Besl. O. nr. 30 (2001-2002)", False),
        ("Tillegg til Innst. O. nr. 30 (2001-2002)", False),
    ],
)
def test_a_hint_names_the_innst_o_exactly(henvisning: str, hit: bool) -> None:
    assert innst_o_candidates([SakHint(23063, henvisning)], INNST) == ((23063,) if hit else ())


def test_several_saker_named_by_one_innst_o_are_all_candidates() -> None:
    hints = [
        SakHint(32779, "Innst. O. nr. 30 (2001-2002)"),
        SakHint(33039, "Innst. O. nr. 30 (2001-2002)"),
    ]
    assert innst_o_candidates(hints, INNST) == (32779, 33039)


# -- the case: typed vedtak, exact text, consistent link ----------------------------------


def test_the_typed_odelsting_vedtak_is_read() -> None:
    case = _sak(
        23063,
        _ref("Besl. O. nr. 45 (2001-2002)"),
        _ref("Innst. O. nr. 30 (2001-2002)", kind="innstilling"),
    )
    assert [r.text for r in typed_besl_o(case)] == ["Besl. O. nr. 45 (2001-2002)"]


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        (URL, True),
        ("https:" + URL, True),
        (URL.rstrip("/"), True),
        (URL.replace("beso-200102-045", "beso-200102-046"), False),
        (URL.replace("/2001-2002/", "/2002-2003/"), False),
        (URL.replace("Odelstinget", "Lagtinget"), False),
        (URL.replace("beso-200102-045", "beso-200203-045"), False),
        ("//www.stortinget.no/no/elsewhere/beso-200102-045/", False),
    ],
)
def test_a_link_names_the_decision_exactly(url: str, ok: bool) -> None:
    assert link_names(url, BESL) is ok


def test_an_exact_vedtak_confirms() -> None:
    assert case_verdict(_sak(23063, _ref("Besl. O. nr. 45 (2001-2002)")), BESL) == "confirmed"


def test_an_exact_vedtak_without_a_link_confirms_on_its_text() -> None:
    assert (
        case_verdict(_sak(23063, _ref("Besl. O. nr. 45 (2001-2002)", url=None)), BESL)
        == "confirmed"
    )


def test_a_vedtak_whose_link_names_another_decision_is_contradicted() -> None:
    wrong = URL.replace("beso-200102-045", "beso-200102-046")
    assert (
        case_verdict(_sak(23063, _ref("Besl. O. nr. 45 (2001-2002)", url=wrong)), BESL)
        == "contradicted"
    )


def test_a_link_naming_the_decision_under_another_text_is_contradicted() -> None:
    assert case_verdict(_sak(23063, _ref("Besl. O. nr. 46 (2001-2002)")), BESL) == "contradicted"


@pytest.mark.parametrize(
    "ref",
    [
        _ref("Besl. O. nr. 46 (2001-2002)", url=None),
        _ref("Besl. O. nr. 45 (2002-2003)", url=None),
        _ref("Besl. O. nr. 45 (2001-2002)", kind="innstilling"),
        _ref("Besl. O. nr. 45 (2001-2002)", sub="lagting"),
        _ref("Lovvedtak 45 (2001-2002)", kind="lovvedtak"),
    ],
    ids=["other-number", "wrong-session", "not-vedtak", "not-odelsting", "lovvedtak"],
)
def test_anything_but_the_exact_typed_odelsting_vedtak_is_absent(ref: str) -> None:
    assert case_verdict(_sak(23063, ref), BESL) == "absent"


def test_a_malformed_case_is_a_parse_error_never_a_verdict() -> None:
    case = _sak(23063, _ref("Besl. O. nr. 45 (2001-2002)"))
    broken = CaseSnapshot(
        case.sak_id,
        case.source_url,
        case.observed_at,
        case.content_type,
        case.source_sha256,
        b"<detaljert_sak",
    )
    with pytest.raises(ParseError):
        case_verdict(broken, BESL)


# -- discovery: exactly one confirmation, never a choice ---------------------------------


def test_one_confirming_case_discovers() -> None:
    found = discover_besl_o(BESL, [_sak(23063, _ref("Besl. O. nr. 45 (2001-2002)")), _sak(23151)])
    assert (found.outcome, found.sak_ids, found.candidates) == (
        "discovered",
        (23063,),
        (23063, 23151),
    )


def test_two_confirming_cases_are_ambiguous() -> None:
    cases = [
        _sak(32779, _ref("Besl. O. nr. 45 (2001-2002)")),
        _sak(33039, _ref("Besl. O. nr. 45 (2001-2002)")),
    ]
    found = discover_besl_o(BESL, cases)
    assert (found.outcome, found.sak_ids) == ("ambiguous", (32779, 33039))


def test_a_contradicting_candidate_wins_over_a_confirmation() -> None:
    wrong = URL.replace("beso-200102-045", "beso-200102-046")
    cases = [
        _sak(23063, _ref("Besl. O. nr. 45 (2001-2002)")),
        _sak(23064, _ref("Besl. O. nr. 45 (2001-2002)", url=wrong)),
    ]
    assert discover_besl_o(BESL, cases).outcome == "contradicted"


def test_a_candidate_not_read_leaves_discovery_incomplete() -> None:
    found = discover_besl_o(
        BESL, [_sak(23063, _ref("Besl. O. nr. 45 (2001-2002)"))], failed=[23064]
    )
    assert (found.outcome, found.failed) == ("incomplete", (23064,))


def test_no_confirmation_is_not_found() -> None:
    assert discover_besl_o(BESL, [_sak(23151)]).outcome == "not_found"


def test_no_candidate_at_all_is_no_hint() -> None:
    assert discover_besl_o(BESL, []).outcome == "no_hint"


def test_a_case_opened_in_the_session_before_still_confirms() -> None:
    case = _sak(23063, _ref("Besl. O. nr. 45 (2001-2002)"), session="2000-2001")
    assert discover_besl_o(BESL, [case]).outcome == "discovered"
