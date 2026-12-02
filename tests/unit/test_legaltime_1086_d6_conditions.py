"""#1086: the owner's D6 ruling (2026-12-02), condition by condition, with #1123 and #1124.

"Loven for øvrig trer i kraft D" dates the remaining operations of the same amending law only
when every specific scope is readable and complete, each operation is attributed to its act,
and the remainder leaves out what a specific scope covers. An unknown scope, a conflicting
date, an incomplete list or an ambiguous attribution stays unresolved. ``LIST`` and ``REST``
are FOR-2020-12-04-2592's own sentences (see ``test_legaltime_861_act_named_lists``).
"""

from datetime import date

import pytest

from lovspor.legaltime.baseline import PART_UNPLACED, baseline_commencement
from lovspor.legaltime.scopes import ORPHAN, UNPLACED, _scopes_of
from tests.unit.test_legaltime_861_act_named_lists import (
    LIST,
    PART_III,
    REST,
    _decided,
    _law,
    _timings,
)

LAW = _law((PART_III, "§ 27 oppheves.", "§ 77 oppheves."))
OUTSIDE = "partial decision outside the grammar"
CONFLICT = "conflicting commencement decisions"


def _states(body: str, law=LAW) -> dict[str, tuple[str, date | None, str]]:
    found = _timings(law, body=body)
    return {key: (t.status, t.effective, t.reason) for key, (_, t) in found.items()}


def test_the_pinned_shape_dates_the_item_and_the_remainder() -> None:
    states = _states(f"{LIST} {REST}")
    assert states["§27"] == ("dated", date(2020, 12, 4), "")
    assert states["§77"] == ("dated", date(2021, 1, 1), "")
    assert states["§84"] == ("unresolved", None, UNPLACED)  # straffeprosessloven: not bound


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
    """No intro names the act: the item cannot bind, and the remainder does not step in."""
    states = _states(f"{LIST} {REST}", law=_law(("§ 27 oppheves.", "§ 77 oppheves.")))
    assert states["§27"] == ("unresolved", None, UNPLACED)
    assert states["§77"] == ("unresolved", None, UNPLACED)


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
