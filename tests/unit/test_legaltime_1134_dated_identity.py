"""#1134 R2 (owner ruling, revised 2026-12-06): one approved identity, from an explicit allowlist.

The owner approved exactly one dated identity: lov/1981-05-22-25 is "straffeprosessloven" for
forskrift/2020-12-04-2592, on the evidence of lti/2020/nl-20200424-033.xml (sha256 d01dc248…,
published 2020-04-24). No other act, member or decision gains an identity. The entry holds only
when the member's bytes, publication day and own intro verify, the decision is the target and
the evidence precedes its day, and nothing from the evidence's publication to the decision's
day gives the act another title, retitles it or cannot be read. The 2004 nynorsk
"(straffeprosesslova)" stays visible in the audit and outside the window.

The archives are synthetic, so a test approves its synthetic member's own sha256 through
``collect(..., approved=…)``; one test checks the owner's ``APPROVED`` entry itself, and that the
synthetic bytes do not pass it. EVIDENCE_PART_I is the pinned part I intro of
lti/2020/nl-20200424-033.xml (lovtidend-avd1-2001-2025.tar.bz2 of the 2026-12-01 pins),
EVIDENCE_LIST its first two "Endringer i følgende lover" entries, NYNORSK_PART_II the part II
intro of
lti/2004/nl-20040702-061.xml (sha256 11a42cf8…), PART_I lov/2020-12-04-135's own part I
intro, which gives no short title.
"""

from datetime import date
from hashlib import sha256
from importlib import resources
from pathlib import Path

import pytest

from lovspor.legaltime import run
from lovspor.legaltime.archive import Evidence, collect, index_archive, window_members
from lovspor.legaltime.dated_scan import contradictions_in, member_text
from lovspor.legaltime.dated_titles import (
    APPROVED,
    BLOCKED,
    CONTRADICTED,
    NO_DECISION_DATE,
    NO_MANIFEST,
    NOT_BEFORE,
    NOT_NAMED,
    NOT_PINNED,
    NOT_TARGET,
    UNDATED,
    WINDOW_CHANGED,
    WRONG_DAY,
    WRONG_SHA,
    ApprovedIdentity,
    DatedTitle,
    intro_name,
    intro_names,
    reading,
    titles_at,
    window_mismatch,
)
from lovspor.legaltime.dated_window import (
    WINDOW_2592,
    WINDOW_2592_FILE,
    WINDOW_2592_SHA256,
    parse_manifest,
)
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.scopes import ORPHAN
from tests.unit.test_legaltime_861_act_named_lists import PART_I, REST, STRPL
from tests.unit.test_legaltime_1134_amended_act_titles import (
    DECISION,
    ENACTING,
    POLREG,
    STRL,
    STRPL_LIST,
    THREE,
    _archive,
    _decision,
    _enacting,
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
    "(Straffeprosessloven). Lov 28. mai 2010 nr. 16 om behandling av opplysninger i politiet og "
    "påtalemyndigheten (politiregisterloven)."
)
NYNORSK_PART_II = (
    "I lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker (straffeprosesslova) gjerast "
    "følgjande endringar:"
)
EVIDENCE = "lti/2020/nl-20200424-033.xml"
RETITLE = "lti/2020/nl-20200619-999.xml"  # synthetic: no pinned member has this path
TARGET = "forskrift/2020-12-04-2592"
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


def _approval(body: bytes, **changes: object) -> ApprovedIdentity:
    """The owner's entry with the synthetic member's own digest, or with ``changes``; its
    window manifest is the synthetic archive's own (``_replays``) unless ``changes`` gives one."""
    entry = APPROVED[0].model_copy(update={"member_sha256": sha256(body).hexdigest(), "window": ()})
    return entry.model_copy(update=changes)


def _retitling_of_strpl(intro: str, published: str = "2020-06-19 12:30") -> bytes:
    title = (
        f'<section class="section"><h2>I</h2><article class="legalP">{intro}</article>'
        '<article class="defaultP">Lovens tittel skal lyde:</article>'
        '<article class="defaultP"><i>Lov om noe annet (annetloven)</i></article></section>'
    )
    return _amender("lov/2020-06-19-999", published, title)


