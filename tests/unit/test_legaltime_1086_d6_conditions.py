"""#1086: the owner's D6 ruling (2026-12-02), condition by condition, with #1123 and #1124.

"Loven for øvrig trer i kraft D" dates the remaining operations of the same amending law only
when every specific scope is readable and complete, each operation is attributed to its act,
and the remainder leaves out what a specific scope covers. An unknown scope, a conflicting
date, an incomplete list or an ambiguous attribution stays unresolved. ``LIST`` and ``REST``
are FOR-2020-12-04-2592's own sentences (see ``test_legaltime_861_act_named_lists``).
"""

from datetime import date

import pytest

from lovspor.legaltime.archive import Evidence
from lovspor.legaltime.baseline import PART_UNPLACED, baseline_commencement
from lovspor.legaltime.commencement import Decisions, resolve_timings
from lovspor.legaltime.document import parse_document
from lovspor.legaltime.instructions import interpret
from lovspor.legaltime.run import decisions_for, events_for
from lovspor.legaltime.scopes import ORPHAN, UNATTRIBUTED, _scopes_of
from lovspor.legaltime.titles import ShortTitle
from tests.unit.test_legaltime_861_act_named_lists import (
    LIST,
    LISTED,
    PART_I,
    PART_III,
    REAL_PART_IV,
    REST,
    STRL,
    STRPL,
    _decided,
    _law,
    _timings,
)

LAW = _law((PART_III, "§ 27 oppheves.", "§ 77 oppheves.", *LISTED))
OUTSIDE = "partial decision outside the grammar"
CONFLICT = "conflicting commencement decisions"


def _states(body: str, law=LAW) -> dict[str, tuple[str, date | None, str]]:
    found = _timings(law, body=body)
    return {key: (t.status, t.effective, t.reason) for key, (_, t) in found.items()}


def test_the_pinned_shape_dates_the_item_and_the_remainder() -> None:
    """Every part readable (synthetic part IV) and every amended act's title known: the items
    date § 27 and § 84, the remainder § 77 (the pins give no title for straffeprosessloven)."""
    states = _states(f"{LIST} {REST}")
    assert states["§27"] == ("dated", date(2020, 12, 4), "")
    assert states["§77"] == ("dated", date(2021, 1, 1), "")
    assert states["§84"] == ("dated", date(2020, 12, 4), "")  # straffeprosessloven's item


@pytest.mark.parametrize("titles", [{STRL: "straffeloven"}, {STRPL: "straffeprosessloven"}, {}])
def test_the_pinned_law_s_unreadable_part_iv_unreads_the_decision(titles) -> None:
    """Owner ruling 2026-12-03 (strict D6): part IV's only instruction, ``§ 12 annet ledd nr. 2
    første punktum``, is outside the grammar, so ``politiregisterloven § 12`` matches no
    operation and FOR-2020-12-04-2592 is unread for every act the law amends: no 4 + 22."""
    law = _law((PART_III, "§ 27 oppheves.", "§ 77 oppheves.", *LISTED), part_iv=REAL_PART_IV)
    found = _timings(law, titles=titles)
    assert {(t.status, t.effective, t.reason) for _, t in found.values()} == {
        ("unresolved", None, ORPHAN)
    }


@pytest.mark.parametrize("titles", [{STRL: "straffeloven"}, {STRPL: "straffeprosessloven"}, {}])
def test_a_listed_section_no_operation_of_its_part_amends_unreads_for_every_act(titles) -> None:
    """``straffeprosessloven § 999`` is in no operation of part I: the list is incomplete for
    every act the law amends, so the straffeloven replay dates nothing either."""
    body = (
        "Loven del I, endringene i straffeprosessloven § 999, og del III, endringene i "
        f"straffeloven § 27, trer i kraft straks. {REST}"
    )
    found = _timings(_law((PART_III, "§ 27 oppheves.", "§ 77 oppheves.")), body=body, titles=titles)
    assert {(t.status, t.reason) for _, t in found.values()} == {("unresolved", ORPHAN)}


