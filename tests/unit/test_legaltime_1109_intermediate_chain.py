"""#1109: a member that lists only a law amending the act is owed to the act (ADR-0020 D7).

``lov/2010-12-10-76`` (pinned ``lti/2010/nl-20101210-076.xml``) part VIII reads: "I lov 19. juni
2009 nr. 74 om endringer i straffeloven 20. mai 2005 nr. 28 mv. (…) gjøres følgende endring:" and
"Under romertall I om endringer i lov 20. mai 2005 nr. 28 om straff skal § 412 om endringer i
andre lover, nr. 179 om endringer i folketrygdloven, lyde:". Its header lists ``lov/2009-06-19-74``
and not straffeloven, so the replay of straffeloven never collected it: § 412 was replayed with
the 2009 wording and no problem named the later change.

Until amendments of amendments are read, every law reached from the act's amenders through
header lists is collected apart from them. Nothing in it is applied. A node of it is owed to the
act when it names the act (citation, date-only citation or short title) outside a payload or as a
payload instruction, when one of its operations names the act, or when #1106's rule holds for a
law that amends the act. The problem holds at every date: the member's publication is recorded,
never a bound on its effect (ADR-0020 Clarification 1). The markup is synthetic; the sentence
shapes are the archive's.
"""

import io
import tarfile
from collections.abc import Iterable
from datetime import date
from hashlib import sha256
from pathlib import Path

import pytest

import lovspor.legaltime.archive as archive_mod
from lovspor.legaltime.archive import Evidence, collect
from lovspor.legaltime.document import Document
from lovspor.legaltime.run import build_report, events_for, silences_for, state_at
from lovspor.legaltime.silence_intermediate import INTERMEDIATE
from tests.unit.test_legaltime_893_nested_timing import (
    _act,
    _bytes_of,
    _doc,
    _future,
    _header,
    _ledd,
    _p,
)

ACT = "lov/2005-05-20-28"  # straffeloven 2005
TITLE = "Lov om straff (straffeloven)"
LAW = "lov/2009-06-19-74"  # amends straffeloven, § 412 among it
LAW_TITLE = (
    "Lov om endringer i straffeloven 20. mai 2005 nr. 28 mv. (siste delproposisjon – "  # noqa: RUF001 — the source uses EN DASH
    "sluttføring av spesiell del og tilpasning av annen lovgivning)"
)
LATER = "lov/2010-12-10-76"
LATER_MEMBER = "lti/2010/nl-20101210-076.xml"
FOLKETRYGD = "lov/1997-02-28-19"
_ENACTED = _act(
    ACT, "lti/2005/nl-20050520-028.xml", ("§1", "Loven gjelder."), ("§412", "Endringer."),
    in_force="2009-01-01",
)  # fmt: skip
BASE = _ENACTED.model_copy(update={"header": _ENACTED.header.model_copy(update={"title": TITLE})})

INTRO = (
    "I lov 19. juni 2009 nr. 74 om endringer i straffeloven 20. mai 2005 nr. 28 mv. (siste "
    "delproposisjon – sluttføring av spesiell del og tilpasning av annen lovgivning) gjøres "  # noqa: RUF001 — the source uses EN DASH
    "følgende endring:"
)
UNDER = (
    "Under romertall I om endringer i lov 20. mai 2005 nr. 28 om straff skal § 412 om endringer "
    "i andre lover, nr. 179 om endringer i folketrygdloven, lyde:"
)
VIII = (
    _p(INTRO),
    _p(UNDER),
    _p("179. I lov 28. februar 1997 nr. 19 om folketrygd gjøres følgende endringer:"),
    _p("§ 13-12 første ledd bokstav e skal lyde:"),
    _ledd("medlemmer som utfører samfunnsstraff etter straffeloven § 48,"),
)
STRAKS = (_p("Loven trer i kraft straks."),)


def _section(label: str, nodes: tuple[str, ...]) -> str:
    return f'<section class="section"><h2>{label}</h2>{"".join(nodes)}</section>'


