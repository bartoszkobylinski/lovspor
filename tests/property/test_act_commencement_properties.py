"""Property-based invariants for reading what a source says about an act's start.

The unit tests hold the shapes that stand in real headers. These hold the promise behind
them for every list of such shapes and for any other text: a start is reported only when
the source states a date for it and the date has come.
"""

import re
from datetime import date

from hypothesis import given
from hypothesis import strategies as st

from lovspor.act_commencement import evaluate_act_commencement

_DAY = st.dates(date(1800, 1, 1), date(2100, 12, 31))
_PERIOD = st.lists(_DAY, min_size=2, max_size=2).map(sorted)
_OPEN = st.sampled_from(["Kongen bestemmer", "departementet fastset", "Ikkje i kraft"])
_OTHER_WORDS = st.sampled_from(
    ["Budsjettåret 2026", "2026-12-17 med virkning fra 2027-01-01", "2026-02-30"]
)
_ISO_START = re.compile(r"\d{4}-\d{2}-\d{2}( \u2013 \d{4}-\d{2}-\d{2}| - \d{4}-\d{2}-\d{2})?")


def _words(days: list[date], periods: list[list[date]], left_open: list[str]) -> str:
    items = [day.isoformat() for day in days]
    items += [f"{first.isoformat()} \u2013 {last.isoformat()}" for first, last in periods]
    return ", ".join([*items, *left_open])


_PARTS = (
    st.lists(_DAY, max_size=3),
    st.lists(_PERIOD, max_size=2),
    st.lists(_OPEN, max_size=1),
)


@given(st.tuples(*_PARTS), _DAY)
def test_every_part_that_waits_keeps_the_act_from_being_in_effect(
    parts: tuple[list[date], list[list[date]], list[str]], today: date
) -> None:
    days, periods, left_open = parts
    starts = [*days, *(first for first, _ in periods)]
    reached = [start for start in starts if start <= today]
    waiting = len(reached) < len(starts) or bool(left_open)

    answer = evaluate_act_commencement(_words(days, periods, left_open), today)

    if not (starts or left_open):
        assert answer.commencement_status == "indeterminate"
    elif any(last < today for _, last in periods):
        assert answer.status_reason == ["stated_period_ended"]
    elif not waiting:
        assert answer.commencement_status == "in_effect"
    else:
        assert answer.commencement_status == ("partly_in_effect" if reached else "not_in_effect")


@given(st.tuples(*_PARTS), _OTHER_WORDS, _DAY)
def test_one_item_that_is_not_read_leaves_the_whole_undecided(
    parts: tuple[list[date], list[list[date]], list[str]], other: str, today: date
) -> None:
    words = ", ".join(filter(None, [other, _words(*parts)]))

    answer = evaluate_act_commencement(words, today)

    assert (answer.commencement_status, answer.dates) == ("indeterminate", [])


@given(st.text(max_size=60), _DAY)
def test_any_text_is_answered_and_only_dates_can_be_in_effect(text: str, today: date) -> None:
    answer = evaluate_act_commencement(text, today)

    assert answer.source_text == text
    if answer.commencement_status in {"in_effect", "partly_in_effect"}:
        assert _ISO_START.search(text)
    if answer.commencement_status == "in_effect":
        items = [item.strip() for item in text.removesuffix(".").split(",")]
        assert all(_ISO_START.fullmatch(item) for item in items if item)
