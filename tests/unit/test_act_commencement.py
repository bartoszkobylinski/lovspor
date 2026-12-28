"""The start an act's source states, held against a day the caller names.

The words are real header words; the days are the last day of 2026 and the first of
2027, between which most of the announced acts start.
"""

from datetime import date

import pytest

from lovspor.act_commencement import (
    ActCommencement,
    ActCommencementReason,
    ActCommencementStatus,
    evaluate_act_commencement,
    stated_start,
    with_commencement_notice,
)
from lovspor.temporal import CommencementStatus, EvaluationReason
from tests.unit.commencement_support import ABOUT

NEW_YEARS_EVE = date(2026, 12, 31)
NEW_YEARS_DAY = date(2027, 1, 1)
AHEAD, LEFT_OPEN = "date_ahead", "left_open_by_source"
IN_WORDS, PERIOD_ENDED, NOT_RECORDED = "stated_in_words", "stated_period_ended", "not_recorded"


def _verdict(words: str, day: date) -> tuple[str, list[str] | None]:
    answer = evaluate_act_commencement(words, day).model_dump(mode="json")
    return answer["commencement_status"], answer["status_reason"]


def _dates(words: str) -> list[str]:
    dates: list[str] = stated_start(words).model_dump(mode="json")["dates"]
    return dates


# --- the regression cases of the finding ---


@pytest.mark.parametrize(
    ("words", "on_new_years_eve", "on_new_years_day"),
    [
        ("Kongen bestemmer", ("not_in_effect", [LEFT_OPEN]), ("not_in_effect", [LEFT_OPEN])),
        ("Ikkje i kraft", ("not_in_effect", [LEFT_OPEN]), ("not_in_effect", [LEFT_OPEN])),
        ("2027-01-01", ("not_in_effect", [AHEAD]), ("in_effect", None)),
        ("2026-12-31", ("in_effect", None), ("in_effect", None)),
        (
            "2027-01-01, Kongen bestemmer",
            ("not_in_effect", [AHEAD, LEFT_OPEN]),
            ("partly_in_effect", [LEFT_OPEN]),
        ),
        (
            "2026-12-11, 2027-01-01, Kongen bestemmer",
            ("partly_in_effect", [AHEAD, LEFT_OPEN]),
            ("partly_in_effect", [LEFT_OPEN]),
        ),
        ("2026-07-01, 2027-01-01", ("partly_in_effect", [AHEAD]), ("in_effect", None)),
        (
            "2026-12-17 med virkning fra 2027-01-01",
            ("indeterminate", [IN_WORDS]),
            ("indeterminate", [IN_WORDS]),
        ),
        ("Budsjettåret 2026", ("indeterminate", [IN_WORDS]), ("indeterminate", [IN_WORDS])),
        (  # one date is that of a provision, and the act gets no status from it
            "2026-03-01, 2027-01-01 (§ 8-1)",
            ("indeterminate", [IN_WORDS]),
            ("indeterminate", [IN_WORDS]),
        ),
        ("", ("indeterminate", [NOT_RECORDED]), ("indeterminate", [NOT_RECORDED])),
    ],
)
def test_the_day_decides_and_nothing_has_to_be_synced(
    words: str,
    on_new_years_eve: tuple[str, list[str] | None],
    on_new_years_day: tuple[str, list[str] | None],
) -> None:
    assert _verdict(words, NEW_YEARS_EVE) == on_new_years_eve
    assert _verdict(words, NEW_YEARS_DAY) == on_new_years_day


def test_the_whole_object() -> None:
    answer = evaluate_act_commencement("2027-01-01, Kongen bestemmer", NEW_YEARS_EVE)

    assert answer.model_dump(mode="json") == {
        "about": ABOUT,
        "source_text": "2027-01-01, Kongen bestemmer",
        "commencement_status": "not_in_effect",
        "status_reason": ["date_ahead", "left_open_by_source"],
        "dates": ["2027-01-01"],
        "evaluation_date": "2026-12-31",
    }


def test_the_facts_alone_carry_no_evaluation() -> None:
    assert stated_start("2027-01-01, Kongen bestemmer").model_dump(mode="json") == {
        "about": ABOUT,
        "source_text": "2027-01-01, Kongen bestemmer",
        "dates": ["2027-01-01"],
    }


@pytest.mark.parametrize(
    "words", ["2026-07-01", "2026-07-01, Kongen bestemmer", "2027-01-01", "Budsjettåret 2026", ""]
)
def test_the_object_begins_with_what_it_is_about_whatever_it_says(words: str) -> None:
    """An act that has started says it too: that is where it could pass for more."""
    evaluated = evaluate_act_commencement(words, NEW_YEARS_EVE).model_dump(mode="json")
    stated = stated_start(words).model_dump(mode="json")

    assert (next(iter(evaluated)), next(iter(stated))) == ("about", "about")
    assert evaluated["about"] == stated["about"] == ABOUT


