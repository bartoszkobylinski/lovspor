"""#1402 (ADR-0031 C0, owner OD-4 2026-12-21): a decision's footnotes and its "Rettelser"
section are never commencement sentences of the decision.

``lti/2016/sf-20161209-1460.xml`` prints its editorial footnote "Loven trer i kraft 1. januar
2017 (Lovtidend-redaksjonens anm.)." inside ``<footer class="footnotes">``; it was the only
sentence read for the decision's block, so an editorial note dated the law.
``lti/2020/sf-20201120-2420.xml`` prints a correction note under ``<h2>Rettelser</h2>``
(``article.gazettenote``) that restates the decision's second sentence; it was read as a second
commencement sentence. Corrections are not read at all until ADR-0031 is accepted. The law's
own parsing (``document.py``) is untouched: only the decision reader leaves these out.
The markup is synthetic; the shapes are the archive's.
"""

from lovspor.legaltime import commencement
from lovspor.legaltime.decision_text import decision_nodes
from lovspor.legaltime.document import Document, parse_document

TITLE = "Ikraftsetting av lov 13. juni 2016 nr. 49 om endringer i helse- og omsorgstjenesteloven"
LAW = "lov/2016-06-13-49"
FOOTNOTE = (
    '<footer class="footnotes"><article class="footnote" data-name="1">'
    '<span class="footnoteLabel">1</span> Loven trer i kraft 1. januar 2017 '
    "(Lovtidend-redaksjonens anm.).</article></footer>"
)
RETTELSER = (
    '<section class="section"><h2>Rettelser</h2>'
    '<article class="defaultP">Det som er rettet er satt i kursiv.</article>'
    '<article class="gazettenote" data-gazette-note-date="2021-03-08" '
    'data-gazette-note-type="rettelse"><article class="defaultP">Etter protokolltilførsel '
    '25. januar 2021 skal vedtaket annet punktum lyde:</article><article class="defaultP">'
    "Loven trer i kraft 1. januar 2021.</article></article></section>"
)


def _decision(body: str) -> Document:
    header = (
        '<header><dl><dd class="refid">forskrift/2016-12-09-1460</dd>'
        '<dd class="dateInForce">2017-01-01</dd>'
        '<dd class="dateOfPublication">2016-12-09 12:00</dd>'
        f'<dd class="title">{TITLE}</dd><dd class="changesToDocuments"><ul>'
        f"<li>{LAW}</li></ul></dd></dl></header>"
    )
    xml = f"<html><body>{header}<main><h1>{TITLE}</h1>{body}</main></body></html>"
    return parse_document(xml.encode(), "lti/2016/sf-20161209-1460.xml")


def _sentences(document: Document) -> list[str]:
    return [s for _, sentences in commencement._blocks(document) for s in sentences]


def test_an_editorial_footnote_is_never_a_commencement_sentence() -> None:
    """RED on main: the footnote was the decision's only sentence."""
    decision = _decision(f'<article class="legalP">{TITLE}.</article>{FOOTNOTE}')
    assert not any("1. januar 2017" in s for s in _sentences(decision))


def test_a_rettelser_note_is_never_a_second_commencement_sentence() -> None:
    own = "Loven trer i kraft 1. januar 2021, med unntak av § 16-3 nr. 10."
    decision = _decision(f'<article class="legalP">{own}</article>{RETTELSER}')
    assert _sentences(decision) == [own]


def test_the_decisions_own_text_is_read_as_before() -> None:
    own = "Loven trer i kraft 1. januar 2017."
    assert _sentences(_decision(f'<article class="legalP">{own}</article>')) == [own]


def test_only_decision_reading_changes_the_document_keeps_every_node() -> None:
    """Law and decision parsing are untouched: the notes are still in the parsed document."""
    decision = _decision(f'<article class="legalP">{TITLE}.</article>{FOOTNOTE}{RETTELSER}')
    every = [n for part in decision.parts for n in part.nodes]
    read = list(decision_nodes(decision))
    left_out = [n.css_class for n in every if n not in read]
    assert left_out == ["footnotes", "defaultP", "gazettenote"]  # the note, the preamble, the fix
    assert any(part.label == "Rettelser" for part in decision.parts)
    assert not any(n.text == "Det som er rettet er satt i kursiv." for n in read)


def test_a_part_merely_titled_like_a_correction_elsewhere_in_the_label_is_read() -> None:
    """Only a part whose heading is the Rettelser heading is left out."""
    body = (
        '<section class="section"><h2>Om rettelser i registeret</h2>'
        '<article class="legalP">Loven trer i kraft 1. januar 2017.</article></section>'
    )
    assert _sentences(_decision(body)) == ["Loven trer i kraft 1. januar 2017."]


UTGATT = (
    '<article class="gazettenote" data-gazette-note-type="utgått">'
    '<article class="defaultP">Loven trer i kraft 1. juli 2016.</article></article>'
)


def test_a_gazette_note_outside_rettelser_is_read_as_before() -> None:
    """An utgått notice is not C0's: dropping it dated operations from a withdrawn decision."""
    decision = _decision(UTGATT)
    assert _sentences(decision) == ["Loven trer i kraft 1. juli 2016."]


STRAY = (
    '<article class="gazettenote" data-gazette-note-date="2020-07-01" '
    'data-gazette-note-type="rettelse"><article class="defaultP">Loven trer i kraft '
    "1. juli 2020.</article></article>"
)


def test_a_correction_note_outside_a_rettelser_section_is_left_out_too() -> None:
    """Seven pinned members print a typed correction note outside any Rettelser section."""
    own = "Loven trer i kraft 1. januar 2017."
    decision = _decision(f'<article class="legalP">{own}</article>{STRAY}')
    assert _sentences(decision) == [own]


def test_the_rettelser_heading_with_a_colon_is_a_rettelser_section() -> None:
    own = "Loven trer i kraft 1. januar 2017."
    colon = RETTELSER.replace("<h2>Rettelser</h2>", "<h2>Rettelser:</h2>")
    assert _sentences(_decision(f'<article class="legalP">{own}</article>{colon}')) == [own]


def test_a_note_keeps_its_printed_type_on_the_parsed_node() -> None:
    decision = _decision(f"{STRAY}{UTGATT}")
    types = [n.note_type for part in decision.parts for n in part.nodes if n.note_type]
    assert types == ["rettelse", "utgått"]


def test_text_after_a_rettelser_section_is_still_read() -> None:
    before = "Loven trer i kraft 1. januar 2017."
    after = "Endringene trer i kraft 1. juli 2017."
    body = (
        f'<article class="legalP">{before}</article>{RETTELSER}'
        '<section class="section"><h2>Ikraftsetting</h2>'
        f'<article class="legalP">{after}</article></section>'
    )
    assert _sentences(_decision(body)) == [before, after]


def test_a_correction_note_cannot_create_a_law_block() -> None:
    other_title = "Ikraftsetting av lov 17. juni 2016 nr. 50 om endringer i arbeidsmiljøloven"
    own = "Loven trer i kraft 1. januar 2017."
    body = (
        f'<article class="legalP">{TITLE}.</article>'
        '<article class="gazettenote" data-gazette-note-type="rettelse">'
        f'<article class="defaultP">{other_title}.</article></article>'
        f'<article class="legalP">{own}</article>'
    )
    assert commencement._blocks(_decision(body)) == [(None, []), (f"{TITLE}.", [own])]
