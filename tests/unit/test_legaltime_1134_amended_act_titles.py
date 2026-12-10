"""#1134: the short title of every amended act, from its pinned Lovtidend enacting member.

Owner decision 2026-12-03 (#1128 comment 7393345694): research-note rule 4 widens from "the
replayed act's enacting member" to "the enacting member of every act the amending law changes,
from the pinned Lovtidend archive only". Never gjeldende-lover, never a Lovdata note or the
amending law's "Endringer i følgende lover" list. An act without a pinned enacting member stays
untitled, and so does one whose title is uncertain: a missing, unreadable, ambiguous or
untitled enacting member, or any pinned amender that changes the act's title. An act-named
list then stays unread (ORPHAN) under the strict D6 binding rules, which do not change.

The archives here are synthetic. The list sentence and the part intros follow
FOR-2020-12-04-2592 and lov/2020-12-04-135 (see ``test_legaltime_861_act_named_lists``).
"""

import io
import tarfile
from datetime import date
from hashlib import sha256
from pathlib import Path

import pytest
from pydantic import ValidationError

from lovspor.legaltime import run
from lovspor.legaltime.archive import Evidence, collect, file_sha256
from lovspor.legaltime.scopes import ORPHAN
from tests.unit.test_legaltime_861_act_named_lists import (
    PART_I,
    PART_II,
    PART_III,
    PART_IV,
    REST,
    STRL,
    STRPL,
    TITLE,
)

VOLD = "lov/2001-04-20-13"
POLREG = "lov/2010-05-28-16"
LAW = "lov/2020-12-04-135"
THREE = {STRL: "straffeloven", VOLD: "voldsoffererstatningsloven", POLREG: "politiregisterloven"}
LIST = (
    "Loven del II, endringene i voldsoffererstatningsloven § 1, del III, endringene i "
    "straffeloven § 27, og del IV, endringene i politiregisterloven § 12, trer i kraft straks."
)
STRPL_LIST = (
    "Loven del I, endringene i straffeprosessloven § 84, del II, endringene i "
    "voldsoffererstatningsloven § 1, del III, endringene i straffeloven § 27, og del IV, "
    "endringene i politiregisterloven § 12, trer i kraft straks."
)
ENACTING = {
    STRL: ("lti/2005/nl-20050520-028.xml", "Lov om straff (straffeloven).", "2005-05-20"),
    VOLD: (
        "lti/2001/nl-20010420-013.xml",
        "Lov om erstatning fra staten for personskade voldt ved straffbar handling m.m. "
        "(voldsoffererstatningsloven).",
        "2001-04-20",
    ),
    POLREG: (
        "lti/2010/nl-20100528-016.xml",
        "Lov om behandling av opplysninger i politiet og påtalemyndigheten (politiregisterloven)",
        "2010-05-28",
    ),
}
DECISION = "lti/2020/sf-20201204-2592.xml"
AMENDING = "lti/2020/nl-20201204-135.xml"


def _header(refid: str, title: str, published: str, changes: tuple[str, ...] = ()) -> str:
    """A Lovtidend header; its "Endrer" list labelled, then "Rettsområde", as in the pins."""
    listed = "".join(f"<li>{c}</li>" for c in changes)
    return (
        f'<html><body><header><dl><dd class="refid">{refid}</dd>'
        f'<dd class="dateInForce">{published[:10]}</dd>'
        f'<dd class="dateOfPublication">{published}</dd><dd class="title">{title}</dd>'
        '<dt class="changesToDocuments">Endrer</dt>'
        f'<dd class="changesToDocuments"><ul>{listed}</ul></dd>'
        '<dt class="legalArea">Rettsområde</dt><dd class="legalArea">Strafferett</dd>'
        "</dl></header><main>"
    )


def _section(label: str, *articles: str) -> str:
    body = "".join(f'<article class="legalP">{a}</article>' for a in articles)
    return f'<section class="section"><h2>{label}</h2>{body}</section>'


