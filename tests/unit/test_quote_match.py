"""What ``verify_quote`` confirms: the words a reader sees, and only whole ones.

The corpus is Markdown. A quotation was compared with the Markdown itself, so almost one true
sentence in five was refused, for a link or an escape in the middle of it, while ``skyldig``
was confirmed where the constitution says ``uskyldig``.
"""

import time
from pathlib import Path
from typing import Any

import pytest

from lovspor.mcp import CorpusReader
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
CITED = "Unntak etter [§ 17](lov/1981-05-22-25/§17) d første ledd."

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
    "change a number ('5' and '100 kroner' become '5 100 kroner', '§ 20' and the item 'a.' "
    "become '§ 20 a'). Keep the line break or the border, or quote them one at a time. "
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
        "§ 1",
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
        ("Etter § 5 a og § 5 gjelder", "§ 5"),
        ("Etter § 5 i loven", "Etter § 5"),
        ("Etter § 5 biskopens vedtak", "Etter § 5"),
        ("Etter § 5 a gjelder", "Etter § 5 a"),
        ("kjøre- og hviletid", "kjøre"),
        ("Gebyret er 1 500 kroner", "Gebyret er 1 500"),
        ("Fra 1. januar 2020 100 kroner", "Fra 1. januar 2020"),
        ("Fra 2020\n\n100 kroner", "2020 100 kroner"),
        ("Klasse 5\n\n1000 kroner", "5 1000 kroner"),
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
        ("Betegnelsen u[^1] brukes", "u"),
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
        ("Etter §§ 7 og 8\n\nB. Fordeler", "§§ 7 og 8 b"),
        ("Etter kapittel II\n\nc) Fordeler", "kapittel II c"),
        ("Etter § 5\n\ni) om søker", "§ 5 i"),
        ("| § 5 | a |", "§ 5 a"),
    ],
)
def test_two_lines_or_cells_do_not_make_one_number(tmp_path: Path, body: str, quote: str) -> None:
    assert _answer(tmp_path, body, quote) == _said(ONE_LINE)


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        ("| 180 | 101 |\n| 200 | 105 |", "180\t101\n200\t105"),
        ("| 180 | 101 |\n| 200 | 105 |", "| 180 | 101 |\n| 200 | 105 |"),
        ("| 180 | 101 |\n| 200 | 105 |", "101"),
        # A decimal and a name of letters and figures go on in no other number.
        ("| 39,70 | 100,61 | 748,92 |", "39,70 100,61 748,92"),
        ("| C1 | 100 kg |", "C1 100 kg"),
        ("| Metakolin | 51-84-3 | 200-128-9 |", "Metakolin 51-84-3 200-128-9"),
        ("Merking, jf. § 20\n\na. Varedeklarasjon", "Merking, jf. § 20"),
        ("Merking, jf. § 20\n\na. Varedeklarasjon", "Merking, jf. § 20\na."),
        ("Merking, jf. § 20\n\na. Varedeklarasjon", "Merking, jf. § 20\n\na. Varedeklarasjon"),
        ("Etter §§ 7 og 8\n\nB. Fordeler", "§§ 7 og 8"),
        ("Etter § 5\n\ni loven", "Etter § 5 i loven"),
        ("Bank, jf. § 2-9\n\ne-pengeforetak", "Bank, jf. § 2-9 e-pengeforetak"),
        ("Etter § 5\n\nKongen", "Etter § 5 Kongen"),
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
}


@pytest.mark.parametrize("quote", LONG_QUOTES.values(), ids=LONG_QUOTES)
def test_a_very_long_quotation_is_answered_at_once(tmp_path: Path, quote: str) -> None:
    _answer(tmp_path, f"Fradrag gis etter {LINK}. " * 200, "a")
    reader = CorpusReader(tmp_path)

    start = time.process_time()
    answer = reader.verify_quote(SLUG, "1", quote)

    assert time.process_time() - start < 3
    assert answer["verified"] is False


def test_a_section_with_a_line_of_numbers_is_read_at_once(tmp_path: Path) -> None:
    _answer(tmp_path, "1.  " * 26 + "a", "a")
    reader = CorpusReader(tmp_path)

    start = time.process_time()
    answer = reader.verify_quote(SLUG, "1", "ord")

    assert time.process_time() - start < 3
    assert answer == _said(NOT_FOUND)


@pytest.mark.parametrize("quote", ["a", "ab a", "9", "a\u00ad"])
def test_a_quotation_that_is_cut_many_times_is_answered_at_once(tmp_path: Path, quote: str) -> None:
    body = "ab ab 19 " * 20_000
    _answer(tmp_path, body, "ord")
    reader = CorpusReader(tmp_path)

    start = time.process_time()
    answer = reader.verify_quote(SLUG, "1", quote)

    assert time.process_time() - start < 5
    assert answer == _said(CUT)