@pytest.mark.parametrize(
    "item",
    [
        "del VI, endringene i straffeloven",  # a part the law does not have
        "del V, endringene i straffeloven",  # a part that holds no operation
    ],
)
def test_an_item_naming_a_part_without_operations_leaves_the_decision_unread(item: str) -> None:
    """The list dates straffeloven § 27 in a part where no operation sits: the remainder must
    not date the § 27 operation found elsewhere, nor anything else (an unknown scope)."""
    body = LIST.replace("del III, endringene i straffeloven", item) + f" {REST}"
    states = _states(body)
    assert {key: state[:2] for key, state in states.items()} == dict.fromkeys(
        states, ("unresolved", None)
    )
    assert {state[2] for state in states.values()} == {ORPHAN}


@pytest.mark.parametrize(
    "rest",
    [
        "Loven for øvrig trer i kraft 1. januar 2021 og 1. mars 2021.",  # two dates
        "Loven for øvrig trer i kraft straks og 1. januar 2021.",
        "Loven for øvrig trer i kraft 1. januar 2021 for saker som kommer inn etter dette.",
        "Loven for øvrig trer i kraft 1. januar 2021, med unntak av § 77.",
        "Loven for øvrig trer i kraft 31. februar 2021.",  # #1124: no calendar day
    ],
)
def test_a_remainder_states_one_date_and_nothing_after_it(rest: str) -> None:
    assert _scopes_of(rest, date(2020, 12, 4)) is None
    states = _states(f"{LIST} {rest}")
    assert set(states.values()) == {("unresolved", None, OUTSIDE)}


@pytest.mark.parametrize(
    "stated", ["31. februar 2021", "straks og 31. februar 2021", "30. februar 2020"]
)
def test_an_impossible_date_in_the_list_is_refused(stated: str) -> None:
    """#1124: a written date that is no calendar day never dates, and never reads as straks."""
    sentence = LIST.replace("straks", stated)
    assert _scopes_of(sentence, date(2020, 12, 4)) is None
    assert set(_states(f"{sentence} {REST}").values()) == {("unresolved", None, OUTSIDE)}


def test_a_whole_law_with_exceptions_tail_still_refuses_the_decision() -> None:
    """#1123: the whole-with-exceptions sentence reads one bare date; a tail refuses it."""
    tail = "Loven trer i kraft 1. januar 2021, med unntak av § 27 og noe mer."
    assert _scopes_of(tail, date(2020, 12, 4)) is None
    assert set(_states(f"{LIST} {tail}").values()) == {("unresolved", None, OUTSIDE)}


def test_an_unattributed_operation_in_a_named_part_is_never_dated() -> None:
    """No intro names the act: the item naming straffeloven cannot bind, so nothing reads."""
    states = _states(f"{LIST} {REST}", law=_law(("§ 27 oppheves.", "§ 77 oppheves.", *LISTED)))
    assert states["§27"] == ("unresolved", None, ORPHAN)
    assert states["§77"] == ("unresolved", None, ORPHAN)
    unbound = _timings(_law(("§ 27 oppheves.", "§ 77 oppheves.", *LISTED)), titles={})
    assert {t.reason for key, (_, t) in unbound.items() if key in {"§27", "§77"}} == {ORPHAN}


def test_the_older_remainder_wording_dates_an_attributed_operation() -> None:
    rest = "De andre bestemmelsene i endringsloven trer i kraft 1. januar 2021."
    assert _states(f"{LIST} {rest}")["§77"] == ("dated", date(2021, 1, 1), "")


def test_two_remainders_with_different_dates_conflict() -> None:
    states = _states(f"{LIST} {REST} Loven for øvrig trer i kraft 1. mars 2021.")
    assert states["§77"] == ("unresolved", None, CONFLICT)
    assert states["§27"] == ("dated", date(2020, 12, 4), "")  # the item, not the remainder


