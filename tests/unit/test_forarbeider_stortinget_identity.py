"""Innst. L identity from data.stortinget.no ids and stated references (#1373)."""

import pytest

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.identity import OfficialReference, citation
from lovspor.forarbeider.stortinget_identity import (
    document_id,
    parse_publication_id,
    parse_reference,
    publication_url,
    require_agreement,
)

INNST_78 = OfficialReference(document_type="innst-l", session="2024-2025", proposition_number=78)


def test_reads_the_id_of_innst_78_l() -> None:
    assert parse_publication_id("inns-202425-078l") == INNST_78


def test_reads_a_four_digit_number() -> None:
    assert parse_publication_id("inns-201617-1004l").proposition_number == 1004


def test_reads_the_first_suffixed_session() -> None:
    assert parse_publication_id("inns-201617-004l").session == "2016-2017"


@pytest.mark.parametrize("publication_id", ["inns-201516-001l", "inns-199899-004l"])
def test_refuses_a_suffixed_id_from_before_2016_17(publication_id: str) -> None:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        parse_publication_id(publication_id)
    assert raised.value.reason is RefusalReason.UNSUPPORTED_DOCUMENT_TYPE


def test_reads_a_session_across_the_century() -> None:
    assert parse_publication_id("inns-209900-001l").session == "2099-2100"


@pytest.mark.parametrize(
    "publication_id",
    [
        "inns-200910-356",  # pre-2016-17: no family suffix, read inside the document
        "Inns-201516-010",  # capitalised legacy id
        "inns-202425-078s",  # Innst. S
        "inno-199899-004",  # Innst. O.
        "inns-202425-078l ",
        "inns-202425-78l",
        "inns-202425-078L",
    ],
)
def test_refuses_anything_but_an_innst_l_id(publication_id: str) -> None:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        parse_publication_id(publication_id)
    assert raised.value.reason is RefusalReason.UNSUPPORTED_DOCUMENT_TYPE


@pytest.mark.parametrize("publication_id", ["inns-202426-078l", "inns-202425-000l"])
def test_refuses_an_impossible_session_or_number(publication_id: str) -> None:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        parse_publication_id(publication_id)
    assert raised.value.reason is RefusalReason.CONFLICTING_IDENTITY


@pytest.mark.parametrize(
    "text",
    ["Innst. 78 L (2024\u20132025)", "Innst. 78\nL (2024\u20132025)", "Innst. 78 L (2024-2025)"],
)
def test_reads_the_stated_reference(text: str) -> None:
    assert parse_reference(text) == INNST_78


@pytest.mark.parametrize(
    "text", ["Innst. 78 S (2024\u20132025)", "Prop. 78 L (2024\u20132025)", "Innst. 78 L"]
)
def test_refuses_a_reference_that_is_not_an_innst_l(text: str) -> None:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        parse_reference(text)
    assert raised.value.reason is RefusalReason.REFERENCE_MISSING


def test_refuses_a_stated_reference_with_an_impossible_session() -> None:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        parse_reference("Innst. 78 L (2024\u20132026)")
    assert raised.value.reason is RefusalReason.CONFLICTING_IDENTITY


def test_agreement_returns_the_shared_reference() -> None:
    assert require_agreement("inns-202425-078l", "Innst. 78 L (2024\u20132025)") == INNST_78


@pytest.mark.parametrize("stated", ["Innst. 79 L (2024\u20132025)", "Innst. 78 L (2023\u20132024)"])
def test_refuses_an_id_and_a_reference_that_name_two_documents(stated: str) -> None:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        require_agreement("inns-202425-078l", stated)
    assert raised.value.reason is RefusalReason.CONFLICTING_IDENTITY


def test_the_corpus_id_and_the_api_url() -> None:
    assert document_id("inns-202425-078l") == "stortinget-inns-202425-078l"
    assert publication_url("inns-202425-078l") == (
        "https://data.stortinget.no/eksport/publikasjon?publikasjonid=inns-202425-078l"
    )


@pytest.mark.parametrize("builder", [document_id, publication_url])
def test_no_corpus_id_or_url_for_an_invalid_id(builder: object) -> None:
    with pytest.raises(ForarbeiderRefusedError):
        builder("inns-200910-356")  # type: ignore[operator]


def test_cites_an_innst_l_as_the_source_writes_it() -> None:
    assert citation("innst-l", "2024-2025", 78) == "Innst. 78 L (2024\u20132025)"


def test_prop_and_otprp_citations_are_unchanged() -> None:
    assert citation("prop-l", "2024-2025", 9) == "Prop. 9 L (2024\u20132025)"
    assert citation("otprp", "2002-2003", 28) == "Ot.prp. nr. 28 (2002-2003)"
