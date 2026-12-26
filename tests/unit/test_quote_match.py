"""What ``verify_quote`` confirms: the words a reader sees, and only whole ones.

The corpus is Markdown. A quotation was compared with the Markdown itself, so almost one true
sentence in five was refused, for a link or an escape in the middle of it, while ``skyldig``
was confirmed where the constitution says ``uskyldig``.
"""

import gc
import re
import time
import tracemalloc
from pathlib import Path
from typing import Any

import pytest

from lovspor.mcp import CorpusReader, _normalize_for_quote_match
from lovspor.quote_match import quote_refusal
from tests.unit.test_mcp import _record, _seed_corpus
from tests.unit.test_mcp_recorded_at import _commit_all, _doc, _manifest, _run_git
from tests.unit.test_mcp_recorded_at import _record as _dated_record

SLUG = "testloven"
LINK = "[skatteloven § 5-12](lov/1999-03-26-14/§5-12)"
TABLE = (
    "| *Type* | Gebyr |\n| --- | --- |\n| Klasse 5 | 100 kroner |\n"
    "| Fører<br>eller eier | 1 000 kroner |"
)
SPANS = (
    "| Vare | Kvote | Avgift |\n| --- | --- | --- |\n"
    "| Tobakk | Til sammen 500 gram | 217 kroner |\n"
    "| Snus | 〃 Til sammen 500 gram | 124 kroner |\n"
    "| Sigarer | 〃 5 \\| 6 | 〃 217 kroner |"
)
"""Cells that span rows: from the second row on a cell stands behind a ditto mark."""
LIST = "Dette avgjøres av\n\n1. Kongen\n2. departementet, inntil 5\n3. 100 kommuner."
RATES = (
    "Satsene er\n\n| Tap av evne | Stønad |\n| --- | --- |\n| 30-34 % | 70 % av full stønad |\n"
    "| 25-29 % | 60 % av full stønad |\n| 20-24 % | 50 % av full stønad |\n\nStønaden gis i ett år."
)
MANY = ", ".join(str(number) for number in range(10, 122))
"""A list of sections as long as the longest of the corpus."""
PARAGRAPHS = (
    "§ 5 første, annet, andre, tredje, fjerde, femte, sjette, sjuende, syvende, åttende, niende, "
    "tiende og siste ledd."
)
CITED = "Unntak etter [§ 17](lov/1981-05-22-25/§17) d første ledd."

MARKS = (
    "Det skal legges vekt på\n\n- a. forhold som er kjent,\n- b. arbeidsmengde og tidspress:\n"
    "  - i. om dagen,\n  - ii. nr. 5 om natten,\n  - iii. ellers,\n- ba. annet.\n- (3) Til slutt."
)
"""Items with the marks the law gives them."""

CUT = (
    "the quote stands in § 1 of 'testloven' only with a word or number cut short at its "
    "start or end, and a piece can say something else ('skyldig' for 'uskyldig', 'og' for "
    "'og/eller', '500' for '1 500'). Quote whole words and numbers. "
    "Call get_section('testloven', '1') to read the actual text."
)
NOT_FOUND = (
    "quote not found in § 1 of 'testloven' after case, "
    "whitespace and typographic-punctuation normalization. The quote "
    "may be from a different section, paraphrased rather than "
    "verbatim, or hallucinated. "
    "Call get_section('testloven', '1') to read the actual text."
)
TWO_ROWS = (
    "the quote begins inside one table row of § 1 of 'testloven' and goes on into another, "
    "so it can join cells that do not belong together. Quote whole rows, or cells of one row. "
    "Call get_section('testloven', '1') to read the actual text."
)
ONE_LINE = (
    "the quote writes two lines or cells of § 1 of 'testloven' as one, and that can "
    "change a number ('5' and '100 kroner' become '5 100 kroner') or a reference ('§ 20' and "
    "the item 'a.' become '§ 20 a', 'jf. § 20.' and 'Styret avgjør' become '§ 20. Styret "
    "avgjør'). Keep the line break or the border, or quote them one at a time. "
    "Call get_section('testloven', '1') to read the actual text."
)
ONLY_A_MARK = (
    "the quote is a number or a letter alone, and that can be the number of a section or of "
    "an item. Quote the words that go with it. "
    "Call get_section('testloven', '1') to read the actual text."
)
NO_WORDS = "quote has no word or number to compare"


def _answer(root: Path, body: str, quote: str, heading: str = "§ 1. Formål") -> dict[str, Any]:
    """The whole answer for a quotation of § 1 with this body."""
    text = f"### {heading}\n\n{body}\n\n### § 2. Annet\n\nNeste paragraf.\n"
    record = _record(slug=SLUG, title="Testloven")
    _seed_corpus(root, {"nl-1": record}, body_for={SLUG: text})
    return CorpusReader(root).verify_quote(SLUG, "1", quote)


def _said(reason: str | None) -> dict[str, Any]:
    return {"verified": reason is None, "slug": SLUG, "section_id": "1", "reason": reason}


# --- the text a reader sees ---


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        (f"Fradrag gis etter {LINK} første ledd.", "etter skatteloven § 5-12 første ledd"),
        ("Se [[Kapittel 5](lov/2002-06-21-34/kap5)](lov/2002-06-21-34/kap5).", "Se Kapittel 5."),
        ("[lova[^12a] §§ 5-2](lov/1969-06-13-26/§5-2) gjelder", "lova §§ 5-2 gjelder"),
        ("Fastsatt av Kongen[^fotnote-12] i statsråd", "Fastsatt av Kongen i statsråd"),
        ("Etter forordningen[^1](EU) skal ståltau[^\\*\\*]", "forordningen(EU) skal ståltau"),
        ("*Myndighet:* Fylket i **første** instans", "Myndighet: Fylket i første instans"),
        ("*Klasse 5* gjelder *5* år", "Klasse 5 gjelder 5 år"),
        # A line, a bracket and a sign that Markdown would read as its own.
        ("2\\) Nemnda. 5 \\* 3 er 15.", "2) Nemnda. 5 * 3 er 15."),
        ("1\\. januar 2020 trer loven i kraft", "1. januar 2020 trer loven i kraft"),
        ("\\> 5 år", "> 5 år"),
        ("[1-(5-fluor)-indol]\\(2,2-tetra)metanon", "[1-(5-fluor)-indol](2,2-tetra)metanon"),
        (
            "Tekst.\n\n> Endret ved [lov nr. 40](lov/2017-06-09-40).",
            "Tekst. Endret ved lov nr. 40.",
        ),
        ("> 1. Kongen\n> 2. departementet", "1. Kongen 2. departementet"),
        (TABLE, "Fører eller eier | 1 000 kroner"),
    ],
)
def test_a_quotation_is_compared_with_the_text_a_reader_sees(
    tmp_path: Path, body: str, quote: str
) -> None:
    assert _answer(tmp_path, body, quote) == _said(None)


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        (TABLE, "Type Gebyr Klasse 5"),
        (TABLE, "Klasse 5\t100 kroner"),
        (TABLE, "Fører eller eier 1 000 kroner"),
        ("Satser:\n\n   | Vekt | Avgift |\n   | --- | --- |\n   | 5 \\| 6 | 7 |", "Avgift 5 | 6 7"),
        (LIST, "Dette avgjøres av Kongen departementet, inntil 5"),
        ("1. Kongen\n2. 1. nemnda\n   2. rådet", "Kongen nemnda rådet"),
        ("- Kongen\n- departementet", "Kongen departementet"),
        ("> 1. Kongen\n> 2. departementet", "Kongen departementet"),
        # What a browser copies: the numbers are there and the borders are not.
        ("1. Utslipp\n\n   | g/km | kr |\n   | --- | --- |\n   | 5 | 7 |", "1. Utslipp\ng/km\tkr"),
        ("- Kongen\n- 1. nemnda\n  2. rådet", "Kongen 1. nemnda 2. rådet"),
    ],
)
def test_the_borders_of_cells_and_the_numbers_of_a_list_may_be_left_out(
    tmp_path: Path, body: str, quote: str
) -> None:
    assert _answer(tmp_path, body, quote) == _said(None)


@pytest.mark.parametrize(
    "quote",
    [
        "b. arbeidsmengde og tidspress",
        "- b. arbeidsmengde og tidspress",
        "b) arbeidsmengde og tidspress",
        "vekt på a. forhold som er kjent, b. arbeidsmengde og tidspress: i. om dagen, ii. nr. 5",
        "vekt på a) forhold som er kjent, b) arbeidsmengde",
        "iii) ellers, ba) annet.",
        "forhold som er kjent, b)",
        "er kjent, arbeidsmengde og tidspress: om dagen, nr. 5 om natten, ellers, annet",
        "annet. (3) Til slutt.",
        "annet. Til slutt.",
        "arbeidsmengde og tidspress",
    ],
)
def test_an_item_may_be_quoted_with_the_mark_of_the_law_or_without_it(
    tmp_path: Path, quote: str
) -> None:
    assert _answer(tmp_path, MARKS, quote) == _said(None)


@pytest.mark.parametrize(
    "quote",
    [
        "c. arbeidsmengde og tidspress",
        "2. arbeidsmengde og tidspress",
        "a) arbeidsmengde og tidspress",
        "kjent, c. arbeidsmengde",
        "iv) ellers",
        "om dagen, 5 om natten",
    ],
)
def test_an_item_is_not_quoted_with_another_mark(tmp_path: Path, quote: str) -> None:
    assert _answer(tmp_path, MARKS, quote) == _said(NOT_FOUND)


@pytest.mark.parametrize(
    "mark",
    [
        *("a.", "A.", "ba.", "bb.", "aa.", "ab.", "iv.", "IV.", "ii)", "(2)", "(a)", "a))", "«a)"),
        *("4\\.", "12.", "1.1.", "2.10.3.", "3a.", "(4b)", ".1", ".1.2", ".1a"),
    ],
)
def test_the_marks_of_neighbouring_items_may_be_left_out(tmp_path: Path, mark: str) -> None:
    body = f"Som annet regnes\n\n- {mark} fisk og\n- {mark} kjøtt."

    assert _answer(tmp_path, body, "regnes fisk og kjøtt.") == _said(None)
    shown = mark.replace("\\", "")
    assert _answer(tmp_path, body, f"regnes {shown} fisk og {shown} kjøtt.") == _said(None)


