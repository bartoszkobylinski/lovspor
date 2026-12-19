"""Innst. L read from the Storting's XML into the FC3 extraction model (#1373)."""

import hashlib
from datetime import UTC, datetime
from pathlib import Path

import pytest
from lxml import etree

from lovspor.forarbeider.document_models import (
    DocumentExtraction,
    Gap,
    GapCode,
    Part,
    Span,
    extraction_text,
    text_digest,
)
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.stortinget_extract import (
    INNST_EXTRACTOR_VERSION,
    PDF_ONLY_DETAIL,
    SOURCE_ONLY_DETAIL,
    extract_innstilling,
)
from lovspor.forarbeider.stortinget_identity import publication_url
from lovspor.parsing.xml_normalizer import safe_parser
from tests.unit.test_forarbeider_document_extract import QUOTED
from tests.unit.test_forarbeider_document_extract import extract as extract_prop

FIXTURES = Path(__file__).parents[1] / "fixtures" / "stortinget"
WHEN = datetime(2026, 12, 18, 12, tzinfo=UTC)
SAMPLES = ("inns-202425-142l", "inns-202425-106l", "inns-201617-004l")
_SILENT = {
    GapCode.BARE_TEXT,
    GapCode.UNSUPPORTED_INLINE,
    GapCode.UNSUPPORTED_STRUCTURE,
    GapCode.COVERAGE_MISMATCH,
}


def payload(publication_id: str) -> bytes:
    return (FIXTURES / f"doc-{publication_id}.xml").read_bytes()


def extract(publication_id: str = "inns-202425-142l") -> DocumentExtraction:
    return extract_innstilling(payload(publication_id), publication_id, WHEN)


def spans(part: Part) -> list[Span]:
    return [entry for entry in part.entries if isinstance(entry, Span)]


def part_titled(extraction: DocumentExtraction, title: str) -> Part:
    (only,) = [part for part in extraction.parts if part.title == title]
    return only


def refusal(body: bytes, publication_id: str = "inns-202425-142l") -> RefusalReason:
    with pytest.raises(ForarbeiderRefusedError) as caught:
        extract_innstilling(body, publication_id, WHEN)
    return caught.value.reason


MINIMAL = (
    '<Innstilling Status="Komplett"><Startseksjon><Navn>Innst. 142\nL</Navn>'
    "<Aar>(2024\u20132025)</Aar><Doktit>Innstilling til Stortinget</Doktit>"
    "<Ingress>Innstilling om noe</Ingress></Startseksjon>"
    '<Hovedseksjon><Kapittel Num="Nei"><Tittel>Sammendrag</Tittel>{body}</Kapittel>'
    "</Hovedseksjon></Innstilling>"
)


def minimal(body: str) -> Part:
    extraction = extract_innstilling(MINIMAL.format(body=body).encode(), "inns-202425-142l", WHEN)
    return part_titled(extraction, "Sammendrag")


# --- identity ------------------------------------------------------------------------


def test_identity_is_the_publication_the_id_and_the_document_both_name() -> None:
    document = extract()
    assert document.document_id == "stortinget-inns-202425-142l"
    assert document.document_type == "innst-l"
    assert (document.session, document.proposition_number) == ("2024-2025", 142)
    assert document.source_url == publication_url("inns-202425-142l")
    assert document.extractor_version == INNST_EXTRACTOR_VERSION == "stortinget-innst/1"
    assert document.source_document_id is None
    assert document.ministry is None


def test_title_is_the_ingress_verbatim_whitespace_collapsed() -> None:
    assert extract().title == (
        "Innstilling fra justiskomiteen om Lov om Statens kommisjon for partnerdrap"
    )


def test_a_mismatched_publication_id_is_refused() -> None:
    assert refusal(payload("inns-202425-142l"), "inns-202425-143l") == (
        RefusalReason.CONFLICTING_IDENTITY
    )


def test_an_old_format_id_is_refused() -> None:
    assert refusal(payload("inns-202425-142l"), "inns-200910-356") == (
        RefusalReason.UNSUPPORTED_DOCUMENT_TYPE
    )


def test_a_status_other_than_komplett_is_refused() -> None:
    body = payload("inns-202425-142l").replace(b'Status="Komplett"', b'Status="Foreloepig"', 1)
    assert refusal(body) == RefusalReason.INCOMPLETE_PAGE