def test_one_section_dated_twice_by_items_conflicts() -> None:
    again = "Loven del III, endringene i straffeloven § 27, trer i kraft 1. mars 2021."
    states = _states(f"{LIST} {again} {REST}")
    assert states["§27"] == ("unresolved", None, CONFLICT)
    assert states["§77"] == ("dated", date(2021, 1, 1), "")


def test_without_a_remainder_the_rest_waits() -> None:
    """No implicit date: an operation no scope names stays pending."""
    states = _states(LIST)
    assert states["§27"] == ("dated", date(2020, 12, 4), "")
    assert states["§77"] == ("pending", None, "")


def test_a_remainder_alone_is_no_decision() -> None:
    assert set(_states(REST).values()) == {("unresolved", None, OUTSIDE)}


def test_the_remainder_never_commences_the_amending_law_itself() -> None:
    """Replayed as an act, the amending law's own commencement is not the remainder's date:
    the items date other acts' sections in its parts, which no unit of its own can hold."""
    commencement = baseline_commencement(LAW, (_decided(),), [])
    assert (commencement.default.status, commencement.default.effective) == ("unresolved", None)
    assert commencement.default.reason == PART_UNPLACED


# Review round 2 (2026-12-03): an item binds to the operations of its own part, or nothing reads.
ITEM_27 = "Loven del I, endringene i straffeloven § 27, trer i kraft straks."


def test_an_item_naming_the_act_in_a_part_amending_another_act_unreads_the_decision() -> None:
    """Part I amends straffeprosessloven: ``del I, endringene i straffeloven § 27`` names units
    its part does not hold, so neither the item nor the remainder dates § 27 in part III."""
    assert set(_states(f"{ITEM_27} {REST}").values()) == {("unresolved", None, ORPHAN)}


def test_an_item_listing_a_section_its_part_does_not_amend_unreads_the_decision() -> None:
    """Part I amends straffeloven § 84; § 27 sits in part III: the list is incomplete or wrong."""
    law = _law((PART_III, "§ 27 oppheves."), part_i=(PART_III, "§ 84 oppheves."))
    assert set(_states(f"{ITEM_27} {REST}", law=law).values()) == {("unresolved", None, ORPHAN)}


def test_an_unattributed_operation_never_takes_the_remainder_date() -> None:
    """Part I has no intro naming an act: its § 84 is not the remainder's, whatever the item."""
    law = _law((PART_III, "§ 27 oppheves."), part_i=("§ 84 oppheves.",))
    item = "Loven del III, endringene i straffeloven § 27, trer i kraft straks."
    states = _states(f"Loven del III trer i kraft straks. {REST}", law=law)
    assert states["§27"] == ("dated", date(2020, 12, 4), "")
    assert states["§84"] == ("unresolved", None, UNATTRIBUTED)
    # review round 4: an act-named list cannot verify an act it cannot name: nothing reads
    assert set(_states(f"{item} {REST}", law=law).values()) == {("unresolved", None, ORPHAN)}


def test_an_unknown_part_unreads_the_decision_whichever_act_it_names() -> None:
    """``del VI, endringene i straffeprosessloven § 1``: the law has no part VI. The replay of
    straffeloven does not know straffeprosessloven's title, and the decision is still unread."""
    body = (
        "Loven del III, endringene i straffeloven § 27, og del VI, endringene i "
        f"straffeprosessloven § 1, trer i kraft straks. {REST}"
    )
    assert set(_states(body).values()) == {("unresolved", None, ORPHAN)}


def test_a_list_reads_fra_before_its_one_date() -> None:
    sentence = "Loven del III, endringene i straffeloven § 27, trer i kraft fra 1. januar 2021."
    (scope,) = _scopes_of(sentence, date(2020, 12, 4)) or []
    assert (scope.part, scope.act_name, scope.when) == ("III", "straffeloven", date(2021, 1, 1))