@pytest.mark.parametrize(
    ("item", "quote"),
    [
        ("nr. 5 om natten", "regnes 5 om natten"),
        ("nr. 5 om natten", "regnes om natten"),
        ("ca. 5 kg fisk", "regnes 5 kg fisk"),
        ("Ca. 5 kg fisk", "regnes 5 kg fisk"),
        ("5 kg fisk", "regnes kg fisk"),
        ("250.000 kroner", "regnes kroner"),
        ("2,5 prosent", "regnes prosent"),
        ("1\\. januar 2020", "regnes januar 2020"),
        ("31\\. desember", "regnes desember"),
        ("1\\. mars", "regnes mars"),
        ("kl. 15 om dagen", "regnes 15 om dagen"),
        ("1.1 Fisk", "regnes Fisk"),
    ],
)
def test_the_first_word_of_an_item_is_not_its_mark(tmp_path: Path, item: str, quote: str) -> None:
    body = f"Som annet regnes\n\n- {item}\n- resten"

    assert _answer(tmp_path, body, quote) == _said(NOT_FOUND)


@pytest.mark.parametrize(("quote", "reason"), [("c) {}", None), ("b) {}", NOT_FOUND)])
def test_other_brackets_in_an_item_are_no_marks(
    tmp_path: Path, quote: str, reason: str | None
) -> None:
    text = "Flyging skal følge reglene (BSL F 1-1) i sone N) så langt de passer (kolonne 7)."

    assert _answer(tmp_path, f"- c. {text}", quote.format(text)) == _said(reason)


@pytest.mark.parametrize(
    ("body", "quote", "reason"),
    [
        ("- a. Baccalaureate (IB)\n- b. Oppnådd sertifikat", "b) Oppnådd sertifikat", None),
        ("- a. Unntak, jf. bokstav b)\n- b. Gevinsten føres", "b) Gevinsten føres", None),
        ("- 11\\. Fisk\n- 13\\. Kjøtt", "13) Kjøtt", None),
        # Only as a mark: "(2)" is not "2.", nor "b)," in the text "b.,".
        ("- (2) Fisk\n- a. Kjøtt", "2. Fisk a) Kjøtt", NOT_FOUND),
        ("- a. Etter b., c. og d.", "a) Etter b), c) og d.", NOT_FOUND),
        ("- a. Unntak står i bokstav c.\n- b. Gevinsten føres", "c) Gevinsten føres", NOT_FOUND),
        ("- 1\\. januar 2020 gjelder satsen", "1) januar 2020 gjelder", NOT_FOUND),
        ("- 1\\. des. 2020 gjelder satsen", "1) des. 2020 gjelder", NOT_FOUND),
        ("- 5\\. Dessuten gjelder satsen", "5) Dessuten gjelder", None),
        ("- 2.1. Gevinsten føres", "2.1) Gevinsten føres", None),
        ("- 5.2 Krav til fisk", "5)2 Krav til fisk", NOT_FOUND),
        ("- a. Fisk\n- b. Kjøtt", "- b) Kjøtt", None),
        ("- a. Fisk\n- b.\n\n  Gevinsten føres", "b)\nGevinsten føres", None),
        ("- «6. Alle henvisninger»", "«6) Alle henvisninger»", None),
        ("- 1. Fisk\n- 2. [Slettet.]", "2) [Slettet.]", None),
        ("- 1. Fisk\n- 2. [Slettet.]", "1) [Slettet.]", NOT_FOUND),
        # With no such item, the first reason stays.
        ("- a. Baccalaureate (IB)\n- c. Oppnådd sertifikat", "b) Oppnådd sertifikat", CUT),
        ("- a. Unntak, jf. bokstav b)\n- c. Gevinsten føres", "b) Gevinsten føres", ONE_LINE),
    ],
)
def test_a_bracket_is_read_as_a_dot_whatever_ends_the_line_above(
    tmp_path: Path, body: str, quote: str, reason: str | None
) -> None:
    assert _answer(tmp_path, body, quote) == _said(reason)


PARAGRAPHS_WITH_LETTERS = (
    "1. Unntatt er:\n\n   - a. fisk (jf. nr. 2)\n   - b. kjøtt:\n     - i. rått\n     - ii. kokt\n"
    "2. Resten."
)


@pytest.mark.parametrize(
    ("quote", "reason"),
    [
        # As the acts of the EU are printed: the number with a dot, the letter with a bracket.
        ("1. Unntatt er: a) fisk", None),
        ("1. Unntatt er:\na) fisk (jf. nr. 2)\nb) kjøtt: i. rått ii. kokt\n2. Resten.", None),
        ("a) fisk (jf. nr. 2) b) kjøtt: i) rått ii) kokt 2. Resten.", None),
        ("1) Unntatt er: a. fisk", None),
        ("a) fisk (jf. nr. 2) b. kjøtt", None),
        ("1. Unntatt er: b) fisk", NOT_FOUND),
        ("2. Unntatt er: a) fisk", NOT_FOUND),
        ("1) Unntatt er: 1) fisk", NOT_FOUND),
        ("1. Unntatt er: a) fisk (jf. nr. 2) kjøtt", NOT_FOUND),
        ("1. Unntatt er: a) fisk (jf. nr. 2.", NOT_FOUND),
    ],
)
def test_each_mark_may_be_written_with_a_dot_or_with_a_bracket(
    tmp_path: Path, quote: str, reason: str | None
) -> None:
    assert _answer(tmp_path, PARAGRAPHS_WITH_LETTERS, quote) == _said(reason)


@pytest.mark.parametrize(
    ("body", "quote", "reason"),
    [
        ("- 4a. Fisk\n- 4b. Kjøtt", "4a) Fisk", None),
        ("- 4a. Fisk\n- 4b. Kjøtt", "4b) Fisk", NOT_FOUND),
        ("- a. lam\n- b. svin\n\nNr. 2 gjelder ikke rein.", "b) svin\n\nNr. 2 gjelder", None),
        ("1. - a. fisk\n   - b. kjøtt", "1. a. fisk", None),
        # An item that begins with a list of its own has two marks on one line.
        ("1. - a. fisk\n   - b. kjøtt", "1. a) fisk b) kjøtt", None),
        ("1. - a. fisk\n   - b. kjøtt", "1) a) fisk", None),
        ("1. - a. fisk\n   - b. kjøtt", "1) a. fisk", None),
        ("1. - a. fisk\n   - b. kjøtt", "a) fisk", None),
        ("1. - a. fisk\n   - b. kjøtt", "1. - a) fisk", None),
        ("10. - a. fisk\n    - b. kjøtt", "10. a) fisk", None),
        ("1. - a. fisk\n   - b. kjøtt", "1. b) fisk", NOT_FOUND),
        ("1. Etter a. fisk\n2. kjøtt", "1. Etter a) fisk", NOT_FOUND),
        # The same number begins both lines, and each keeps its own sign.
        ("1. Unntatt er:\n\n   - 1\\. fisk\n   - 2\\. kjøtt", "1. Unntatt er: 1) fisk", None),
        # The words stand twice, and only the second time behind the mark.
        ("Etter bokstav a. fisk.\n\n- a. fisk og kjøtt", "a) fisk", None),
        ("Etter bokstav a. fisk.\n\n- b. fisk og kjøtt", "a) fisk", NOT_FOUND),
    ],
)
def test_a_bracket_counts_for_the_dot_of_a_mark_only(
    tmp_path: Path, body: str, quote: str, reason: str | None
) -> None:
    assert _answer(tmp_path, body, quote) == _said(reason)


@pytest.mark.parametrize(
    ("heading", "body", "quote"),
    [(") fisk", "og kjøtt a", "a) fisk"), ("§ 1. Unntak", "- a. fisk b", "a) fisk b) kjøtt")],
    ids=["begins in front of it", "ends behind it"],
)
def test_a_quotation_stands_within_the_text(heading: str, body: str, quote: str) -> None:
    section = {"heading": heading, "body": body, "slug": SLUG, "section_id": "1"}

    assert quote_refusal(quote, section, _normalize_for_quote_match) == NOT_FOUND


def test_a_counted_list_with_lettered_items_is_quoted_with_both(tmp_path: Path) -> None:
    body = "1. Unntatt er:\n\n   - a. fisk\n   - b. kjøtt\n2. Resten."

    assert _answer(tmp_path, body, "1. Unntatt er: a. fisk b. kjøtt 2. Resten.") == _said(None)
    assert _answer(tmp_path, body, "Unntatt er: fisk kjøtt Resten.") == _said(None)
    # A browser copies the letters, which are text, and not the numbers it counts itself.
    assert _answer(tmp_path, body, "Unntatt er:\na. fisk\nb. kjøtt\nResten.") == _said(None)


@pytest.mark.parametrize(
    "quote",
    [
        # Row by row as the source has it: the shared cell stands in the row it begins in.
        "Tobakk Til sammen 500 gram 217 kroner Snus 124 kroner Sigarer",
        "Snus 124 kroner",
        "Snus | 124 kroner",
        "Sigarer",
        # As it is served, with the mark.
        "Snus | 〃 Til sammen 500 gram | 124 kroner",
        "Snus 〃 Til sammen 500 gram 124 kroner",
        "| Snus | 〃 Til sammen 500 gram | 124 kroner |",
        "〃 Til sammen 500 gram",
        "Til sammen 500 gram",
    ],
)
def test_a_row_may_be_quoted_with_or_without_the_cell_it_shares(tmp_path: Path, quote: str) -> None:
    assert _answer(tmp_path, SPANS, quote) == _said(None)


@pytest.mark.parametrize(
    "quote",
    [
        "Snus Til sammen 500 gram",
        "Snus | Til sammen 500 gram",
        "| Snus | Til sammen 500 gram | 124 kroner |",
        "Sigarer 217 kroner",
        "Snus 217 kroner",
    ],
)
def test_a_shared_cell_is_no_value_of_the_row_alone(tmp_path: Path, quote: str) -> None:
    """The limit is one for tobacco and snus together, not one for each of them."""
    assert _answer(tmp_path, SPANS, quote) == _said(NOT_FOUND)


@pytest.mark.parametrize(
    "quote",
    [
        "70 % av full stønad 25-29 %",
        "70 % av full stønad\n25-29 %",
        "70 % av full stønad | | 25-29 %",
        "| 70 % av full stønad | | 25-29 % |",
        "av full stønad 25-29 % 60 % av full",
        "Stønad 30-34 %",
        "70 % av full stønad 25-29 % 60 % av full stønad 20-24 %",
    ],
)
def test_a_value_is_not_joined_to_the_row_below(tmp_path: Path, quote: str) -> None:
    """70 % is what the row for 30-34 % says, and 25-29 % gets 60 %."""
    assert _answer(tmp_path, RATES, quote) == _said(TWO_ROWS)