def test_a_missing_status_is_refused() -> None:
    body = payload("inns-202425-142l").replace(b' Status="Komplett"', b"", 1)
    assert refusal(body) == RefusalReason.INCOMPLETE_PAGE


def test_another_root_is_refused() -> None:
    assert refusal(b'<Publikasjon Status="Komplett"/>') == (RefusalReason.UNSUPPORTED_DOCUMENT_TYPE)


def test_a_doctype_is_refused_before_any_entity_is_read() -> None:
    body = b'<!DOCTYPE Innstilling [<!ENTITY x "Innst. 142 L">]>' + payload("inns-202425-142l")
    assert refusal(body) == RefusalReason.INPUT_UNREADABLE


def test_a_lowercase_doctype_is_refused() -> None:
    assert refusal(b"<!doctype Innstilling>" + payload("inns-202425-142l")) == (
        RefusalReason.INPUT_UNREADABLE
    )


def test_a_utf16_doctype_is_refused_even_when_the_byte_scan_cannot_see_it() -> None:
    xml = '<!DOCTYPE Innstilling [<!ENTITY x "text">]>' + MINIMAL.format(body="<A>&x;</A>")
    body = xml.encode("utf-16")
    assert b"<!DOCTYPE" not in body.upper()
    assert refusal(body) == RefusalReason.INPUT_UNREADABLE


def test_malformed_utf8_is_refused() -> None:
    body = MINIMAL.format(body="<A>tekst</A>").encode().replace(b"tekst", b"\xff", 1)
    assert refusal(body) == RefusalReason.INPUT_UNREADABLE


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-be", "utf-16-le"])
def test_encoded_doctype_with_nested_entities_is_refused(encoding: str) -> None:
    document = (
        '<?xml version="1.0" encoding="UTF-16"?>'
        '<!DOCTYPE Innstilling [<!ENTITY a "text"><!ENTITY b "&a;&a;">]>'
        + MINIMAL.format(body="<A>&b;</A>")
    )
    # The BOM selects byte order for UTF-16; explicit byte orders need one too.
    if encoding == "utf-16-be":
        body = b"\xfe\xff" + document.encode(encoding)
    elif encoding == "utf-16-le":
        body = b"\xff\xfe" + document.encode(encoding)
    else:
        body = document.encode(encoding)
    assert refusal(body) == RefusalReason.INPUT_UNREADABLE


def test_malformed_xml_is_refused() -> None:
    assert refusal(b'<Innstilling Status="Komplett">') == RefusalReason.INPUT_UNREADABLE


def test_a_missing_ingress_is_refused() -> None:
    body = payload("inns-202425-142l").replace(b"<Ingress>", b"<Uingress>", 1)
    body = body.replace(b"</Ingress>", b"</Uingress>", 1)
    assert refusal(body) == RefusalReason.TITLE_MISSING


def test_a_missing_reference_is_refused() -> None:
    body = payload("inns-202425-142l").replace(b"<Navn>", b"<Unavn>", 1)
    body = body.replace(b"</Navn>", b"</Unavn>", 1)
    assert refusal(body) == RefusalReason.REFERENCE_MISSING


# --- parts ---------------------------------------------------------------------------


def test_one_part_per_chapter_with_minority_and_tilraading_in_source_order() -> None:
    document = extract()
    assert [(part.chapter_number, part.title) for part in document.parts] == [
        (1, "Innstilling til Stortinget fra justiskomiteen"),
        (2, "Sammendrag"),
        (3, "Komiteens behandling"),
        (4, "Komiteens merknader"),
        (5, "Forslag fra mindretall"),
        (6, "Komiteens tilråding"),
    ]
    assert [(c.chapter_number, c.title) for c in document.chapters_listed] == [
        (part.chapter_number, part.title) for part in document.parts
    ]


def test_every_part_names_the_api_url_and_the_raw_digest() -> None:
    document = extract()
    digest = hashlib.sha256(payload("inns-202425-142l")).hexdigest()
    url = publication_url("inns-202425-142l")
    for part in document.parts:
        assert (part.source_page_url, part.source_sha256) == (url, digest)
        assert part.retrieved_at == WHEN
        assert part.annex is False
    assert {chapter.url for chapter in document.chapters_listed} == {url}