def _replays(
    tmp_path: Path,
    extra: dict[str, bytes],
    decision: bytes | None = None,
    approved: tuple[ApprovedIdentity, ...] | None = None,
) -> dict[str, Evidence]:
    decision = decision or _decision(f"{STRPL_LIST} {REST}")
    members = {**_members(*THREE, law=_law(with_strpl=True), decision=decision), **extra}
    archive = _archive(tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", members)
    if approved is None:
        approved = (_approval(extra[EVIDENCE]),) if EVIDENCE in extra else ()
    approved = tuple(_manifested(archive, a) for a in approved)
    return {act: collect(act, [archive], None, approved) for act in THREE}


def _manifested(archive: Path, approval: ApprovedIdentity) -> ApprovedIdentity:
    """The approval with the synthetic window as its manifest, unless it carries one."""
    if approval.window:
        return approval
    indexed = [(archive, index_archive(archive))]
    return approval.model_copy(update={"window": window_members(indexed, approval)})


def _target(evidence: Evidence) -> Document:
    (decision,) = [d for d in evidence.decisions if d.member == DECISION]
    return decision


def _decision_titles(evidence: Evidence) -> dict[str, str]:
    decisions = run.decisions_for(evidence)
    return titles_at(decisions.short_titles, decisions.dated_titles, _target(evidence))


def _strpl_reading(evidence: Evidence) -> tuple[str | None, str | None]:
    (record,) = evidence.dated_titles
    found = reading(record, _target(evidence))
    return found.name, found.refusal


def _alike(replays: dict[str, Evidence]) -> tuple[str | None, str | None]:
    """The one reading every replay gives the target decision (strict D6)."""
    (found,) = {_strpl_reading(e) for e in replays.values()}
    return found


def _all_orphan(replays: dict[str, Evidence]) -> bool:
    return all({t[2] for t in _timings(e).values()} == {ORPHAN} for e in replays.values())


GRANTED = ("straffeprosessloven", None)


def test_the_owner_approved_exactly_one_identity() -> None:
    assert (
        ApprovedIdentity(
            act="lov/1981-05-22-25",
            member="lti/2020/nl-20200424-033.xml",
            member_sha256="d01dc248b83d44dd77b2e7bd5b5624114c52a49be84c1bb3835c0e50af4688b3",
            published=date(2020, 4, 24),
            decision="forskrift/2020-12-04-2592",
            name="straffeprosessloven",
            window=WINDOW_2592,
        ),
    ) == APPROVED
    assert len(WINDOW_2592) == 1090
    assert sum("/nl-" in member for member, _ in WINDOW_2592) == 107
    assert sum("/sf-" in member for member, _ in WINDOW_2592) == 983
    assert ("lti/2020/nl-20200424-033.xml", APPROVED[0].member_sha256) in WINDOW_2592


def test_the_approved_evidence_identifies_the_act_alike_in_every_replay(tmp_path: Path) -> None:
    """FOR-2020-12-04-2592's shape with the approved intro: every replay gives the target the
    same four titles and reads its list the same way (strict D6)."""
    replays = _replays(tmp_path, {EVIDENCE: _evidence()})
    assert {act: _decision_titles(e) for act, e in replays.items()} == dict.fromkeys(THREE, NAMED)
    assert _alike(replays) == GRANTED
    assert len({e.dated_titles for e in replays.values()}) == 1
    strl, vold, polreg = (_timings(replays[act]) for act in THREE)
    assert strl == {
        f"{STRL} §27": ("dated", date(2020, 12, 4), ""),
        f"{STRL} §77": ("dated", date(2021, 1, 1), ""),
    }
    assert vold == {"lov/2001-04-20-13 §1": ("dated", date(2020, 12, 4), "")}
    assert polreg == {"lov/2010-05-28-16 §12": ("dated", date(2020, 12, 4), "")}
    report = run.build_report(replays[STRL], [date(2021, 1, 1)], None, [])
    assert report["replay_version"] == "legaltime-replay-17"
    assert [(r["act"], r["name"], r["refusal"]) for r in report["dated_readings"]] == [
        (STRPL, "straffeprosessloven", None)
    ]
    assert report["dated_readings"][0]["evidence"]["member"] == EVIDENCE
    assert report["dated_titles"][0]["approval"]["decision"] == TARGET


def test_the_static_map_stays_decision_independent(tmp_path: Path) -> None:
    evidence = _replays(tmp_path, {EVIDENCE: _evidence()})[STRL]
    assert run.decisions_for(evidence).short_titles == THREE
    assert {t.act: t.refusal for t in evidence.titles}[STRPL] == (
        "no pinned Lovtidend enacting member"
    )


def test_the_owner_entry_refuses_bytes_other_than_the_approved(tmp_path: Path) -> None:
    """Under the owner's own ``APPROVED`` the synthetic member's sha256 differs: refused."""
    body = _evidence()
    replays = _replays(tmp_path, {EVIDENCE: body}, approved=APPROVED)
    assert _alike(replays) == (None, WRONG_SHA + sha256(body).hexdigest())
    assert _all_orphan(replays)


@pytest.mark.parametrize(
    ("changes", "refusal"),
    [
        ({"member": "lti/2020/nl-20200424-034.xml"}, NOT_PINNED),
        ({"member_sha256": "0" * 64}, WRONG_SHA),
        ({"published": date(2020, 4, 23)}, WRONG_DAY),
        ({"name": "straffeprosesslova"}, NOT_NAMED),
    ],
    ids=["missing-member", "incorrect-sha", "other-day", "other-name"],
)
def test_an_entry_that_does_not_match_the_pins_refuses(
    tmp_path: Path, changes: dict[str, object], refusal: str
) -> None:
    body = _evidence()
    replays = _replays(tmp_path, {EVIDENCE: body}, approved=(_approval(body, **changes),))
    assert _alike(replays)[1].startswith(refusal)  # type: ignore[union-attr]
    assert _all_orphan(replays)


def test_an_evidence_member_without_a_publication_date_refuses(tmp_path: Path) -> None:
    body = _evidence().replace(b'<dd class="dateOfPublication">2020-04-24 12:00</dd>', b"")
    assert b"dateOfPublication" not in body
    replays = _replays(tmp_path, {EVIDENCE: body})
    assert _alike(replays) == (None, UNDATED)


@pytest.mark.parametrize(
    ("published", "approved_day", "refusal"),
    [
        ("2020-12-07 12:00", date(2020, 12, 7), NO_MANIFEST),
        ("2020-12-04 16:00", date(2020, 12, 4), NOT_BEFORE),
        ("2020-12-04 09:00", date(2020, 12, 4), NOT_BEFORE),
    ],
    ids=["later-day", "same-day-after", "same-day-before"],
)
def test_future_and_same_day_evidence_is_never_used(
    tmp_path: Path, published: str, approved_day: date, refusal: str
) -> None:
    """Evidence after the decision's day leaves an empty window, which carries no manifest and
    refuses (#1180); evidence on the decision's day refuses as not published before it."""
    body = _evidence(published)
    approval = _approval(body, published=approved_day)
    replays = _replays(tmp_path, {EVIDENCE: body}, approved=(approval,))
    assert _alike(replays) == (None, refusal)
    assert _all_orphan(replays)


def test_the_decision_day_is_the_earlier_of_its_date_and_its_publication(
    tmp_path: Path,
) -> None:
    """A target decision published on the evidence's day (synthetic): its day is that day, so
    the evidence does not precede it, whatever its refid's date."""
    early = _decision(f"{STRPL_LIST} {REST}").replace(b"2020-12-04 15:30", b"2020-04-24 15:30")
    replays = _replays(tmp_path, {EVIDENCE: _evidence()}, decision=early)
    assert _alike(replays) == (None, NOT_BEFORE)


@pytest.mark.parametrize(
    ("refid", "day"),
    [("forskrift/2020-03-02-300", "2020-03-02"), ("forskrift/2021-01-15-55", "2021-01-15")],
    ids=["before-the-evidence", "after-the-target"],
)
def test_no_identity_for_any_decision_but_the_target(tmp_path: Path, refid: str, day: str) -> None:
    """No retroactive identity before April 2020, and none for a later decision either."""
    replays = _replays(tmp_path, {EVIDENCE: _evidence()})
    for evidence in replays.values():
        other = parse_document(
            _decision(f"{STRPL_LIST} {REST}")
            .replace(b"forskrift/2020-12-04-2592", refid.encode())
            .replace(b"2020-12-04 15:30", f"{day} 15:30".encode()),
            "lti/x/sf-other.xml",
        )
        (record,) = evidence.dated_titles
        assert (reading(record, other).name, reading(record, other).refusal) == (None, NOT_TARGET)
        assert STRPL not in titles_at({}, evidence.dated_titles, other)


@pytest.mark.parametrize(
    ("intro", "published"),
    [
        (PART_I, "2020-06-19 12:30"),
        ("Følgende endringer gjøres:", "2020-06-19 12:30"),
        (EVIDENCE_PART_I, "2020-06-19 12:30"),
        (PART_I, "2020-12-04 09:00"),
        (PART_I, "2020-04-24 12:00"),
    ],
    ids=["attributed", "unattributed", "with-a-consistent-intro", "decision-day", "evidence-day"],
)
def test_a_retitling_inside_the_window_refuses(tmp_path: Path, intro: str, published: str) -> None:
    """Attributed to the act, or not attributable, from the evidence's day through the
    decision's: refused, with the retitling member named."""
    extra = {EVIDENCE: _evidence(), RETITLE: _retitling_of_strpl(intro, published)}
    replays = _replays(tmp_path, extra)
    assert _alike(replays) == (None, BLOCKED + RETITLE)
    assert _all_orphan(replays)


def test_a_retitling_before_the_evidence_does_not_refuse(tmp_path: Path) -> None:
    older = _amender(
        "lov/2019-06-21-50", "2019-06-21 12:00",
        _section("I", PART_I, "Lovens tittel skal lyde:", "Lov om noe (noeloven)"),
    )  # fmt: skip
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), "lti/2019/nl-20190621-050.xml": older})
    assert _alike(replays) == GRANTED


def test_the_2004_nynorsk_intro_stays_visible_and_outside_the_window(tmp_path: Path) -> None:
    """lti/2004/nl-20040702-061's "(straffeprosesslova)" predates the evidence: audited, not
    normalised, not refusing; so does the same intro after the decision. Inside the window it
    refuses."""
    nynorsk = _amender(
        "lov/2004-07-02-61", "2004-07-02 00:00", _section("II", NYNORSK_PART_II, "§ 1 oppheves.")
    )
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), "lti/2004/nl-20040702-061.xml": nynorsk})
    assert _alike(replays) == GRANTED
    (record,) = replays[STRL].dated_titles
    assert {(c.member, c.name) for c in record.clauses} == {
        ("lti/2004/nl-20040702-061.xml", "straffeprosesslova"),
        (EVIDENCE, "straffeprosessloven"),
    }
    assert {(c.member, c.name) for c in record.contradictions} == {
        ("lti/2004/nl-20040702-061.xml", "name: straffeprosesslova"),
        ("lti/2004/nl-20040702-061.xml", "year: 1981"),
        ("lti/2004/nl-20040702-061.xml", "number: nr. 25"),
        ("lti/2004/nl-20040702-061.xml", "long title: rettergangsmåten"),
    }  # audited with its provenance, outside the window
    later = nynorsk.replace(b"2004-07-02 00:00", b"2021-02-01 12:00")
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), "lti/2021/nl-20210201-061.xml": later})
    assert _alike(replays) == GRANTED  # after the decision: never evidence, never a conflict
    inside = nynorsk.replace(b"2004-07-02 00:00", b"2020-06-01 12:00")
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), "lti/2020/nl-20200601-061.xml": inside})
    assert _alike(replays) == (None, CONTRADICTED + "lti/2020/nl-20200601-061.xml")
    assert _all_orphan(replays)


