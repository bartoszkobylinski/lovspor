"""#1196 Stage B: the text rules of ADR-0020 Addendum 1, rule 2 (forms) and the replacement.

Only the listed old forms are replaced, character for character, as whole words. Another
capital, inflection or alias is an unlisted form, found by the closed stem scan the addendum
accepts for these five pairs (``friskol``, ``frittst``). A pair list with no accepted closed
scan has none, so it is never applied.
"""

import pytest

from lovspor.legaltime import actwide_scan as scan

INTRO = (
    "I følgende lover skal «friskolelova» erstattes med «privatskolelova», «lov 4. juli 2003 nr. 84"
    " om frittståande skolar» med «lov 4. juli 2003 nr. 84 om private skolar med rett til"
    " statstilskot (privatskolelova)», «friskolelovas» med «privatskolelovas», «frittstående"
    " skoler» med «skoler godkjent etter privatskolelova» og «friskolar» med «skolar godkjent"
    " etter privatskolelova»:"
)
PAIRS = scan.pairs(INTRO)
STEMS = scan.closed_scan(PAIRS)


def test_the_five_pairs_are_read_in_order() -> None:
    assert PAIRS == (
        ("friskolelova", "privatskolelova"),
        (
            "lov 4. juli 2003 nr. 84 om frittståande skolar",
            "lov 4. juli 2003 nr. 84 om private skolar med rett til statstilskot (privatskolelova)",
        ),
        ("friskolelovas", "privatskolelovas"),
        ("frittstående skoler", "skoler godkjent etter privatskolelova"),
        ("friskolar", "skolar godkjent etter privatskolelova"),
    )


def test_the_accepted_closed_scan_belongs_to_exactly_these_pairs() -> None:
    assert STEMS == ("friskol", "frittst")
    assert scan.closed_scan(PAIRS[:4]) is None
    assert scan.closed_scan((("friskolelova", "privatskolelova"),)) is None
    assert scan.closed_scan((*PAIRS[:4], ("friskolar", "skolar"))) is None


def test_an_unreadable_intro_has_no_pairs() -> None:
    assert scan.pairs("I følgende lover skal «friskolelova» erstattes med:") == ()
    assert scan.pairs("I følgende lover skal ordet endres:") == ()


def _hits(text: str) -> scan.Hits:
    assert STEMS is not None
    return scan.scan(text, PAIRS, STEMS)


def test_each_listed_form_is_counted_as_a_whole_word() -> None:
    hits = _hits("Etter friskolelova og friskolelovas § 2, jf. friskolar og frittstående skoler.")
    assert hits.listed == (1, 0, 1, 1, 1)
    assert hits.unlisted == ()
    assert hits.quoted == 0


def test_the_long_form_is_one_occurrence_and_accounts_for_its_stem() -> None:
    hits = _hits("Etter lov 4. juli 2003 nr. 84 om frittståande skolar gjeld dette.")
    assert hits.listed == (0, 1, 0, 0, 0)
    assert hits.unlisted == ()


@pytest.mark.parametrize(
    "text",
    [
        "Etter Friskolelova gjeld dette.",
        "Etter friskolelovens § 2.",
        "Ein friskole kan søkje.",
        "Lov 4. juli 2003 nr. 84 om frittståande skolar.",
        "Frittstående skoler kan søke.",
        "Etter friskolelovaen.",
    ],
)
def test_a_form_the_statute_does_not_list_is_unlisted(text: str) -> None:
    hits = _hits(text)
    assert hits.unlisted
    assert sum(hits.listed) == 0


def test_a_listed_form_inside_another_word_is_not_an_occurrence() -> None:
    hits = _hits("Ikkjefriskolelova og friskolelova2 er ingen ord her.")
    assert hits.listed == (0, 0, 0, 0, 0)
    assert len(hits.unlisted) == 2


def test_an_occurrence_inside_a_quotation_is_counted_apart() -> None:
    hits = _hits("Ordet «friskolelova» skal forstås slik, jf. friskolelova.")
    assert hits.listed == (2, 0, 0, 0, 0)
    assert hits.quoted == 1


def test_no_hit_at_all() -> None:
    assert _hits("Barnevernstenesta skal hjelpe barnet.") == scan.Hits(
        listed=(0, 0, 0, 0, 0), unlisted=(), quoted=0
    )


def test_the_replacement_is_simultaneous_and_counts_per_pair() -> None:
    text = "Etter friskolelova og lov 4. juli 2003 nr. 84 om frittståande skolar, jf. friskolar."
    replaced, counts = scan.replace(text, PAIRS)
    assert replaced == (
        "Etter privatskolelova og lov 4. juli 2003 nr. 84 om private skolar med rett til"
        " statstilskot (privatskolelova), jf. skolar godkjent etter privatskolelova."
    )
    assert counts == (1, 1, 0, 0, 1)


def test_the_replacement_never_touches_a_capitalised_or_inflected_form() -> None:
    text = "Friskolelova og friskolelovens og friskolelova."
    replaced, counts = scan.replace(text, PAIRS)
    assert replaced == "Friskolelova og friskolelovens og privatskolelova."
    assert counts == (1, 0, 0, 0, 0)


def test_the_replacement_in_markup_leaves_tags_alone() -> None:
    xml = '<span class="x" title="friskolelova">friskolelova</span> og <b>friskole</b>lova'
    replaced, counts = scan.replace(xml, PAIRS, markup=True)
    assert (
        replaced
        == '<span class="x" title="friskolelova">privatskolelova</span> og <b>friskole</b>lova'
    )
    assert counts == (1, 0, 0, 0, 0)
