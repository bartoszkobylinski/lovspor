"""#1134 R2 (owner ruling 2026-12-05): an act's identity as of a decision, from a pinned intro.

An amending-law intro published on or before the decision that names the act by date, number
and parenthesised short title identifies it, when the act has no pinned enacting member. Fail
closed on future evidence, a retitling or an unreadable member between the evidence and the
decision, intros that disagree, and every source the ruling bars (the "Endringer i følgende
lover" list, headings, regulations, gjeldende-lover). Every replay reads one decision alike.

The archives are synthetic. EVIDENCE_PART_I is the pinned part I intro of
lti/2020/nl-20200424-033.xml (lovtidend-avd1-2001-2025.tar.bz2 of the 2026-12-01 pins, member
sha256 d01dc248b83d44dd77b2e7bd5b5624114c52a49be84c1bb3835c0e50af4688b3, published
2020-04-24 12:00), and
EVIDENCE_LIST its "Endringer i følgende lover" entry; PART_I is lov/2020-12-04-135's own part I
intro, which gives no short title.
"""

from datetime import date
from pathlib import Path

import pytest

from lovspor.legaltime import run
from lovspor.legaltime.archive import Evidence, collect
from lovspor.legaltime.dated_titles import (
    BLOCKED,
    CONFLICT,
    NO_EVIDENCE,
    intro_name,
    reading,
    titles_at,
)
from lovspor.legaltime.scopes import ORPHAN
from tests.unit.test_legaltime_861_act_named_lists import PART_I, REST, STRPL
from tests.unit.test_legaltime_1134_amended_act_titles import (
    DECISION,
    STRPL_LIST,
    THREE,
    _archive,
    _decision,
    _header,
    _law,
    _members,
    _section,
    _timings,
)

EVIDENCE_PART_I = (
    "I lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker (straffeprosessloven) gjøres "
    "følgende endringer:"
)
EVIDENCE_LIST = (
    "Endringer i følgende lover: Lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker "
    "(Straffeprosessloven)."
)
EVIDENCE = "lti/2020/nl-20200424-033.xml"
NAMED = {**THREE, STRPL: "straffeprosessloven"}


def _amender(refid: str, published: str, *parts: str, lead: str = "") -> bytes:
    """A pinned Lovtidend law amending straffeprosessloven: a lead list, then its parts."""
    head = _header(refid, "Lov om endringer i straffeprosessloven", published, (STRPL,))
    listed = f'<article class="defaultP">{lead}</article>' if lead else ""
    return (head + listed + "".join(parts) + "</main></body></html>").encode()


def _evidence(published: str = "2020-04-24 12:00", intro: str = EVIDENCE_PART_I) -> bytes:
    return _amender(
        "lov/2020-04-24-33", published, _section("I", intro, "§ 216 a oppheves."),
        lead=EVIDENCE_LIST,
    )  # fmt: skip


def _retitling_of_strpl(intro: str) -> bytes:
    title = (
        f'<section class="section"><h2>I</h2><article class="legalP">{intro}</article>'
        '<article class="defaultP">Lovens tittel skal lyde:</article>'
        '<article class="defaultP"><i>Lov om noe annet (annetloven)</i></article></section>'
    )
    return _amender("lov/2020-06-19-84", "2020-06-19 12:30", title)