def test_a_reservation_word_in_the_date_slot_is_refused() -> None:
    """The only place an exception word fits the list's grammar is the month: it never dates."""
    sentence = "Loven del III, endringene i straffeloven § 27, trer i kraft 1. likevel 2021."
    assert _scopes_of(sentence, date(2020, 12, 4)) is None


# Review round 3 (2026-12-03): the decision reads the same for every act the law amends.
def _reasons(body: str, law, titles: dict[str, str]) -> set[tuple[str, str]]:
    return {(t.status, t.reason) for _, (_, t) in _timings(law, body=body, titles=titles).items()}


def test_an_item_misnaming_the_replayed_act_s_part_unreads_the_decision() -> None:
    """Part I amends straffeprosessloven, the item calls it straffeloven: replayed as
    straffeprosessloven, the remainder must not date § 96 in part III either."""
    law = _law((PART_I, "§ 96 oppheves."), part_i=(PART_I, "§ 84 oppheves."))
    body = f"Loven del I, endringene i straffeloven § 84, trer i kraft straks. {REST}"
    assert _reasons(body, law, {STRPL: "straffeprosessloven"}) == {("unresolved", ORPHAN)}


def test_an_item_naming_another_act_for_the_replayed_act_s_part_unreads_the_decision() -> None:
    law = _law((PART_III, "§ 27 oppheves.", "§ 77 oppheves."))
    body = (
        "Loven del I, endringene i straffeprosessloven § 84, og del III, endringene i "
        f"straffeprosesslova § 27, trer i kraft straks. {REST}"
    )
    assert _reasons(body, law, {STRL: "straffeloven"}) == {("unresolved", ORPHAN)}


# Review round 4 (2026-12-03): an item naming an act whose title is not known cannot be verified,
# so the decision is unread for every act alike. #1134: every replay passes the same titles.
REPLAYS = [{STRL: "straffeloven"}, {STRPL: "straffeprosessloven"}, {}]


@pytest.mark.parametrize("titles", REPLAYS)
@pytest.mark.parametrize("named", ["endringene i straffeprosessloven", "endringene i straffeloven"])
def test_a_misnamed_item_unreads_the_decision_whichever_act_is_replayed(named, titles) -> None:
    """``fooloven`` for part I (straffeprosessloven) or for part III (straffeloven): no replay can
    tell a misnamed act from an act whose title it does not hold, so none reads the list."""
    body = LIST.replace(named, "endringene i fooloven") + f" {REST}"
    assert _reasons(body, LAW, titles) == {("unresolved", ORPHAN)}


@pytest.mark.parametrize("titles", REPLAYS)
def test_a_list_naming_an_act_the_replay_cannot_verify_is_unread(titles) -> None:
    """The pinned list's four names, all correct: any title missing, and it is unread."""
    assert _reasons(f"{LIST} {REST}", LAW, titles) == {("unresolved", ORPHAN)}


# Review round 5 (2026-12-03): beside a remainder, every scope must name what the law holds.
UNKNOWN_BESIDE_REST = [
    "Loven del I trer i kraft straks. Loven del VI trer i kraft 1. mars 2021.",
    "Romertall I og VI trer i kraft straks.",
    "Loven del I trer i kraft straks. Loven del II, endringene i lov 20. april 2001 nr. 13 om "
    "erstatning fra staten for personskade § 99, trer i kraft 1. mars 2021.",
    "Loven del I trer i kraft straks. Følgende endringer trer i kraft 1. mars 2021: Loven del II "
    "lov 20. april 2001 nr. 13 om erstatning fra staten for personskade § 99.",
]


