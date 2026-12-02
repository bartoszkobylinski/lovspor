"""#1109: a later act listing only a law that amends the act is scanned for the act (D7).

``lov/2004-01-09-1`` ("Lov om endring i lov 20. desember 2002 nr. 88 om endringer i …") lists
only ``lov/2002-12-20-88`` in its header, not the acts that law amends. Only members whose header
lists the act were read for it, so such a member could change an amendment of the act before it
took effect and nothing was owed to the act: the same fail-open as #1106.

A law member that is not the act, does not list the act, and lists a law whose own header lists
the act is now read beside the amenders, in the same pass over each archive
(``Evidence.chained``). Only its sources that #1106's rule (``silence.Chain.owes``) accepts are
owed to the act, from its publication on (owner ruling 2026-12-02). It gives the act no event and
no applied operation, and owes no #1100 unread or silent-member debt and no debt for operations of
unknown act: it never listed the act. The markup is synthetic; the sentence shapes are the
archive's.
"""

from datetime import date
from pathlib import Path

import pytest

from lovspor.legaltime import archive
from lovspor.legaltime.archive import Evidence, collect
from lovspor.legaltime.document import Document
from lovspor.legaltime.run import build_report, events_for, state_at
from lovspor.legaltime.silence import AMENDMENT, CHAINED, UNREAD
from tests.unit.test_legaltime_893_nested_timing import _bytes_of, _doc, _header, _ledd, _p
from tests.unit.test_legaltime_1106_amending_law import (
    ACT,
    AMENDED_9A,
    BASE,
    CHAIN,
    CHAINED_PART,
    DIRECT,
    ELSEWHERE,
    ETIAS_LAW,
    INSERTS,
    INTERMEDIATE,
    INTERMEDIATE_LAW,
    LATER,
    LATER_MEMBER,
    OTHER_CHANGE,
    PASSING,
    REPEAL,
    TITLE,
    UNRELATED,
    WORDED,
    _later,
    _law,
    _owed,
)
from tests.unit.test_legaltime_archive import make_archive

ONLY_INTERMEDIATE = (INTERMEDIATE,)


def _state(
    amenders: tuple[Document, ...], chained: tuple[Document, ...], at: date = date(2025, 1, 1)
) -> tuple[tuple[str, ...], set[str]]:
    evidence = Evidence(
        act=ACT, archives=(), baseline=BASE, amenders=amenders, decisions=(), chained=chained
    )
    state = state_at(evidence, events_for(evidence), at)
    return state.act_level_problems, set(state.applied)


def _listing(*parts: tuple[str, ...], changes: tuple[str, ...] = ONLY_INTERMEDIATE) -> Document:
    return _later(*parts, changes=changes)


# --------------------------------------------------------------------------- owed


def test_a_member_listing_only_the_intermediate_act_owes_its_amendment_of_an_amendment() -> None:
    problems, _ = _state((INTERMEDIATE_LAW,), (_listing(CHAINED_PART),))
    assert problems == (_owed(CHAIN, "I", 0),)


def test_the_problem_counts_from_the_listing_members_publication() -> None:
    chained = (_listing(CHAINED_PART),)
    assert _state((INTERMEDIATE_LAW,), chained, at=date(2024, 6, 20))[0] == ()
    assert _state((INTERMEDIATE_LAW,), chained, at=date(2024, 6, 21))[0] == (_owed(CHAIN, "I", 0),)


def test_the_wording_alone_ties_it_to_the_act() -> None:
    problems, _ = _state((ETIAS_LAW,), (_listing((_p(WORDED), AMENDED_9A)),))
    assert problems == (_owed(WORDED, "I", 0, AMENDMENT),)


def test_any_operation_on_a_pure_amending_act_naming_the_act_is_owed() -> None:
    titled = "Lov om endringer i grenseloven, utlendingsloven og politiregisterloven (ETIAS)"
    pure = _law(INTERMEDIATE, "lti/2022/nl-20220429-026.xml", (ACT,), INSERTS, title=titled)
    problems, _ = _state((pure,), (_listing((_p(REPEAL), AMENDED_9A)),))
    assert problems == (_owed(REPEAL, "I", 0, CHAINED),)


def test_nothing_applied_changes_and_the_member_gives_the_act_no_event() -> None:
    chained = (_listing(DIRECT, CHAINED_PART),)
    _, applied = _state((INTERMEDIATE_LAW,), chained)
    assert applied == _state((INTERMEDIATE_LAW,), ())[1]
    assert not any(op.startswith(f"{LATER}#") for op in applied)