def _law(refid: str, member: str, changes: tuple[str, ...], *parts: tuple[str, tuple[str, ...]],
         title: str = "Lov om endringer") -> Document:  # fmt: skip
    body = "".join(_section(label, nodes) for label, nodes in (*parts, ("IX", STRAKS)))
    year, month, day = refid.split("/")[1].split("-")[:3]
    published = f"{year}-{month}-{day} 12:00"
    return _doc(member, _header(refid, published[:10], published, title, changes), body)


AMENDS = (
    _p("I lov 20. mai 2005 nr. 28 om straff gjøres følgende endringer:"),
    _p("§ 412 skal lyde:"),
    _future("§412", "Endringer i andre lover", "179. Folketrygdloven endres."),
)
INTERMEDIATE_LAW = _law(LAW, "lti/2009/nl-20090619-074.xml", (ACT,), ("I", AMENDS), title=LAW_TITLE)
CHAINED = _law(
    LATER, LATER_MEMBER, (FOLKETRYGD, LAW), ("VIII", VIII),
    title="Lov om endringer i straffeprosessloven mv.",
)  # fmt: skip


def _owed(text: str, part: str, node: int, refid: str = LATER, member: str = LATER_MEMBER) -> str:
    digest = sha256(text.encode("utf-8")).hexdigest()
    return f"{refid}#{part}:{node}: {INTERMEDIATE} ({member}; quote sha256 {digest})"


def _evidence(*chained: Document, amenders: tuple[Document, ...] = ()) -> Evidence:
    return Evidence(
        act=ACT, archives=(), baseline=BASE, amenders=(INTERMEDIATE_LAW, *amenders),
        decisions=(), chained=chained,
    )  # fmt: skip


def _problems(*chained: Document, at: date = date(2016, 1, 1)) -> tuple[str, ...]:
    evidence = _evidence(*chained)
    return state_at(evidence, events_for(evidence), at).act_level_problems


# --------------------------------------------------------------------------- the straffeloven chain


def test_a_member_changing_the_intermediate_laws_amendment_of_the_act_owes_the_act() -> None:
    """RED on main: 2010-76 VIII rewrites 2009-74's § 412 nr. 179 and no problem named it."""
    assert _problems(CHAINED) == (_owed(INTRO, "VIII", 0), _owed(UNDER, "VIII", 1))


def test_without_the_chained_member_the_act_owes_nothing() -> None:
    assert _problems() == ()


def test_the_problem_holds_before_the_members_publication() -> None:
    """Clarification 1: the publication is provenance; a later law may act retroactively."""
    assert _problems(CHAINED, at=date(2009, 7, 1)) == _problems(CHAINED, at=date(2016, 1, 1))


def test_the_members_publication_is_recorded_as_provenance_not_as_a_bound() -> None:
    evidence = _evidence(CHAINED)
    owed = [s for s in silences_for(evidence, events_for(evidence)) if INTERMEDIATE in s.problem]
    assert {s.known_from for s in owed} == {
        date(2010, 12, 10)
    }  # every silence holds at every date (#1403)


def test_nothing_is_applied_from_the_chained_member() -> None:
    """No speculative application: the intermediate law's § 412 stays as replayed today."""
    evidence = _evidence(CHAINED)
    with_chain = state_at(evidence, events_for(evidence), date(2016, 1, 1))
    without = state_at(_evidence(), events_for(_evidence()), date(2016, 1, 1))
    assert with_chain.applied == without.applied
    assert not any(op.startswith(f"{LATER}#") for op in with_chain.applied)


def test_the_report_lists_the_chained_member_with_its_digest() -> None:
    report = build_report(_evidence(CHAINED), [date(2016, 1, 1)], None, [])
    chained = [m for m in report["members"] if m["role"] == "chained"]
    assert [(m["member"], m["sha256"]) for m in chained] == [(LATER_MEMBER, CHAINED.sha256)]