def _replays(tmp_path: Path, extra: dict[str, bytes]) -> dict[str, Evidence]:
    members = _members(
        *THREE, law=_law(with_strpl=True), decision=_decision(f"{STRPL_LIST} {REST}")
    )
    archive = _archive(tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", {**members, **extra})
    return {act: collect(act, [archive]) for act in THREE}


def _decision_titles(evidence: Evidence) -> dict[str, str]:
    (decision,) = [d for d in evidence.decisions if d.member == DECISION]
    decisions = run.decisions_for(evidence)
    return titles_at(decisions.short_titles, decisions.dated_titles, decision)


def _strpl_reading(evidence: Evidence) -> tuple[str | None, str | None, str | None]:
    (record,) = [t for t in evidence.dated_titles if t.act == STRPL]
    (decision,) = [d for d in evidence.decisions if d.member == DECISION]
    found = reading(record, decision)
    return found.name, found.evidence.member if found.evidence else None, found.refusal


def _all_orphan(replays: dict[str, Evidence]) -> bool:
    return all({t[2] for t in _timings(e).values()} == {ORPHAN} for e in replays.values())


def test_a_dated_intro_identifies_the_act_alike_in_every_replay(tmp_path: Path) -> None:
    """FOR-2020-12-04-2592's shape with the 2020-04-24 intro pinned: every replay gives the
    decision the same four titles, the same evidence, and reads the list the same way."""
    replays = _replays(tmp_path, {EVIDENCE: _evidence()})
    assert {act: _decision_titles(e) for act, e in replays.items()} == dict.fromkeys(THREE, NAMED)
    assert {_strpl_reading(e) for e in replays.values()} == {
        ("straffeprosessloven", EVIDENCE, None)
    }
    assert len({e.dated_titles for e in replays.values()}) == 1
    strl, vold, polreg = (_timings(replays[act]) for act in THREE)
    assert strl == {
        "lov/2005-05-20-28 §27": ("dated", date(2020, 12, 4), ""),
        "lov/2005-05-20-28 §77": ("dated", date(2021, 1, 1), ""),
    }
    assert vold == {"lov/2001-04-20-13 §1": ("dated", date(2020, 12, 4), "")}
    assert polreg == {"lov/2010-05-28-16 §12": ("dated", date(2020, 12, 4), "")}
    report = run.build_report(replays["lov/2005-05-20-28"], [date(2021, 1, 1)], None, [])
    assert report["replay_version"] == "legaltime-replay-16"
    assert [(r["act"], r["name"]) for r in report["dated_readings"]] == [
        (STRPL, "straffeprosessloven")
    ]
    assert report["dated_titles"][0]["clauses"][0]["member"] == EVIDENCE


def test_the_static_map_stays_decision_independent(tmp_path: Path) -> None:
    """The global title map does not learn the dated identity: the act stays NO_MEMBER there."""
    evidence = _replays(tmp_path, {EVIDENCE: _evidence()})["lov/2005-05-20-28"]
    assert run.decisions_for(evidence).short_titles == THREE
    assert {t.act: t.refusal for t in evidence.titles}[STRPL] == (
        "no pinned Lovtidend enacting member"
    )


@pytest.mark.parametrize(
    "published",
    ["2020-12-07 12:00", "2020-12-04 16:00"],
    ids=["later-day", "same-day-after-the-decision"],
)
def test_evidence_published_after_the_decision_is_never_used(
    tmp_path: Path, published: str
) -> None:
    replays = _replays(tmp_path, {EVIDENCE: _evidence(published)})
    assert {_strpl_reading(e) for e in replays.values()} == {(None, None, NO_EVIDENCE)}
    assert _all_orphan(replays)


RETITLE = "lti/2020/nl-20200619-084.xml"


@pytest.mark.parametrize(
    ("intro", "evidence"),
    [
        (PART_I, EVIDENCE),
        ("Følgende endringer gjøres:", EVIDENCE),
        (EVIDENCE_PART_I, RETITLE),
    ],
    ids=["attributed", "unattributed", "the-latest-intro-itself-retitles"],
)
def test_a_retitling_between_evidence_and_decision_refuses(
    tmp_path: Path, intro: str, evidence: str
) -> None:
    """A pinned law published from the intro's day to the decision changes the act's title, or
    a title change it holds cannot be attributed: no identity, the list stays unread. The
    window includes the evidence itself: an intro whose law retitles the act names it as it was."""
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), RETITLE: _retitling_of_strpl(intro)})
    assert {_strpl_reading(e) for e in replays.values()} == {(None, evidence, BLOCKED + RETITLE)}
    assert _all_orphan(replays)


def test_a_retitling_before_the_evidence_does_not_refuse(tmp_path: Path) -> None:
    """The intro states the title as of its own publication: an older retitling is behind it."""
    older = _amender(
        "lov/2019-06-21-50", "2019-06-21 12:00",
        _section("I", EVIDENCE_PART_I, "Lovens tittel skal lyde:", "Lov om noe (noeloven)"),
    )  # fmt: skip
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), "lti/2019/nl-20190621-050.xml": older})
    assert {_strpl_reading(e) for e in replays.values()} == {
        ("straffeprosessloven", EVIDENCE, None)
    }


