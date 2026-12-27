"""#1120: an impossible calendar date is an unreadable sentence, never a crash or no date.

``31. februar 2025`` is written like a date, so a sentence that carries it states a
date the grammar cannot read. Every reader that crashed on it before refuses it (the op
stays unresolved); none reads it as a sentence without a date, which would let ``straks``
or the header date it, or let the sentence pass as informational prose.

Out of scope, and unchanged here: a decision sentence whose phrase is dated by ``straks``
or by nothing while a date stands before the phrase never crashed, and is dated as its
valid-date twin is (#1125). Only the first ``D. måned YYYY`` is read, so an impossible
second date is no more read than a valid one.
"""

from datetime import date

import pytest

from lovspor.legaltime import commencement as c
from lovspor.legaltime import text
from lovspor.legaltime.baseline import _statement
from lovspor.legaltime.document import Document, parse_document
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


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("31. februar 2025 og 1. mars 2025", None),
        ("1. mars 2025 og 31. februar 2025", date(2025, 3, 1)),
        ("29. februar 2000", date(2000, 2, 29)),
        ("29. februar 1900", None),
        ("1. januar 0000", None),
    ],
)
def test_only_the_first_written_date_is_read(written: str, expected: date | None) -> None:
    assert text.names_date(written) is True
    assert text.parse_date(written) == expected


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
    assert c._informational("Loven gjelder også 31. februar 2025.") is False  # _TRANSITIONAL
    assert (
        c._informational("Dersom vilkårene er oppfylt, trer endringene i kraft 31. februar 2025.")
        is False
    )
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


def test_instrument_ignores_cited_act_date_when_reading_straks() -> None:
    sentence = "Loven trer i kraft straks etter lov 22. mai 1902 nr. 10."
    event = _event("replace_ledd", sentence)
    read = _statement(event, sentence)
    assert read is not None
    assert read.when == event.timing.effective
    assert read.when is not None
    assert read.problem is None


def _decision(body: str) -> Document:
    header = (
        '<header><dl><dd class="refid">forskrift/2024-12-01-5</dd>'
        '<dd class="dateInForce">2025-03-01</dd><dd class="dateOfPublication">2024-12-02 16:10</dd>'
        '<dd class="title">Ikraftsetting av lov 18. desember 2020 nr. 999 om endringer</dd>'
        "</dl></header>"
    )
    page = (
        f'<html><body>{header}<main><article class="legalP">{body}</article></main></body></html>'
    )
    return parse_document(page.encode(), "lti/2024/sf-x.xml")


@pytest.mark.parametrize(
    "body",
    [
        "Endringene får virkning 31. februar 2025.",  # no commencement phrase
        "Fra 31. februar 2025 gjelder loven.",  # the date before any phrase
        "Loven gjelder også fra 31. februar 2025 og trer i kraft straks.",  # _TRANSITIONAL
        "Dersom 31. februar 2025 er passert, trer loven i kraft.",  # _INFORMATIONAL opening
        # a valid first date must not hide an impossible one after the phrase
        "Loven gjelder også fra 1. mars 2025 og trer i kraft 31. februar 2025.",
        "Loven fortsetter å gjelde til 1. mars 2025 og trer i kraft 31. februar 2025.",
        "Dersom søknaden er levert 1. januar 2025, trer loven i kraft 31. februar 2025.",
        "Loven gjelder for saker innkomne etter 1. januar 2025 og trer i kraft 31. februar 2025.",
    ],
)
def test_a_decision_sentence_dated_only_by_an_impossible_date_is_refused(body: str) -> None:
    law = _law(
        "lov/2020-12-18-999", "Kongen bestemmer", "Loven gjelder fra den tid Kongen bestemmer."
    )
    ops, timings = _timings(law, (_decision(body),))
    read = {(timings[op.id].status, timings[op.id].effective, timings[op.id].reason) for op in ops}
    assert read == {("unresolved", None, "commencement sentence with an impossible date")}


def test_a_valid_date_is_never_impossible() -> None:
    assert c._impossible_date("Endringene får virkning 1. april 2025.") is False
    assert c._impossible_date("Fra 1. april 2025 gjelder loven.") is False