def _enacting(act: str, title: str | None = None) -> bytes:
    _, own, day = ENACTING[act]
    body = _section("§ 1", "Første ledd.")
    return (_header(act, title or own, f"{day} 12:00") + body + "</main></body></html>").encode()


def _law(with_strpl: bool = False) -> bytes:
    parts = [
        _section("II", PART_II, "§ 1 oppheves."),
        _section("III", PART_III, "§ 27 oppheves.", "§ 77 oppheves."),
        _section("IV", PART_IV, "§ 12 oppheves."),
        _section("V", "Loven gjelder fra den tid Kongen bestemmer."),
    ]
    acts = (VOLD, STRL, POLREG)
    if with_strpl:
        parts.insert(0, _section("I", PART_I, "§ 84 oppheves."))
        acts = (STRPL, *acts)
    head = _header(LAW, "Lov om endringer i straffeloven mv.", "2020-12-04 15:00", acts)
    return (head + "".join(parts) + "</main></body></html>").encode()


def _decision(body: str = f"{LIST} {REST}", acts: tuple[str, ...] = (LAW,)) -> bytes:
    head = _header("forskrift/2020-12-04-2592", TITLE, "2020-12-04 15:30", acts)
    return (head + f'<article class="legalP">{body}</article></main></body></html>').encode()


SKADE = "lov/1969-06-13-26"


def _retitling(intro: str, sentence: str = "Lovens tittel skal lyde:") -> bytes:
    """A later amender of voldsoffererstatningsloven and skadeserstatningsloven, marked up as
    lov/2017-06-21-91 is: part I changes the title of the act its intro names, part II amends
    voldsoffererstatningsloven § 2."""
    head = _header(
        "lov/2017-06-21-91", "Lov om endringer i diverse lover", "2017-06-21 15:00", (SKADE, VOLD)
    )
    part_i = (
        f'<section class="section"><h2>I</h2><article class="legalP">{intro}</article>'
        f'<article class="defaultP">{sentence}</article>'
        '<article class="defaultP"><i>Lov om noe annet (annetloven)</i></article></section>'
    )
    part_ii = _section(
        "II", "I lov 20. april 2001 nr. 13 om erstatning fra staten gjøres følgende endringer:",
        "§ 2 oppheves.",
    )  # fmt: skip
    return (head + part_i + part_ii + "</main></body></html>").encode()


def _archive(path: Path, members: dict[str, bytes]) -> Path:
    with tarfile.open(path, "w:bz2") as tar:
        for name, body in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    return path


def _members(*acts: str, law: bytes | None = None, decision: bytes | None = None) -> dict:
    members = {ENACTING[a][0]: _enacting(a) for a in acts}
    members[AMENDING] = law or _law()
    members[DECISION] = decision or _decision()
    return members


def _timings(evidence: Evidence) -> dict[str, tuple[str, date | None, str]]:
    return {
        f"{e.operation.act} {e.operation.address.section}": (
            e.timing.status, e.timing.effective, e.timing.reason,
        )
        for e in run.events_for(evidence)
    }  # fmt: skip