# --------------------------------------------------------------------------- what stays its own

OWN = "I lov 19. juni 2009 nr. 74 skal § 3 lyde:"
ORDINARY_TITLE = "Lov om folketrygd (folketrygdloven)"


def _ordinary() -> Document:
    """An ordinary act that once amended the act in passing."""
    return _law(
        FOLKETRYGD, "lti/1997/nl-19970228-019.xml", (ACT,), ("I", AMENDS), title=ORDINARY_TITLE
    )


def _listing(
    *parts: tuple[str, tuple[str, ...]], lists: tuple[str, ...] = (FOLKETRYGD,)
) -> Document:
    return _law("lov/2011-01-07-1", "lti/2011/nl-20110107-001.xml", lists, *parts)


def _problems_with(intermediate: Document, member: Document) -> tuple[str, ...]:
    evidence = Evidence(
        act=ACT, archives=(), baseline=BASE, amenders=(intermediate,), decisions=(),
        chained=(member,),
    )  # fmt: skip
    return state_at(evidence, events_for(evidence), date(2016, 1, 1)).act_level_problems


def test_an_own_text_amendment_of_an_act_that_once_amended_the_act_is_not_owed() -> None:
    own = ("I", (_p("I lov 28. februar 1997 nr. 19 om folketrygd skal § 8 lyde:"), _ledd("Ny.")))
    assert _problems_with(_ordinary(), _listing(own)) == ()


def test_a_payload_quoting_the_act_in_passing_does_not_tie_the_member_to_it() -> None:
    passing = _ledd("medlemmer som utfører samfunnsstraff etter straffeloven § 48,")
    own = ("I", (_p("I lov 28. februar 1997 nr. 19 om folketrygd skal § 8 lyde:"), passing))
    assert _problems_with(_ordinary(), _listing(own)) == ()


def test_a_new_acts_own_provision_citing_the_act_is_not_owed() -> None:
    """kommuneloven shape: its own text refers to straffeloven; that amends nothing."""
    cites = _ledd("Overtredelse av § 17 om taushetsplikt straffes etter straffeloven § 209.")
    assert _problems_with(_ordinary(), _listing(("Kapittel 4", (cites,)))) == ()


def test_a_header_list_of_amended_acts_naming_the_act_is_not_owed() -> None:
    """2010-76 opens so: the list names 2009-74 by its title, which names straffeloven."""
    listed = _p(f"Endringer i følgende lover: Lov 19. juni 2009 nr. 74 {LAW_TITLE[4:]}.")
    assert _problems_with(INTERMEDIATE_LAW, _listing(("", (listed,)), lists=(LAW,))) == ()


OTHER = (
    "I lov 28. februar 1997 nr. 19 om folketrygd skal endringen i lov 20. april 2018 nr. 8 om "
    "grensetilsyn § 8 lyde:"
)


def test_an_amendment_of_an_amendment_of_another_act_is_not_owed() -> None:
    assert _problems_with(_ordinary(), _listing(("I", (_p(OTHER), _ledd("Ny."))))) == ()


def test_any_operation_on_a_pure_amending_act_naming_the_act_is_owed() -> None:
    """#1106's rule, now for a member that lists only the intermediate law."""
    member = _listing(("I", (_p(OWN), _ledd("Ny tekst."))), lists=(LAW,))
    assert _problems_with(INTERMEDIATE_LAW, member) == (
        _owed(OWN, "I", 0, "lov/2011-01-07-1", "lti/2011/nl-20110107-001.xml"),
    )


DEFERRED = "Endringen i lov 19. juni 2009 nr. 74 trer i kraft 1. januar 2012."


def test_a_clause_changing_the_intermediate_laws_commencement_is_owed() -> None:
    """lov/2007-12-21-118 III shape: the amendment of the act may now take effect elsewhen."""
    member = _listing(("I", (_p(DEFERRED),)), lists=(LAW,))
    assert _problems_with(INTERMEDIATE_LAW, member) == (
        _owed(DEFERRED, "I", 0, "lov/2011-01-07-1", "lti/2011/nl-20110107-001.xml"),
    )