def test_each_chapter_opens_with_its_heading_verbatim() -> None:
    for part in extract().parts[1:]:
        first = spans(part)[0]
        assert (first.kind, first.level, first.text) == ("heading", 1, part.title)


def test_front_matter_keeps_every_element_of_the_cover() -> None:
    cover = extract().parts[0]
    assert [span.text for span in spans(cover)] == [
        "Innst. 142 L",
        "(2024\u20132025)",
        "Innstilling til Stortinget fra justiskomiteen",
        "Prop. 30 L (2024\u20132025)",
        "Innstilling fra justiskomiteen om Lov om Statens kommisjon for partnerdrap",
        "Til Stortinget",
    ]


def test_nested_sections_take_deeper_heading_levels() -> None:
    headings = [
        (span.level, span.text)
        for part in extract("inns-202425-106l").parts
        for span in spans(part)
        if span.kind == "heading"
    ]
    assert headings[:2] == [(1, "Sammendrag"), (2, "Bakgrunn")]


# --- text fidelity -------------------------------------------------------------------


def test_a_committee_remark_keeps_its_speaker_words_in_the_text() -> None:
    remarks = spans(part_titled(extract(), "Komiteens merknader"))
    flertall = [span for span in remarks if span.text.startswith("Flertallet ")]
    assert flertall
    assert all(span.speaker == "Flertallet" for span in flertall)
    disse = [span for span in remarks if span.speaker == "Disse medlemmer"]
    assert disse
    assert all(span.text.startswith("Disse medlemmer ") for span in disse)


def test_the_full_committee_sentence_is_one_verbatim_span() -> None:
    (first,) = [s for s in spans(part_titled(extract(), "Komiteens merknader")) if s.speaker][:1]
    assert first.speaker is not None
    assert first.speaker.startswith("Komiteen, medlemmene fra Arbeiderpartiet, Ragnhild")
    assert first.speaker.endswith("og fra Venstre, Ingvild Wetrhus Thorsvik")
    assert first.text.startswith(first.speaker + ", viser til at regjeringen")


def test_a_paragraph_without_an_opening_sperret_has_no_speaker() -> None:
    part = minimal('<A Type="Innrykk">Tekst med <Uth Type="Sperret">sperret</Uth> inni.</A>')
    (heading, paragraph) = spans(part)
    assert paragraph.text == "Tekst med sperret inni."
    assert paragraph.speaker is None
    assert heading.speaker is None


def test_an_opening_kursiv_is_no_speaker() -> None:
    (_, paragraph) = spans(minimal('<A><Uth Type="Kursiv">Merk</Uth> dette.</A>'))
    assert (paragraph.text, paragraph.speaker) == ("Merk dette.", None)


def test_a_minority_proposal_keeps_its_fraction_verbatim() -> None:
    minority = spans(part_titled(extract(), "Forslag fra mindretall"))
    assert [span.text for span in minority][:3] == [
        "Forslag fra mindretall",
        "Sosialistisk Venstreparti, Venstre",
        "Forslag fra Sosialistisk Venstreparti og Venstre:",
    ]
    assert minority[1].locator.endswith("Fraksjon[1]/@Fra")
    assert minority[-1].text.startswith("Stortinget ber regjeringen utvide mandatet")


def test_a_person_as_proposer_is_kept_as_stated() -> None:
    minority = spans(part_titled(extract("inns-202425-106l"), "Forslag fra mindretall"))
    assert "femte visepresident Ingrid Fiskaa" in [span.text for span in minority]


def test_the_tilraading_holds_the_law_text() -> None:
    texts = [span.text for span in spans(part_titled(extract(), "Komiteens tilråding"))]
    assert "§\u00a01 Lovens formål" in texts
    assert "om Statens kommisjon for partnerdrap" in texts
    assert any(
        text.startswith("Lovens formål er å bidra til økt fenomenkunnskap") for text in texts
    )
    assert "Oslo, i justiskomiteen, den 20.\u00a0februar 2025" in texts


