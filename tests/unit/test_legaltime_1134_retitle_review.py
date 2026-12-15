"""#1134 review (PR #1137): every wording that may change an act's title leaves it untitled.

The independent review found real Lovtidend wordings the first detector missed ("Tittelen til
lova skal lyde", "Lovens navn skal endres til", ...), so lov/2003-02-21-12 kept ``biobankloven``
after lov/2008-06-20-44 § 56 renamed it ``behandlingsbiobankloven``. The index flag is broad:
any sentence touching a title or a law's name marks the member. Which acts it untitles is rule A
(``test_legaltime_1134_retitle_attribution``): the act its own-title instruction is attributed
to, or every act the law changes when none is. The archives are synthetic; the sentences are the
wordings found in the pins.
"""

import hashlib
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from lovspor.legaltime import retitle, run, titles
from lovspor.legaltime.archive import INDEX_VERSION, MemberRecord, collect, index_archive
from lovspor.legaltime.document import parse_document
from lovspor.legaltime.instructions import interpret
from tests.unit.test_legaltime_1134_amended_act_titles import (
    ENACTING,
    POLREG,
    SKADE,
    STRL,
    THREE,
    VOLD,
    _archive,
    _enacting,
    _header,
    _members,
    _retitling,
    _section,
)

VOLD_INTRO = "I lov 20. april 2001 nr. 13 om erstatning fra staten gjøres følgende endringer:"
AMENDER = "lti/2017/nl-20170621-091.xml"
RETITLED = f"a pinned amender changes the act's title: {AMENDER}"
BIOBANK = "lov/2003-02-21-12"