@pytest.mark.parametrize(
    "quote",
    [
        "30-34 % 70 % av full stønad 25-29 %",
        "30-34 % 70 % av full stønad 25-29 % 60 % av full stønad",
        "| 30-34 % | 70 % av full stønad |\n| 25-29 % | 60 % av full stønad |",
        "30-34 % | 70 % av full stønad |\n| 25-29 % | 60 % av full stønad",
        "70 % av full stønad 25-29 % 60 % av full stønad",
        "av full stønad 25-29 % 60 % av full stønad 20-24 % 50 % av full stønad Stønaden gis",
        "Satsene er Tap av evne Stønad 30-34 %",
        "50 % av full stønad Stønaden gis",
    ],
)
def test_a_quotation_may_run_over_whole_rows(tmp_path: Path, quote: str) -> None:
    assert _answer(tmp_path, RATES, quote) == _said(None)


def test_empty_cells_do_not_belong_to_the_end_of_a_row(tmp_path: Path) -> None:
    body = "| Vare | Sats | Merknad |\n| --- | --- | --- |\n| Øl | 5 kr |  |\n|  | 7 kr | Ny |"

    assert _answer(tmp_path, body, "Merknad Øl 5 kr") == _said(None)
    assert _answer(tmp_path, body, "5 kr 7 kr") == _said(TWO_ROWS)
    assert _answer(tmp_path, body, "Øl | 5 kr | | | | 7 kr") == _said(None)


GROUPS = (
    "| Art | Renhet |\n| --- | --- |\n| Raps | 85,0 |\n| *Lin*<br>alle sorter |  |\n"
    "| Klasse 1 | 97,5 |\n\nSist endret i mai.\n\n"
    "  | Merknad |\n  | --- |\n  | Prøven tas først. |\n  | Så veies den. |"
)
"""A row that is the heading of the rows below, and a table of running text."""


@pytest.mark.parametrize(
    ("quote", "reason"),
    [
        ("85,0 Lin", TWO_ROWS),
        ("85,0 Lin alle sorter", TWO_ROWS),
        ("85,0 | | Lin<br>alle sorter |", TWO_ROWS),
        ("Renhet Raps 85,0 Lin alle sorter", TWO_ROWS),
        ("Raps 85,0 Lin", None),
        ("alle sorter Klasse 1", None),
        ("85,0 Lin alle sorter Klasse 1 97,5", None),
        ("tas først. Så veies", None),
        ("tas først. |\n  | Så veies", None),
        ("sorter |  |\n| Klasse 1", None),
        ("endret i mai. Merknad Prøven tas", None),
    ],
)
def test_a_heading_inside_a_table_is_not_joined_to_the_value_above(
    tmp_path: Path, quote: str, reason: str | None
) -> None:
    """85,0 is the purity of rape, not of flax."""
    assert _answer(tmp_path, GROUPS, quote) == _said(reason)


EGGS = (
    "| Vare | Varme | Tid |\n| --- | --- | --- |\n| Hele egg | 60 °C | 188 s |\n"
    "| 〃 Hele egg | Gjennomkokt |  |\n| Masse | 61 °C | 94 s |\n"
    "|  | 〃 61 °C | Et døgn | 〃 94 s |\n| Plomme | 65 °C | 20 s |"
)
"""Rows that begin with a cell of the row above, which the source does not repeat."""


@pytest.mark.parametrize(
    ("quote", "reason"),
    [
        ("Gjennomkokt Masse", TWO_ROWS),
        ("Gjennomkokt\nMasse 61 °C", TWO_ROWS),
        ("188 s Gjennomkokt", TWO_ROWS),
        ("Et døgn Plomme", TWO_ROWS),
        ("Gjennomkokt", None),
        ("Gjennomkokt Masse 61 °C 94 s", None),
        ("60 °C 188 s Gjennomkokt Masse 61 °C 94 s", None),
        ("Hele egg 60 °C 188 s Gjennomkokt Masse", None),
        ("| Hele egg | 60 °C | 188 s |\n| Gjennomkokt |  |\n| Masse | 61 °C", None),
    ],
)
def test_a_row_that_shares_its_first_cell_is_no_whole_row_without_it(
    tmp_path: Path, quote: str, reason: str | None
) -> None:
    """The eggs are cooked through, not the mass."""
    assert _answer(tmp_path, EGGS, quote) == _said(reason)


AXLES = (
    "| Aksler | Avstand | Vekt |\n| --- | --- | --- |\n| To | 1,30 m | 16 tonn |\n"
    "| 〃 To | 1,80 m | 18 tonn |\n| Tre | 5,00 m | 24 tonn |\n| 〃 Tre | 6,00 m | 26 tonn |"
)


@pytest.mark.parametrize(
    ("quote", "reason"),
    [
        ("16 tonn 1,80 m 18 tonn", TWO_ROWS),
        ("1,30 m 16 tonn 1,80 m 18 tonn", TWO_ROWS),
        ("16 tonn 1,80 m 18 tonn Tre", TWO_ROWS),
        ("24 tonn 6,00 m", TWO_ROWS),
        ("1,80 m 18 tonn", None),
        ("16 tonn 〃 To 1,80 m 18 tonn", None),
        ("To 1,30 m 16 tonn 1,80 m 18 tonn", None),
        ("16 tonn 1,80 m 18 tonn Tre 5,00 m 24 tonn", None),
        ("18 tonn Tre 5,00 m 24 tonn 6,00 m 26 tonn", None),
        ("18 tonn Tre 5,00 m 24 tonn 6,00 m", TWO_ROWS),
    ],
)
def test_a_quotation_does_not_end_with_a_whole_row_that_lacks_its_shared_cell(
    tmp_path: Path, quote: str, reason: str | None
) -> None:
    """16 tons is the weight at 1.30 m, and nothing in "1,80 m 18 tonn" says so."""
    assert _answer(tmp_path, AXLES, quote) == _said(reason)


@pytest.mark.parametrize(
    ("quote", "reason"),
    [
        ("1,80 m 18 tonn 2,00 m 20 tonn", None),
        ("1,80 m\t18 tonn\n2,00 m\t20 tonn", None),
        ("18 tonn 2,00 m 20 tonn", TWO_ROWS),
        ("1,80 m 18 tonn 2,00 m", TWO_ROWS),
        ("1,30 m 16 tonn 1,80 m 18 tonn 2,00 m 20 tonn", TWO_ROWS),
    ],
)
def test_rows_of_one_shared_cell_are_whole_as_the_page_shows_them(
    tmp_path: Path, quote: str, reason: str | None
) -> None:
    """The page shows the shared cell once, beside the first of its rows."""
    body = AXLES.replace("\n| Tre |", "\n| 〃 To | 2,00 m | 20 tonn |\n| Tre |", 1)

    assert _answer(tmp_path, body, quote) == _said(reason)


def test_served_markdown_is_not_joined_to_the_row_below(tmp_path: Path) -> None:
    body = "| Øl | [5 kr](lov/x) |\n| Vin | 7 kr |"

    assert _answer(tmp_path, body, "[5 kr](lov/x) |\n| Vin") == _said(TWO_ROWS)


def test_a_row_is_one_where_it_stands_indented(tmp_path: Path) -> None:
    body = "1. Satser:\n\n   | Vare | Sats |\n   | --- | --- |\n   | Øl | 5 kr |\n   | Vin | 7 kr |"

    assert _answer(tmp_path, body, "5 kr Vin") == _said(TWO_ROWS)


@pytest.mark.parametrize(
    "quote",
    [
        "§ 1. Formål",
        "Formål",
        "1. Formål",
        "§ 1. Formål Loven skal sikre",
        "### § 1. Formål\n\nLoven skal",  # as ``get_law`` serves it
    ],
)
def test_the_heading_belongs_to_the_section(tmp_path: Path, quote: str) -> None:
    assert _answer(tmp_path, "Loven skal sikre fred.", quote) == _said(None)


def test_a_list_can_follow_the_heading(tmp_path: Path) -> None:
    assert _answer(tmp_path, "1. Kongen\n2. nemnda", "Formål Kongen nemnda") == _said(None)


def test_a_link_in_the_heading_is_read_as_its_text(tmp_path: Path) -> None:
    heading = "§ 1. Formål, jf. [§ 2](lov/2005-06-17-90/§2)"

    assert _answer(tmp_path, "Tekst.", "Formål, jf. § 2 Tekst.", heading) == _said(None)


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        (f"Fradrag gis etter {LINK} første ledd.", f"etter {LINK} første ledd"),
        # The quotation begins, or ends, inside the link.
        (f"Fradrag gis etter {LINK} første ledd.", "§ 5-12](lov/1999-03-26-14/§5-12) første ledd"),
        (f"Fradrag gis etter {LINK} første ledd.", "Fradrag gis etter [skatteloven"),
        (f"Fradrag gis etter {LINK} første ledd.", " etter [skatteloven § 5-12](lov/1999-03 "),
        (LIST, LIST),
        (TABLE, TABLE),
        # The lines were joined on the way, so the marks no longer stand at the start of one.
        ("| a | b |\n| --- | --- |\n| c | d |", "| a | b | | --- | --- | | c | d |"),
        ("Tekst.\n\n> Endret ved lov.", "Tekst. > Endret ved lov."),
        ("**Kongen** kan\\* gi [^1] forskrift", "**Kongen** kan\\* gi [^1] forskrift"),
        # A client that shows the quotation as one.
        ("Kongen kan gi forskrift.\n\nDen skal kunngjøres.", "> Kongen kan gi forskrift.\n> Den"),
        ("Kongen fastsetter vilkårene for tilbakekall.", "> vilkårene for tilbakekall"),
        ("Kongen fastsetter vilkårene for avslag.", "> fastsetter vilkårene\n> for avslag"),
        ("Kongen gir en tillatelse til toller.", "> en tillatelse\n> til toller."),
        ("Retten gir et årlig tilskudd.", "> et årlig tilskudd"),
        ("Regler om krav til retten.", "> krav til retten."),
    ],
)
def test_the_markdown_as_it_was_served_is_a_true_quotation(
    tmp_path: Path, body: str, quote: str
) -> None:
    assert _answer(tmp_path, body, quote) == _said(None)


