"""Section shapes of real Innst. L read as text, not as gaps (#1390)."""

import hashlib

import pytest
from lxml import etree

from lovspor.forarbeider.chapter_models import normalized
from lovspor.forarbeider.document_models import DocumentExtraction, Gap, GapCode, Span
from lovspor.forarbeider.stortinget_walker import source_text
from lovspor.parsing.xml_normalizer import safe_parser
from tests.unit.test_forarbeider_stortinget_extract import FIXTURES, extract, payload

INNSTILLINGER = sorted(path.stem.removeprefix("doc-") for path in FIXTURES.glob("doc-inns-*l.xml"))
#: Elements still read as gaps on purpose, each with the reason it is not text.
DELIBERATE_GAPS = {
    "Tbl": "a table (the signature table of Signtab): cells, not running text",
    "table": "the CALS table inside a Tbl",
    "Vedlegg": "an attachment, extracted by no Innst. L part",
}


def _all_spans(document: DocumentExtraction) -> list[Span]:
    return [entry for part in document.parts for entry in part.entries if isinstance(entry, Span)]


def _all_gaps(document: DocumentExtraction) -> list[Gap]:
    entries = [entry for part in document.parts for entry in part.entries]
    return [*document.gaps, *(entry for entry in entries if isinstance(entry, Gap))]


def _paragraphs_under(publication_id: str, tag: str) -> list[str]:
    root = etree.fromstring(payload(publication_id), safe_parser(remove_blank_text=False))
    return [normalized(source_text(a)) for holder in root.iter(tag) for a in holder.iter("A")]


def test_every_innstilling_fixture_is_read() -> None:
    assert {"inns-201617-257l", "inns-201920-296l", "inns-202526-037l"} <= set(INNSTILLINGER)


@pytest.mark.parametrize("publication_id", INNSTILLINGER)
def test_only_deliberate_elements_remain_gaps(publication_id: str) -> None:
    document = extract(publication_id)
    for gap in _all_gaps(document):
        assert gap.code is not GapCode.UNSUPPORTED_STRUCTURE, gap.locator
        assert gap.detail in DELIBERATE_GAPS or str(gap.detail).startswith("vedlegg:"), gap
    assert all(part.coverage.exact for part in document.parts)


@pytest.mark.parametrize("publication_id", ["inns-201617-257l", "inns-201920-296l"])
def test_the_decisions_of_a_vedtak_s_are_spans(publication_id: str) -> None:
    decisions = _paragraphs_under(publication_id, "RomertallSeksjon")
    texts = [span.text for span in _all_spans(extract(publication_id))]
    assert decisions
    assert all(decision in texts for decision in decisions)


def test_the_roman_numerals_of_257_l_are_headings() -> None:
    spans = _all_spans(extract("inns-201617-257l"))
    headings = [
        span.text for span in spans if span.kind == "heading" and "Romertall" in span.locator
    ]
    assert headings == ["I", "II", "III"]


def test_the_ulv_decision_is_verbatim() -> None:
    texts = [span.text for span in _all_spans(extract("inns-201617-257l"))]
    assert (
        "Stortinget ber regjeringen foreta en faglig gjennomgang av den norske delbestanden av ulv."
        in texts
    )


def test_a_bokstav_seksjon_heads_its_roman_sections_in_296_l() -> None:
    spans = _all_spans(extract("inns-201920-296l"))
    (letter,) = [span for span in spans if span.text == "B." and span.kind == "heading"]
    first = next(span for span in spans if span.locator.endswith("RomertallSeksjon[1]/Tittel[1]"))
    assert first.text == "I"
    assert first.level == letter.level + 1


def test_the_seksjon3_text_of_37_l_is_spans() -> None:
    paragraphs = _paragraphs_under("inns-202526-037l", "Seksjon3")
    spans = _all_spans(extract("inns-202526-037l"))
    texts = [span.text for span in spans]
    assert sum(map(len, paragraphs)) > 7000
    assert all(paragraph in texts for paragraph in paragraphs)
    assert "Departementets vurdering og forslag" in texts


def test_seksjon4_sits_one_level_below_seksjon3() -> None:
    spans = _all_spans(extract("inns-202526-037l"))
    (outer,) = [s for s in spans if s.text == "Departementets vurdering og forslag"]
    (inner,) = [s for s in spans if s.locator.endswith("Seksjon4[1]/Tittel[1]")]
    assert inner.text == "Lukking av ordningen"
    assert outer.kind == inner.kind == "heading"
    assert inner.level == outer.level + 1


SERVED = {
    "inns-201617-257l": "2e61d34a3529db451e99039df4d237f53decb088b1931853166abbc5317a49eb",
    "inns-201920-296l": "56ddd390778a50fbec195b3018712c969eac3a80add0d88e6250c170a39fc375",
    "inns-202526-037l": "42a7435061274e117215572e77d749dffeaac4028c770ea4ae4e44c432afbbb5",
}


@pytest.mark.parametrize(("publication_id", "digest"), SERVED.items())
def test_fixture_bytes_are_as_served(publication_id: str, digest: str) -> None:
    assert hashlib.sha256(payload(publication_id)).hexdigest() == digest