def test_amendment_markup_stays_inline() -> None:
    texts = [span.text for span in spans(part_titled(extract(), "Komiteens tilråding"))]
    assert any(
        "§\u00a0242\u00a0a første ledd. Reglene i §\u00a0242\u00a0a andre og tredje ledd" in t
        for t in texts
    )


def test_a_quotation_is_a_numbered_group() -> None:
    quoted = [s for s in spans(part_titled(extract(), "Komiteens merknader")) if s.quote_group]
    assert [(s.quote_group, s.quote_depth) for s in quoted] == [(1, 1)]
    assert quoted[0].text.startswith("«En full informasjonstilgang")


def test_list_points_are_list_items() -> None:
    items = [
        span
        for part in extract("inns-202425-106l").parts
        for span in spans(part)
        if span.kind == "list_item"
    ]
    assert items[0].text == "a. motvirker at noen får særlige konkurransefordeler"
    assert (items[0].level, items[0].list_group, items[0].list_item) == (1, 1, 1)


def test_the_signature_table_is_a_table_gap_with_its_text() -> None:
    tilraading = part_titled(extract(), "Komiteens tilråding")
    tables = [e for e in tilraading.entries if isinstance(e, Gap) and e.code is GapCode.TABLE]
    assert [gap.text for gap in tables] == ["Helge André Njåstad Ingunn Foss leder ordfører"]


# --- gaps ----------------------------------------------------------------------------


def test_a_pdf_only_vedlegg_is_a_document_gap_with_its_marker() -> None:
    (gap,) = extract().gaps
    assert (gap.code, gap.scope, gap.detail) == (GapCode.ATTACHMENT, "document", PDF_ONLY_DETAIL)
    assert gap.text == "Vedlegg Vedlegg finnes kun i PDF, se merknadsfelt."
    assert gap.locator == "Vedlegg[1]"


def test_a_vedlegg_in_the_source_is_a_gap_and_never_a_part() -> None:
    document = extract("inns-201617-004l")
    assert [(gap.code, gap.detail, gap.locator) for gap in document.gaps] == [
        (GapCode.ATTACHMENT, SOURCE_ONLY_DETAIL, "Vedlegg[1]"),
        (GapCode.ATTACHMENT, SOURCE_ONLY_DETAIL, "Vedlegg[2]"),
    ]
    assert document.gaps[0].text is not None
    assert document.gaps[0].text.startswith("VEDLEGG 1 Brev fra Finansdepartementet")
    written = extraction_text(document.model_copy(update={"gaps": ()}))
    assert "Korrigering av feil/unøyaktigheter" not in written


@pytest.mark.parametrize("publication_id", SAMPLES)
def test_no_text_of_a_sample_is_lost(publication_id: str) -> None:
    document = extract(publication_id)
    for part in document.parts:
        assert part.coverage.exact, part.title
        assert part.coverage.source_characters == (
            part.coverage.span_characters + part.coverage.gap_characters
        )
        codes = {entry.code for entry in part.entries if isinstance(entry, Gap)}
        assert not codes & _SILENT, part.title


@pytest.mark.parametrize("publication_id", SAMPLES)
def test_every_text_character_is_in_a_part_or_a_document_gap(publication_id: str) -> None:
    document = extract(publication_id)
    counted = sum(part.coverage.source_characters for part in document.parts)
    counted += sum(len("".join((gap.text or "").split())) for gap in document.gaps)
    assert counted == _text_characters(payload(publication_id))


def _text_characters(body: bytes) -> int:
    root = etree.fromstring(body, safe_parser(remove_blank_text=False))
    text = "".join(root.itertext()) + "".join(
        element.get("Fra", "") for element in root.iter("Fraksjon")
    )
    return len("".join(text.split()))


def test_an_unknown_block_is_a_gap_with_its_text() -> None:
    part = minimal("<A>Før.</A><Ukjent><A>Inni.</A></Ukjent><A>Etter.</A>")
    gaps = [entry for entry in part.entries if isinstance(entry, Gap)]
    assert [(gap.code, gap.text, gap.detail) for gap in gaps] == [
        (GapCode.UNSUPPORTED_STRUCTURE, "Inni.", "Ukjent")
    ]
    assert [span.text for span in spans(part)] == ["Sammendrag", "Før.", "Etter."]
    assert part.coverage.exact


