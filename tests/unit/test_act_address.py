"""An address of lovspor.no in a citation, read as the act and the ``§`` that it names."""

import pytest

from lovspor.act_address import AGAIN, with_addresses_read
from lovspor.citation_check import MAX_CITATION_CHARS

STATES = [
    {"arveloven", "trafikkregler", "anskaffelsesforskriften-foa"},
    {"svalbardtraktaten", "stortingets-forretningsorden", "tolltariffen-2026"},
]


@pytest.mark.parametrize(
    ("citation", "read"),
    [
        ("https://lovspor.no/lov/arveloven/", "arveloven"),
        ("https://lovspor.no/lov/arveloven", "arveloven"),
        ("http://www.lovspor.no/forskrift/teknisk-forskrift-tek17/", "teknisk-forskrift-tek17"),
        ("lovspor.no/lov/arveloven § 5", "arveloven § 5"),
        ("<https://lovspor.no/lov/arveloven/> § 5", "arveloven § 5"),
        ("https://lovspor.no/lov/arveloven/paragraf/5/", "arveloven § 5"),
        ("https://lovspor.no/lov/nav-loven/paragraf/14a/", "nav-loven § 14a"),
        ("https://lovspor.no/lov/arveloven/#paragraf-14-9", "arveloven § 14-9"),
        ("https://lovspor.no/lov/arveloven/?utm_source=chatgpt.com#paragraf-5", "arveloven § 5"),
        ("https://lovspor.no/forskrift/sassen-bünsow-land/", "sassen-bünsow-land"),
        # As a browser copies it.
        ("https://lovspor.no/lov/arbeidsmilj%C3%B8loven-aml/", "arbeidsmiljøloven-aml"),
        # Behind the name of its link, with a title or without.
        ("[avtalen § 5](https://lovspor.no/lov/arveloven/)", "avtalen § 5 arveloven"),
        ('[arv](https://lovspor.no/lov/arveloven/ "Arveloven") § 5', "arv arveloven § 5"),
        ("[](https://lovspor.no/lov/arveloven/) § 5", "arveloven § 5"),
        # A name of an act is one name together with the slug.
        ("[skifteloven](https://lovspor.no/lov/arveloven/) § 5", "«skifteloven arveloven» § 5"),
        (
            "[skifteloven](https://lovspor.no/lov/arveloven/paragraf/5/)",
            "«skifteloven arveloven» § 5",
        ),
        ("[aml.](https://lovspor.no/lov/arveloven/) § 5", "«aml. arveloven» § 5"),
        (
            "[Lov om skifte [skifteloven]](https://lovspor.no/lov/arveloven/) § 5",
            "«Lov om skifte [skifteloven] arveloven» § 5",
        ),
        # One that does not look like an act is told by its slug, if it is no ordinary word.
        (
            "[se Svalbardtraktaten](https://lovspor.no/lov/arveloven/) § 5",
            "«se Svalbardtraktaten arveloven» § 5",
        ),
        (
            "[Stortingets forretningsorden](https://lovspor.no/lov/arveloven/) § 5",
            "«Stortingets forretningsorden arveloven» § 5",
        ),
        (
            "[nye trafikkregler](https://lovspor.no/lov/arveloven/) § 5",
            "nye trafikkregler arveloven § 5",
        ),
        ("[Trafikkregler](https://lovspor.no/lov/arveloven/) § 5", "Trafikkregler arveloven § 5"),
        ("[Se loven](https://lovspor.no/lov/arveloven/) § 5", "Se loven arveloven § 5"),
        (
            "[den nye Svalbardtraktaten](https://lovspor.no/lov/arveloven/) § 5",
            "«den nye Svalbardtraktaten arveloven» § 5",
        ),
        ("[Tolltariffen](https://lovspor.no/lov/arveloven/) § 5", "«Tolltariffen arveloven» § 5"),
        ("[foa.](https://lovspor.no/lov/arveloven/) § 5", "«foa. arveloven» § 5"),
        ("[Arv mv.](https://lovspor.no/lov/arveloven/) § 5", "Arv mv. arveloven § 5"),
        ("[Lov om skifte](https://lovspor.no/lov/arveloven/) § 5", "«Lov om skifte arveloven» § 5"),
        (
            "[§ 5 i skifteloven](https://lovspor.no/lov/arveloven/)",
            "arveloven | «§ 5 i skifteloven arveloven»",
        ),
        # Where it has two, both are read.
        ("https://lovspor.no/lov/arveloven/paragraf/5/#paragraf-7", "arveloven § 5 § 7"),
        # The same in HTML.
        (
            "<a href=https://lovspor.no/lov/arveloven/paragraf/5/><b>Arv</b></a>",
            "<b>Arv</b> arveloven § 5",
        ),
        (
            '<a href="https://lovspor.no/lov/a/">x</a>, <a href="https://lovspor.no/lov/b/">y</a>',
            "x a , y b",
        ),
        ("[100 %C3](https://lovspor.no/lov/arveloven/)", "100 %C3 arveloven"),
        # The name of the site says nothing, the one of another page is a word like any other.
        ("§ 5 ([lovspor.no](https://lovspor.no/lov/arveloven/))", "§ 5 ( arveloven )"),
        ("[ www.Lovspor.no ](https://lovspor.no/lov/arveloven/) § 5", "arveloven § 5"),
        ("[lovdata.no](https://lovspor.no/lov/arveloven/) § 5", "lovdata.no arveloven § 5"),
        ("[(jf.sktl.)](https://lovspor.no/lov/arveloven/) § 5", "«(jf.sktl.) arveloven» § 5"),
        (
            "[lovspor.no/lov/skifteloven](https://lovspor.no/lov/arveloven/) § 5",
            "«skifteloven arveloven» § 5",
        ),
        # Its signs are those of the sentence.
        ("(https://lovspor.no/lov/arveloven/) § 5", "( arveloven ) § 5"),
        ("se https://lovspor.no/lov/arveloven. § 5", "se arveloven . § 5"),
        ("https://lovspor.no/lov/a/, https://lovspor.no/lov/b/", "a , b"),
    ],
)
def test_an_address_is_read_as_the_act_and_the_section_that_it_names(
    citation: str, read: str
) -> None:
    assert " ".join(with_addresses_read(citation, STATES).split()) == read