# --- the words the server already uses ---


def test_an_act_and_an_event_share_their_words() -> None:
    """One key, one vocabulary: an act has one word more, because it can start in parts."""
    event = {status.value for status in CommencementStatus}
    act = {status.value for status in ActCommencementStatus}

    assert act - event == {"partly_in_effect"}
    assert event < act


def test_no_word_claims_validity_or_borrows_a_reason_of_an_event() -> None:
    reasons = {reason.value for reason in ActCommencementReason}
    words = reasons | {status.value for status in ActCommencementStatus}

    assert not any("force" in word or "valid" in word for word in words)
    assert reasons.isdisjoint(reason.value for reason in EvaluationReason)


# --- the grammar: dates ---


def test_the_dates_keep_the_order_of_the_source() -> None:
    words = "2010-01-01, 2007-02-09, 2009-02-27, 2022-01-01, Kongen bestemmer"

    assert _dates(words) == ["2010-01-01", "2007-02-09", "2009-02-27", "2022-01-01"]
    assert _verdict(words, NEW_YEARS_EVE) == ("partly_in_effect", [LEFT_OPEN])


@pytest.mark.parametrize("words", ["1996-02-01.", "Kongen bestemmer, 2015-05-12,"])
def test_a_closing_stop_or_comma_is_not_a_word(words: str) -> None:
    assert _verdict(words, NEW_YEARS_EVE)[0] in {"in_effect", "partly_in_effect"}
    assert len(_dates(words)) == 1


@pytest.mark.parametrize(
    "words", ["2026-02-30", "2026-13-01", "0000-01-01", "2026-01-01, 2026-02-30"]
)
def test_a_day_that_is_not_in_the_calendar_is_not_read(words: str) -> None:
    assert _verdict(words, NEW_YEARS_EVE) == ("indeterminate", [IN_WORDS])
    assert _dates(words) == []


@pytest.mark.parametrize(
    "words",
    [
        "20270101",
        "2027-1-1",
        "01.01.2027",
        "1. januar 2027",
        "2027",
        "\u0662\u0660\u0662\u0667-01-01",
    ],
)
def test_a_date_in_another_form_is_not_read(words: str) -> None:
    assert _verdict(words, NEW_YEARS_DAY) == ("indeterminate", [IN_WORDS])


# --- the grammar: periods ---


@pytest.mark.parametrize("dash", ["\u2013", "-"])
def test_a_period_starts_with_its_first_day_and_says_nothing_after_its_last(dash: str) -> None:
    words = f"2026-01-01 {dash} 2026-12-31"

    assert _verdict(words, date(2025, 12, 31)) == ("not_in_effect", [AHEAD])
    assert _verdict(words, date(2026, 1, 1)) == ("in_effect", None)
    assert _verdict(words, NEW_YEARS_EVE) == ("in_effect", None)
    assert _verdict(words, NEW_YEARS_DAY) == ("indeterminate", [PERIOD_ENDED])
    assert _dates(words) == ["2026-01-01"]


def test_a_period_of_one_part_that_has_ended_leaves_the_act_undecided() -> None:
    words = "2009-06-19 \u2013 2012-06-30, 2009-07-01"

    assert _verdict(words, date(2012, 6, 30)) == ("in_effect", None)
    assert _verdict(words, date(2012, 7, 1)) == ("indeterminate", [PERIOD_ENDED])
    assert _dates(words) == ["2009-06-19", "2009-07-01"]


@pytest.mark.parametrize(
    "words",
    [
        "2026-12-31 \u2013 2026-01-01",
        "2026-01-01 \u2013",
        "1997-04-29 \u2013 Konvensjonens ikrafttredelse",
        "2026-01-01 \u2013 2026-12-31 \u2013 2027-12-31",
    ],
)
def test_what_only_looks_like_a_period_is_not_read(words: str) -> None:
    assert _verdict(words, NEW_YEARS_EVE) == ("indeterminate", [IN_WORDS])


# --- the grammar: a start left open ---


@pytest.mark.parametrize(
    "words",
    [
        "Kongen bestemmer",
        "Kongen fastset",
        "Departementet bestemmer",
        "departementet fastset",
        "Dep. bestemmer",
        "Domstoladm. bestemmer",
        "Klima- og miljødepartementet bestemmer",
        "Statsministerens kontor bestemmer",
        "Miljødirektoratet bestemmer",
        "når Luftfartsverket bestemmer",
        "fra det tidspunkt Fiskeridirektoratet bestemmer",
        "Ikkje i kraft",
        "Ikke i kraft",
    ],
)
def test_the_phrases_of_the_source_that_leave_the_start_open(words: str) -> None:
    assert _verdict(words, NEW_YEARS_DAY) == ("not_in_effect", [LEFT_OPEN])
    assert _verdict(f"2026-07-01, {words}", NEW_YEARS_DAY) == ("partly_in_effect", [LEFT_OPEN])


