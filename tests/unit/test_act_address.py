"""An address of lovspor.no in a citation, read as the act and the ``§`` that it names."""

import pytest

from lovspor.act_address import with_addresses_read
from lovspor.citation_check import MAX_CITATION_CHARS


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
        (
            "[§ 14-9](https://lovspor.no/lov/arbeidsmiljøloven-aml)",
            "§ 14-9 i arbeidsmiljøloven-aml",
        ),
        ("[§ 5](https://lovspor.no/lov/arveloven/paragraf/5/)", "§ 5 i arveloven § 5"),
        ("[avtalen § 5](https://lovspor.no/lov/arveloven/)", "avtalen § 5 arveloven"),
        ('[arv](https://lovspor.no/lov/arveloven/ "Arveloven") § 5', "arv arveloven § 5"),
        ("[](https://lovspor.no/lov/arveloven/) § 5", "arveloven § 5"),
        ("[§ 5]( https://lovspor.no/lov/arveloven/ )", "§ 5 i arveloven"),
        ("[**§ 5**](https://lovspor.no/lov/arveloven/)", "**§ 5** i arveloven"),
        ("[paragraf 5](https://lovspor.no/lov/arveloven/)", "paragraf 5 i arveloven"),
        # A name of an act, and what the words behind the link say of the §, stay apart from it.
        ("[skifteloven](https://lovspor.no/lov/arveloven/) § 5", "«skifteloven arveloven» § 5"),
        (
            "[skifteloven](https://lovspor.no/lov/arveloven/paragraf/5/)",
            "«skifteloven arveloven» § 5",
        ),
        ("[aml.](https://lovspor.no/lov/arveloven/) § 5", "«aml. arveloven» § 5"),
        ("[Lov om skifte](https://lovspor.no/lov/arveloven/) § 5", "«Lov om skifte arveloven» § 5"),
        (
            "[§ 5 i skifteloven](https://lovspor.no/lov/arveloven/)",
            "arveloven | «§ 5 i skifteloven arveloven»",
        ),
        ("[§ 5](https://lovspor.no/lov/arveloven/) i avtalen", "arveloven | § 5 i avtalen"),
        (
            "[§ 5](https://lovspor.no/lov/arveloven/paragraf/5/) i avtalen",
            "arveloven § 5 | § 5 i avtalen",
        ),
        (
            "[§ 5](https://lovspor.no/lov/arveloven/) (1) nr. 2, i avtalen",
            "arveloven | § 5 (1) nr. 2, i avtalen",
        ),
        ("[§ 5](https://lovspor.no/lov/arveloven/) skifteloven", "arveloven § 5 skifteloven"),
        ("[§ 5](https://lovspor.no/lov/arveloven/), **sktl.**", "arveloven § 5, **sktl.**"),
        (
            "[§ 5](https://lovspor.no/lov/arveloven/) (lov om skifte)",
            "arveloven § 5 (lov om skifte)",
        ),
        (
            "[§ 5](https://lovspor.no/lov/arveloven/) første ledd om skifteloven",
            "§ 5 i arveloven første ledd om skifteloven",
        ),
        ("[§ 5](https://lovspor.no/lov/arveloven/). Skifteloven", "§ 5 i arveloven . Skifteloven"),
        ("[§ 5](https://lovspor.no/lov/arveloven/) jf. sktl.", "§ 5 i arveloven jf. sktl."),
        # Where it has two, both are read.
        ("https://lovspor.no/lov/arveloven/paragraf/5/#paragraf-7", "arveloven § 5 § 7"),
        # The same in HTML.
        ('<a href="https://lovspor.no/lov/arveloven/">§ 5</a>', "§ 5 i arveloven"),
        (
            "<A class='x' HREF = 'https://lovspor.no/lov/arveloven/' id=x>§ 5</A > i avtalen",
            "arveloven | § 5 i avtalen",
        ),
        (
            "<a href=https://lovspor.no/lov/arveloven/paragraf/5/><b>Arv</b></a>",
            "<b>Arv</b> arveloven § 5",
        ),
        (
            '<a href="https://lovspor.no/lov/a/">x</a>, <a href="https://lovspor.no/lov/b/">y</a>',
            "x a , y b",
        ),
        ("[§ 5](<https://lovspor.no/lov/arveloven/>)", "§ 5 i arveloven"),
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
    assert " ".join(with_addresses_read(citation).split()) == read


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
    assert with_addresses_read(citation) == citation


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
    ],
)
def test_the_longest_citation_is_read_in_one_go(filler: str) -> None:
    citation = (filler * MAX_CITATION_CHARS)[:MAX_CITATION_CHARS]
    assert len(with_addresses_read(citation)) <= 2 * MAX_CITATION_CHARS