@pytest.mark.parametrize(
    ("intro", "lead", "refused"),
    [
        (NYNORSK_PART_II, "", True),
        (PART_I, EVIDENCE_LIST.replace("(Straffeprosessloven)", "(Straffeprosesslova)"), True),
        (EVIDENCE_PART_I, "", False),
    ],
    ids=["other-name-intro", "other-name-list", "same-name"],
)
def test_an_undated_law_citing_another_name_refuses(
    tmp_path: Path, intro: str, lead: str, refused: bool
) -> None:
    """An undated law may stand anywhere, so another name in it refuses; the same name does not."""
    member = "lti/2019/nl-20190101-001.xml"
    undated = _amender("lov/2019-01-01-1", "", _section("I", intro, "§ 1 oppheves."), lead=lead)
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), member: undated})
    assert _alike(replays) == ((None, CONTRADICTED + member) if refused else GRANTED)


@pytest.mark.parametrize(
    ("member", "refused"),
    [
        ("lti/2020/nl-20200901-100.xml", True),
        ("lti/2020/nl-20200424-099.xml", True),
        ("lti/2019/nl-20191220-100.xml", True),
        ("lti/2020/broken.xml", True),
        ("lti/2021/nl-20210105-001.xml", False),
        ("lti/2020/sf-20200901-1000.xml", True),
        ("lti/2019/sf-20191220-1000.xml", True),
        ("lti/2021/sf-20210105-0001.xml", False),
        ("lti/2020/sf-broken.xml", True),
        ("nl/nl-20200901-100.xml", True),
        ("lti/sf-extra/nl-20200601-915.xml", True),
        ("./lti/2020/sf-20200601-0916.xml", True),
    ],
    ids=[
        "in-window",
        "evidence-day",
        "enacted-before",
        "undated",
        "after-decision",
        "regulation-in-window",
        "regulation-enacted-before",
        "regulation-after-decision",
        "regulation-undated",
        "outside-lovtidend",
        "law-under-an-sf-folder",
        "dot-slash-regulation",
    ],
)
def test_an_unreadable_member_that_may_fall_in_the_window_refuses(
    tmp_path: Path, member: str, refused: bool
) -> None:
    """#1181: the manifest cannot see a member it cannot read, so an unreadable Lovtidend
    member of any type refuses unless its path proves it outside the window. A path's day only
    bounds the publication from below: a member enacted any day up to the decision may be
    published inside the window, one enacted after the decision cannot, and one with no day in
    its path is undatable. Any unreadable member blocks, outside lti/ too: the archive is not
    what was reviewed."""
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), member: b"<html><body>unreadable"})
    assert _alike(replays) == ((None, BLOCKED + member) if refused else GRANTED)
    assert _all_orphan(replays) is refused


@pytest.mark.parametrize(
    ("act", "intro"),
    [
        (
            "lov/1999-07-16-66",
            "I lov 16. juli 1999 nr. 66 om Schengen informasjonssystem (SIS) gjøres følgende "
            "endringer:",
        ),
        (
            "lov/1984-06-15-74",
            "I lov 15. juni 1984 nr. 74 om internasjonal jernbanetransport (COTIF) gjøres "
            "følgende endringer:",
        ),
        (
            "lov/1997-06-19-82",
            "I lov 19. juni 1997 nr. 82 om pass (passgebyr) gjøres følgende endringer:",
        ),
    ],
    ids=["SIS", "COTIF", "passgebyr"],
)
def test_no_identity_without_an_approval(tmp_path: Path, act: str, intro: str) -> None:
    """The grammar reads these parentheticals; only an owner approval grants an identity."""
    law = _header("lov/2020-06-01-50", "Lov om endringer", "2020-06-01 12:00", (act, STRL))
    law += _section("I", intro, "§ 1 oppheves.")
    law += _section("II", "I lov 20. mai 2005 nr. 28 om straff gjøres følgende endringer:")
    law += "</main></body></html>"
    extra = {EVIDENCE: _evidence(), "lti/2020/nl-20200601-050.xml": law.encode()}
    evidence = _replays(tmp_path, extra)[STRL]
    assert intro_name(intro, act) is not None
    assert [t.act for t in evidence.dated_titles] == [STRPL]
    assert act not in _decision_titles(evidence)


def test_a_list_only_source_is_refused(tmp_path: Path) -> None:
    """lov/2020-12-04-135's shape: its part I intro gives no short title; the list's does not
    count, so the approved member does not verify."""
    law = _amender(
        "lov/2020-04-24-33", "2020-04-24 12:00", _section("I", PART_I, "§ 94 oppheves."),
        lead=EVIDENCE_LIST,
    )  # fmt: skip
    replays = _replays(tmp_path, {EVIDENCE: law})
    assert _alike(replays) == (None, NOT_NAMED)
    assert _all_orphan(replays)


def _heading() -> bytes:
    return _amender(
        "lov/2020-04-24-33", "2020-04-24 12:00",
        f'<section class="section"><h2>{EVIDENCE_PART_I}</h2>'
        '<article class="legalP">§ 216 a oppheves.</article></section>',
    )  # fmt: skip


def _as_title() -> bytes:
    return _amender(
        "lov/2020-04-24-33", "2020-04-24 12:00",
        f'<section class="section"><h2>I</h2><article class="legalP">{PART_I}</article>'
        '<article class="legalP">§ 84 oppheves.</article>'
        f'<article class="futuretitle">{EVIDENCE_PART_I}</article></section>',
    )  # fmt: skip


def _idle() -> bytes:
    return _amender(
        "lov/2020-04-24-33", "2020-04-24 12:00",
        _section("I", PART_I, "§ 84 oppheves."), _section("II", EVIDENCE_PART_I),
    )  # fmt: skip


@pytest.mark.parametrize(
    ("name", "body"),
    [
        ("lti/2020/nl-20200424-033.xml", _heading()),
        ("lti/2020/nl-20200424-033.xml", _as_title()),
        ("lti/2020/nl-20200424-033.xml", _idle()),
        (
            "lti/2020/nl-20200424-033.xml",
            _evidence().replace(f"<li>{STRPL}</li>".encode(), b""),
        ),
        (
            "lti/2020/nl-20200424-033.xml",
            _evidence().replace(b"lov/2020-04-24-33", b"forskrift/2020-04-24-600"),
        ),
        ("lti/2020/sf-20200424-0600.xml", _evidence()),
        ("nl/nl-20200424-033.xml", _evidence()),
    ],
    ids=[
        "heading",
        "inserted-title",
        "part-without-ops",
        "header-unlisted",
        "regulation-refid",
        "regulation-path",
        "gjeldende-lover",
    ],
)
def test_an_approved_member_from_a_barred_source_does_not_verify(
    tmp_path: Path, name: str, body: bytes
) -> None:
    approval = _approval(body, member=name)
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), name: body}, approved=(approval,))
    assert _alike(replays) == (None, NOT_NAMED)