# --- whole words and numbers ---


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        ("ansett som uskyldig inntil skyld er bevist", "skyldig inntil skyld er bevist"),
        ("Avtalen er ugyldig", "Avtalen er ugyld"),
        ("Bare ikke-økonomisk virksomhet", "økonomisk virksomhet"),
        ("Bare ikke-økonomisk virksomhet", "Bare ikke"),
        ("Bare ikke-økonomisk virksomhet", "Bare ikke-"),
        ("Unntatt bokstav a\u2013c i andre ledd", "Unntatt bokstav a"),
        ("Gebyret er 1 500 kroner", "500 kroner"),
        ("Gebyret er 1\u00a0500 kroner", "Gebyret er 1"),
        ("Gebyret er 1 500 000 kroner", "Gebyret er 1 500"),
        ("Satsen er 2,5 prosent", "Satsen er 2,"),
        ("Fra 1.1.2020 gjelder", "1.2020 gjelder"),
        ("Satsen er 8 1/3 prosent", "Satsen er 8"),
        ("Satsen er 8 1/3 prosent", "1/3 prosent"),
        ("Satsen er 8 \u00bd prosent", "Satsen er 8"),
        ("Satsen er \u00bd prosent", "Satsen er 1"),
        ("Satsen er \u00bd prosent", "2 prosent"),
        ("Satsen er 1\u00bd prosent", "Satsen er 1"),
        ("Satsen er 1\u00bd prosent", "1/2 prosent"),
        ("Tåler \u22125 °C", "5 °C"),
        ("Tåler ned til -20 °C", "20 °C"),
        ("Tåler ned til \u2013 5°C", "5°C"),
        ("Tåler ned til \u2013 125,75 °C", "125,75 °C"),
        ("Unntak etter § 5 a gjelder", "Unntak etter § 5"),
        ("Unntak etter §5 a gjelder", "Unntak etter §5"),
        ("Unntak etter § 5 a-c gjelder", "Unntak etter § 5"),
        ("Unntak etter § 5-12 b første ledd", "Unntak etter § 5-12"),
        ("Unntak etter § 11 A-1 a gjelder", "Unntak etter § 11 A-1"),
        ("Unntak etter § 4A-6 a gjelder", "Unntak etter § 4A-6"),
        ("Unntak etter § 11 A-1 gjelder", "Unntak etter § 11"),
        ("Unntak etter kapittel 5 A gjelder", "Unntak etter kapittel 5"),
        ("Unntak etter kap. 5 A gjelder", "Unntak etter kap. 5"),
        ("Unntak etter artikkel 5 b gjelder", "Unntak etter artikkel 5"),
        ("Unntak etter art. 5 b gjelder", "Unntak etter art. 5"),
        ("Taushetsplikt etter §§ 13 til 13 e", "Taushetsplikt etter §§ 13 til 13"),
        ("Taushetsplikt etter §§ 13 e og 13 g", "Taushetsplikt etter §§ 13 e og 13"),
        ("Taushetsplikt etter §§ 13 eller 13 g", "Taushetsplikt etter §§ 13 eller 13"),
        (
            "Etter §§ 14-12 a første og annet ledd, 14-12 b",
            "§§ 14-12 a første og annet ledd, 14-12",
        ),
        ("Aktivitet over 1 x 10^9 Bq", "Aktivitet over 1 x 10"),
        ("Aktivitet over 1 x 10^-6 Bq", "Aktivitet over 1 x 10"),
        ("Aktivitet over 1 x 10^9 Bq", "Aktivitet over 1 x 10^"),
        ("Fart på minst 100 km/t", "Fart på minst 100 km"),
        ("Inntil 20 mg/kg", "Inntil 20 mg"),
        ("Personer og/eller foretak", "eller foretak"),
        ("Mellom 5 \u2013 10 prosent", "10 prosent"),
        ("Mellom 5 \u2013 10 prosent", "Mellom 5"),
        ("Mellom 5 \u2013 10 prosent", "Mellom 5 \u2013"),
        ("Mellom 5 \u2013 10 prosent", "\u2013 10 prosent"),
        ("Mellom 1,5 \u2013 2,5 prosent", "Mellom 1,5"),
        ("Årene 2020 \u2013 2021", "Årene 2020"),
        ("Areal på 5000 \u2013 10 000 m2", "10 000 m2"),
        ("Areal på 5000 \u2013 10 000 m2", "Areal på 5000"),
        ("Mellom 0,0001 \u2013 0,0005 gram", "0,0005 gram"),
        ("Fra 5 %\u201310 % av prisen", "Fra 5 %"),
        ("Etter 1.\u20133. ledd", "Etter 1."),
        ("Unntak etter § 216 i første ledd", "Unntak etter § 216"),
        ("Unntak etter § 216 i andre og tredje ledd", "Unntak etter § 216"),
        ("Unntak etter § 216 i, jf. § 215 a", "Unntak etter § 216"),
        ("Unntak etter § 216 i; det samme gjelder skip", "Unntak etter § 216"),
        ("Unntak etter § 216 i: skip og fly", "Unntak etter § 216"),
        ("Unntak etter § 216 i", "Unntak etter § 216"),
        ("Unntak etter § 216 i.", "Unntak etter § 216"),
        ("Unntak etter §§ 216 i og 216 k", "Unntak etter §§ 216"),
        ("Unntak etter § 216 i eller § 216 k", "Unntak etter § 216"),
        ("Unntak etter § 216 i til § 216 m", "Unntak etter § 216"),
        ("Unntak etter § 216 i første, annet og tredje ledd", "Unntak etter § 216"),
        ("Unntak etter § 216 i første eller andre ledd", "Unntak etter § 216"),
        ("Unntak etter § 216 i første til tredje ledd", "Unntak etter § 216"),
        ("Unntak etter § 216 i fjerde ledd", "Unntak etter § 216"),
        ("Unntak etter § 216 i sjette ledd", "Unntak etter § 216"),
        ("Unntak etter § 216 i femte punktum", "Unntak etter § 216"),
        ("Unntak etter § 216 i siste ledd", "Unntak etter § 216"),
        ("Unntak etter § 216 i nr. 2", "Unntak etter § 216"),
        ("Unntak etter § 216 i bokstav a", "Unntak etter § 216"),
        ("Etter § 5 (jf. § 216 i) gjelder", "jf. § 216"),
        ("Reglene i § 216 i gjelder tilsvarende", "Reglene i § 216"),
        ("Reglane i § 216 i gjeld òg", "Reglane i § 216"),
        ("§ 216 i\n\nAlle skal bevare taushet", "§ 216"),
        ("Unntak etter kapittel 16 i, ii og iii", "Unntak etter kapittel 16"),
        ("Unntak etter kapittel 16 i og ii", "Unntak etter kapittel 16"),
        ("Unntak etter artikkel 12 bis gjelder", "Unntak etter artikkel 12"),
        ("Unntak etter artikkel 12 ter gjelder", "Unntak etter artikkel 12"),
        ("Unntak etter artikkel 12 quater", "Unntak etter artikkel 12"),
        ("Unntak etter kapittel II A gjelder", "Unntak etter kapittel II"),
        (f"Unntak etter §§ {MANY} og 122 a", f"{MANY} og 122"),
        (
            "Unntak etter §§ 16, 17, 19 til 21, 24, 25, 28, 34, 38, 42, 45, 50, 53, 56 a",
            "50, 53, 56",
        ),
        ("1. Kongen avgjør saken", "1. Kong"),
        # The word is whole for a reader, though its letters stand apart in the Markdown.
        ("Avtalen er u*gyldig*", "gyldig"),
        ("Se [lov](lov/2005-06-17-90)givningen", "Se lov"),
        # Copies of the Markdown that stop inside a word and inside the second link.
        ("*1\\. januar* trer loven i kraft", "*1\\. januar* tre"),
        (f"Etter [§ 5](lov/x/§5) og {LINK}.", "Etter [§ 5](lov/x/§5) og [skatteloven § 5-1"),
        # Copies that stop, or start, at a link and leave out the rest of the word.
        (CITED, "Unntak etter [§ 17](lov/1981-05-22-25/§17)"),
        (CITED, "Unntak etter [§ 17](lov/1981-05-22"),
        (CITED, "Unntak etter [§ 17"),
        ("Avgift på 1[500](lov/x) kroner", "[500](lov/x) kroner"),
    ],
)
def test_a_quotation_that_cuts_a_word_or_a_number_is_refused(
    tmp_path: Path, body: str, quote: str
) -> None:
    assert _answer(tmp_path, body, quote) == _said(CUT)


@pytest.mark.parametrize("sign", [",", ".", "/", ":", "_"])
@pytest.mark.parametrize("quote", ["Verdien er 12", "34 brukes"])
def test_both_sides_of_a_sign_inside_a_number_belong_together(
    tmp_path: Path, sign: str, quote: str
) -> None:
    assert _answer(tmp_path, f"Verdien er 12{sign}34 brukes", quote) == _said(CUT)


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        ("uskyldig eller skyldig", "skyldig"),
        ("Etter § 5 a og § 5 gjelder", "§ 5 gjelder"),
        ("Etter § 5 i loven", "Etter § 5"),
        ("Etter § 5 i første omgang", "Etter § 5"),
        ("Etter § 5 i andre tilfeller", "Etter § 5"),
        ("Etter § 5 i og utenfor sentrum", "Etter § 5"),
        ("Etter § 5 i eller ved sentrum", "Etter § 5"),
        ("Etter § 5 i første utkast til annet ledd", "Etter § 5"),
        ("Etter § 5 i gjeldende lov", "Etter § 5"),
        ("Etter § 5 i bokstavelig forstand", "Etter § 5"),
        ("Jf. art. 24 i.f. om frister", "Jf. art. 24"),
        ("Etter § 216 i første ledd", "Etter § 216 i"),
        ("Etter § 5 biskopens vedtak", "Etter § 5"),
        ("Etter § 5 a gjelder", "Etter § 5 a"),
        ("kjøre- og hviletid", "kjøre"),
        ("Gebyret er 1 500 kroner", "Gebyret er 1 500"),
        ("Fra 1. januar 2020 100 kroner", "Fra 1. januar 2020"),
        ("Fra 2020\n\n100 kroner", "2020 100 kroner"),
        ("Klasse 5\n\n1000 kroner", "Klasse 5 1000 kroner"),
        ("Klasse 5 1000 kroner", "1000 kroner"),
        ("Klasse 5 1000 kroner", "Klasse 5"),
        ("| 10 | 0 | 0 |", "0 | 0"),
        ("Avstand etter § 5 fra 1,5 til 2,0 m", "etter § 5 fra 1,5"),
        ("Avstand etter § 5, inntil 2,0 m", "etter § 5, inntil 2,0"),
        ("Etter § 5. Avstand mellom 10 og 20 m", "mellom 10 og 20"),
        ("Satsen er 2,5 prosent", "2,5"),
        ("Tåler \u22125 °C", "-5 °C"),
        ("Satsen er 8 1/3 prosent", "8 1/3 prosent"),
        ("Aktivitet over 1 x 10^9 Bq", "1 x 10\u2079"),
        ("Betegnelsen u[^1] brukes", "Betegnelsen u"),
        ("Det gis fradrag. (Gjelder ikke skip)", "fradrag. (Gjelder"),
        ("Fart på minst 100 km/t", "minst 100 km/t"),
        ("Personer og/eller foretak", "Personer og/eller"),
        ("Etter § 6-8 m.v. gjelder", "Etter § 6-8"),
        ("Etter kapittel III i loven", "Etter kapittel III"),
        ("Satsene er 5 \u2013 10 prosent", "5 \u2013 10 prosent"),
        # A spaced dash behind a name, a year or a date makes no range.
        ("Dør i klasse A-60 \u2013 60 minutter", "Dør i klasse A-60"),
        ("Dør i klasse A-60 \u2013 60 minutter", "60 minutter"),
        ("Tilhenger til klasse C1 \u2013 750 kg", "Tilhenger til klasse C1"),
        ("2010 \u2013 10 prosent reduksjon", "10 prosent reduksjon"),
        ("Fra 1. januar 2020 \u2013 31. mai 2021", "Fra 1. januar 2020"),
        ("Mastergrad av 1\u00bd års varighet", "Mastergrad av 1 1/2 års varighet"),
        ("Mastergrad av 1\u00bd års varighet", "Mastergrad av 1\u00bd års varighet"),
        ("Etter § 5; bredde 10, 12 m", "bredde 10, 12"),
        ("Etter § 5: bredde 10, 12 m", "bredde 10, 12"),
        ("Etter § 5 (bredde 10, 12 m)", "bredde 10, 12"),
    ],
)
def test_a_quotation_of_whole_words_and_numbers_is_confirmed(
    tmp_path: Path, body: str, quote: str
) -> None:
    assert _answer(tmp_path, body, quote) == _said(None)