@pytest.mark.parametrize(
    ("link", "behind", "read"),
    [
        ("[§ 5](https://lovspor.no/lov/arveloven/)", "", "arveloven § 5"),
        ("[§ 5](https://lovspor.no/lov/arveloven)", " ikke", "arveloven § 5 ikke"),
        ("[§ 5]( https://lovspor.no/lov/arveloven/ )", ", ikke", "arveloven § 5, ikke"),
        ("[§ 5](<https://lovspor.no/lov/arveloven/>)", "", "arveloven § 5"),
        ("[§ 5 nr. 2](https://lovspor.no/lov/arveloven/)", "", "arveloven § 5 nr. 2"),
        ("[**§ 5**](https://lovspor.no/lov/arveloven/)", "", "arveloven **§ 5**"),
        ("[<b>§ 5</b>](https://lovspor.no/lov/arveloven/)", "", "arveloven <b>§ 5</b>"),
        ("[[§ 5]](https://lovspor.no/lov/arveloven/)", "", "arveloven [§ 5]"),
        ("[paragraf 5](https://lovspor.no/lov/arveloven/)", "", "arveloven paragraf 5"),
        ('<a href="https://lovspor.no/lov/arveloven/">§ 5</a>', "", "arveloven § 5"),
        # What names an act there stands beside the § like in any other citation.
        ("[§ 5](https://lovspor.no/lov/arveloven/)", " skifteloven", "arveloven § 5 skifteloven"),
        ("[§ 5](https://lovspor.no/lov/arveloven/)", " (sktl.)", "arveloven § 5 (sktl.)"),
        ("[§ 5](https://lovspor.no/lov/arveloven/)", ". Ny linje", "arveloven § 5. Ny linje"),
        # Words that say of what the § is one stand beside the § alone.
        ("[§ 5](https://lovspor.no/lov/arveloven/)", " i avtalen", "arveloven | § 5 i avtalen"),
        ("[§ 5](https://lovspor.no/lov/arveloven/)", " of the Act", "arveloven | § 5 of the Act"),
        (
            "[§ 5](https://lovspor.no/lov/arveloven/)",
            " (1) nr. 2, i avtalen",
            "arveloven | § 5 (1) nr. 2, i avtalen",
        ),
        (
            "[§ 5](https://lovspor.no/lov/arveloven/)",
            " første ledd <i>av avtalen</i>",
            "arveloven | § 5 første ledd <i>av avtalen</i>",
        ),
        (
            "<A class='x' HREF = 'https://lovspor.no/lov/arveloven/' id=x>§ 5</A >",
            ", til avtalen",
            "arveloven | § 5, til avtalen",
        ),
        (
            "[§ 5](https://lovspor.no/lov/arveloven/)",
            " første ledd. I avtalen",
            "arveloven § 5 første ledd. I avtalen",
        ),
        (
            "[§ 5](https://lovspor.no/lov/arveloven/)",
            " jf. avtalen",
            "arveloven § 5 jf. avtalen",
        ),
    ],
)
def test_a_link_that_is_a_section_is_read_with_each_side_of_it(
    link: str, behind: str, read: str
) -> None:
    """``skifteloven [§ 5](address) (arveloven)``: the act of the address would part the ``§``
    from one of the two."""
    first, *again = with_addresses_read(f"Etter avtalen {link}{behind}", STATES).split(AGAIN)
    name = read.removeprefix("arveloven").removeprefix(" |").strip().removesuffix(behind.strip())
    assert " ".join(first.split()) == f"Etter avtalen {name.rstrip(' ,.')} i arveloven"
    assert [" ".join(text.split()) for text in again] == [read]


