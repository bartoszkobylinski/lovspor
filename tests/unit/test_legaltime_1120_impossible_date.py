"""#1120: an impossible calendar date is an unreadable sentence, never a crash or no date.

``31. februar 2025`` is written like a date, so a sentence that carries it states a
date the grammar cannot read. Every reader refuses it (the op stays unresolved); none
reads it as a sentence without a date, which would let ``straks`` or the header date
it, or let the sentence pass as informational prose.
"""

from datetime import date

import pytest

from lovspor.legaltime import commencement as c
from lovspor.legaltime import text
from lovspor.legaltime.baseline import _statement
from lovspor.legaltime.scopes import _scopes_of, _when
from tests.unit.test_legaltime_baseline_rules import _event
from tests.unit.test_legaltime_commencement import _law, _timings
from tests.unit.test_legaltime_remediation import xml_doc

IMPOSSIBLE = "Loven trer i kraft 31. februar 2025."
OWN = date(2023, 6, 16)


@pytest.mark.parametrize(
    "written", [IMPOSSIBLE, "29. februar 2025", "31. april 2024", "0. mai 2024", "32. januar 2024"]
)
def test_an_impossible_date_is_named_but_not_read(written: str) -> None:
    assert text.parse_date(written) is None
    assert text.names_date(written) is True


def test_real_calendar_days_still_parse() -> None:
    assert text.parse_date("Loven trer i kraft 29. februar 2024.") == date(2024, 2, 29)
    assert text.parse_date("Loven trer i kraft 31. desember 2025.") == date(2025, 12, 31)
    assert text.names_date("Loven gjelder fra den tid Kongen bestemmer.") is False


def test_the_issue_sentence_leaves_every_op_unresolved() -> None:
    ops, timings = _timings(_law("lov/2022-06-22-81", "2022-06-22", IMPOSSIBLE))
    assert {timings[op.id].status for op in ops} == {"unresolved"}
    assert {timings[op.id].effective for op in ops} == {None}


def test_straks_beside_an_impossible_date_is_not_the_header_date() -> None:
    clause = "Loven trer i kraft straks og 31. februar 2025."
    ops, timings = _timings(_law("lov/2022-06-22-81", "2022-06-22", clause))
    assert {timings[op.id].status for op in ops} == {"unresolved"}
    assert c._clause_date(xml_doc(""), clause) is None


def test_a_valid_date_still_dates_the_ops() -> None:
    ops, timings = _timings(
        _law("lov/2022-06-22-81", "2022-06-22", "Loven trer i kraft 1. juli 2024.")
    )
    assert {timings[op.id].effective for op in ops} == {date(2024, 7, 1)}


def test_an_impossible_date_without_a_phrase_is_not_informational() -> None:
    assert c._informational("Endringene får virkning 31. februar 2025.") is False
    assert c._informational("Bestemmelsen gjelder fortsatt til 31. februar 2025.") is False
    assert c._states_commencement("Fra samme tidspunkt trer § 2 i kraft 31. februar 2025.") is True


def test_a_decision_body_with_an_impossible_date_is_unreadable() -> None:
    assert (
        c._block_date(xml_doc(""), [IMPOSSIBLE]) == "commencement sentence with an impossible date"
    )
    assert c._block_date(xml_doc(""), ["Loven trer i kraft straks 31. februar 2025."]) == (
        "commencement sentence with an impossible date"
    )
    assert c._block_date(xml_doc(""), ["Loven trer i kraft 29. februar 2024."]) == date(2024, 2, 29)


def test_a_scope_sentence_with_an_impossible_date_is_foreign() -> None:
    assert _when("straks 31. februar 2025", OWN) is None
    assert _when("31. februar 2025", OWN) is None
    assert _when("straks", OWN) == OWN
    assert _scopes_of("Loven trer i kraft 31. februar 2025, med unntak av § 5.", OWN) is None
    assert _scopes_of("Romertall I trer i kraft 31. februar 2025.", OWN) is None
    assert _scopes_of("Paragrafane 1 til 3 gjeld frå 31. februar 2025.", OWN) is None


def test_an_instrument_statement_with_an_impossible_date_has_a_problem() -> None:
    event = _event("replace_ledd", IMPOSSIBLE)
    for sentence in (IMPOSSIBLE, "Loven trer i kraft straks 31. februar 2025."):
        read = _statement(event, sentence)
        assert read is not None and read.when is None
        assert read.problem == "commencement statement without a readable date"