@pytest.fixture
def lovtidend(tmp_path: Path) -> Path:
    return _archive(tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", _members(*THREE))


def test_every_replay_passes_the_same_titles_and_reads_the_decision_alike(
    lovtidend: Path,
) -> None:
    """The same decision, replayed as each of the three acts it amends: one title map, read
    from each act's own enacting member, and the same reading of the list in every replay."""
    found = {act: collect(act, [lovtidend]) for act in THREE}
    assert {act: run.decisions_for(e).short_titles for act, e in found.items()} == dict.fromkeys(
        THREE, THREE
    )
    assert _timings(found[STRL]) == {
        f"{STRL} §27": ("dated", date(2020, 12, 4), ""),
        f"{STRL} §77": ("dated", date(2021, 1, 1), ""),
    }
    assert _timings(found[VOLD]) == {f"{VOLD} §1": ("dated", date(2020, 12, 4), "")}
    assert _timings(found[POLREG]) == {f"{POLREG} §12": ("dated", date(2020, 12, 4), "")}


def test_a_missing_enacting_member_leaves_its_act_untitled_and_the_decision_orphan(
    tmp_path: Path,
) -> None:
    archive = _archive(tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", _members(STRL, VOLD))
    for act in (STRL, VOLD):
        evidence = collect(act, [archive])
        assert run.decisions_for(evidence).short_titles == {
            STRL: "straffeloven", VOLD: "voldsoffererstatningsloven"
        }  # fmt: skip
        assert {t[:2] for t in _timings(evidence).values()} == {("unresolved", None)}
        assert {t[2] for t in _timings(evidence).values()} == {ORPHAN}
    record = {t.act: t for t in collect(STRL, [archive]).titles}[POLREG]
    assert (record.name, record.member, record.refusal) == (
        None, None, "no pinned Lovtidend enacting member",
    )  # fmt: skip


def test_a_consolidated_title_is_never_used(tmp_path: Path) -> None:
    """gjeldende-lover carries politiregisterloven's title, and straffeprosessloven's (1981, no
    Lovtidend member in the pins): both are ignored, so both acts stay untitled."""
    lovtidend = _archive(
        tmp_path / "lovtidend-avd1-2001-2025.tar.bz2",
        _members(STRL, VOLD, law=_law(with_strpl=True), decision=_decision(f"{STRPL_LIST} {REST}")),
    )
    consolidated = _archive(
        tmp_path / "gjeldende-lover.tar.bz2",
        {
            "nl/nl-20100528-016.xml": _enacting(POLREG),
            "nl/nl-19810522-025.xml": (
                _header(
                    STRPL,
                    "Lov om rettergangsmåten i straffesaker (Straffeprosessloven)",
                    "1981-05-22 12:00",
                )
                + "</main></body></html>"
            ).encode(),
        },
    )
    evidence = collect(STRL, [lovtidend, consolidated])
    assert run.decisions_for(evidence).short_titles == {
        STRL: "straffeloven", VOLD: "voldsoffererstatningsloven"
    }  # fmt: skip
    refusals = {t.act: t.refusal for t in evidence.titles if t.name is None}
    assert refusals == dict.fromkeys((STRPL, POLREG), "no pinned Lovtidend enacting member")
    assert {t[2] for t in _timings(evidence).values()} == {ORPHAN}


def test_a_pre_2001_act_stays_untitled_and_blocks_the_list(tmp_path: Path) -> None:
    """FOR-2020-12-04-2592's shape: straffeprosessloven (1981) has no pinned enacting member,
    so the list is unread in every replay, even with the other three titles known."""
    members = _members(
        *THREE, law=_law(with_strpl=True), decision=_decision(f"{STRPL_LIST} {REST}")
    )
    archive = _archive(tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", members)
    for act in THREE:
        evidence = collect(act, [archive])
        assert run.decisions_for(evidence).short_titles == THREE
        assert {t[2] for t in _timings(evidence).values()} == {ORPHAN}


def test_a_pinned_amender_that_retitles_the_act_leaves_it_untitled(tmp_path: Path) -> None:
    """A title-changing instruction in any pinned amender of the act: the enacting title may no
    longer be the act's title on the decision's date, so the act stays untitled (fail closed)."""
    intro = "I lov 20. april 2001 nr. 13 om erstatning fra staten gjøres følgende endringer:"
    members = {**_members(*THREE), "lti/2017/nl-20170621-091.xml": _retitling(intro)}
    archive = _archive(tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", members)
    evidence = collect(STRL, [archive])
    assert run.decisions_for(evidence).short_titles == {
        STRL: "straffeloven",
        POLREG: "politiregisterloven",
    }
    record = {t.act: t for t in evidence.titles}[VOLD]
    assert record.name is None
    assert (
        record.refusal == "a pinned amender changes the act's title: lti/2017/nl-20170621-091.xml"
    )
    assert record.member == ENACTING[VOLD][0]
    assert {t[2] for t in _timings(evidence).values()} == {ORPHAN}


def test_a_retitling_of_another_act_does_not_untitle_this_one(tmp_path: Path) -> None:
    """The amender changes voldsoffererstatningsloven elsewhere, but its title instruction sits
    in a part whose intro names another act: voldsoffererstatningsloven keeps its title."""
    intro = "I lov 13. juni 1969 nr. 26 om skadeserstatning gjøres følgende endringer:"
    members = {**_members(*THREE), "lti/2017/nl-20170621-091.xml": _retitling(intro)}
    archive = _archive(tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", members)
    evidence = collect(STRL, [archive])
    assert run.decisions_for(evidence).short_titles == THREE


def test_an_unattributed_retitling_untitles_every_act_its_law_changes(tmp_path: Path) -> None:
    members = {
        **_members(*THREE),
        "lti/2017/nl-20170621-091.xml": _retitling("Følgende endringer gjøres:"),
    }
    archive = _archive(tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", members)
    evidence = collect(STRL, [archive])
    assert run.decisions_for(evidence).short_titles == {
        STRL: "straffeloven", POLREG: "politiregisterloven"
    }  # fmt: skip
    record = {t.act: t for t in evidence.titles}[VOLD]
    assert (
        record.refusal == "a pinned amender changes the act's title: lti/2017/nl-20170621-091.xml"
    )


@pytest.mark.parametrize(
    ("own", "later", "refusal"),
    [
        (
            _enacting(POLREG),
            {ENACTING[POLREG][0]: _enacting(POLREG)},
            "several pinned Lovtidend members claim the act",
        ),
        (
            _enacting(POLREG, "Lov om politiregistre"),
            {},
            "the enacting title declares no short title",
        ),
        (
            b"<html><body>unreadable",
            {},
            "an unreadable pinned member may be the act's enacting member",
        ),
    ],
    ids=["two-members", "no-short-title", "unreadable"],
)
def test_an_uncertain_enacting_member_leaves_the_act_untitled(
    tmp_path: Path, own: bytes, later: dict[str, bytes], refusal: str
) -> None:
    """Two members claim it, its title declares no short title, or a member that may be it
    cannot be read: the act stays untitled and the list unread."""
    members = {**_members(STRL, VOLD), ENACTING[POLREG][0]: own}
    archives = [_archive(tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", members)]
    if later:
        archives.append(_archive(tmp_path / "lovtidend-avd1-2026.tar.bz2", later))
    evidence = collect(STRL, archives)
    assert POLREG not in run.decisions_for(evidence).short_titles
    assert {t.act: t.refusal for t in evidence.titles}[POLREG] == refusal
    assert {t[2] for t in _timings(evidence).values()} == {ORPHAN}


def test_each_title_records_its_member_and_archive_digests(lovtidend: Path) -> None:
    evidence = collect(STRL, [lovtidend])
    digest = file_sha256(lovtidend)
    with tarfile.open(lovtidend, "r:bz2") as tar:
        own = {
            name: sha256(tar.extractfile(name).read()).hexdigest()  # type: ignore[union-attr]
            for name, _, _ in ENACTING.values()
        }
    records = [
        (t.act, t.name, t.member, t.member_sha256, t.archive, t.archive_sha256, t.refusal)
        for t in evidence.titles
    ]
    assert records == sorted(
        (act, name, ENACTING[act][0], own[ENACTING[act][0]], lovtidend.name, digest, None)
        for act, name in THREE.items()
    )
    with pytest.raises(ValidationError):
        evidence.titles[0].name = "annetloven"  # type: ignore[misc]
    report = run.build_report(evidence, [date(2021, 1, 1)], None, [lovtidend])
    assert report["short_titles"] == [t.model_dump(mode="json") for t in evidence.titles]
    assert report["replay_version"] == "legaltime-replay-26"
    again = run.build_report(collect(STRL, [lovtidend]), [date(2021, 1, 1)], None, [lovtidend])
    assert again["short_titles"] == report["short_titles"]