def test_report_lists_the_member_read_and_owes_from_it() -> None:
    later = _listing(CHAINED_PART)
    evidence = Evidence(
        act=ACT, archives=(), baseline=BASE, amenders=(INTERMEDIATE_LAW,), decisions=(),
        chained=(later,),
    )  # fmt: skip
    report = build_report(evidence, [date(2025, 1, 1)], None, [])
    roles = {(m["member"], m["role"]) for m in report["members"]}
    assert (LATER_MEMBER, "chained") in roles
    assert report["states"][0]["act_level_problems"] == [_owed(CHAIN, "I", 0)]
    plain = build_report(evidence.model_copy(update={"chained": ()}), [date(2025, 1, 1)], None, [])
    assert (report["events"], report["unattributed_events"]) == (
        plain["events"],
        plain["unattributed_events"],
    )


# --------------------------------------------------------------------------- not owed


def test_its_unread_instructions_and_silence_are_not_owed() -> None:
    """It never listed the act: #1100's unread and silent-member debts are not its."""
    unread = (_p("I § 2 skal annet ledd oppheves etter nærmere regler."),)
    assert _state((INTERMEDIATE_LAW,), (_listing(unread),))[0] == ()
    assert _state((INTERMEDIATE_LAW,), (_listing((_p("Annet."),)),))[0] == ()
    opener = (_p("Endringen i lov 29. april 2022 nr. 26 del I skal lyde:"), AMENDED_9A)
    assert _state((INTERMEDIATE_LAW,), (_listing(opener),))[0] == ()  # #1110's, not owed here


HIDDEN_AFTER_PAYLOAD = (
    "I lov 29. april 2022 nr. 26 om endringer i grenseloven skal endringen i del I lyde: "
    "Ny tekst. I § 2 skal annet ledd oppheves."
)


def test_an_accepted_source_hiding_an_instruction_after_its_payload_stays_owed() -> None:
    """No #1100-unread source is skipped: a chained member owes no unread debt to skip for."""
    problems, _ = _state((ETIAS_LAW,), (_listing((_p(HIDDEN_AFTER_PAYLOAD),)),))
    assert problems == (_owed(HIDDEN_AFTER_PAYLOAD, "I", 0, AMENDMENT),)


def test_its_operations_of_unknown_act_are_not_owed() -> None:
    unknown = (_p("§ 3 skal lyde:"), AMENDED_9A)
    assert _state((INTERMEDIATE_LAW,), (_listing(unknown),))[0] == ()


def test_an_own_text_amendment_of_an_act_that_once_amended_the_act_is_not_owed() -> None:
    later = _listing(ELSEWHERE, changes=(UNRELATED,))
    assert _state((PASSING,), (later,))[0] == ()


def test_an_amendment_of_an_amendment_of_another_cited_act_is_not_owed() -> None:
    later = _listing((_p(OTHER_CHANGE), AMENDED_9A))
    assert _state((ETIAS_LAW,), (later,))[0] == ()


def test_a_listed_law_that_does_not_amend_the_act_owes_nothing() -> None:
    """The intermediate act is not among the act's amenders: no evidence it amends the act."""
    assert _state((), (_listing(CHAINED_PART),))[0] == ()


# --------------------------------------------------------------------------- known gap


@pytest.mark.xfail(strict=True, reason="#1115 S1: chained member's own op for A not owed")
def test_an_operation_it_states_for_the_act_itself_is_owed() -> None:
    """The engine reads this source as an operation of the act itself, yet the member lists only
    the intermediate act: it is neither applied nor owed (fail-open, tracked in #1115)."""
    problems, applied = _state((INTERMEDIATE_LAW,), (_listing(DIRECT),))
    assert not any(op.startswith(f"{LATER}#") for op in applied)
    assert problems != ()


# --------------------------------------------------------------------------- amender skip (#1107)

UNREAD_PURE = "I lov 29. april 2022 nr. 26 skal § 3 lyde: Ny tekst. I § 2 skal annet ledd oppheves."


def test_an_amenders_chained_source_unread_by_1100_openers_is_owed_as_unread_only() -> None:
    """#1107: a source #1100's openers already owe as unread is not owed again as chained."""
    titled = "Lov om endringer i grenseloven, utlendingsloven og politiregisterloven (ETIAS)"
    pure = _law(INTERMEDIATE, "lti/2022/nl-20220429-026.xml", (ACT,), INSERTS, title=titled)
    later = _later(DIRECT, (_p(UNREAD_PURE), _ledd("Ny tekst.")))
    assert _state((pure, later), ())[0] == (_owed(UNREAD_PURE, "II", 0, UNREAD),)