# --- words that do not stand there ---


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        ("Støtte skal ikke gis.", "Støtte skal gis."),
        ("Støtte skal gis.", "Støtte skal ikke gis."),
        ("Støtte gis etter søknad.", "Støtte etter søknad gis."),
        # What a link points at is not shown to a reader.
        (f"Etter {LINK}.", "lov/1999-03-26-14/§5-12"),
        (f"Etter {LINK}.", "(lov/1999-03-26-14/§5-12)"),
        # The next section, and the seam between the two.
        ("Siste ord.", "Neste paragraf."),
        ("Siste ord.", "Siste ord. § 2. Annet"),
        # The cells 101 and 200 stand in two rows.
        ("| 180 | 101 |\n| 200 | 105 |", "101 | 200"),
        # A star between two figures is none of the marks of emphasis.
        ("Bredde 53 m", "Bredde 5*3 m"),
        # "More than" is no mark of a quotation.
        ("Inntil 5 år", "> 5 år"),
        ("Inntil to år", "> to år"),
        ("Inntil ett år", "> ett år"),
        ("Høyst et år", "> et år"),
        ("Høyst én uke", "> én uke"),
        ("Høyst en halv time", "> en halv time"),
        ("Høyst en prosent", "> en prosent"),
        ("Inntil en kilometer", "> en kilometer"),
        ("Inntil en million kroner", "> en million kroner"),
        ("Inntil \u00bd år", "> \u00bd år"),
        ("Inntil -5 °C", "> -5 °C"),
        ("Høyst halvannet år", "> halvannet år"),
        ("Høyst femten år", "> femten år"),
        ("Høyst tjuefem år", "> tjuefem år"),
        ("Inntil kr 400", "> kr 400"),
        ("Inntil Kr 400", "> Kr 400"),
        ("Inntil NOK 400", "> NOK 400"),
        ("Høyst ca. 5 år", "> ca. 5 år"),
        ("Født før 1. juli 1957", "> 1. juli 1957"),
        ("Merket 5 år", "#5 år"),
        ("Aktivitet over 1 x 10^{2/3} Bq", "Aktivitet over 1 x 10^2"),
        ("1. Kongen", "2. Kongen"),
        ("Mastergrad av 1\u00bd års varighet", "Mastergrad av 11/2 års varighet"),
    ],
)
def test_words_that_do_not_stand_there_are_refused_as_before(
    tmp_path: Path, body: str, quote: str
) -> None:
    assert _answer(tmp_path, body, quote) == _said(NOT_FOUND)


# --- two lines that a blank would make into something else ---


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        (TABLE, "5 100 kroner"),
        (LIST, "inntil 5 100 kommuner"),
        ("Klasse 5\n\n100 kroner", "Klasse 5 100 kroner"),
        ("Klasse 500\n\n100 kroner", "Klasse 500 100 kroner"),
        ("| 5-10 | 500 kroner |", "5-10 500 kroner"),
        ("| Klasse 5<br>100 kroner |", "Klasse 5 100 kroner"),
        ("| Klasse 5 | 100 kroner |", "> Klasse 5 100 kroner"),
        ("| 180 | 101 |\n| 200 | 105 |", "180 101 200 105"),
        ("Merking, jf. § 20\n\na. Varedeklarasjon", "Merking, jf. § 20 a"),
        ("Merking, jf. § 20\n\na. Varedeklarasjon", "Merking, jf. § 20 a. Varedeklarasjon"),
        ("Merking, jf. § 20\n\n- a. Varedeklarasjon", "Merking, jf. § 20 a. Varedeklarasjon"),
        ("Merking, jf. § 20\n\n- a. Varedeklarasjon", "Merking, jf. § 20 a) Varedeklarasjon"),
        # The end of the line above is not the mark of the item.
        ("1. Etter § 44 nr. 3.\n2. Gevinsten føres", "3. Gevinsten føres"),
        ("1. Etter § 44 nr. 3.\n2. Gevinsten føres", "nr. 3. Gevinsten føres"),
        ("- a. Unntak står i bokstav c.\n- b. Gevinsten føres", "c. Gevinsten føres"),
        ("- a. Unntak står i bokstav ba.\n- b. Gevinsten føres", "ba. Gevinsten føres"),
        ("- a. Unntak står i bokstav å.\n- b. Gevinsten føres", "å. Gevinsten føres"),
        ("Etter første ledd bokstav ba.\n\nGevinsten føres", "første ledd bokstav ba. Gevinsten"),
        ("- a. Etter bokstav a eller å.\n- b. Gevinsten", "bokstav a eller å. Gevinsten"),
        ("- a. Unntak (jf. nr. 5)\n- b. Gevinsten føres", "Unntak (jf. nr. 5) b)"),
        ("- 2.1. Se punkt 2.3.\n- 2.2. Gevinsten føres", "2.3. Gevinsten føres"),
        ("- b. Krav etter § 77.\n- c. Sjekker for krav", "77. Sjekker for krav"),
        ("- a. Unntak etter nr. 3)\n- b. Gevinsten føres", "3) Gevinsten føres"),
        ("- a. Unntak, jf. § 3 (5)\n- b. Gevinsten føres", "5) Gevinsten føres"),
        ("- e. Boplasser, gravplasser o.l.\n- f. Tingsteder, varp", "l. Tingsteder, varp"),
        ("- a. Varmes til 80 °C.\n- b. Avkjøles raskt", "c. Avkjøles raskt"),
        ("Etter §§ 7 og 8\n\nB. Fordeler", "§§ 7 og 8 b"),
        ("Etter kapittel II\n\nc) Fordeler", "kapittel II c"),
        ("Merking, jf. § 2 A-1\n\nb. Varedeklarasjon", "jf. § 2 A-1 b. Varedeklarasjon"),
        # The sign before the numbers stands outside the quotation.
        ("Etter §§ 7 og 8\n\nb. Fordeler", "og 8 b. Fordeler"),
        ("Etter § 5\n\ni) om søker", "§ 5 i"),
        ("| § 5 | a |", "§ 5 a"),
        ("Kravene i § 10 til og med § 13.\n\nRør i skadeområdet", "13. Rør i skadeområdet"),
        ("Jf. § 44 nr. 3.\n\nStyret avgjør saken", "3. Styret avgjør"),
        ("Etter artikkel 5 (nr. 2)\n\nStyret avgjør saken", "2) Styret avgjør"),
    ],
)
def test_two_lines_or_cells_do_not_make_one_number(tmp_path: Path, body: str, quote: str) -> None:
    assert _answer(tmp_path, body, quote) == _said(ONE_LINE)


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        ("| 180 | 101 |\n| 200 | 105 |", "180\t101\n200\t105"),
        ("| 180 | 101 |\n| 200 | 105 |", "| 180 | 101 |\n| 200 | 105 |"),
        ("| 180 | 101 |\n| 200 | 105 |", "180 | 101"),
        # A decimal and a name of letters and figures go on in no other number.
        ("| 39,70 | 100,61 | 748,92 |", "39,70 100,61 748,92"),
        ("| C1 | 100 kg |", "C1 100 kg"),
        ("| Metakolin | 51-84-3 | 200-128-9 |", "Metakolin 51-84-3 200-128-9"),
        ("Merking, jf. § 20\n\na. Varedeklarasjon", "Merking, jf. § 20"),
        ("Merking, jf. § 20\n\na. Varedeklarasjon", "Merking, jf. § 20\na."),
        ("Merking, jf. § 20\n\na. Varedeklarasjon", "Merking, jf. § 20\n\na. Varedeklarasjon"),
        ("Merking, jf. § 20\n\n- a. Varedeklarasjon", "Merking, jf. § 20\na)\nVaredeklarasjon"),
        ("Merking, jf. § 20\n\n- a. Varedeklarasjon", "Merking, jf. § 20 Varedeklarasjon"),
        ("- a. Fisk\n- c.\n\n  1. Gevinsten føres.", "c. Gevinsten føres."),
        ("- a. Fisk\n- c.\n\n  1. Gevinsten føres.", "Fisk Gevinsten føres."),
        ("Etter §§ 7 og 8\n\nB. Fordeler", "§§ 7 og 8"),
        ("Etter § 5\n\ni loven", "Etter § 5 i loven"),
        ("Bank, jf. § 2-9\n\ne-pengeforetak", "Bank, jf. § 2-9 e-pengeforetak"),
        ("Etter § 5\n\nKongen", "Etter § 5 Kongen"),
        ("Merking, jf. § 5 a\n\nb. Varedeklarasjon", "jf. § 5 a b. Varedeklarasjon"),
        ("Klasse 5\n\n100 kroner\n\nStyret avgjør", "Klasse 5\n100 kroner Styret avgjør"),
        ("Klasse 5\n\n100 kroner\n\nOrd til den\n\nsom avgjør.", "Ord til den som avgjør."),
        ("Jf. § 44 nr. 3.\n\nStyret avgjør saken", "3.\n\nStyret avgjør"),
        ("Vedtatt i 2013.\n\nStyret avgjør saken", "2013. Styret avgjør"),
        # A line of the law that is broken on the way is still the line of the law.
        ("Gebyret er 1 500 kroner etter § 20 a", "Gebyret er 1\n500 kroner etter § 20\na"),
        # Cells and lines are no range, and no sign belongs to the number after them.
        ("| Øl | 5 | \u2013 | 10 |", "Øl 5"),
        ("Etter § 5\n\nBredde 10, 12 m", "Bredde 10, 12"),
        ("Avgiften er 100 kroner\n\n^1 Endret", "Avgiften er 100 kroner"),
    ],
)
def test_a_line_end_stays_one(tmp_path: Path, body: str, quote: str) -> None:
    assert _answer(tmp_path, body, quote) == _said(None)