def test_only_an_act_without_an_enacting_member_gets_a_dated_identity(tmp_path: Path) -> None:
    """politiregisterloven's enacting member declares no short title: an approval for it (and
    033's pinned part II intro naming it) never stands in for its enacting member."""
    part_ii = (
        "I lov 28. mai 2010 nr. 16 om behandling av opplysninger i politiet og "
        "påtalemyndigheten (politiregisterloven) skal § 50 nytt tredje ledd lyde:"
    )
    head = _header("lov/2020-04-24-33", "Lov om endringer", "2020-04-24 12:00", (STRPL, POLREG))
    law = head + _section("I", EVIDENCE_PART_I, "§ 216 a oppheves.")
    law += _section("II", part_ii, "Ny tekst.") + "</main></body></html>"
    body = law.encode()
    approved = (_approval(body), _approval(body, act=POLREG, name="politiregisterloven"))
    untitled = _enacting(POLREG, "Lov om politiregistre")
    replays = _replays(tmp_path, {EVIDENCE: body, ENACTING[POLREG][0]: untitled}, approved=approved)
    assert {tuple(t.act for t in e.dated_titles) for e in replays.values()} == {(STRPL,)}
    assert {POLREG in _decision_titles(e) for e in replays.values()} == {False}


def test_a_dated_identity_never_overrides_a_static_title(tmp_path: Path) -> None:
    evidence = _replays(tmp_path, {EVIDENCE: _evidence()})[STRL]
    (record,) = evidence.dated_titles
    other = DatedTitle.model_validate(
        {
            **record.model_dump(), "act": STRL, "clauses": [],
            "approval": {**record.approval.model_dump(), "act": STRL, "name": "annetloven"},
        }
    )  # fmt: skip
    assert reading(other, _target(evidence)).name == "annetloven"
    assert titles_at(THREE, [other], _target(evidence)) == THREE


def test_intro_names_needs_the_act_in_the_header() -> None:
    listed = parse_document(_evidence(), EVIDENCE)
    unlisted = parse_document(_evidence().replace(f"<li>{STRPL}</li>".encode(), b""), EVIDENCE)
    assert [name for name, _ in intro_names(listed, STRPL)] == ["straffeprosessloven"]
    assert intro_names(unlisted, STRPL) == []


@pytest.mark.parametrize(
    ("text", "name"),
    [
        (EVIDENCE_PART_I, "straffeprosessloven"),
        (NYNORSK_PART_II, "straffeprosesslova"),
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
        (f"Følgende endringer: {EVIDENCE_PART_I}", None),
        (
            "I lov 21. juni 2013 nr. 86 om endringer i straffeprosessloven mv. oppheves i del I om "
            "endringer i lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker "
            "(straffeprosessloven) følgende:",
            None,
        ),
        (EVIDENCE_PART_I.replace("nr. 25", "nr. 26"), None),
        (EVIDENCE_PART_I.replace(" nr. 25", ""), None),
        (EVIDENCE_PART_I.replace("gjøres", "og"), None),
        (
            "I lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker (straffeprosessloven) "
            "gjøres følgende endringer i § 3 og i lov 13. august 1915 nr. 5 om domstolene:",
            None,
        ),
        (
            "I lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker (straffeprosessloven) "
            "og i lov om domstolene gjøres følgende endringer:",
            None,
        ),
        (
            "I lov 22. mai 1981 nr. 25 om endringer i lov om folketrygd (folketrygdloven) gjøres "
            "følgende endringer:",
            None,
        ),
        (
            "I lov 21. juni 2013 nr. 86 om endringer i lov 22. mai 1981 nr. 25 om rettergangsmåten "
            "i straffesaker (straffeprosessloven) gjøres følgende endringer:",
            None,
        ),
        (
            EVIDENCE_PART_I.replace(" om rettergangsmåten", " for rettergangsmåten"),
            "straffeprosessloven",
        ),
    ],
    ids=[
        "pinned-033",
        "pinned-2004-nynorsk",
        "numbered-item",
        "capitalised",
        "no-short-title",
        "list",
        "intro-mid-node",
        "another-act-first",
        "other-number",
        "no-number",
        "no-verb",
        "multi-act-tail",
        "multi-act-before-verb",
        "undated-act-in-title",
        "names-a-cited-act",
        "for-form",
    ],
)
def test_intro_grammar(text: str, name: str | None) -> None:
    assert intro_name(text, STRPL) == name
    assert intro_name(text, "lov/2013-06-21-86") is None


WINDOWED = "lti/2020/nl-20200601-070.xml"
LOVA_LIST = EVIDENCE_LIST.replace("(Straffeprosessloven)", "(Straffeprosesslova)")
LOVA_INTRO = EVIDENCE_PART_I.replace("(straffeprosessloven)", "(straffeprosesslova)")


def _windowed_law(*parts: str, lead: str = "", acts: tuple[str, ...] = (STRPL,)) -> bytes:
    head = _header("lov/2020-06-01-70", "Lov om endringer", "2020-06-01 12:00", acts)
    listed = f'<article class="defaultP">{lead}</article>' if lead else ""
    return (head + listed + "".join(parts) + "</main></body></html>").encode()


@pytest.mark.parametrize(
    "law",
    [
        _windowed_law(_section("I", PART_I, "§ 1 oppheves."), lead=LOVA_LIST),
        _windowed_law(
            _section(
                "I",
                LOVA_INTRO.replace(" gjøres", " og i lov om domstolene gjøres"),
                "§ 1 oppheves.",
            )
        ),
        _windowed_law(_section("I", f"Følgende endringer: {LOVA_INTRO}", "§ 1 oppheves.")),
        _windowed_law(
            f'<section class="section"><h2>{LOVA_INTRO}</h2>'
            '<article class="legalP">§ 1 oppheves.</article></section>'
        ),
        _windowed_law(
            _section(
                "I",
                "I lov 22. mai 1981 nr. 25 om endringer i lov om rettergang (rettergangsloven) "
                "gjøres følgende endringer:",
                "§ 1 oppheves.",
            )
        ),
        _windowed_law(_section("I", LOVA_INTRO, "§ 1 oppheves."), acts=("lov/1915-08-13-5",)),
    ],
    ids=["list", "multi-act-intro", "non-opening-intro", "heading", "lov-om-title", "header-omits"],
)
def test_another_name_anywhere_in_the_window_refuses(tmp_path: Path, law: bytes) -> None:
    """A pinned law published in the window that cites lov/1981-05-22-25 by date and number with
    another parenthesised name refuses, whatever the shape; it never grants. No -lova folding."""
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), WINDOWED: law})
    assert _alike(replays) == (None, CONTRADICTED + WINDOWED)
    (record,) = replays[STRL].dated_titles
    assert {(c.member, c.published is not None) for c in record.contradictions} == {
        (WINDOWED, True)
    }
    assert _all_orphan(replays)


@pytest.mark.parametrize(
    ("published", "lead"),
    [
        ("2020-06-01 12:00", EVIDENCE_LIST),
        ("2019-06-01 12:00", LOVA_LIST),
        ("2021-02-01 12:00", LOVA_LIST),
    ],
    ids=["same-name-other-case", "before-the-evidence", "after-the-decision"],
)
def test_a_citation_that_does_not_contradict_does_not_refuse(
    tmp_path: Path, published: str, lead: str
) -> None:
    """lov/2020-12-04-135's list prints "(Straffeprosessloven)": case is not a contradiction.
    Outside the window nothing refuses, and another act's name is never read as this act's."""
    law = _windowed_law(_section("I", PART_I, "§ 1 oppheves."), lead=lead)
    law = law.replace(b"2020-06-01 12:00", published.encode())
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), WINDOWED: law})
    assert _alike(replays) == GRANTED


@pytest.mark.parametrize(
    ("published", "member"),
    [
        ("2020-04-24 15:00", "lti/2020/nl-20200424-050.xml"),
        ("2020-12-04 09:00", "lti/2020/nl-20201204-050.xml"),
    ],
    ids=["evidence-day", "decision-day"],
)
def test_a_conflicting_intro_on_a_window_boundary_refuses(
    tmp_path: Path, published: str, member: str
) -> None:
    other = _amender("lov/2020-01-01-50", published, _section("I", LOVA_INTRO, "§ 1 oppheves."))
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), member: other})
    assert _alike(replays) == (None, CONTRADICTED + member)


