"""#1119: the whole-law-with-exceptions shape reads exactly one date, nothing after it.

``Loven trer i kraft 1. desember 2024 for saker, med unntak av § 5.`` limits the
commencement to some cases. Reading it as the whole law on that date, less § 5,
drops the qualifier and dates without evidence, so the sentence is foreign and the
decision unreadable. The supported sentences below are verbatim from the pinned
lovtidend archive (2026-12-01) and must read as before.
"""

from datetime import date

import pytest

from lovspor.legaltime.commencement import resolve_timings
from lovspor.legaltime.scopes import _act_scopes, _partial_scopes, _scopes_of
from lovspor.legaltime.units import Unit
from tests.unit.test_legaltime_decisions import _act_delt, _embedded

OWN = date(2020, 11, 27)
ISSUE = "Loven trer i kraft 1. desember 2024 for saker, med unntak av § 5."


@pytest.mark.parametrize(
    "sentence",
    [
        ISSUE,
        "Lova trer i kraft 1. januar 2023 for kommunane, med unntak av § 2.",
        "Loven trer i kraft 1. januar 2023 og 1. juli 2023, med unntak av § 2.",
        "Loven trer i kraft 1. januar 2023 i Oslo med unntak av § 2.",
        "Loven trer i kraft straks for nye saker, med unntak av § 2.",
        "Loven trer i kraft fra 1. januar 2023 for saker, med unntak av § 2.",
        "Loven trer i kraft for saker 1. januar 2023, med unntak av § 2.",
        "Loven trer i kraft 1. desember 2024, med unntak av § 5 for saker.",
        "Loven trer i kraft 1. desember 2024, med unntak av § 5, som trer i kraft 1. juli 2025.",
        "Loven trer i kraft fra og med 1. januar 2023, med unntak av § 2.",
        "Loven trer i kraft den 1. januar 2023, med unntak av § 2.",
    ],
)
def test_text_around_the_date_or_after_the_exceptions_is_foreign(sentence: str) -> None:
    assert not _act_scopes(sentence, OWN)  # no shape of the act reads it, or its units fail
    assert _scopes_of(sentence, OWN) is None
    assert _partial_scopes([sentence], OWN) is None


@pytest.mark.parametrize(
    ("sentence", "when", "excluded"),
    [
        (
            "Loven trer i kraft 1. januar 2011 med unntak av § 12-17.",
            date(2011, 1, 1),
            (Unit(section="§12-17"),),
        ),
        (
            "Loven trer i kraft 1. januar 2023, med unntak av § 2-6 og § 15-7 fjerde ledd.",
            date(2023, 1, 1),
            (Unit(section="§2-6"), Unit(section="§15-7", ledd=4)),
        ),
        (
            "Loven trer i kraft straks, med unntak av § 2 og § 5.",
            OWN,
            (Unit(section="§2"), Unit(section="§5")),
        ),
        (
            "Loven trer i kraft fra 1. juli 2016 med unntak av § 8, § 12 og nytt kapittel 8.",
            date(2016, 7, 1),
            (Unit(section="§8"), Unit(section="§12"), Unit(chapter="kap8", new=True)),
        ),
        (
            "Lova trer i kraft 1. juli 2018, med unntak av § 7.",
            date(2018, 7, 1),
            (Unit(section="§7"),),
        ),
        (
            "Lova trer i kraft frå 1. juli 2018, med unntak av § 7.",
            date(2018, 7, 1),
            (Unit(section="§7"),),
        ),
    ],
)
def test_the_supported_sentences_still_read(
    sentence: str, when: date, excluded: tuple[Unit, ...]
) -> None:
    found = _scopes_of(sentence, OWN)
    assert found is not None and len(found) == 1
    assert (found[0].whole, found[0].when, found[0].excluded) == (True, when, excluded)


def test_qualified_exception_makes_the_entire_partial_decision_unreadable() -> None:
    act, ops, clauses = _embedded()
    body = (
        "Paragrafane 1 til 10 gjeld frå 1. januar 2026. "
        "Loven trer i kraft 1. januar 2026 for saker, med unntak av § 11."
    )
    timings = resolve_timings(act, clauses, ops, (_act_delt(body),))
    assert timings
    assert {timing.status for timing in timings.values()} == {"unresolved"}
    assert {timing.reason for timing in timings.values()} == {
        "partial decision outside the grammar"
    }
    assert all(timing.effective is None for timing in timings.values())


def test_an_impossible_date_in_the_whole_law_shape_is_refused() -> None:
    """With #1120 merged, the one date this shape reads must also be a calendar day."""
    sentence = "Loven trer i kraft 31. februar 2025, med unntak av § 2."
    assert not _act_scopes(sentence, OWN)
    assert _scopes_of(sentence, OWN) is None