def test_the_section_in_the_address_is_read_with_each_side_too() -> None:
    both = with_addresses_read("[§ 5](https://lovspor.no/lov/arveloven/paragraf/7/) ikke", STATES)
    assert both.split(AGAIN) == ["§ 5 i arveloven § 7 ", " arveloven § 7 § 5 ikke"]


def test_no_citation_parts_its_own_readings() -> None:
    assert with_addresses_read(f"avtalen {AGAIN} § 5", STATES) == "avtalen   § 5"


@pytest.mark.parametrize(
    "citation",
    [
        "arveloven § 5",
        "[arveloven](https://lovdata.no/lov/2019-06-14-21) § 5",
        "https://example.org/lov/arveloven/ § 5",
        "https://lovspor.no/lov/",
        "https://lovspor.no/en/ § 5",
        "https://notlovspor.no/lov/arveloven/ § 5",
        "https://example.org/lovspor.no/lov/arveloven/ § 5",
        "https://example.org/?u=https://lovspor.no/lov/arveloven/",
        # Of a link nothing is left out: it has the § in no form that the site has.
        "[arveloven § 5](https://lovspor.no/lov/arveloven/§7)",
        "[arveloven § 5](https://lovspor.no/lov/arveloven/kapittel/2/)",
        "[arveloven § 5](https://lovspor.no/lov/arveloven/?paragraf=7)",
        "[arveloven § 5]",
        '<a href="https://example.org/arveloven/">§ 5</a>',
        '<a title="https://lovspor.no/">arveloven § 5</a>',
    ],
)
def test_any_other_text_stays_as_it_is(citation: str) -> None:
    assert with_addresses_read(citation, STATES) == citation


@pytest.mark.parametrize(
    "filler",
    [
        "[",
        "[a](",
        "lovspor.no/lov/a",
        "https://",
        "%C3",
        "<a href=",
        "<a href=lovspor.no/>",
        "[§ 5](lovspor.no/lov/a)",
    ],
)
def test_the_longest_citation_is_read_in_one_go(filler: str) -> None:
    citation = (filler * MAX_CITATION_CHARS)[:MAX_CITATION_CHARS]
    assert len(with_addresses_read(citation, STATES)) <= 2 * MAX_CITATION_CHARS