def test_an_approved_member_giving_two_names_does_not_verify(tmp_path: Path) -> None:
    body = _amender(
        "lov/2020-04-24-33", "2020-04-24 12:00",
        _section("I", EVIDENCE_PART_I, "§ 216 a oppheves."),
        _section("II", NYNORSK_PART_II, "§ 217 oppheves."),
    )  # fmt: skip
    replays = _replays(tmp_path, {EVIDENCE: body})
    assert _alike(replays) == (None, NOT_NAMED)


def test_the_target_without_a_publication_date_is_dated_by_its_refid(tmp_path: Path) -> None:
    unpublished = _decision(f"{STRPL_LIST} {REST}").replace(b"2020-12-04 15:30", b"")
    replays = _replays(tmp_path, {EVIDENCE: _evidence()}, decision=unpublished)
    assert _target(replays[STRL]).header.published_at is None
    assert _alike(replays) == GRANTED


def test_a_target_without_any_date_refuses(tmp_path: Path) -> None:
    """An approval whose target refid carries no date, and a decision with no publication."""
    undated = (
        _decision(f"{STRPL_LIST} {REST}")
        .replace(b"2020-12-04 15:30", b"")
        .replace(b"forskrift/2020-12-04-2592", b"forskrift/udatert")
    )
    body = _evidence()
    approval = _approval(body, decision="forskrift/udatert")
    replays = _replays(tmp_path, {EVIDENCE: body}, decision=undated, approved=(approval,))
    assert _alike(replays) == (None, NO_DECISION_DATE)


def test_only_laws_in_the_window_or_listing_the_act_are_read_for_other_names(
    tmp_path: Path,
) -> None:
    """A 2019 law that cites the act by another name but does not list it is neither read nor
    audited; one that lists it is audited and, outside the window, refuses nothing."""
    unlisted = _windowed_law(_section("I", LOVA_INTRO, "§ 1 oppheves."), acts=("lov/1915-08-13-5",))
    listed = _windowed_law(_section("I", LOVA_INTRO, "§ 1 oppheves."))
    extra = {
        EVIDENCE: _evidence(),
        "lti/2019/nl-20190601-070.xml": unlisted.replace(b"2020-06-01 12:00", b"2019-06-01 12:00"),
        "lti/2019/nl-20190601-071.xml": listed.replace(b"2020-06-01 12:00", b"2019-06-01 12:00"),
    }
    replays = _replays(tmp_path, extra)
    assert _alike(replays) == GRANTED
    (record,) = replays[STRL].dated_titles
    assert {c.member for c in record.contradictions} == {"lti/2019/nl-20190601-071.xml"}


def test_an_undated_law_that_does_not_list_the_act_is_read_too(tmp_path: Path) -> None:
    """An undated law may fall in the window, so it is read whatever its header lists."""
    member = "lti/2019/nl-20190101-002.xml"
    law = _windowed_law(_section("I", LOVA_INTRO, "§ 1 oppheves."), acts=("lov/1915-08-13-5",))
    law = law.replace(b'<dd class="dateOfPublication">2020-06-01 12:00</dd>', b"")
    assert b"dateOfPublication" not in law
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), member: law})
    assert _alike(replays) == (None, CONTRADICTED + member)


# #1169: every text a windowed law carries is read, and what cannot be classified refuses.
CITED = "lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker (straffeprosesslova)"


def _future_article(text: str) -> str:
    return (
        '<section class="section"><h2>I</h2>'
        f'<article class="legalP">{PART_I}</article>'
        '<article class="futureLegalArticle" data-name="§1a"><h3>§ 1 a. Ny</h3>'
        f'<article class="legalP">{text}</article></article></section>'
    )


def _nested_heading(text: str) -> str:
    return (
        '<section class="section"><h2>I</h2>'
        f'<article class="legalP">{PART_I}</article>'
        f'<section class="section"><h3>{text}</h3>'
        '<article class="legalP">§ 1 oppheves.</article></section></section>'
    )


def _noted(css: str, text: str) -> str:
    return _section("I", f'{PART_I}<span class="{css}">{text}</span>', "§ 1 oppheves.")


@pytest.mark.parametrize(
    "law",
    [
        _windowed_law(
            _section("I", PART_I, "§ 1 oppheves."),
            lead="Endringer i følgende lover: Lov 22. mai 1981 nr. 25 (straffeprosesslova).",
        ),
        _windowed_law(
            _section("I", PART_I, "§ 1 oppheves."),
            lead="Endringer i følgende lover: Lov 22. mai 1981 om rettergangsmåten i "
            "straffesaker (straffeprosesslova).",
        ),
        _windowed_law(
            _section("I", PART_I, "§ 1 oppheves."),
            lead="Endringer i følgende lover: Lov 22. mai 1981 nr. 25 for rettergangsmåten "
            "(rettergangsloven).",
        ),
        _windowed_law(_future_article(f"Etter {CITED} gjeld dette.")),
        _windowed_law(_nested_heading(f"Endringar i {CITED}")),
        _windowed_law(_noted("footnotereference", f"Jf. {CITED}.")),
        _windowed_law(_noted("changesToParent", f"Endra ved {CITED}.")),
        _windowed_law(_section("I", PART_I, "Straffeprosesslova § 3 skal lyde:", "Ny tekst.")),
        _windowed_law(_section("I", PART_I, "Endringane av 22. mai 1981 gjeld.", "§ 1 oppheves.")),
    ],
    ids=[
        "no-om-or-for",
        "no-nr",
        "for-form",
        "future-article",
        "nested-heading",
        "footnote",
        "editorial-note",
        "variant-word",
        "unclassified-date",
    ],
)
def test_every_text_of_a_windowed_law_is_read_and_fails_closed(tmp_path: Path, law: bytes) -> None:
    """#1169: a citation the reader cannot classify as a confirmation, or another
    straffeprosessl* word, wherever it stands in a windowed law, refuses with the member."""
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), WINDOWED: law})
    assert _alike(replays) == (None, CONTRADICTED + WINDOWED)
    assert _all_orphan(replays)


@pytest.mark.parametrize(
    "text",
    [
        "I lov 21. juni 2013 nr. 86 om endringer i straffeprosessloven mv. oppheves i del I om "
        "endringer i lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker følgende:",
        "I lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker skal § 67 lyde:",
        "Etter lov 22. mai 1981 nr. 26 om noe annet (noeloven) gjeld dette.",
    ],
    ids=["033-part-III", "084-part-II", "another-act-same-day"],
)
def test_a_classifiable_citation_does_not_refuse(tmp_path: Path, text: str) -> None:
    """Pinned shapes of the window (033 part III, 084 part II), another act of the same day and
    a confirmation by the approved name: nothing refuses."""
    law = _windowed_law(_section("I", PART_I, "§ 1 oppheves."), _section("II", text))
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), WINDOWED: law})
    assert _alike(replays) == GRANTED


@pytest.mark.parametrize(
    ("published", "member"),
    [
        ("2020-04-24 15:00", "lti/2020/nl-20200424-071.xml"),
        ("2020-12-04 09:00", "lti/2020/nl-20201204-071.xml"),
    ],
    ids=["evidence-day", "decision-day"],
)
def test_an_unlisting_law_on_a_window_boundary_is_read(
    tmp_path: Path, published: str, member: str
) -> None:
    """A law that does not list the act is read only for its window: both days included."""
    law = _windowed_law(_section("I", LOVA_INTRO, "§ 1 oppheves."), acts=("lov/1915-08-13-5",))
    law = law.replace(b"2020-06-01 12:00", published.encode())
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), member: law})
    assert _alike(replays) == (None, CONTRADICTED + member)


