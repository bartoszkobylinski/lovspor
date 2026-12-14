"""#1118 on top of #1086, #1123 and #1124: the whole-law-less-parts reader beside its neighbours.

``_whole_less_parts`` runs before ``_act_scopes``, whose ``_WHOLE_WITH_EXCEPTIONS`` #1123
narrowed to one bare date. A sentence the first refuses must not be read more widely by the
second, and an impossible date (#1124) refuses both. ``WHOLE`` is FOR-2024-11-29-2890's own
sentence (see ``test_legaltime_861_whole_act_less_part``).
"""

from datetime import date

import pytest

from lovspor.legaltime.scopes import _scopes_of
from tests.unit import test_legaltime_861_act_named_lists as lists
from tests.unit.test_legaltime_861_whole_act_less_part import OWN, WHOLE, _law, _timings

OUTSIDE = "partial decision outside the grammar"


def test_the_pinned_sentence_is_read_by_the_whole_less_parts_reader() -> None:
    (scope,) = _scopes_of(WHOLE, OWN) or []
    assert (scope.whole, scope.excluded_parts, scope.excluded, scope.when) == (
        True, ("V",), (), date(2024, 12, 1),
    )  # fmt: skip


@pytest.mark.parametrize(
    "sentence",
    [
        "Loven trer i kraft 31. februar 2024, med unntak av endringene under del V.",  # #1124
        "Loven trer i kraft 30. februar 2024, med unntak av del V.",
        # #1123: a second date, a tail or a unit beside the parts is never widened
        "Loven trer i kraft 1. desember 2024 og 1. januar 2025, med unntak av del V.",
        "Loven trer i kraft 1. desember 2024 for nye saker, med unntak av del V.",
        "Loven trer i kraft 1. desember 2024, med unntak av endringene under del V og § 3.",
        "Loven trer i kraft 1. desember 2024, med unntak av del V, som trer i kraft senere.",
        "Loven trer i kraft straks, med unntak av endringene under del V.",
        "Loven trer i kraft fra den tid Kongen bestemmer, med unntak av del V.",
    ],
)
def test_a_sentence_outside_both_whole_law_shapes_is_refused(sentence: str) -> None:
    assert _scopes_of(sentence, OWN) is None
    found = _timings(_law(), body=sentence)
    assert {(t.status, t.reason) for _, t in found.values()} == {("unresolved", OUTSIDE)}


def test_a_whole_law_with_unit_exceptions_is_still_read_by_the_1123_shape() -> None:
    (scope,) = _scopes_of("Loven trer i kraft 1. desember 2024, med unntak av § 3.", OWN) or []
    assert (scope.whole, scope.excluded_parts, scope.when) == (True, (), date(2024, 12, 1))
    assert [unit.section for unit in scope.excluded] == ["§3"]


@pytest.mark.parametrize(
    "titles", [{lists.STRL: "straffeloven"}, {lists.STRPL: "straffeprosessloven"}, {}]
)
@pytest.mark.parametrize("misnamed", ["straffeprosessloven § 84", "straffeloven § 27"])
def test_a_misnamed_item_beside_a_whole_law_less_a_part_unreads_for_every_act(
    misnamed: str, titles: dict[str, str]
) -> None:
    """#1086 review round 4 with #1118's sentence: an item no replay can verify (``fooloven``
    for part I or part III) leaves the decision unread whichever act is replayed. Since the
    owner's narrowing (2026-12-03) the second sentence alone refuses it, before any binding."""
    part = "I" if "prosess" in misnamed else "III"
    item = (
        f"Loven del {part}, endringene i fooloven § {misnamed.split('§ ')[1]}, trer i kraft straks."
    )
    whole = "Loven trer i kraft 1. januar 2021, med unntak av endringene under del II."
    law = lists._law((lists.PART_III, "§ 27 oppheves.", "§ 77 oppheves.", *lists.LISTED))
    found = lists._timings(law, body=f"{item} {whole}", titles=titles)
    assert {(t.status, t.reason) for _, (_, t) in found.items()} == {("unresolved", OUTSIDE)}
