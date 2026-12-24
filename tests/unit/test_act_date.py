"""The date and number that identify an act: as a citation writes them, and in its document id."""

import pytest

from lovspor.act_date import DATED, ActDate, act_date, date_said

SKATTELOVEN = ActDate(1999, 3, 26, 14)
"""As a citation gives it, without the kind of act."""


@pytest.mark.parametrize(
    ("doc_id", "expected"),
    [
        ("nl-19990326-014", ActDate(1999, 3, 26, 14, is_law=True)),
        ("sf-20040601-0930", ActDate(2004, 6, 1, 930, is_law=False)),
        ("nl-18140517-000", ActDate(1814, 5, 17, 0, is_law=True)),
        ("lf-20040601-0930", None),
        ("", None),
    ],
)
def test_the_document_id_holds_the_kind_the_date_and_the_number(
    doc_id: str, expected: ActDate | None
) -> None:
    assert act_date(doc_id) == expected


@pytest.mark.parametrize(
    ("words", "expected"),
    [
        ("26. mars 1999 nr. 14", SKATTELOVEN),
        ("nr. 14 av 26. mars 1999", SKATTELOVEN),
        ("26 mars 1999, no 14", SKATTELOVEN),
        ("26.03.1999 nr 14", SKATTELOVEN),
        ("1999-03-26-14", SKATTELOVEN),
        ("1999-03-26 nr. 14", SKATTELOVEN),
        ("26. mars 1999", ActDate(1999, 3, 26, None)),
        ("26.3.1999", ActDate(1999, 3, 26, None)),
        ("1999-03-26", ActDate(1999, 3, 26, None)),
        ("1999", ActDate(1999, None, None, None)),
        ("1999 nr. 14", ActDate(1999, None, None, 14)),
        ("nr. 14", ActDate(None, None, None, 14)),
    ],
)
def test_a_date_is_read_in_every_form_it_is_written_in(words: str, expected: ActDate) -> None:
    assert date_said(words) == expected
    assert expected.agrees_with(SKATTELOVEN)


MONTHS = "jan. feb. mars april mai juni juli august sept. oktober november desember"


@pytest.mark.parametrize(("month", "name"), enumerate(MONTHS.split(), start=1))
def test_every_month_is_known(month: int, name: str) -> None:
    assert date_said(f"3. {name} 2005") == ActDate(2005, month, 3, None)


@pytest.mark.parametrize(("month", "name"), [(5, "May"), (10, "October"), (12, "December")])
def test_a_month_may_be_written_in_english(month: int, name: str) -> None:
    assert date_said(f"3 {name} 2005") == ActDate(2005, month, 3, None)


@pytest.mark.parametrize(
    "words", ["1911", "26. mars 1911", "26. april 1999", "25. mars 1999", "nr. 15", "1999 nr. 15"]
)
def test_one_part_that_differs_makes_it_another_act(words: str) -> None:
    assert not date_said(words).agrees_with(SKATTELOVEN)


@pytest.mark.parametrize(
    ("kind", "is_law"),
    [("lov ", True), ("LOV-", True), ("Forskrift ", False), ("FOR-", False), (None, None)],
)
def test_the_word_before_a_date_says_what_kind_of_act_it_is_of(
    kind: str | None, is_law: bool | None
) -> None:
    said = date_said("26. mars 1999 nr. 14", kind)

    assert said == ActDate(1999, 3, 26, 14, is_law)
    assert said.agrees_with(ActDate(1999, 3, 26, 14, is_law=True)) is (is_law is not False)
    assert said.agrees_with(ActDate(1999, 3, 26, 14, is_law=False)) is (is_law is not True)


@pytest.mark.parametrize(
    ("date", "expected"),
    [
        (ActDate(1999, 3, 26, 14, is_law=True), "the law of 1999-03-26 nr. 14"),
        (ActDate(2004, 6, 1, 930, is_law=False), "the regulation of 2004-06-01 nr. 930"),
        # Grunnloven has no number, and its document id the number 0.
        (ActDate(1814, 5, 17, 0, is_law=True), "the law of 1814-05-17"),
    ],
)
def test_a_date_is_written_as_a_reader_can_check_it(date: ActDate, expected: str) -> None:
    assert str(date) == expected


@pytest.mark.parametrize(
    ("text", "kind", "said"),
    [
        ("skatteloven av 26. mars 1999 nr. 14 om skatt", None, "26. mars 1999 nr. 14"),
        ("lov av 26. mars 1999 nr. 14", "lov ", "26. mars 1999 nr. 14"),
        ("LOV-1999-03-26-14", "LOV-", "1999-03-26-14"),
        ("lov nr. 14 av 26. mars 1999", "lov ", "nr. 14 av 26. mars 1999"),
        ("skatteloven (1999)", None, "1999"),
        ("loven frå 1999", None, "1999"),
    ],
)
def test_a_date_is_found_with_the_kind_of_act_before_it(
    text: str, kind: str | None, said: str
) -> None:
    [found] = DATED.finditer(text)

    assert (found["kind"], found["said"]) == (kind, said)


@pytest.mark.parametrize("text", ["skatteloven § 5-12", "nr. 14", "1999-3-26", "§ 1500", "3 mars"])
def test_what_is_no_date_is_left_alone(text: str) -> None:
    assert not list(DATED.finditer(text))