@pytest.mark.parametrize("line_end", ["\n", "\n\n", "\t", " \n ", "\r"])
def test_two_lines_may_be_quoted_as_two_lines(tmp_path: Path, line_end: str) -> None:
    assert _answer(tmp_path, "Klasse 5\n\n100 kroner", f"Klasse 5{line_end}100 kroner") == _said(
        None
    )


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        ("Uttrykket «rettshjelpsloven» endres", 'Uttrykket "rettshjelpsloven" endres'),
        ("Uttrykket «rettshjelpsloven» endres", "Uttrykket \u201crettshjelpsloven\u201d endres"),
        ('Uttrykket "rettshjelpsloven" endres', "Uttrykket «rettshjelpsloven» endres"),
        ("Unntak etter § 5-12 første ledd", "Unntak etter § 5\u201112 første ledd"),
        ("Unntak etter § 5\u201012 første ledd", "Unntak etter § 5-12 første ledd"),
        ("Mellom 5\u201210 og 5\u201510 prosent", "Mellom 5-10 og 5-10 prosent"),
        ("Vilkårene\u200b i loven", "Vilkårene i loven"),
        ("Vilkårene i loven", "Vil\u200bkårene\u200c i\u200d lo\u2060ven\ufeff"),
        ("Vilkårene i loven", "\u202aVilkårene\u202c\u200e i \u2066loven\u2069\ufe0f"),
        ("Trykk \u23ce for linjeskift", "Trykk for linjeskift"),
        ("Trykk en gang \u23ce og to ganger \u23ce for å slutte", "gang og to ganger for å slutte"),
        ("Vilkårene i loven", "\nVilkårene i loven\n"),
    ],
)
def test_signs_that_look_alike_are_one_sign(tmp_path: Path, body: str, quote: str) -> None:
    assert _answer(tmp_path, body, quote) == _said(None)


@pytest.mark.parametrize(
    "quote",
    [".", "-", "\u00ad", "…", "[^1]", "| |", "§", "](lov/1999-03-26-14/§5-12)", "**\\***"],
)
def test_a_quotation_without_a_word_is_refused(tmp_path: Path, quote: str) -> None:
    body = f"Etter {LINK} - eller\u00ad[^1] … \\* | |."

    assert _answer(tmp_path, body, quote) == _said(NO_WORDS)


# --- the mark of one line beside the words of another ---


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        ("Jf. § 44 nr. 3.\n\nStyret avgjør saken", "3. Styret avgjør"),
        ("Jf. § 44 nr. 3.\n\nStyret avgjør saken", "nr. 3. Styret avgjør"),
        ("Etter artikkel 5 (nr. 2)\n\nStyret avgjør saken", "2) Styret avgjør"),
        ("Krav til emnet § 3-8 (2)\n\nStyret avgjør saken", "(2) Styret avgjør"),
        ("Etter reglene i § 4-20.\n\nStyret avgjør saken", "§ 4-20. Styret avgjør"),
        ("Etter reglene i § 4-20.\n\nStyret avgjør saken", "4-20. Styret avgjør"),
        ("Etter reglene i § 5 a.\n\nStyret avgjør saken", "§ 5 a. Styret avgjør"),
        ("Etter reglene i § 5a\n\nStyret avgjør saken", "5a Styret avgjør"),
        ("Etter første ledd bokstav c.\n\nStyret avgjør saken", "c. Styret avgjør"),
        ("Etter første ledd bokstav c.\n\nStyret avgjør saken", "bokstav c. Styret avgjør"),
        ("Etter første ledd bokstav i.\n\nStyret avgjør saken", "i. Styret avgjør"),
        ("Etter reglene i kapittel II.\n\nStyret avgjør saken", "II. Styret avgjør"),
        ("Etter reglene i kapittel XIV.\n\nStyret avgjør saken", "kapittel XIV. Styret avgjør"),
        ("Etter reglene i punkt 2.1.3.\n\nStyret avgjør saken", "2.1.3. Styret avgjør"),
        ("Etter reglene i § 12 A-4.\n\nStyret avgjør saken", "§ 12 A-4. Styret avgjør"),
        ("Etter reglene i § 12 A-4.\n\nStyret avgjør saken", "12 A-4. Styret avgjør"),
        ("Etter reglene i § 3-2 a.\n\nStyret avgjør saken", "3-2 a. Styret avgjør"),
        ("Etter reglene i § 3-2 h.\n\nStyret avgjør saken", "3-2 h. Styret avgjør"),
        ("Etter reglene i § 5 a.\n\nStyret avgjør saken", "5 a. Styret avgjør"),
        ("Etter artikkel 5 (nr. 2)\n\nStyret avgjør saken", "nr. 2) Styret avgjør"),
        ("Etter artikkel 5 (nr. 2)\n\nStyret avgjør saken", "(nr. 2) Styret avgjør"),
        ("Inndelt i gruppe 5.\n\nStyret avgjør saken", "gruppe 5. Styret avgjør"),
        ("Se vedtekten (tab. c).\n\nStyret avgjør saken", "(tab. c). Styret avgjør"),
        ("| Etter nr. 3. | Styret avgjør |", "3. Styret avgjør"),
        ("| Etter nr. 3. |\n| Styret avgjør |", "3. Styret avgjør"),
        # A longer reference reads the more like the name of what the next line says.
        ("Etter reglene i § 44 nr. 3.\n\nStyret avgjør saken", "§ 44 nr. 3. Styret avgjør"),
        ("Etter reglene i § 44 nr. 3\n\nStyret avgjør saken", "§ 44 nr. 3 Styret avgjør"),
        ("Etter reglene i § 44 nr. 3:\n\nStyret avgjør saken", "nr. 3: Styret avgjør"),
        ("Etter reglene i § 44 nr. 3,\n\nStyret avgjør saken", "nr. 3, Styret avgjør"),
        ("Etter reglene i § 44 nr. 3:\n\n1. Styret avgjør saken", "nr. 3: 1. Styret avgjør"),
        ("Etter reglene i § 44 (3).\n\nStyret avgjør saken", "§ 44 (3). Styret avgjør"),
        ("Etter § 2-1 andre ledd.\n\nStyret avgjør saken", "§ 2-1 andre ledd. Styret avgjør"),
        ("Etter § 2-1 andre ledd.\n\nStyret avgjør saken", "andre ledd. Styret avgjør"),
        ("Etter § 2 A-1 første punktum.\n\nStyret avgjør", "§ 2 A-1 første punktum. Styret"),
        ("Etter reglene i §§ 7 og 8.\n\nStyret avgjør saken", "§§ 7 og 8. Styret avgjør"),
        ("Etter reglene i §§ 7, 8 til 10.\n\nStyret avgjør", "§§ 7, 8 til 10. Styret avgjør"),
        ("Etter bokstav a eller b.\n\nStyret avgjør saken", "bokstav a eller b. Styret avgjør"),
        ("Etter kapittel 5\n\nStyret avgjør saken", "kapittel 5 Styret avgjør"),
        ("Etter vedlegg III del 2\n\nStyret avgjør saken", "vedlegg III del 2 Styret avgjør"),
        ("Etter kap. 5 punkt 2\n\nStyret avgjør saken", "kap. 5 punkt 2 Styret avgjør"),
        ("Etter pkt. 5\n\nStyret avgjør saken", "pkt. 5 Styret avgjør"),
        ("Etter avsnitt III\n\nStyret avgjør saken", "avsnitt III Styret avgjør"),
        (f"Etter {PARAGRAPHS}\n\nStyret avgjør saken", f"{PARAGRAPHS} Styret avgjør"),
        ("Etter artikkel 5 litra c\n\nStyret avgjør", "artikkel 5 litra c Styret avgjør"),
        ("Etter reglene i § 7 og § 8.\n\nStyret avgjør saken", "og § 8. Styret avgjør"),
        ("Etter skatteloven § 5.\n\nStyret avgjør saken", "skatteloven § 5. Styret avgjør"),
        ("Etter skattelova §5.\n\nStyret avgjør saken", "skattelova §5. Styret avgjør"),
        ("Etter sktl. § 5 a.\n\nStyret avgjør saken", "sktl. § 5 a. Styret avgjør"),
        ("Etter forskriftens § 5.\n\nStyret avgjør saken", "forskriftens § 5. Styret avgjør"),
        (
            "Etter plan- og bygningsloven § 5.\n\nStyret avgjør",
            "plan- og bygningsloven § 5. Styret",
        ),
        ("Etter EØS-avtalen art. 5.\n\nStyret avgjør saken", "EØS-avtalen art. 5. Styret avgjør"),
        ("Etter fastlegeforskrift § 5.\n\nStyret avgjør", "fastlegeforskrift § 5. Styret avgjør"),
        ("Etter § 12 a-13 andre ledd.\n\nStyret avgjør", "§ 12 a-13 andre ledd. Styret avgjør"),
        ("Etter forordningen art. 5.\n\nStyret avgjør saken", "forordningen art. 5. Styret avgjør"),
        ("Reglene (skatteloven § 5)\n\nStyret avgjør", "(skatteloven § 5) Styret avgjør"),
        # The mark of the item below reads like the end of an amount or of a reference.
        ("Gebyret er inntil\n\n1. 500 kroner\n2. 700 kroner", "Gebyret er inntil 1."),
        ("Gebyret er inntil\n\n1. 500 kroner\n2. 700 kroner", "Gebyret er inntil 1"),
        ("Gebyret er inntil\n\n(1) 500 kroner", "Gebyret er inntil (1)"),
        ("Gebyret er:\n\n1. 500 kroner", "Gebyret er: 1."),
        ("Gebyret er (jf. § 5)\n\n1. 500 kroner", "Gebyret er (jf. § 5) 1."),
        ("Styret avgjør etter kapittel\n\nII. Saker om lån", "etter kapittel II."),
        ("Styret avgjør etter bokstav\n\na) i saker om lån", "etter bokstav a"),
        ("| Gebyr | 1. Voksne |", "Gebyr 1."),
        ("Styret avgjør etter\n\n§ 112 A-4 a. Satser", "Styret avgjør etter § 112 A-4 a."),
        ("Uttrykket er «laget»\n\n2. rådet", "er «laget» 2."),
        # The quotation keeps one line break, and not the one beside the mark.
        ("Etter nr. 3.\n\nStyret avgjør\n\nsaken", "3. Styret avgjør\nsaken"),
        ("Gebyret er\n\ninntil\n\n1. 500 kroner", "Gebyret er\ninntil 1."),
        # Several line breaks are written as blanks: the first, or the last, is beside the mark.
        ("Etter nr. 3.\n\nStyret avgjør\n\nsaken", "3. Styret avgjør saken"),
        ("Gebyret er\n\ninntil\n\n1. 500 kroner", "Gebyret er inntil 1."),
        ("Styret avgjør saken.\n\nGebyret er\n\n1. 500 kroner", "avgjør saken. Gebyret er 1."),
        ("Unntak etter § 216\n\ni) skip og fly", "Unntak etter § 216 i"),
    ],
)
def test_the_mark_of_one_line_does_not_go_with_the_words_of_another(
    tmp_path: Path, body: str, quote: str
) -> None:
    assert _answer(tmp_path, body, quote) == _said(ONE_LINE)


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        # The mark is all of its line or cell.
        ("(3)\n\nStyret avgjør saken", "(3) Styret avgjør"),
        ("(3)\n\nStyret avgjør saken", "3) Styret avgjør"),
        ("2.1\n\nStyret avgjør saken", "2.1 Styret avgjør"),
        ("Jf. nr. 2\n\n3.\n\nStyret avgjør saken", "3. Styret avgjør"),
        ("| Voksne | 500 |\n| --- | --- |\n| Barn | 100 |", "Voksne 500"),
        ("| Voksne | 500 |\n| --- | --- |\n| Barn | 100 |", "Voksne 500 Barn 100"),
        ("| 3 | Styret avgjør |", "3 Styret avgjør"),
        ("| \u2013 \u2013 \u2013 \u2013 \u2013 (3) | Styret avgjør |", "3) Styret avgjør"),
        ("| Andel | 5 % |", "Andel 5"),
        ("Inndelt i klasse\n\n5", "Inndelt i klasse 5"),
        # The line break is in the quotation as well.
        ("Jf. § 44 nr. 3.\n\nStyret avgjør saken", "nr. 3.\nStyret avgjør"),
        ("Gebyret er inntil\n\n1. 500 kroner", "Gebyret er inntil\n1."),
        ("Gebyret\n\ner inntil\n\n1. 500 kroner", "Gebyret er inntil\n1."),
        # A word of its sentence shows where the reference belongs.
        ("Etter reglene i § 4-20.\n\nStyret avgjør saken", "i § 4-20. Styret avgjør"),
        ("Vedtak treffes, jf. § 5 a.\n\nStyret avgjør saken", "jf. § 5 a. Styret avgjør"),
        ("Vedtak treffes, jf. § 5 a.\n\nStyret avgjør saken", "treffes, jf. § 5 a. Styret"),
        ("Etter reglene i § 44 nr. 3.\n\nStyret avgjør saken", "i § 44 nr. 3. Styret avgjør"),
        ("Etter skatteloven § 5.\n\nStyret avgjør saken", "Etter skatteloven § 5. Styret"),
        ("Vedtak treffes etter § 5.\n\nStyret avgjør saken", "etter § 5. Styret avgjør"),
        ("Inndelt i gruppe 5.\n\nStyret avgjør saken", "i gruppe 5. Styret avgjør"),
        # The reference is all of its line, or in the quotation with the line break.
        ("§ 5 første ledd\n\nStyret avgjør saken", "§ 5 første ledd Styret avgjør"),
        ("| Skatteloven § 5 | Styret avgjør |", "Skatteloven § 5 Styret avgjør"),
        ("Etter § 44 nr. 3.\n\nStyret avgjør saken", "§ 44 nr. 3.\n\nStyret avgjør"),
        ("Gebyret er inntil\n\n1. 500 kroner", "Gebyret er inntil 1. 500 kroner"),
        # Behind a line that is closed it begins something new.
        ("1. Styret i laget,\n2. rådet", "Styret i laget, 2."),
        ("(1) Styret avgjør saken.\n\n(2) Fristen løper", "Styret avgjør saken. (2)"),
        ("1. Styret avgjør saken;\n2. fristen løper", "Styret avgjør saken; 2."),
        ("Hvem avgjør saken?\n\na. Styret i laget", "Hvem avgjør saken? a."),
        ("Styret avgjør saken!\n\na. Fristen løper", "Styret avgjør saken! a."),
        ("Gebyret er\n\nfem kroner.\n\n1. Styret avgjør", "Gebyret er fem kroner. 1."),
        ("Dette avgjøres av\n\n1. Kongen i statsråd", "Dette avgjøres av 1. Kongen"),
        (
            "Dette avgjøres av\n\nstyret i laget etter forslag fra det årsmøtet peker ut",
            "Dette avgjøres av styret i laget etter forslag fra det årsmøtet peker ut",
        ),
        # A year, a unit, an amount and a preposition number nothing.
        ("Vedtatt i 2013.\n\nStyret avgjør saken", "2013. Styret avgjør"),
        ("Høyst 5 %\n\nStyret avgjør saken", "5 % Styret avgjør"),
        ("Gebyret er 1 500\n\nStyret avgjør saken", "1 500 Styret avgjør"),
        ("Fristen følger av regler i\n\nforskrift om lån", "i forskrift om lån"),
        ("Fristen følger av reglene\n\ni forskrift om lån", "følger av reglene i"),
        ("Inndelt i klasse 5\n\nStyret avgjør saken", "klasse 5 Styret avgjør"),
        ("Inndelt i klasse 5,\n\nStyret avgjør saken", "klasse 5, Styret avgjør"),
        ("Inndelt i klasse 5:\n\nStyret avgjør saken", "klasse 5: Styret avgjør"),
        ("Dette avgjøres av\n\nklasse 5. Styret", "Dette avgjøres av klasse 5."),
        ("Mellom 10 og 20\n\nStyret avgjør saken", "10 og 20 Styret avgjør"),
        ("Høyden er 5 m.\n\nStyret avgjør saken", "5 m. Styret avgjør"),
        ("Høyden er på 5 m.\n\nStyret avgjør saken", "på 5 m. Styret avgjør"),
        ("Gebyret er 2.000\n\nStyret avgjør saken", "2.000 Styret avgjør"),
        ("Gebyret er 500,-\n\nStyret avgjør saken", "500,- Styret avgjør"),
        ("Dette er en del.\n\nStyret avgjør saken", "en del. Styret avgjør"),
        ("Dette er en del.\n\nStyret avgjør saken", "del. Styret avgjør"),
        ("Skip, fly eller annet.\n\nStyret avgjør saken", "eller annet. Styret avgjør"),
        ("Fristen er ca.\n\n5 uker fra vedtaket", "ca. 5 uker fra vedtaket"),
        ("Gebyret kan ingen ta\n\nStyret avgjør saken", "ta Styret avgjør"),
    ],
)
def test_a_mark_with_words_or_a_line_of_its_own_is_no_such_mark(
    tmp_path: Path, body: str, quote: str
) -> None:
    assert _answer(tmp_path, body, quote) == _said(None)