@pytest.mark.parametrize(
    "words",
    [
        "2027-01-01 med mindre Kongen bestemmer",
        "2027-01-01, med mindre Kongen bestemmer",
        "Kongen bestemmer at loven trer i kraft 2027-01-01",
        "Kongen bestemmer ikke",
        "bestemmer",
        "Ikkje i kraft før 2027-01-01",
        "Budsjettåret 2026, departementet bestemmer",
        "2024-01-12 med virkning fra og med inntektsåret 2024, Kongen bestemmer",
        "Fastsettes i samråd mellom Politidirektoratet og politidistriktet",
        "Når endringer i overenskomst trer i kraft",
        "2002-07-01 unntatt Svalbard, 2003-01-01",
        "2027-01-01 kl. 00.00",
        ",",
        ".",
    ],
)
def test_other_words_are_quoted_and_never_guessed(words: str) -> None:
    for day in (date.min, NEW_YEARS_EVE, NEW_YEARS_DAY, date.max):
        answer = evaluate_act_commencement(words, day)
        assert answer.commencement_status is ActCommencementStatus.INDETERMINATE
        assert answer.status_reason == [ActCommencementReason.STATED_IN_WORDS]
        assert (answer.source_text, answer.dates) == (words, [])


# --- the notice in front of a whole act ---

LAW = '---\nid: "nl-1"\ntitle: "Prøveloven"\n---\n\n# Prøveloven\n\n## § 1. Formål\n\nTekst.\n'
SCOPE = (
    "The status is about the start of the act as a whole. It does not say whether a single "
    "provision has started, whether the act or a provision has been repealed or is valid, or "
    "whether the act applies to a case."
)


def _notice(words: str, day: date = NEW_YEARS_EVE) -> str:
    """What stands between the front matter and the title; the rest must not change."""
    served = with_commencement_notice(LAW, evaluate_act_commencement(words, day))
    before, _, after = LAW.partition("# Prøveloven")
    assert served.startswith(before)
    assert served.endswith("# Prøveloven" + after)
    return served.removeprefix(before).removesuffix("# Prøveloven" + after)


@pytest.mark.parametrize(
    ("words", "headline", "codes"),
    [
        (
            "Kongen bestemmer",
            "the start that the source states has not been reached",
            "`not_in_effect` (`left_open_by_source`)",
        ),
        (
            "2027-01-01, Kongen bestemmer",
            "the start that the source states has not been reached",
            "`not_in_effect` (`date_ahead`, `left_open_by_source`)",
        ),
        (
            "2026-07-01, Kongen bestemmer",
            "a part of the start that the source states has not been reached",
            "`partly_in_effect` (`left_open_by_source`)",
        ),
        (
            "Budsjettåret 2026",
            "the source states the start in words that are not evaluated",
            "`indeterminate` (`stated_in_words`)",
        ),
        (
            "2001-03-01, 2001-07-01 (§ 8-1)",
            "the source states the start in words that are not evaluated",
            "`indeterminate` (`stated_in_words`)",
        ),
        (
            "2025-01-01 \u2013 2025-12-31",
            "a period that the source states has ended",
            "`indeterminate` (`stated_period_ended`)",
        ),
    ],
)
def test_the_notice_quotes_the_source_in_front_of_the_text(
    words: str, headline: str, codes: str
) -> None:
    assert _notice(words) == (
        f"> **Commencement notice (evaluated 2026-12-31): {headline}.** The source says "
        f"(«I kraft fra»): «{words}». Status: {codes}. {SCOPE}\n\n"
    )


@pytest.mark.parametrize("words", ["2026-12-31", "2026-01-01 \u2013 2026-12-31", ""])
def test_an_act_that_has_started_and_one_without_words_get_no_notice(words: str) -> None:
    commencement = evaluate_act_commencement(words, NEW_YEARS_EVE)

    assert with_commencement_notice(LAW, commencement) == LAW


def test_the_notice_names_the_day_it_was_made_for() -> None:
    assert "(evaluated 2026-12-31)" in _notice("2027-01-01")
    assert _notice("2027-01-01", NEW_YEARS_DAY) == ""


def test_a_text_without_front_matter_gets_the_notice_first() -> None:
    commencement = evaluate_act_commencement("Kongen bestemmer", NEW_YEARS_EVE)

    served = with_commencement_notice("# Prøveloven\n\nTekst.\n", commencement)

    assert served.startswith("> **Commencement notice")
    assert served.endswith("\n\n# Prøveloven\n\nTekst.\n")


def test_the_object_does_not_change_after_it_was_made() -> None:
    commencement = evaluate_act_commencement("Kongen bestemmer", NEW_YEARS_EVE)

    with pytest.raises(ValueError, match="frozen"):
        commencement.source_text = "2026-01-01"  # type: ignore[misc]
    assert isinstance(commencement, ActCommencement)