def test_a_variant_word_in_a_windowed_law_s_title_refuses(tmp_path: Path) -> None:
    """lti/2004/nl-20040702-061's title names "straffeprosesslova": a windowed law's header title
    is read too."""
    law = _windowed_law(_section("I", PART_I, "§ 1 oppheves.")).replace(
        b"Lov om endringer", b"Lov om endringar i straffeprosesslova"
    )
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), WINDOWED: law})
    assert _alike(replays) == (None, CONTRADICTED + WINDOWED)


# #1173: every form of the act, every clause shape, every split word, entities and tails.
OURS = "lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker"


def _part_ii(markup: str) -> bytes:
    return _windowed_law(
        _section("I", PART_I, "§ 1 oppheves."),
        f'<section class="section"><h2>II</h2><article class="legalP">{markup}</article></section>',
    )


@pytest.mark.parametrize(
    "law",
    [
        _part_ii("Etter lov 22.05.1981 nr. 25 (rettargangslova) gjeld."),
        _part_ii("Etter lov 22.5.1981 nr. 25 (rettargangslova) gjeld."),
        _part_ii("Etter LOV-1981-05-22-25 (rettargangslova) gjeld."),
        _part_ii('Sjå <a href="lov/1981-05-22">lova</a>.'),
        _part_ii('Sjå <a title="Lov 22. mai 1981 nr. 25 (rettargangslova)">lova</a>.'),
        _part_ii(f"Etter {OURS}: (rettargangslova) gjeld."),
        _part_ii(f"Etter {OURS} § 3 (rettargangslova) gjeld."),
        _part_ii(f"Etter {OURS}. Lova (rettargangslova) gjeld."),
        _part_ii("Etter lov 22. mai 1981 nr. 25, rettargangslova, gjeld."),
        _part_ii("Etter lov 22. mai 1981 nr. 25 «rettargangsregelverket» gjeld."),
        _part_ii("Etter lov 22. mai 1981 nr. 25 \u201crettargangsregelverket\u201d gjeld."),
        _part_ii("Etter lov 22. mai 1981 nr. 25 \uff08rettargangsregelverket\uff09 gjeld."),
        _part_ii(f"Etter {OURS} (straffeprosessloven) (rettargangslova) gjeld."),
        _part_ii("Etter lov 22. mai 1981 nr. 26 og nr. 25 (rettargangslova) gjeld."),
        _part_ii("Straffeprosess\u00adlova § 3 gjeld."),
        _part_ii("Straffeprosess-lova § 3 gjeld."),
        _part_ii("Straffeprosess\u200blova § 3 gjeld."),
        _part_ii("Straffe<b>prosesslova</b> § 3 gjeld."),
        _part_ii("<!-- straffeprosesslova --> § 3 gjeld."),
        _part_ii("<b>Sjå</b> lov 22. mai 1981 nr. 25 (rettargangslova)."),
        b'<!DOCTYPE html [<!ENTITY s "x">]>' + _part_ii("Sjå &s; § 3."),
        _part_ii("Etter lov 22. mai\u00ad 1981 nr. 25 (rettargangsregelverket) gjeld."),
    ],
    ids=[
        "numeric-date",
        "numeric-date-short",
        "iso-identifier",
        "iso-without-number-in-href",
        "attribute-title",
        "bare-colon",
        "section-then-name",
        "next-sentence-lova",
        "comma-name",
        "guillemets",
        "curly-quotes",
        "full-width-parentheses",
        "approved-then-other",
        "other-number-then-ours",
        "soft-hyphen",
        "hyphen",
        "zero-width-space",
        "inline-split-word",
        "comment",
        "element-tail",
        "unresolved-entity",
        "soft-hyphen-in-date",
    ],
)
def test_every_form_and_shape_in_a_windowed_law_fails_closed(tmp_path: Path, law: bytes) -> None:
    """#1173: each shape the scan cannot classify as harmless refuses, with the member."""
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), WINDOWED: law})
    assert _alike(replays) == (None, CONTRADICTED + WINDOWED)


@pytest.mark.parametrize(
    "markup",
    [
        f"I {OURS} skal § 67 lyde: (ny) tekst etter lov 14. juni 2019 nr. 21 (arvelova).",
        "Etter lov 22. mai 1981 nr. 3 om noe (noeloven) gjeld.",
    ],
    ids=["instruction-colon-then-new-text", "lower-other-number"],
)
def test_harmless_forms_do_not_refuse(tmp_path: Path, markup: str) -> None:
    """An instruction's new text after its colon, a link to the act by number, another act."""
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), WINDOWED: _part_ii(markup)})
    assert _alike(replays) == GRANTED


def test_a_finding_names_its_kind_and_text() -> None:
    text = "22. mai 1981 om noe, og så ein lengre tekst etter."
    (claim,) = {c for c, _ in contradictions_in(text, STRPL, NAMED[STRPL])}
    assert claim == "year: 1981"


# #1178: an allow-list. Only the exact shapes the pins show are harmless; all else refuses.
NOT_A_SHAPE = [
    "Etter Lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker (Straffeprosessloven).",
    "Etter lov 22. mai 1981 om rettergangsmåten i straffesaker (straffeprosessloven) § 3.",
    "Etter lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker og lov 28. mai 2010 "
    "nr. 16 om behandling av opplysninger i politiet (politiregisterloven).",
    "Etter lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker. Det gjelder også (se over).",
    'Sjå <a href="https://lovdata.no/lov/1981-05-22-25/§3">§ 3</a>.',
    "Etter LOV-1981-05-22-26 (noeloven) gjeld.",
    "<dl><dt>Endrer</dt><dd>lov/1981-05-22-25 lov/2010-05-28-16</dd><dt>Korttittel</dt>"
    "<dd>Endringslov til straffeprosessloven og politiregisterloven</dd></dl>",
    "Etter lov 22. mai 1981 nr. 26 og 25 (rettargangslova og x) gjeld.",
    "Etter lovene 22. mai 1981 nr. 24, 25 og 26 (rettargangslova) gjeld.",
    "Etter lov 22. mai 1981 nr. 25 med senere endringer: (rettargangslova) gjeld.",
    "I lov 22. mai 1981 nr. 25 gjelder følgende: rettargangslova gjeld.",
    "I lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker gjøres følgende endring: "
    "Lova skal kallast rettargangslova.",
    "Etter lov 22. mai 1981 nr. 25, kalla rettargangslov, gjeld.",
    "Etter lov 22. mai 1981 nr. 25 \u2013 strpl. \u2013 gjeld.",
    "Etter lov 22. mai 1981 nr. 25 [strpl] gjeld.",
    "Etter lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker. Denne lova vert kalla "
    "rettargangslova.",
    "Etter lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker. Den kallast "
    "(rettargangslova).",
    "Etter lov 22. mai 1981 nr. 25 jf. Grunnloven (x) gjeld.",
    "Etter LOV-1981-05-22-25 rettargangslova gjeld.",
    "Etter LOV-1981-05-22-25 \u2013 rettargangslova gjeld.",
    "Etter LOV-1981-05-22-25, (rettargangslova) gjeld.",
    'Sjå <a href="lov/1981-05-22-25" title="rettargangslova">lova</a>.',
    "Etter lov 22 mai 1981 nr. 25 (rettargangslova) gjeld.",
    "Etter lov 22.05.81 nr. 25 (rettargangslova) gjeld.",
    "Etter lov 22. mai, 1981 nr. 25 (rettargangslova) gjeld.",
    "Etter lov 22de mai 1981 nr. 25 (rettargangslova) gjeld.",
    "Etter lov 2<b>2</b>. mai 19<b>81</b> nr. 25 (rettargangslova) gjeld.",
    "Etter lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker. Loven (rettargangslova) "
    "gjeld.",
    "Etter lov 22.\u200bmai 1981 nr. 25 (rettargangsregelverket) gjeld.",
    "Etter straffeprosessl. § 3 gjeld.",
    "Etter straffeprosesslovens § 3 gjeld.",
    "Etter strpl. § 3 gjeld.",
    "Etter lova frå 22. mai i året 1981 gjeld.",
    # #1179
    "Etter lov 22. mai 1981 nr. 025 (rettargangslova) gjeld.",
    "Etter lov 22. mai 1981 nr. 26 samt nr. 25 (rettargangslova) gjeld.",
    "Etter lov 22. mai 1981 nr. 26 eller 25 (rettargangslova) gjeld.",
    "Etter lov 22. mai 1981 nr. 26\u201425 (rettargangslova) gjeld.",
    "Etter lov 22. mai 1981 nr. 26/25 (rettargangslova) gjeld.",
    "I lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker skal § 5 nytt "
    "straffeprosesslova ledd lyde:",
    "I lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker skal § 5 nytt strpl ledd lyde:",
    "Etter straffeprosessloven (lov 22. mai 1981 nr. 26) gjeld.",
    "Etter straffeprosessloven gjeld dette.",
    "Etter lov nr. 25/1981 (rettargangslova) gjeld.",
    "Etter lov om rettergangsmåten i straffesaker (rettargangslova) gjeld.",
    "Etter lova frå 22. mai, som blei vedteken av Stortinget i året 1981, gjeld.",
    "Etter lova frå 1981, vedteken 22. mai, gjeld.",
    "Sjå lov/1981/05/22/25 (rettargangslova).",
    "Sjå 1981.05.22 (rettargangslova).",
    "Etter strprl. § 3 gjeld.",
    "I lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker gjøres følgende endringer: "
    "Lova skal kallast rettargangslova.",
    "Etter lov 22 May 1981 no. 25 (rettargangslova) gjeld.",
    "Etter lov 22. mai \uff11\uff19\uff18\uff11 nr. 25 (rettargangslova) gjeld.",
    "Etter straffe prosesslova § 3 gjeld.",
    "Endrer lov/1981-05-22-25 Rettsområdestraffeprosesslova",
    "Sjå nl-19810522-025 (x).",
    "Lov om endringer i rettargangslova og straffeprosessloven mv.",
    "Etter lov 22. mai 1981 nr. 025 om noe (x) gjeld.",
    "Etter lov 22. mai 1981 nr. 26 (x) gjeld.",
    "Etter lov 12. juni 1981 nr. 64 (x) gjeld.",
    "Lov om endringer i straffeprosesslova og straffeprosessloven.",
    "I lov 22. mai\u200b 1981 nr. 25 om rettergangsmåten i straffesaker gjøres følgende endringer:",
]


