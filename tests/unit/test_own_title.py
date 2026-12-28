"""A citation written on one line: which of its lines begin anew."""

import pytest

from lovspor.own_title import plain

_CALL_FOR_THE_NEXT = [
    "i",
    "in",
    "of",
    "av",
    "til",
    "om",
    "for",
    "etter",
    "den",
    "det",
    "the",
    "ny",
    "nye",
    "gamle",
    "gammel",
    "gjeldende",
    "norske",
    "svenske",
    "og",
    "eller",
    "jf",
    "jf.",
    "jfr",
    "jfr.",
]


@pytest.mark.parametrize("word", _CALL_FOR_THE_NEXT)
@pytest.mark.parametrize("line", ["\n", " \n  "])
def test_a_line_goes_on_behind_a_word_that_calls_for_the_next(word: str, line: str) -> None:
    assert plain(f"§ 5 {word}{line}Arveloven") == f"§ 5 {word} Arveloven"


@pytest.mark.parametrize("word", [word for word in _CALL_FOR_THE_NEXT if word != "i"])
def test_it_goes_on_over_an_empty_line_too(word: str) -> None:
    assert plain(f"§ 5 {word}\n\nArveloven") == f"§ 5 {word} Arveloven"


@pytest.mark.parametrize("word", ["i", "avtalen", "hvordan", "ettertid", "bord", "sette"])
def test_an_empty_line_parts_it_from_any_other_word(word: str) -> None:
    assert plain(f"§ 5 {word}\n\narveloven") == f"§ 5 {word} | arveloven"


@pytest.mark.parametrize("word", ["avtalen", "hvordan", "ettertid", "bord", "sette", "§ 5"])
@pytest.mark.parametrize(
    "begin", ["Arveloven", "Åndsverkloven", "§ 5", "**Arveloven**", "> «Arv", "- arv", "* arv"]
)
def test_a_line_that_begins_like_a_new_one_is_parted_from_the_last(word: str, begin: str) -> None:
    assert plain(f"{word}\n{begin}") == f"{word} | {begin}"


def test_before_a_small_letter_the_last_line_goes_on() -> None:
    assert plain("Etter reglene i\r\nden norske\narveloven § 5") == (
        "Etter reglene i den norske arveloven § 5"
    )