def test_intros_that_disagree_refuse(tmp_path: Path) -> None:
    """Two intros published by the decision give the act different short titles: fail closed."""
    other = _evidence(
        "2020-03-27 12:00", EVIDENCE_PART_I.replace("straffeprosessloven", "straffeprosesslova")
    ).replace(b"lov/2020-04-24-33", b"lov/2020-03-27-15")
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), "lti/2020/nl-20200327-015.xml": other})
    expected = CONFLICT + "straffeprosesslova, straffeprosessloven"
    assert {_strpl_reading(e) for e in replays.values()} == {(None, None, expected)}
    assert _all_orphan(replays)


@pytest.mark.parametrize(
    ("member", "refused"),
    [
        ("lti/2020/nl-20200901-100.xml", True),
        ("lti/2020/nl-20200424-099.xml", True),
        ("lti/2020/broken.xml", True),
        ("lti/2019/nl-20190901-100.xml", False),
    ],
    ids=["in-window", "evidence-day", "undated", "before-evidence"],
)
def test_an_unreadable_member_in_the_window_refuses(
    tmp_path: Path, member: str, refused: bool
) -> None:
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), member: b"<html><body>unreadable"})
    expected = (
        (None, EVIDENCE, BLOCKED + member) if refused else ("straffeprosessloven", EVIDENCE, None)
    )
    assert {_strpl_reading(e) for e in replays.values()} == {expected}
    assert _all_orphan(replays) is refused


def test_a_list_only_source_is_refused(tmp_path: Path) -> None:
    """lov/2020-12-04-135's shape: its part I intro gives no short title; the short title is
    only in its "Endringer i følgende lover" list, which is never a title source."""
    law = _amender(
        "lov/2020-11-20-130", "2020-11-20 12:00", _section("I", PART_I, "§ 94 oppheves."),
        lead=EVIDENCE_LIST,
    )  # fmt: skip
    replays = _replays(tmp_path, {"lti/2020/nl-20201120-130.xml": law})
    assert {_strpl_reading(e) for e in replays.values()} == {(None, None, NO_EVIDENCE)}
    assert _all_orphan(replays)


def test_barred_sources_give_no_identity(tmp_path: Path) -> None:
    """The intro in a regulation, in gjeldende-lover, as a heading, or in a law whose header
    does not list the act: none is evidence."""
    regulation = _amender("forskrift/2020-04-24-600", "2020-04-24 12:00",
                          _section("I", EVIDENCE_PART_I, "§ 216 a oppheves."))  # fmt: skip
    heading = _amender(
        "lov/2020-04-24-33", "2020-04-24 12:00",
        f'<section class="section"><h2>{EVIDENCE_PART_I}</h2>'
        '<article class="legalP">§ 216 a oppheves.</article></section>',
    )  # fmt: skip
    unlisted = _evidence().replace(f"<li>{STRPL}</li>".encode(), b"")
    for extra in (
        {"lti/2020/sf-20200424-0600.xml": regulation},
        {"nl/nl-20200424-033.xml": _evidence()},
        {EVIDENCE: heading},
        {EVIDENCE: unlisted},
    ):
        replays = _replays(tmp_path, extra)
        assert {_strpl_reading(e) for e in replays.values()} == {(None, None, NO_EVIDENCE)}
        assert _all_orphan(replays)


@pytest.mark.parametrize(
    ("text", "name"),
    [
        (EVIDENCE_PART_I, "straffeprosessloven"),
        (
            "3. I lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker (straffeprosessloven) "
            "skal § 118 første ledd første og nytt annet punktum lyde: Ny tekst (annetloven).",
            "straffeprosessloven",
        ),
        (
            "I lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker (Straffeprosessloven) "
            "skal § 230 annet ledd første punktum lyde:",
            "straffeprosessloven",
        ),
        (PART_I, None),
        (EVIDENCE_LIST, None),
        (
            "I lov 21. juni 2013 nr. 86 om endringer i straffeprosessloven mv. oppheves i del I om "
            "endringer i lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker "
            "(straffeprosessloven) følgende:",
            None,
        ),
        (EVIDENCE_PART_I.replace("nr. 25", "nr. 26"), None),
        (EVIDENCE_PART_I.replace(" nr. 25", ""), None),
    ],
    ids=[
        "pinned-033",
        "numbered-item",
        "capitalised",
        "no-short-title",
        "list",
        "another-act-first",
        "other-number",
        "no-number",
    ],
)
def test_intro_grammar(text: str, name: str | None) -> None:
    assert intro_name(text, STRPL) == name