# --------------------------------------------------------------------------- collect

NOT_AMENDING = "lov/2019-01-01-1"


def _archive(tmp_path: Path, *documents: Document, base: Document = BASE) -> Path:
    return make_archive(
        tmp_path / "lovtidend-avd1-2001-2025.tar.bz2",
        layout={},
        extra={d.member: _bytes_of(d) for d in (base, *documents)},
    )


LISTS_INTERMEDIATE = _listing(CHAINED_PART)
LISTS_BOTH = _law("lov/2024-06-22-50", "lti/2024/nl-20240622-050.xml", (ACT, INTERMEDIATE), DIRECT)
LISTS_NEITHER = _law(
    "lov/2024-06-23-51", "lti/2024/nl-20240623-051.xml", (NOT_AMENDING,), CHAINED_PART
)


def test_collect_reads_a_member_listing_a_law_that_lists_the_act(tmp_path: Path) -> None:
    documents = (INTERMEDIATE_LAW, LISTS_INTERMEDIATE, LISTS_BOTH, LISTS_NEITHER)
    evidence = collect(ACT, [_archive(tmp_path, *documents)], cache_dir=tmp_path)
    assert [d.header.refid for d in evidence.chained] == [LATER]
    assert {d.header.refid for d in evidence.amenders} == {INTERMEDIATE, "lov/2024-06-22-50"}


@pytest.mark.parametrize("reverse", [False, True])
def test_collect_finds_chained_member_across_archives(tmp_path: Path, reverse: bool) -> None:
    first = _archive(tmp_path, INTERMEDIATE_LAW)
    second = make_archive(
        tmp_path / "later.tar.bz2", extra={LISTS_INTERMEDIATE.member: _bytes_of(LISTS_INTERMEDIATE)}
    )
    archives = [second, first] if reverse else [first, second]
    evidence = collect(ACT, archives, cache_dir=tmp_path)

    assert [d.header.refid for d in evidence.chained] == [LATER]
    assert INTERMEDIATE in {d.header.refid for d in evidence.amenders}
    assert state_at(evidence, events_for(evidence), date(2025, 1, 1)).act_level_problems == (
        _owed(CHAIN, "I", 0),
    )


def test_collect_reads_the_listing_member_in_the_same_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    passes: list[Path] = []
    real = archive.iter_tarball_xml

    def counting(path: Path):  # type: ignore[no-untyped-def]
        passes.append(path)
        return real(path)

    monkeypatch.setattr(archive, "iter_tarball_xml", counting)
    plain = tmp_path / "plain"
    plain.mkdir()
    collect(ACT, [_archive(plain, INTERMEDIATE_LAW)], cache_dir=plain)
    without = len(passes)
    passes.clear()
    collect(ACT, [_archive(tmp_path, INTERMEDIATE_LAW, LISTS_INTERMEDIATE)], cache_dir=tmp_path)
    assert len(passes) == without


BASE_LISTS_INTERMEDIATE = _doc(
    BASE.member,
    _header(ACT, "2010-01-01", "2000-01-01 12:00", TITLE, ONLY_INTERMEDIATE),
    '<article class="legalArticle" data-name="§1"><span class="legalArticleHeader">§ 1.</span>'
    f"{_ledd('Loven gjelder.')}</article>",
)


def test_collect_never_reads_the_acts_own_member_as_chained(tmp_path: Path) -> None:
    """The act's own law member listing the intermediate act is the act, not a chained member."""
    archives = [
        _archive(tmp_path, INTERMEDIATE_LAW, LISTS_INTERMEDIATE, base=BASE_LISTS_INTERMEDIATE)
    ]
    evidence = collect(ACT, archives, cache_dir=tmp_path)
    assert [d.header.refid for d in evidence.chained] == [LATER]


REGULATION = _law(
    "forskrift/2024-06-24-52", "lti/2024/sf-20240624-052.xml", ONLY_INTERMEDIATE, CHAINED_PART
)


def test_collect_never_reads_a_regulation_listing_the_intermediate_act_as_chained(
    tmp_path: Path,
) -> None:
    documents = (INTERMEDIATE_LAW, LISTS_INTERMEDIATE, REGULATION)
    evidence = collect(ACT, [_archive(tmp_path, *documents)], cache_dir=tmp_path)
    assert [d.header.refid for d in evidence.chained] == [LATER]