# --- a number or a letter alone ---


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        ("Satsen er 2,5 prosent", "1"),
        ("Satsen er 2,5 prosent", "§ 1."),
        ("Fristen er 30 dager", "30"),
        ("(1) Fristen er 1,2 år.\n\n(2) Fristen gjelder ikke skip.", "(2)"),
        ("- 5. avgift på 2,5 kroner", "- 5."),
        ("2.1\n\nBussklasse", "2.1"),
        ("Etter § 6-4 gjelder", "6-4"),
        ("Etter § 6-4 a gjelder", "§ 6-4 a"),
        ("Etter § 6-4a gjelder", "6-4a"),
        ("Etter § 6-4 a gjelder", "6-4 a"),
        ("Etter § 6-4 h gjelder", "6-4 h"),
        ("Etter § 6-123 gjelder", "6-123"),
        ("Etter § 4-10-1 gjelder", "§ 4-10-1"),
        ("Etter § 2A-1 gjelder", "§ 2A-1"),
        ("Etter § 2 A-1 gjelder", "§ 2 A-1"),
        ("Etter § 2 A-1 gjelder", "2 A-1"),
        ("Etter § 11 A-1 a gjelder", "11 A-1 a"),
        ("Etter § 11 A-1 h gjelder", "11 A-1 h"),
        ("Etter § 11A-1 h gjelder", "11A-1 h"),
        ("Etter § 120 a gjelder", "120 a"),
        ("Etter § 120 f gjelder", "120 f"),
        ("Etter § 216 m gjelder", "§ 216 m"),
        ("Etter §5 m gjelder", "§5 m"),
        ("| 5 | \u2013 | 7 |", "5 | \u2013"),
        ("Etter § 101 gjelder", "101"),
        ("- 12.34. Fisk", "12.34"),
        ("a) avgift på 2,5 kroner", "a)"),
        ("h) avgift på 2,5 kroner", "h)"),
        ("i) avgift på 2,5 kroner", "i)"),
        ("j) avgift på 2,5 kroner", "j)"),
        ("z) avgift på 2,5 kroner", "z)"),
        ("Etter del II, III, VIII og IX", "II"),
        ("Etter del II, III, VIII og IX", "III"),
        ("Etter del II, III, VIII og IX", "VIII"),
        ("Etter del II, III, VIII og IX", "IX"),
        ("Etter del XXX, XL, LX og IV", "XXX"),
        ("Etter del XXX, XL, LX og IV", "XL"),
        ("Etter del XXX, XL, LX og IV", "LX"),
        ("Etter del XXX, XL, LX og IV", "IV"),
        ("Etter kapittel XIV gjelder", "XIV"),
        ("Etter **§ 5** gjelder", "**§ 5**"),
        ("Etter [§ 5](lov/x/§5) gjelder", "[§ 5](lov/x/§5)"),
        ("Etter § 5, «6» og 7", '"6"'),
        (MARKS, "ba."),
        (MARKS, "ba)"),
        (MARKS, "- iii."),
        (MARKS, "(3)"),
        ("- aa. Fisk\n- ab. Kjøtt\n- bb. Brød", "ab."),
        ("- aa. Fisk\n- ab. Kjøtt\n- bb. Brød", "bb)"),
    ],
)
def test_a_number_or_a_letter_alone_is_no_quotation(tmp_path: Path, body: str, quote: str) -> None:
    assert _answer(tmp_path, body, quote) == _said(ONLY_A_MARK)


@pytest.mark.parametrize("heading", ["Art 6. Rett", "Regel 6. Rett", "Avsnitt 6", "Kap. 6. Rett"])
def test_the_number_in_a_heading_is_no_quotation(tmp_path: Path, heading: str) -> None:
    section = {"heading": heading, "body": "Satsen er 2,5.", "slug": SLUG, "section_id": "1"}

    assert quote_refusal("6", section, _normalize_for_quote_match) == ONLY_A_MARK


