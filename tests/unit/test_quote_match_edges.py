"""A documented edge of ``quote_refusal`` the author's own suite never exercises.

docs/mcp.md, added by this same change: "Nor is every cut recognised: § 216 passes
for § 216 i, because that letter reads like the preposition, nr. 3 for nr. 3 e, and
5 % for 5 % - 10 %." ``_is_cut`` treats a number followed by a single letter as cut
short only when the number ends a recognised provision keyword (``§``, ``kapittel``,
``kap.``, ``artikkel``, ``art.``); test_quote_match.py pins that for ``§`` but never
for a plain number outside any such keyword, which is the case the sentence about
``nr. 3`` and ``Klasse 5 a`` actually promises.
"""

from pathlib import Path

import pytest

from tests.unit.test_quote_match import _answer, _said


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        ("Unntak etter nr. 3 e gjelder.", "Unntak etter nr. 3"),
        ("Klasse 5 a gjelder for alle.", "Klasse 5"),
        ("Nummer 5 b trer i kraft straks.", "Nummer 5"),
    ],
)
def test_a_plain_number_before_a_letter_is_not_cut_outside_a_provision(
    tmp_path: Path, body: str, quote: str
) -> None:
    assert _answer(tmp_path, body, quote) == _said(None)