@pytest.mark.parametrize("markup", NOT_A_SHAPE)
def test_anything_but_a_pinned_shape_refuses(tmp_path: Path, markup: str) -> None:
    """#1178: (a) no name-like token, (b) a non-instruction colon, (c) an ISO identifier with a
    name, (d) a list of numbers with 25, the date forms, split dates, the next "Loven" sentence,
    a zero-width space; and shapes the deny-list read as harmless but the pins never show."""
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), WINDOWED: _part_ii(markup)})
    assert _alike(replays) == (None, CONTRADICTED + WINDOWED)


@pytest.mark.parametrize(
    "markup",
    [
        "Lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker (Straffeprosessloven). "
        "Lov 28. mai 2010 nr. 16 om behandling av opplysninger i politiet og påtalemyndigheten "
        "(politiregisterloven).",
        f"I {OURS} (straffeprosessloven) gjøres følgende endringer:",
        f"I {OURS} gjøres følgende endringer:",
        f"I {OURS} skal § 67 annet ledd bokstav c lyde: overtredelse av militær straffelov.",
        f"I lov 21. juni 2013 nr. 86 oppheves i del I om endringer i {OURS} følgende: § 202 a.",
        "Etter lov 22. mai 1981 nr. 26 om noe annet (noeloven) gjeld dette.",
        "Etter § 81 i lova gjeld dette.",
        "Etter lov 12. juni 1981 nr. 64 om tilskott til livssynssamfunn gjeld.",
        "Sjå lov/1981-06-12-64.",
        "Etter straffeprosessloven § 118 første ledd gjeld.",
        "Reglene i straffeprosessloven kapittel 26 gjeld.",
        "Lov 21. juni 2013 nr. 86 om endringer i straffeprosessloven mv. (x).",
        "Rettsbok over forhandlinger i saker etter straffeprosessloven anses undertegnet.",
        "Retten kan gi oppfriskning som om avgjørelsen var tatt under rettergang.",
        "Lov 17. juni 2005 nr. 90 om mekling og rettergang i sivile tvister (tvisteloven).",
        "I lov 17. juni 2005 nr. 90 om mekling og rettergang i sivile tvister skal § 1 lyde:",
        "Lov om endringer i lakse- og innlandsfiskloven og straffeprosessloven (x).",
    ],
    ids=[
        "list-entry",
        "intro-named",
        "intro",
        "single-section-intro",
        "part-repeal",
        "other-act",
        "a-year-without-its-month",
        "another-act-of-1981",
        "another-act-s-identifier",
        "name-before-section",
        "name-before-chapter",
        "pinned-2013-title",
        "pinned-047-sentence",
        "pinned-038-sentence",
        "pinned-067-list",
        "pinned-067-intro",
        "title-naming-the-act",
    ],
)
def test_each_pinned_shape_is_harmless(tmp_path: Path, markup: str) -> None:
    """Each shape of ``dated_scan.HARMLESS``, as the window's pinned laws write it."""
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), WINDOWED: _part_ii(markup)})
    assert _alike(replays) == GRANTED


def test_an_unreadable_member_text_is_a_finding() -> None:
    assert contradictions_in(member_text(b"<html><body>broken"), STRPL, NAMED[STRPL]) == [
        ("unreadable member", contradictions_in("unreadable member", STRPL, NAMED[STRPL])[0][1])
    ]


# #1179: the window manifest. The grant rests only on window laws whose bytes were reviewed.
def _synthetic_window(tmp_path: Path) -> tuple[tuple[str, str], ...]:
    body = _evidence()
    members = {
        **_members(*THREE, law=_law(with_strpl=True), decision=_decision(f"{STRPL_LIST} {REST}")),
        EVIDENCE: body,
    }
    archive = _archive(tmp_path / "manifest" / "lovtidend-avd1-2001-2025.tar.bz2", members)
    return window_members([(archive, index_archive(archive))], _approval(body))


def test_the_approved_manifest_grants(tmp_path: Path) -> None:
    (tmp_path / "manifest").mkdir()
    window = _synthetic_window(tmp_path)
    approval = _approval(_evidence(), window=window)
    replays = _replays(tmp_path, {EVIDENCE: _evidence()}, approved=(approval,))
    assert _alike(replays) == GRANTED
    assert {member for member, _ in window} == {EVIDENCE, "lti/2020/nl-20201204-135.xml", DECISION}
    (record,) = replays[STRL].dated_titles
    assert record.unscanned == 1  # the decision: a regulation, pinned by its bytes, not scanned


@pytest.mark.parametrize("change", ["missing", "extra", "changed"])
def test_a_window_that_is_not_the_manifest_refuses(tmp_path: Path, change: str) -> None:
    """A law of the window the manifest does not list, a listed one that is gone, or one whose
    bytes changed: refused, whatever its text, naming the member."""
    (tmp_path / "manifest").mkdir()
    window = _synthetic_window(tmp_path)
    extra: dict[str, bytes] = {EVIDENCE: _evidence()}
    member = "lti/2020/nl-20201204-135.xml"
    if change == "missing":
        window = (*window, ("lti/2020/nl-20200601-999.xml", "0" * 64))
        member = "lti/2020/nl-20200601-999.xml"
    elif change == "extra":
        member = "lti/2020/nl-20200601-070.xml"
        extra[member] = _windowed_law(_section("I", "Ingen omtale av lova.", "§ 1 oppheves."))
    else:
        window = tuple((m, "0" * 64 if m == member else h) for m, h in window)
    replays = _replays(tmp_path, extra, approved=(_approval(_evidence(), window=window),))
    assert _alike(replays) == (None, f"{WINDOW_CHANGED}{change} {member}")
    assert _all_orphan(replays)