def test_an_unknown_inline_cuts_the_paragraph_around_a_gap() -> None:
    part = minimal("<A>Første <Fotnote>note</Fotnote> andre.</A>")
    entries = part.entries[1:]
    assert [(type(e).__name__, e.text) for e in entries] == [
        ("Span", "Første"),
        ("Gap", "note"),
        ("Span", "andre."),
    ]
    assert [e.segment for e in entries if isinstance(e, Span)] == [1, 2]
    assert part.coverage.exact


def test_loose_text_in_a_section_is_a_gap() -> None:
    part = minimal("løs tekst<A>Avsnitt.</A>")
    gaps = [entry for entry in part.entries if isinstance(entry, Gap)]
    assert [(gap.code, gap.text) for gap in gaps] == [(GapCode.BARE_TEXT, "løs tekst")]


def test_a_chapter_without_a_title_is_a_document_gap() -> None:
    body = MINIMAL.format(body="").replace("<Tittel>Sammendrag</Tittel>", "<A>Uten tittel.</A>")
    document = extract_innstilling(body.encode(), "inns-202425-142l", WHEN)
    assert [part.title for part in document.parts] == ["Innstilling til Stortinget"]
    assert [(gap.code, gap.text, gap.locator) for gap in document.gaps] == [
        (GapCode.BOUNDARY_UNCONFIRMED, "Uten tittel.", "Hovedseksjon[1]/Kapittel[1]")
    ]


def test_an_unknown_top_level_element_is_a_document_gap() -> None:
    body = MINIMAL.format(body="").replace(
        "</Innstilling>", "<Etterord>Slutt.</Etterord></Innstilling>"
    )
    document = extract_innstilling(body.encode(), "inns-202425-142l", WHEN)
    assert [(gap.code, gap.text, gap.detail) for gap in document.gaps] == [
        (GapCode.UNSUPPORTED_STRUCTURE, "Slutt.", "Etterord")
    ]


# --- determinism and the shared model -------------------------------------------------


@pytest.mark.parametrize("publication_id", SAMPLES)
def test_same_bytes_give_the_same_extraction(publication_id: str) -> None:
    first, second = extract(publication_id), extract(publication_id)
    assert first == second
    assert extraction_text(first) == extraction_text(second)
    assert DocumentExtraction.model_validate_json(extraction_text(first)) == first


def test_entry_ids_are_unique_and_scoped_to_their_part() -> None:
    document = extract("inns-201617-004l")
    for part in document.parts:
        assert all(entry.id.startswith(f"{part.id}/") for entry in part.entries)


def test_a_speaker_must_open_the_span_text() -> None:
    with pytest.raises(ValueError, match="speaker"):
        Span(
            id="x/region/1",
            kind="paragraph",
            level=0,
            text="Komiteen viser til",
            text_sha256=text_digest("Komiteen viser til"),
            section_id="region",
            locator="A[1]",
            source_line=1,
            speaker="Flertallet",
        )


def test_the_storting_extractor_is_only_for_innst_l_without_a_numeric_id() -> None:
    document = extract()
    with pytest.raises(ValueError, match="extractor"):
        DocumentExtraction.model_validate({**document.model_dump(), "document_type": "prop-l"})
    with pytest.raises(ValueError, match="extractor"):
        DocumentExtraction.model_validate({**document.model_dump(), "source_document_id": 7})


def test_a_prop_extraction_is_byte_identical_to_before_the_speaker_field() -> None:
    """Digests taken on the parent commit (5deccf3c), before ``speaker`` existed."""
    pinned = {
        None: "907e069ce2e89914ddb498cda04ecb147fea11fb3939cdf9199b0bda484c6952",
        QUOTED: "40e71141cef16f2f188378203a495b5e538d3722a6b9cda1750d4d4d5663ce44",
    }
    for body, digest in pinned.items():
        written = extraction_text(extract_prop(body))
        assert '"speaker"' not in written
        assert hashlib.sha256(written.encode()).hexdigest() == digest


def test_a_speaker_named_in_plain_text_is_never_inferred() -> None:
    (_, paragraph) = spans(minimal("<A>Videre viser flertallet til forslaget.</A>"))
    assert (paragraph.text, paragraph.speaker) == ("Videre viser flertallet til forslaget.", None)