def _refusals(tmp_path: Path, extra: dict[str, bytes]) -> dict[str, str | None]:
    members = {**_members(*THREE), **extra}
    archive = _archive(tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", members)
    return {t.act: t.refusal for t in collect(STRL, [archive]).titles}


@pytest.mark.parametrize(
    "sentence",
    [
        "Tittelen på lova skal lyde:",
        "Tittelen på loven skal lyde:",
        "Tittelen til lova skal lyde:",
        "Ny tittel på lova skal lyde:",
        "Lovens navn skal endres til:",
        "Lovens navn endres til Lov om noe annet (annetloven)",
        "Lovens korte tittel skal lyde:",
        "Lovtittelen skal lyde:",
        "Lovens overskrift skal lyde:",  # lti/2012/nl-20121214-094 part I
        "Overskrifta til lova skal lyde:",  # lti/2001/nl-20010615-061 part I
    ],
)
def test_every_pinned_wording_of_a_retitling_untitles_the_act(
    tmp_path: Path, sentence: str
) -> None:
    refusals = _refusals(tmp_path, {AMENDER: _retitling(VOLD_INTRO, sentence)})
    assert refusals[VOLD] == RETITLED
    assert refusals[STRL] is None


def _biobank_amender() -> bytes:
    """lov/2008-06-20-44's shape: a new act whose § 56 (Endringer i andre lover) renames
    biobankloven inside a chapter, behind an intro that also names the act's old short title."""
    head = _header(
        "lov/2008-06-20-44",
        "Lov om medisinsk og helsefaglig forskning (helseforskningsloven)",
        "2008-06-20 15:00",
        (BIOBANK,),
    )
    article = (
        '<article class="legalArticle" data-name="§56"><h3 class="legalArticleHeader">§ 56. '
        "Endringer i andre lover</h3>"
        '<article class="defaultP">1. I lov 21. februar 2003 nr. 12 om biobanker (biobankloven) '
        "gjøres følgende endringer:</article>"
        '<article class="defaultP">Lovens navn skal endres til:</article>'
        '<article class="defaultP"><i>Lov 21. februar 2003 nr. 12 om behandlingsbiobanker '
        "(behandlingsbiobankloven)</i></article>"
        '<article class="defaultP">§ 1 andre ledd skal lyde:</article>'
        '<article class="legalP">Ny tekst.</article></article>'
    )
    body = f'<section class="section"><h2>Kapittel 11</h2>{article}</section>'
    return (head + body + "</main></body></html>").encode()


def test_biobankloven_renamed_by_helseforskningsloven_stays_untitled(tmp_path: Path) -> None:
    own = _header(BIOBANK, "Lov om biobanker (biobankloven).", "2003-02-21 12:00")
    members = {
        "lti/2003/nl-20030221-012.xml": (
            own + _section("§ 1", "Tekst.") + "</main></body></html>"
        ).encode(),
        "lti/2008/nl-20080620-044.xml": _biobank_amender(),
    }
    archive = _archive(tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", members)
    evidence = collect(BIOBANK, [archive])
    assert run.decisions_for(evidence).short_titles == {}
    (record,) = evidence.titles
    assert (
        record.refusal == "a pinned amender changes the act's title: lti/2008/nl-20080620-044.xml"
    )


def test_a_retitling_operation_attributed_to_no_act_untitles_every_act_the_law_changes(
    tmp_path: Path,
) -> None:
    """``I lova gjøres følgende endringer:`` names no act: the title operations are attributed to
    none, so every act the law changes is untitled."""
    refusals = _refusals(tmp_path, {AMENDER: _retitling("I lova gjøres følgende endringer:")})
    assert refusals[VOLD] == RETITLED
    assert refusals[STRL] is None


def test_a_section_title_set_to_a_law_title_fails_closed(tmp_path: Path) -> None:
    """Closed template list (#1134, 2026-12-04): ``Tittelen i § 3 skal lyde:`` is a section
    heading template, but its new text here is a law title (``Lov om noe annet``), so it is not
    proven a heading and the act stays untitled. With ordinary heading text it keeps its title
    (``test_legaltime_1134_retitle_attribution``)."""
    amender = _retitling(VOLD_INTRO, "Tittelen i § 3 skal lyde:")
    assert _refusals(tmp_path, {AMENDER: amender})[VOLD] == RETITLED


def test_a_retitling_in_a_forskrift_or_a_consolidated_member_is_not_a_pinned_amender(
    tmp_path: Path,
) -> None:
    """Only Lovtidend law members amend: a forskrift at a law-shaped path, and a gjeldende-lover
    ``nl/`` member, are never read for retitlings."""
    forskrift = _retitling(VOLD_INTRO).replace(b"lov/2017-06-21-91", b"forskrift/2017-06-21-91")
    lovtidend = _archive(
        tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", {**_members(*THREE), AMENDER: forskrift}
    )
    consolidated = _archive(
        tmp_path / "gjeldende-lover.tar.bz2", {"nl/nl-20170621-091.xml": _retitling(VOLD_INTRO)}
    )
    evidence = collect(STRL, [lovtidend, consolidated])
    assert run.decisions_for(evidence).short_titles == THREE


def test_a_consolidated_claimant_beside_the_lovtidend_member_never_counts(tmp_path: Path) -> None:
    lovtidend = _archive(tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", _members(*THREE))
    consolidated = _archive(
        tmp_path / "gjeldende-lover.tar.bz2",
        {"nl/nl-20100528-016.xml": _enacting(POLREG, "Lov om politiregistre (registerloven)")},
    )
    evidence = collect(STRL, [lovtidend, consolidated])
    assert run.decisions_for(evidence).short_titles == THREE


def test_an_enacting_member_at_another_act_s_path_gives_no_title(tmp_path: Path) -> None:
    """The claimant's path must be the act's own (``own_member``): a member published under
    another number that claims politiregisterloven is not its enacting text."""
    members = {**_members(STRL, VOLD), "lti/2010/nl-20100528-017.xml": _enacting(POLREG)}
    archive = _archive(tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", members)
    record = {t.act: t for t in collect(STRL, [archive]).titles}[POLREG]
    assert (record.name, record.refusal) == (
        None,
        "the enacting member's path is not the act's own",
    )
    assert titles.own_member(POLREG) == ENACTING[POLREG][0]
    assert titles.own_member("forskrift/2020-12-04-2592") is None


def test_the_index_version_names_the_retitle_detector() -> None:
    """A cached flag is only as good as the detector that set it: a change to the pattern must
    change the index version (stale caches are then ignored), and this pin must be updated."""
    pattern = titles.RETITLE
    digest = hashlib.sha256(f"{pattern.pattern}\x1f{pattern.flags}".encode()).hexdigest()
    assert digest == titles.RETITLE_DIGEST
    assert digest[:12] == "90da887272cf"
    assert f"legaltime-index-5.{digest[:12]}" == INDEX_VERSION
    assert pattern.flags & re.I


def test_a_member_record_states_its_retitle_flag(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        MemberRecord(  # type: ignore[call-arg]
            name="x", sha256="0", refid="lov/1", title="t", date_in_force="",
            published_at=None, changes_to_documents=(),
        )  # fmt: skip
    archive = _archive(
        tmp_path / "lovtidend-avd1-2001-2025.tar.bz2",
        {**_members(*THREE), AMENDER: _retitling(VOLD_INTRO)},
    )
    flags = {m.name: m.retitles for m in index_archive(archive).members}
    assert flags[AMENDER] is True
    assert flags[ENACTING[STRL][0]] is False


def test_an_own_title_beside_an_unattributed_operation_untitles_its_own_act_only() -> None:
    """Rule A: part I's title sentence is attributed to voldsoffererstatningsloven by its intro;
    a later intro naming no act in the same part does not widen it (#1137 untitled every act)."""
    head = _header("lov/2017-06-21-91", "Lov om endringer", "2017-06-21 15:00", (SKADE, VOLD))
    part = (
        f'<section class="section"><h2>I</h2><article class="legalP">{VOLD_INTRO}</article>'
        '<article class="defaultP">Lovens tittel skal lyde:</article>'
        '<article class="defaultP"><i>Lov om noe annet (annetloven)</i></article>'
        '<article class="legalP">I lova gjøres følgende endringer:</article>'
        '<article class="defaultP">§ 2 skal lyde:</article><article class="legalP">Ny.</article>'
        "</section>"
    )
    document = parse_document((head + part + "</main></body></html>").encode(), AMENDER)
    assert {op.act for op in interpret(document).operations} == {VOLD, None}
    assert retitle.retitled_acts(document) == {VOLD}