@pytest.mark.parametrize(
    "body",
    [
        b"<!-- straffeprosesslova --><html><body><main>x</main></body></html>",
        b"<html><body><main>x</main></body></html><?x straffeprosesslova?>",
    ],
    ids=["comment-before-the-root", "instruction-after-the-root"],
)
def test_text_around_the_root_is_read(body: bytes) -> None:
    """#1179: comments and processing instructions outside the root element are read too."""
    claims = {claim for claim, _ in contradictions_in(member_text(body), STRPL, NAMED[STRPL])}
    assert claims == {"name: straffeprosesslova"}


@pytest.mark.parametrize(
    ("text", "claim"),
    [
        ("Sjå nl-19810522-025.", "identifier: 19810522"),
        ("Sjå lov/1981/05/22/25.", "identifier: 1981/05/22"),
        ("Sjå 1981.05.22.", "identifier: 1981.05.22"),
        ("Etter lov nr. 25/1981 gjeld.", "number/year: 25/1981"),
        (
            "Etter lov 22. mai \uff11\uff19\uff18\uff11 gjeld.",
            "full-width digits: \uff11\uff19\uff18\uff11",
        ),
    ],
    ids=["compact", "slashed", "dotted", "number-slash-year", "full-width"],
)
def test_each_candidate_kind_is_reported(text: str, claim: str) -> None:
    """Each candidate kind names itself in the finding, so none hides behind another."""
    claims = {c for c, _ in contradictions_in(text, STRPL, NAMED[STRPL])}
    assert claim in claims


# #1180: the manifest's file, its packaging, empty manifests, and the widened window.
def test_the_manifest_file_is_the_pinned_one_and_ships_with_the_package() -> None:
    data = resources.files("lovspor.legaltime").joinpath(WINDOW_2592_FILE).read_bytes()
    assert sha256(data).hexdigest() == WINDOW_2592_SHA256
    assert parse_manifest(data, WINDOW_2592_SHA256) == WINDOW_2592
    assert parse_manifest(data + b"lti/x.xml," + b"0" * 64 + b"\n", WINDOW_2592_SHA256) == ()
    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    assert 'packages = ["src/lovspor"]' in pyproject.read_text(encoding="utf-8")


def test_an_approval_without_a_manifest_refuses() -> None:
    entry = _approval(_evidence())
    assert window_mismatch(entry, ()) == NO_MANIFEST  # even with an empty window observed
    assert window_mismatch(entry, (("lti/2020/nl-20200424-033.xml", "0" * 64),)) == NO_MANIFEST


def test_an_approval_without_a_manifest_refuses_in_the_replay(tmp_path: Path) -> None:
    body = _evidence()
    members = {
        **_members(*THREE, law=_law(with_strpl=True), decision=_decision(f"{STRPL_LIST} {REST}")),
        EVIDENCE: body,
    }
    archive = _archive(tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", members)
    evidence = collect(STRL, [archive], None, (_approval(body),))
    (record,) = evidence.dated_titles
    assert (reading(record, _target(evidence)).name, record.check) == (None, NO_MANIFEST)


@pytest.mark.parametrize(
    ("member", "refid"),
    [
        ("lti/2020/sf-20200601-0700.xml", "forskrift/2020-06-01-700"),
        ("lti/2020/nl-20200601-070.xml", "forskrift/2020-06-01-70"),
        ("lti/2020/other-20200601.xml", "lov/2020-06-01-70"),
    ],
    ids=["regulation", "law-path-other-refid", "other-path-shape"],
)
def test_any_new_member_in_the_window_is_extra(tmp_path: Path, member: str, refid: str) -> None:
    """The observed window is every lti/ member of the window, whatever its refid or path."""
    (tmp_path / "manifest").mkdir()
    window = _synthetic_window(tmp_path)
    head = _header(refid, "Noe", "2020-06-01 12:00", ())
    extra = {EVIDENCE: _evidence(), member: (head + "</main></body></html>").encode()}
    replays = _replays(tmp_path, extra, approved=(_approval(_evidence(), window=window),))
    assert _alike(replays) == (None, f"{WINDOW_CHANGED}extra {member}")


def test_a_member_outside_lovtidend_is_not_part_of_the_window(tmp_path: Path) -> None:
    """The manifest pins the Lovtidend members (lti/); a consolidated text under nl/ in the same
    archive is no member of the window and does not touch it."""
    (tmp_path / "manifest").mkdir()
    window = _synthetic_window(tmp_path)
    head = _header("lov/2020-06-01-70", "Noe", "2020-06-01 12:00", ())
    extra = {
        EVIDENCE: _evidence(),
        "nl/nl-20200601-070.xml": (head + "</main></body></html>").encode(),
    }
    replays = _replays(tmp_path, extra, approved=(_approval(_evidence(), window=window),))
    assert _alike(replays) == GRANTED


@pytest.mark.parametrize(
    "member",
    [
        "./lti/2020/nl-20200601-916.xml",
        "LTI/2020/nl-20200601-917.xml",
        "lti/2020/nl-20200601-918",
        "lti/2020/nl-20200601-919.XML",
    ],
    ids=["dot-slash", "upper-case", "no-suffix", "upper-case-suffix"],
)
def test_a_lovtidend_name_out_of_its_canonical_shape_refuses(tmp_path: Path, member: str) -> None:
    """#1181: a member that looks like Lovtidend but is not named ``lti/….xml`` is not invisible
    to the window: it blocks, whatever its text, unless its path proves it after the decision."""
    head = _header("lov/2020-06-01-91", "Lov om endringer", "2020-06-01 12:00", (STRPL,))
    law = (head + _section("I", LOVA_INTRO, "§ 1 oppheves.") + "</main></body></html>").encode()
    replays = _replays(tmp_path, {EVIDENCE: _evidence(), member: law})
    assert _alike(replays) == (None, BLOCKED + member)


def test_the_same_member_name_in_two_archives_refuses(tmp_path: Path) -> None:
    """#1181: a second copy of a window member in another archive, whatever its bytes, refuses
    before any comparison: no copy may hide behind the other."""
    body = _evidence()
    members = {
        **_members(*THREE, law=_law(with_strpl=True), decision=_decision(f"{STRPL_LIST} {REST}")),
        EVIDENCE: body,
    }
    first = _archive(tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", members)
    copy = "lti/2020/nl-20201204-135.xml"
    second = _archive(tmp_path / "lovtidend-avd1-2026.tar.bz2", {copy: members[copy] + b" "})
    approval = _approval(
        body, window=window_members([(first, index_archive(first))], _approval(body))
    )
    evidence = collect(STRL, [first, second], None, (approval,))
    (record,) = evidence.dated_titles
    assert record.check == f"{WINDOW_CHANGED}duplicate {copy}"


def test_unscanned_counts_every_window_member_that_is_no_law(tmp_path: Path) -> None:
    """A member at a law's path whose refid is not a law is pinned but not scanned."""
    head = _header("forskrift/2020-06-01-70", "Noe", "2020-06-01 12:00", ())
    extra = {EVIDENCE: _evidence(), WINDOWED: (head + "</main></body></html>").encode()}
    replays = _replays(tmp_path, extra)
    assert _alike(replays) == GRANTED
    (record,) = replays[STRL].dated_titles
    assert record.unscanned == 2  # the decision and the forskrift at an nl- path