def test_a_bracket_is_read_as_a_dot_in_a_heading() -> None:
    section = {"heading": "1. Innledning", "body": "Satsen er 2,5.", "slug": SLUG}
    section["section_id"] = "#innledning"

    assert quote_refusal("1) Innledning", section, _normalize_for_quote_match) is None


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        ("Gebyret er 1 500 kroner", "1 500"),
        ("Satsen er 2,5 prosent", "2,5"),
        ("Satsen er 5 %", "5 %"),
        ("Satsen er 5 ‰", "5 ‰"),
        ("Høyst 5 °", "5 °"),
        ("Høyst € 5", "€ 5"),
        ("Høyst £ 5", "£ 5"),
        ("Høyst $ 5", "$ 5"),
        ("Fra +5 grader", "+5"),
        ("Fra -5 grader", "-5"),
        ("Avvik ± 5", "± 5"),
        ("Verdier ≤ 5 regnes med", "≤ 5"),
        ("Verdier ≥ 5 regnes med", "≥ 5"),
        ("Når x = 5", "= 5"),
        ("Gebyret er 2.000 kroner", "2.000"),
        ("Gebyret er 500,- i året", "500,-"),
        ("Vedtatt i 2013", "2013"),
        ("Fra 1.1.2020 gjelder", "1.1.2020"),
        ("Høyst 10^6", "10^6"),
        ("Høyst 5 m", "5 m"),
        ("Høyst 5 g", "5 g"),
        ("Etter rundskriv 12-2013", "12-2013"),
        ("Verdier > 5 regnes med", "> 5"),
        ("Verdier < 5 regnes med", "< 5"),
        ("| Klasse | Gebyr |\n| --- | --- |\n| 5 | 1 500 |", "5 | 1 500"),
        ("| Kadmium | 7440-43-9 |", "7440-43-9"),
        ("Etter artikkel 6 gjelder", "artikkel 6"),
        ("1. avgift\n2. § 8 i loven her", "2. § 8"),
        ("Vi vil", "vil"),
    ],
)
def test_an_amount_a_year_or_a_row_of_numbers_is_compared(
    tmp_path: Path, body: str, quote: str
) -> None:
    assert _answer(tmp_path, body, quote) == _said(None)


def test_a_heading_of_a_number_alone_goes_with_its_words(tmp_path: Path) -> None:
    assert _answer(tmp_path, "Styret avgjør saken", "§ 1 Styret avgjør", "§ 1") == _said(None)


@pytest.mark.parametrize("quote", ["7", "§ 7", "b)"])
def test_a_number_that_does_not_stand_there_is_not_found(tmp_path: Path, quote: str) -> None:
    assert _answer(tmp_path, "Satsen er 2,5 prosent", quote) == _said(NOT_FOUND)


# --- the same rule for a dated state ---


def test_a_dated_quotation_is_read_like_a_live_one(tmp_path: Path) -> None:
    repo = tmp_path / "corpus"
    (repo / "lover").mkdir(parents=True)
    _run_git(repo, "init", "-b", "main")
    _run_git(repo, "config", "user.email", "test@example.com")
    _run_git(repo, "config", "user.name", "Test")
    _run_git(repo, "config", "commit.gpgsign", "false")
    body = f"### § 1. Formål\n\nIngen er uskyldig etter {LINK}.\n"
    (repo / "lover" / f"{SLUG}.md").write_text(_doc(SLUG, body), "utf-8")
    (repo / "manifest.json").write_text(_manifest({"nl-1": _dated_record(SLUG, "hash")}), "utf-8")
    _commit_all(repo, "sync", "2026-05-01T12:00:00Z")
    state = CorpusReader(repo).at_state("2026-05-05")

    answers = [
        state.verify_quote(SLUG, "1", quote)
        for quote in ("§ 1. Formål Ingen er uskyldig etter skatteloven § 5-12.", "skyldig", ".")
    ]

    assert [answer["reason"] for answer in answers] == [None, CUT, NO_WORDS]


# --- length ---


LONG_QUOTES = {
    "brackets": "[" * 100_000,
    "open-links": "[a](" * 25_000,
    "links": "[a](b) " * 14_000,
    "nested": "[" + "[b]" * 30_000,
    "backslashes": "\\" * 100_000,
    "stars": "*a" * 50_000,
    "stars-between-figures": f"5{'*' * 100_000}5",
    "borders": "| --- " * 16_000 + "| a",
    "borders-in-lines": "| --- |\n" * 12_000 + "a",
    "spaces": " " * 100_000 + "a" + "\n" * 50_000 + "b",
    "marks": "> " * 50_000 + "a",
    "items": "1. " * 33_000 + "a",
    "carets": "10^9 " * 20_000,
    "words": "ord " * 25_000,
    "words-behind-a-mark": "a) " + "ord " * 25_000,
    "marks-with-brackets": "a) b) " * 16_000,
    "one-long-number": "1." * 50_000 + "1",
}


@pytest.mark.parametrize("quote", LONG_QUOTES.values(), ids=LONG_QUOTES)
def test_a_very_long_quotation_is_answered_at_once(tmp_path: Path, quote: str) -> None:
    _answer(tmp_path, f"Fradrag gis etter {LINK}. " * 200, "a")
    reader = CorpusReader(tmp_path)

    start = time.process_time()
    answer = reader.verify_quote(SLUG, "1", quote)

    assert time.process_time() - start < 3
    assert answer["verified"] is False


@pytest.mark.parametrize("quote", LONG_QUOTES.values(), ids=LONG_QUOTES)
def test_so_is_one_that_is_shorter_than_the_section(quote: str) -> None:
    """A longer one is not looked for, so the test above does not get that far."""
    body = f"Fradrag gis etter {LINK}. " * 4_500
    section = {"heading": "§ 1. Formål", "body": body, "slug": SLUG, "section_id": "1"}

    start = time.process_time()
    reason = quote_refusal(quote, section, _normalize_for_quote_match)

    assert time.process_time() - start < 3
    assert reason is not None


@pytest.mark.parametrize(
    ("body", "times"),
    [("Fradrag gis etter loven.", 1), ("Som regnes\n\n- fisk\n- kjøtt", 2), (MARKS, 3)],
    ids=["text", "a list without marks", "a list with marks"],
)
def test_a_section_is_compared_once_for_each_way_it_reads(body: str, times: int) -> None:
    section = {"heading": "§ 1. Formål", "body": body, "slug": SLUG, "section_id": "1"}
    folded: list[str] = []

    def fold(text: str) -> str:
        folded.append(text)
        return _normalize_for_quote_match(text)

    assert quote_refusal("Finnes ikke her", section, fold) == NOT_FOUND
    assert len(folded) - 2 == len(set(folded[2:])) == times


def _memory(quote: str, body: str) -> tuple[int, int]:
    """What the comparison takes at most, and what it leaves behind."""
    section = {"heading": "§ 1. Unntak", "body": body, "slug": SLUG, "section_id": "1"}
    re.purge()
    quote_refusal("a) ord", section, _normalize_for_quote_match)
    gc.collect()
    tracemalloc.start()
    try:
        quote_refusal(quote, section, _normalize_for_quote_match)
        most = tracemalloc.get_traced_memory()[1]
        gc.collect()
        return most, tracemalloc.get_traced_memory()[0]
    finally:
        tracemalloc.stop()


@pytest.mark.parametrize(
    ("quote", "without_marks"),
    [("a) " + "ord " * 25_000, "a, " + "ord " * 25_000), ("a) b) " * 16_000, "a, b, " * 16_000)],
    ids=["one mark", "only marks"],
)
def test_the_marks_of_a_long_quotation_take_no_memory(quote: str, without_marks: str) -> None:
    """A request may have 4 MiB, and the server answers several at a time in 1 700 MB."""
    most, left = _memory(quote, MARKS)

    assert most < 1.5 * _memory(without_marks, MARKS)[0]
    assert left < 50_000


def test_a_quotation_as_long_as_its_section_takes_little_memory_for_its_marks() -> None:
    body = "- a. fisk\n- b. lam\n" * 5_000

    most, left = _memory("a) fisk b) lam " * 5_000, body)

    assert most < 3 * _memory("a. fisk b. lam " * 5_000, body)[0]
    assert left < 3 * len(body)


def test_a_section_with_a_line_of_numbers_is_read_at_once(tmp_path: Path) -> None:
    _answer(tmp_path, "1.  " * 26 + "a", "a")
    reader = CorpusReader(tmp_path)

    start = time.process_time()
    answer = reader.verify_quote(SLUG, "1", "ord")

    assert time.process_time() - start < 3
    assert answer == _said(NOT_FOUND)


@pytest.mark.parametrize(
    ("line", "quote"),
    [
        ("b 3.", "3. b " * 1_200 + "3. b"),
        ("3. b", "b 3. " * 1_200 + "b 3."),
        ("ord\n\n1. ord", "ord 1. ord " * 600 + "ord 1."),
        ("ord § 3\n\na. b", "ord § 3 a. b " * 400 + "ord"),
        ("- a. ord § 3", "a) ord § 3 " * 400 + "a) ord"),
    ],
    ids=[
        "the mark ends a line",
        "the mark begins a line",
        "items",
        "a letter below its section",
        "a letter with a bracket",
    ],
)
def test_a_section_that_repeats_itself_is_read_at_once(line: str, quote: str) -> None:
    body = f"{line}\n\n" * 4_000
    section = {"heading": "§ 1. Formål", "body": body, "slug": SLUG, "section_id": "1"}

    start = time.process_time()
    reason = quote_refusal(quote, section, _normalize_for_quote_match)

    assert time.process_time() - start < 5
    assert reason == ONE_LINE


@pytest.mark.parametrize(
    ("last", "expected"), [("b) x", NOT_FOUND), ("a) xy", NOT_FOUND), ("a)", ONE_LINE)]
)
def test_a_quotation_of_one_item_thousands_of_times_is_answered_at_once(
    last: str, expected: str
) -> None:
    """Every item of the list is a place to look at, and all marks but the last one fit there."""
    body = "- a. x\n" * 12_000
    section = {"heading": "§ 1. Formål", "body": body, "slug": SLUG, "section_id": "1"}

    start = time.process_time()
    reason = quote_refusal("a) x " * 6_000 + last, section, _normalize_for_quote_match)

    assert time.process_time() - start < 5
    assert reason == expected


@pytest.mark.parametrize("quote", ["a", "ab a", "9", "a\u00ad"])
def test_a_quotation_that_is_cut_many_times_is_answered_at_once(tmp_path: Path, quote: str) -> None:
    body = "ab ab 19 " * 20_000
    _answer(tmp_path, body, "ord")
    reader = CorpusReader(tmp_path)

    start = time.process_time()
    answer = reader.verify_quote(SLUG, "1", quote)

    assert time.process_time() - start < 5
    assert answer == _said(CUT)