DIRECT = "I lov 20. mai 2005 nr. 28 om straff skal § 1 lyde:"


def test_an_operation_for_the_act_in_a_member_not_listing_it_is_owed_and_not_applied() -> None:
    member = _listing(("I", (_p(DIRECT), _ledd("Loven gjelder fortsatt."))))
    evidence = Evidence(
        act=ACT, archives=(), baseline=BASE, amenders=(_ordinary(),), decisions=(),
        chained=(member,),
    )  # fmt: skip
    state = state_at(evidence, events_for(evidence), date(2016, 1, 1))
    assert state.act_level_problems == (
        _owed(DIRECT, "I", 0, "lov/2011-01-07-1", "lti/2011/nl-20110107-001.xml"),
    )
    assert not any(op.startswith("lov/2011-01-07-1#") for op in state.applied)


# --------------------------------------------------------------------------- identity

DATE_ONLY = "I lov 20. mai 2005 om straff skal § 1 lyde:"
OTHER_YEAR = "I straffeloven 1902 skal § 1 lyde:"


def test_a_date_only_citation_that_may_be_the_act_is_owed() -> None:
    """Ambiguous identity is not resolved in the act's favour: it is owed."""
    member = _listing(("I", (_p(DATE_ONLY), _ledd("Ny."))))
    assert _problems_with(_ordinary(), member) == (
        _owed(DATE_ONLY, "I", 0, "lov/2011-01-07-1", "lti/2011/nl-20110107-001.xml"),
    )


def test_the_short_title_with_another_year_names_another_act() -> None:
    member = _listing(("I", (_p(OTHER_YEAR), _ledd("Ny."))))
    assert _problems_with(_ordinary(), member) == ()


# --------------------------------------------------------------------------- collection


def _xml(refid: str, title: str, changes: tuple[str, ...], published: str, nodes: str) -> bytes:
    header = _header(refid, published[:10], published, title, changes)
    return f"<html><body>{header}<main>{_section('I', (nodes,))}</main></body></html>".encode()


ENACTED_XML = _bytes_of(_ENACTED)
L1 = _xml(LAW, LAW_TITLE, (ACT,), "2009-06-19 12:00", "".join(AMENDS))
M1 = _xml(LATER, "Lov om endringer i straffeprosessloven mv.", (LAW,), "2010-12-10 12:00",
          "".join(VIII))  # fmt: skip
ITS_OWN = "I lov 10. desember 2010 nr. 76 skal del VII lyde:"
M2 = _xml("lov/2012-01-06-2", "Lov om endring", (LATER,), "2012-01-06 12:00", _p(ITS_OWN))
M3 = _xml("lov/2013-01-04-3", "Lov om endring", ("lov/2012-01-06-2",), "2013-01-04 12:00",
          _p("I lov 6. januar 2012 nr. 2 skal ny del lyde:") + _p(DIRECT))  # fmt: skip
BOTH = _xml("lov/2014-01-03-4", "Lov om endring", (ACT, LAW), "2014-01-03 12:00", _p(DIRECT))
LAYOUT = {
    "lti/2005/nl-20050520-028.xml": ENACTED_XML,
    "lti/2009/nl-20090619-074.xml": L1,
    LATER_MEMBER: M1,
    "lti/2012/nl-20120106-002.xml": M2,
    "lti/2013/nl-20130104-003.xml": M3,
    "lti/2014/nl-20140103-004.xml": BOTH,
}


def _archive(path: Path, members: dict[str, bytes]) -> Path:
    with tarfile.open(path, "w:bz2") as tar:
        for name, body in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    return path