@pytest.mark.parametrize("titles", REPLAYS)
@pytest.mark.parametrize("scopes", UNKNOWN_BESIDE_REST)
def test_an_unknown_scope_beside_a_remainder_unreads_the_decision(scopes, titles) -> None:
    """ADR-0020 D6: an unknown scope (part VI the law lacks, part II § 99 no operation holds)
    stays unresolved, so the remainder must not date the rest, whatever act is replayed."""
    assert _reasons(f"{scopes} {REST}", LAW, titles) == {("unresolved", ORPHAN)}


def _single_act_evidence(body: str) -> Evidence:
    """Straffeloven's own enacting title, and an amending law whose parts amend it alone."""
    baseline = parse_document(
        f'<html><body><header><dl><dd class="refid">{STRL}</dd><dd class="dateInForce">2015-10-01'
        '</dd><dd class="dateOfPublication">2005-05-20 12:00</dd><dd class="title">Lov om straff '
        "(straffeloven)</dd></dl></header><main></main></body></html>".encode(),
        "lti/2005/nl-20050520-028.xml",
    )
    law = _law(
        (PART_III, "§ 27 oppheves.", "§ 77 oppheves."),
        part_i=(PART_III, "§ 84 oppheves."),
        part_iv=(PART_III, "§ 12 oppheves."),
        part_ii=(PART_III, "§ 1 oppheves."),
    )
    # #1134: the title comes from the archive's title record, as collect() reads it.
    title = ShortTitle(
        act=STRL, name="straffeloven", member=baseline.member, member_sha256=baseline.sha256
    )
    return Evidence(act=STRL, archives=(), baseline=baseline, amenders=(law,),
                    decisions=(_decided(body),), titles=(title,))  # fmt: skip


def test_the_replay_s_own_title_dates_a_single_act_law_s_list() -> None:
    """Through ``run.decisions_for`` (every amended act's title, #1134): a list naming straffeloven
    for a law that amends straffeloven alone dates its items and the remainder."""
    item = "Loven del I, endringene i straffeloven § 84, og del III, endringene i straffeloven § 27"
    evidence = _single_act_evidence(f"{item}, trer i kraft straks. {REST}")
    assert decisions_for(evidence).short_titles == {STRL: "straffeloven"}
    found = {e.operation.address.section: e.timing for e in events_for(evidence)}
    assert (found["§84"].status, found["§84"].effective) == ("dated", date(2020, 12, 4))
    assert (found["§27"].status, found["§27"].effective) == ("dated", date(2020, 12, 4))
    assert (found["§77"].status, found["§77"].effective) == ("dated", date(2021, 1, 1))


def test_known_plain_scopes_beside_a_remainder_still_date() -> None:
    states = _states(
        f"Loven del I trer i kraft straks. Loven del III trer i kraft 1. mars 2021. {REST}"
    )
    assert states["§84"] == ("dated", date(2020, 12, 4), "")
    assert states["§27"] == ("dated", date(2021, 3, 1), "")
    assert states["§1"] == ("dated", date(2021, 1, 1), "")


# Round 6, #1130 point 1 (owner decision 2026-12-03): a chapter scope beside a remainder.
CHAPTER_REST = (
    "Loven del III kapittel 9 trer i kraft 1. januar 2025. "
    "Loven for øvrig trer i kraft 1. desember 2024."
)


@pytest.mark.parametrize("titles", REPLAYS)
@pytest.mark.parametrize("chapter_of", [{}, {"§27": "kap9"}, {"§27": "kap3", "§77": "kap3"}])
def test_a_chapter_scope_beside_a_remainder_unreads_the_decision(chapter_of, titles) -> None:
    """Which chapter an operation sits in is the replayed act's own map, never the other acts':
    beside a remainder the decision is unread, whatever the map says and whatever act replays."""
    reading = interpret(LAW)
    decisions = Decisions(
        documents=(_decided(CHAPTER_REST),), chapter_of=chapter_of, short_titles=titles
    )
    timings = resolve_timings(LAW, reading.clauses, reading.operations, decisions)
    assert {(t.status, t.reason) for t in timings.values()} == {("unresolved", ORPHAN)}