def _collected(tmp_path: Path, layout: dict[str, bytes]) -> Evidence:
    """The enacting act and the intermediate law in one archive; every later law in another."""
    old, new = dict(list(layout.items())[:2]), dict(list(layout.items())[2:])
    first = _archive(tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", old)
    second = _archive(tmp_path / "lovtidend-avd1-2026.tar.bz2", new)
    return collect(ACT, [first, second])


def test_collect_reaches_every_law_amending_an_amender_through_header_lists(
    tmp_path: Path,
) -> None:
    """Across archives, at any depth, each once; a member listing the act stays an amender."""
    evidence = _collected(tmp_path, LAYOUT)
    assert [d.member for d in evidence.amenders] == [
        "lti/2009/nl-20090619-074.xml",
        "lti/2014/nl-20140103-004.xml",
    ]
    assert [d.member for d in evidence.chained] == [
        LATER_MEMBER,
        "lti/2012/nl-20120106-002.xml",
        "lti/2013/nl-20130104-003.xml",
    ]


def test_a_deeper_member_is_owed_only_when_it_names_the_act(tmp_path: Path) -> None:
    """Depth two (2012-2, its own text) is not owed; depth three names straffeloven and is."""
    problems = _problems_of(_collected(tmp_path, LAYOUT))
    deeper = [p for p in problems if p.startswith(("lov/2012-01-06-2#", "lov/2013-01-04-3#"))]
    assert deeper == [_owed(DIRECT, "I", 1, "lov/2013-01-04-3", "lti/2013/nl-20130104-003.xml")]


def _problems_of(evidence: Evidence) -> tuple[str, ...]:
    return state_at(evidence, events_for(evidence), date(2016, 1, 1)).act_level_problems


def test_a_member_listing_two_amenders_is_collected_once(tmp_path: Path) -> None:
    twice = _xml("lov/2015-01-02-5", "Lov om endring", (LAW, "lov/2014-01-03-4"),
                 "2015-01-02 12:00", _p(OWN))  # fmt: skip
    evidence = _collected(tmp_path, {**LAYOUT, "lti/2015/nl-20150102-005.xml": twice})
    chained = [d.member for d in evidence.chained]
    assert chained.count("lti/2015/nl-20150102-005.xml") == 1


def test_the_core_case_is_owed_when_the_intermediate_law_sits_in_another_archive(
    tmp_path: Path,
) -> None:
    problems = _problems_of(_collected(tmp_path, LAYOUT))
    assert _owed(INTRO, "I", 0) in problems
    assert _owed(UNDER, "I", 1) in problems


def test_collect_reads_no_archive_more_often_for_chained_members(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Chained members are read in the amenders' pass, not in one of their own."""
    passes: list[str] = []
    real = archive_mod.read_members

    def counted(path: Path, names: Iterable[str]) -> dict[str, Document]:
        passes.append(path.name)
        return real(path, names)

    monkeypatch.setattr(archive_mod, "read_members", counted)
    (tmp_path / "chained").mkdir()
    (tmp_path / "none").mkdir()
    _collected(tmp_path / "chained", LAYOUT)
    with_chain, passes[:] = list(passes), []
    chained = {LATER_MEMBER, "lti/2012/nl-20120106-002.xml", "lti/2013/nl-20130104-003.xml"}
    _collected(tmp_path / "none", {k: v for k, v in LAYOUT.items() if k not in chained})
    assert sorted(with_chain) == sorted(passes)


# --------------------------------------------------------------------------- review probes (#1109)

BARE = "§ 412 nr. 179 skal lyde:"


def test_an_instruction_citing_nothing_is_read_for_the_laws_the_header_lists() -> None:
    """The member's header is the evidence that put it in the chain; its body may cite nothing."""
    member = _listing(("I", (_p(BARE), _ledd("179. Ny tekst."))), lists=(LAW,))
    assert _problems_with(INTERMEDIATE_LAW, member) == (
        _owed(BARE, "I", 0, "lov/2011-01-07-1", "lti/2011/nl-20110107-001.xml"),
    )


def test_the_members_own_commencement_clause_is_not_owed() -> None:
    """2010-76's last part: "Loven trer i kraft straks." concerns the member, not the chain."""
    member = _listing(("I", (_p(BARE), _ledd("179. Ny tekst."))), lists=(LAW,))
    problems = _problems_with(INTERMEDIATE_LAW, member)
    assert not any("#IX:" in p for p in problems)


COMMENCED = "Lov 28. februar 1997 nr. 19 om folketrygd del I trer i kraft 1. januar 2012."
REPEALED = "Lov 28. februar 1997 nr. 19 om folketrygd oppheves."
OWN_REPEAL = "I lov 28. februar 1997 nr. 19 om folketrygd oppheves § 8."


@pytest.mark.parametrize("text", [COMMENCED, REPEALED])
def test_commencing_or_repealing_an_ordinary_law_that_amends_the_act_is_owed(text: str) -> None:
    """Its amendment of the act may not be in force yet: when it takes effect, if ever, moves."""
    assert _problems_with(_ordinary(), _listing(("I", (_p(text),)))) == (
        _owed(text, "I", 0, "lov/2011-01-07-1", "lti/2011/nl-20110107-001.xml"),
    )


def test_repealing_one_provision_of_an_ordinary_law_stays_its_own() -> None:
    assert _problems_with(_ordinary(), _listing(("I", (_p(OWN_REPEAL),)))) == ()


NYNORSK = "I lov 28. februar 1997 nr. 19 om folketrygd skal § 8 lyda:"


def test_a_nynorsk_payload_quoting_the_act_in_passing_is_not_owed() -> None:
    passing = _ledd("medlemmer som utfører samfunnsstraff etter straffeloven § 48,")
    assert _problems_with(_ordinary(), _listing(("I", (_p(NYNORSK), passing)))) == ()


def test_two_unlabelled_parts_keep_apart() -> None:
    member = _listing(("", (_p(OWN), _ledd("Ny."))), ("", (_p(OWN), _ledd("Ny."))), lists=(LAW,))
    problems = _problems_with(INTERMEDIATE_LAW, member)
    owed = [p for p in problems if p.startswith("lov/2011-01-07-1#[")]
    assert [p.split(":", 1)[0] for p in owed] == ["lov/2011-01-07-1#[0]", "lov/2011-01-07-1#[1]"]


def test_every_replayed_state_of_the_report_carries_the_problem() -> None:
    """The report path (``_states``, the #1196 actwide path's context) blankets too."""
    report = build_report(_evidence(CHAINED), [date(2009, 7, 1), date(2026, 11, 6)], None, [])
    for state in report["states"]:
        assert _owed(UNDER, "VIII", 1) in state["act_level_problems"]


def test_collect_terminates_on_a_cycle_and_excludes_a_disconnected_cycle(tmp_path: Path) -> None:
    """Only laws reachable from an amender belong to the chain, even with cycles."""
    cycle_amender = _xml(LAW, LAW_TITLE, (ACT, LATER), "2009-06-19 12:00", "".join(AMENDS))
    unrelated_a = _xml(
        "lov/2017-01-06-7",
        "Lov om endring",
        ("lov/2018-01-05-8",),
        "2017-01-06 12:00",
        _p(DIRECT),
    )
    unrelated_b = _xml(
        "lov/2018-01-05-8",
        "Lov om endring",
        ("lov/2017-01-06-7",),
        "2018-01-05 12:00",
        _p(DIRECT),
    )
    layout = {
        **LAYOUT,
        "lti/2009/nl-20090619-074.xml": cycle_amender,
        "lti/2017/nl-20170106-007.xml": unrelated_a,
        "lti/2018/nl-20180105-008.xml": unrelated_b,
    }
    evidence = _collected(tmp_path, layout)
    assert [d.member for d in evidence.chained] == [
        LATER_MEMBER,
        "lti/2012/nl-20120106-002.xml",
        "lti/2013/nl-20130104-003.xml",
    ]
