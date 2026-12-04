"""#1134 rule A: a retitling untitles the act its instruction node is attributed to, and no other.

Owner ruling on #1134 (comment 7404792800). PR #1137 untitled every act of a part holding any
title-touching sentence: lti/2007/nl-20070126-003 item 9 retitles lov/1918-08-14-2 alone, yet all
of the law's 141 acts lost their titles, and so did every act whose section or chapter heading
changed. Rule A attributes per instruction node:

1. an own-title instruction untitles exactly the act it is attributed to;
2. a section, chapter or part heading change never untitles;
3. another act's title, payload and the amending law's own text never untitle;
4. fail closed: own title attributed to no single act, an unparsed title instruction, or one no
   class explains, untitles every act the law changes.

Refinements (e), A2, A+ and A2+ were rejected: the strict outcome is pinned. Each sentence is the
pinned wording cited beside it; the members around it are synthetic in the pinned shape.
"""

import re
from pathlib import Path

import pytest

from lovspor.legaltime import retitle, titles
from lovspor.legaltime import retitle_templates as templates
from lovspor.legaltime.archive import INDEX_VERSION, collect, index_archive
from lovspor.legaltime.document import Document, parse_document
from tests.unit.test_legaltime_1134_amended_act_titles import (
    SKADE,
    STRL,
    THREE,
    VOLD,
    _archive,
    _header,
    _members,
)

AMENDER = "lti/2017/nl-20170621-091.xml"
VOLD_INTRO = "I lov 20. april 2001 nr. 13 om erstatning fra staten gjøres følgende endringer:"
SKADE_INTRO = "I lov 13. juni 1969 nr. 26 om skadeserstatning gjøres følgende endringer:"
NEW_TITLE = "Lov om noe annet (annetloven)"
UTDRAG = "lov/1918-08-14-2"
TVANG = "lov/1992-06-26-86"
TIDSPART = "lov/2012-05-25-27"
KLAGE = "lov/2016-06-17-29"


def _p(text: str) -> str:
    return f'<article class="defaultP">{text}</article>'


def _l(text: str) -> str:
    return f'<article class="legalP">{text}</article>'


def _doc(*parts: tuple[str, str], changes: tuple[str, ...] = (SKADE, VOLD)) -> Document:
    """An amender of ``changes``; each part is (label, its articles' markup)."""
    head = _header("lov/2017-06-21-91", "Lov om endringer i diverse lover", "2017-06-21", changes)
    body = "".join(f'<section class="section"><h2>{n}</h2>{a}</section>' for n, a in parts)
    return parse_document((head + body + "</main></body></html>").encode(), AMENDER)


def _skade_part() -> tuple[str, str]:
    return ("II", _l(SKADE_INTRO) + _p("§ 2 skal lyde:") + _l("Ny tekst."))


def _under_vold(*articles: str) -> set[str]:
    """What a part I amending voldsoffererstatningsloven retitles, beside a part II amending
    skadeserstatningsloven."""
    return retitle.retitled_acts(_doc(("I", _l(VOLD_INTRO) + "".join(articles)), _skade_part()))


# CLASS 1: an own-title instruction untitles exactly its attributed act.


def test_an_own_title_item_untitles_its_act_only_never_the_whole_part() -> None:
    """lti/2007/nl-20070126-003 item 9: ``Lovens tittel skal lyde:`` under the intro of
    lov/1918-08-14-2; item 10 amends straffeloven in the same part and keeps its title."""
    part = (
        _p("9. I lov 14. august 1918 nr. 2 om utdrag i tvistemål og straffesaker gjøres følgende "
           "endringer:")
        + _p("Lovens tittel skal lyde:") + _p("Lov om utdrag i sivile saker og straffesaker.")
        + _p("§ 1 skal lyde:") + _l("Ny tekst.")
        + _p("10. I lov 20. mai 2005 nr. 28 om straff (straffeloven) gjøres følgende endringer:")
        + _p("§ 1 skal lyde:") + _l("Ny tekst.")
    )  # fmt: skip
    document = _doc(("", part), changes=(UTDRAG, STRL, TVANG))
    assert retitle.retitled_acts(document) == {UTDRAG}


@pytest.mark.parametrize(
    "sentence",
    [
        "Lovens tittel skal lyde:",
        "Tittelen til lova skal lyde:",
        "Tittelen på lova skal lyde:",
        "Tittelen på loven skal lyde:",
        "Lovas tittel skal lyde:",
        "Lovens tittel:",
        "Lovens korte tittel skal lyde:",
        "Lovtittelen skal lyde:",
        "Lovens navn skal endres til:",
        "Lovens navn endres til",
        f"Lovens navn endres til {NEW_TITLE}",
        "Lova sitt namn skal vere:",
        "Overskrifta til lova skal lyde:",  # lti/2001/nl-20010615-061
        "Lovens overskrift skal lyde:",  # lti/2012/nl-20121214-094
        "Ny tittel på lova skal lyde:",
        "Lova sin tittel skal lyde:",
        "1. Lovens tittel skal lyde:",
        "Tittelen skal lyde:",  # bare, its new title a law's
        "I lovens tittel endres navnet Statens Pensjonskasse til Statens pensjonskasse.",
        "Lovens tittel og § 1 skal lyde:",  # own title wins over the unit beside it
    ],
)
def test_every_pinned_own_title_wording_untitles_its_act_only(sentence: str) -> None:
    """The distinct own-title wordings of the 157 pinned class-1 sentences
    (lti/2010/nl-20101217-079 for ``I lovens tittel endres navnet``)."""
    assert _under_vold(_p(sentence), _p(NEW_TITLE)) == {VOLD}


def test_an_intro_stating_the_own_title_instruction_inline_untitles_its_act() -> None:
    """``I lov 16. juni 1989 nr. 65 om yrkesskadeforsikring skal lovens tittel lyde:``."""
    part = _p("I lov 20. april 2001 nr. 13 om erstatning fra staten skal lovens tittel lyde:")
    document = _doc(("I", part + _p(NEW_TITLE)), _skade_part())
    assert retitle.retitled_acts(document) == {VOLD}


def test_a_bare_new_title_whose_payload_is_a_law_title_is_own_title() -> None:
    """lti/2006/nl-20061124-063 part I: ``Ny tittel skal lyde:`` with a lowercase law title."""
    payload = _p("lov 20. april 2001 nr. 13 om erstatning fra staten (voldsloven)")
    assert _under_vold(_p("Ny tittel skal lyde:"), payload) == {VOLD}


# CLASS 2: a section, chapter or part heading change never untitles.


@pytest.mark.parametrize(
    "sentence",
    [
        "§ 5 overskriften skal lyde:",
        "Overskriften til § 2-3 skal lyde:",
        "Ny tittel på kapittel 9 a skal lyde:",  # lti/2008/nl-20080307-005
        "Kapittel 2 får tittelen: Institusjonens ledelse",  # lti/2002/nl-20020628-062
        "§ 2-6 får tittelen: Styre og daglig leder",  # lti/2001/nl-20010615-048
        "Kapitel IV overskriften skal lyde:",  # lti/2014/nl-20140620-024
        "Overskriften til lovens fjerde del skal lyde:",  # lti/2014/nl-20140620-052
        "Lovens tredje del overskriften skal lyde:",  # lti/2026/nl-20260619-048
        "§ 6-6. Overskriften og første ledd skal lyde:",  # lti/2013/nl-20130614-054
        "Tittelen i § 3 skal lyde:",
    ],
)
def test_a_heading_change_never_untitles(sentence: str) -> None:
    assert _under_vold(_p(sentence), _p("Ny overskrift")) == set()


def test_a_bare_heading_inside_a_section_block_never_untitles() -> None:
    """lti/2004/nl-20040116-004 part I: ``Overskriften skal lyde:`` after ``I § 10-3 gjøres
    følgende endringer:``, under an intro (``I lov om luftfart av 11. juni 1993 nr. 101 …``) the
    reader cannot bind."""
    part = (
        _l("I lov om luftfart av 11. juni 1993 nr. 101 (luftfartsloven) gjøres følgende endringer:")
        + _p("I § 10-3 gjøres følgende endringer:")
        + _p("Overskriften skal lyde: Om utstedelse av billett m.v.")
        + _p("Annet ledd skal lyde:") + _l("Ny tekst.")
    )  # fmt: skip
    assert retitle.retitled_acts(_doc(("I", part), changes=("lov/1993-06-11-101",))) == set()


def test_a_heading_named_in_a_substitution_location_list_never_untitles() -> None:
    """lti/2011/nl-20110826-040: ``Uttrykket «kirkegård» endres til «gravplass» i:
    Overskriften i kapittel 1 …``."""
    sentence = (
        "Uttrykket «kirkegård» endres til «gravplass» i: Overskriften i kapittel 1 § 1 første, "
        "annet og tredje ledd Overskriften i § 2 og § 2 første og annet ledd"
    )
    assert _under_vold(_p(sentence)) == set()


# CLASS 3: another act's title, payload and the law's own text never untitle.


def test_a_title_change_of_another_act_never_untitles_the_bystander() -> None:
    """One part, two intros: the own-title instruction sits under voldsoffererstatningsloven's,
    so skadeserstatningsloven, amended before it, keeps its title."""
    part = (
        _l(SKADE_INTRO) + _p("§ 3 skal lyde:") + _l("Ny tekst.")
        + _l(VOLD_INTRO) + _p("Lovens tittel skal lyde:") + _p(NEW_TITLE)
    )  # fmt: skip
    assert retitle.retitled_acts(_doc(("I", part))) == {VOLD}


def test_updating_references_to_another_act_s_title_never_untitles() -> None:
    """lti/2005/nl-20050527-031 kapittel 5 item 3."""
    sentence = (
        "3. Tilvisinga til tittelen på gjeldande skogbrukslov endrast til tittelen på den nye "
        "lova i følgjande lover: lov 20. april 2001 nr. 13 om erstatning fra staten § 2, "
        "lov 13. juni 1969 nr. 26 om skadeserstatning § 3."
    )
    assert retitle.retitled_acts(_doc(("Kapittel 5", _p(sentence)))) == set()


def test_a_new_provision_s_payload_about_a_title_never_untitles() -> None:
    provision = (
        '<article class="legalArticle" data-name="§16"><h3 class="legalArticleHeader">§ 16. '
        "Bruk av beskyttet tittel</h3>"
        + _l("(1) Bare personer med norsk advokatbevilling har rett til å benytte tittelen "
             "advokat.")
        + "</article>"
    )  # fmt: skip
    assert _under_vold(_p("Ny § 16 skal lyde:"), provision) == set()


def test_the_enacting_law_s_own_text_never_untitles() -> None:
    """lti/2023/nl-20230616-062 § 5-12 and lti/2022/nl-20220512-028 § 67: provisions of the new
    law itself, beside a part amending another act."""
    own = (
        _l("Valgmyndighetene skal kunngjøre hva som er overskriftene på valglistene og hvor "
           "listene er lagt ut.")
        + _l("(1) Den som har juridisk embetseksamen eller mastergrad i rettsvitenskap, kan "
             "bruke tittelen jurist.")
    )  # fmt: skip
    assert retitle.retitled_acts(_doc(("§ 5-12", own), _skade_part())) == set()


def test_a_title_word_in_an_inline_payload_never_untitles() -> None:
    """lti/2002/nl-20020628-062: the title word only follows ``lyde:``."""
    sentence = (
        "§ 45 nr. 1 og 2 skal lyde: Kongen bestemmer hvilke grader og yrkesutdanninger "
        "institusjonen kan gi, og hvilken tittel graden gir rett til."
    )
    assert _under_vold(_p(sentence)) == set()


# CLASS 4: what cannot be attributed untitles every act the law changes.


def test_an_own_title_attributed_to_no_act_untitles_every_act() -> None:
    """lti/2012/nl-20120622-059 part I: ``Lova sin tittel skal lyde:``, its operation attributed
    to no act."""
    part = (
        _l("I lova gjøres følgende endringer:") + _p("Lova sin tittel skal lyde:")
        + _p("Lov 21. juni 1963 nr. 23 om vegar (veglova)")
    )  # fmt: skip
    assert retitle.retitled_acts(_doc(("I", part), _skade_part())) == {SKADE, VOLD}


def test_an_own_title_the_reader_never_parsed_untitles_every_act() -> None:
    """lti/2007/nl-20071214-105 part I opens with ``Lovens tittel skal lyde:``, no intro."""
    part = (
        _p("Lovens tittel skal lyde:")
        + _p("Lov om skattlegging av personer på Jan Mayen og i Antarktis")
        + _p("§ 1 første punktum skal lyde:") + _l("Ny tekst.")
    )  # fmt: skip
    assert retitle.retitled_acts(_doc(("I", part))) == {SKADE, VOLD}


def test_an_unbound_item_changing_the_title_untitles_every_act_of_the_law() -> None:
    """lti/2020/nl-20200623-098 kapittel 5 item 7: its act is unattributed, so every act of the
    law, never only the act it cites (variant A+ rejected), and never none."""
    part = (
        _p("1. I lov 17. juni 2016 nr. 29 om godkjenning av klageorganer for forbrukersaker gjøres "
           "følgende endringer:")
        + _p("§ 1 skal lyde:") + _l("Ny tekst.")
        + _p("7. I lov 25. mai 2012 nr. 27 om avtaler om deltidsbruksrett og "
             "langtidsferieprodukter mv. endres tittelen til:")
        + _p("lov om avtaler om deltidsbruksrett og langtidsferieprodukter mv. (tidspartloven)")
    )  # fmt: skip
    document = _doc(("Kapittel 5", part), changes=(TIDSPART, KLAGE))
    assert retitle.retitled_acts(document) == {TIDSPART, KLAGE}


def test_a_bare_new_heading_without_a_unit_untitles_every_act() -> None:
    """lti/2003/nl-20030314-016 part I: ``Ny overskrift skal lyde: Ikrafttredelse.``."""
    assert _under_vold(_p("Ny overskrift skal lyde: Ikrafttredelse.")) == {SKADE, VOLD}


def test_a_named_heading_untitles_every_act_of_the_law() -> None:
    """lti/2013/nl-20130621-100 kapittel 9: ``Overskrifta Gjerdeskjøn skal lyde:`` names no
    unit; refinement (e), only its own act, was rejected."""
    articles = (_p("Overskrifta Gjerdeskjøn skal lyde:"), _p("Avgjerd om gjerdehald"))
    assert _under_vold(*articles) == {SKADE, VOLD}


def test_an_unparsed_heading_sentence_untitles_every_act_of_the_law() -> None:
    """lti/2008/nl-20080307-004 part I: straffeloven stays untitled (carve-out 4u rejected)."""
    part = (
        _l("Lov 20. mai 2005 nr. 28 om straff endres slik:")
        + _l("I den alminnelige delen fjernes alle punktum i paragrafoverskriftene, og teksten "
             "i overskriften settes i kursiv.")
        + _p("§ 3 nytt annet ledd skal lyde:") + _l("Ny tekst.")
    )  # fmt: skip
    assert retitle.retitled_acts(_doc(("I", part), changes=(STRL,))) == {STRL}


def test_a_correction_of_the_law_s_own_title_untitles_every_act() -> None:
    """lti/2009/nl-20091211-123, part Rettelser."""
    part = (
        _p("Det som er rettet er satt i kursiv.")
        + _p("Ved en inkurie ble loven kunngjort med feil nummer i lovens tittel. Lovens tittel "
             "skal lyde:")
        + _p("Lov om endringer i lov 26. mars 1999 nr. 14 om skatt av formue og inntekt")
    )  # fmt: skip
    assert retitle.retitled_acts(_doc(("Rettelser", part))) == {SKADE, VOLD}


# Through the replay: titles, index and cache.


def test_a_heading_change_keeps_the_act_s_title_through_collect(tmp_path: Path) -> None:
    """Through ``collect``: the amender stays flagged (the flag is broad), and all three acts keep
    their titles, voldsoffererstatningsloven included."""
    body = _l(VOLD_INTRO) + _p("§ 3 overskriften skal lyde:") + _p("Ny overskrift")
    raw = (
        _header("lov/2017-06-21-91", "Lov om endringer", "2017-06-21", (SKADE, VOLD))
        + f'<section class="section"><h2>I</h2>{body}</section></main></body></html>'
    ).encode()
    members = {**_members(*THREE), AMENDER: raw}
    archive = _archive(tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", members)
    assert {t.act: t.name for t in collect(STRL, [archive]).titles if t.name} == THREE
    assert {m.name: m.retitles for m in index_archive(archive).members}[AMENDER] is True


def test_the_index_flag_stays_the_broad_detector() -> None:
    """The index caches only ``mentions_retitling`` (any ``RETITLE`` match), which rule A leaves
    as it was, so INDEX_VERSION keeps its digest: attribution runs on every replay and is versioned
    by REPLAY_VERSION, never cached in the index."""
    heading = _doc(("I", _l(VOLD_INTRO) + _p("§ 3 overskriften skal lyde:") + _p("Ny.")))
    assert titles.mentions_retitling(heading) is True
    assert retitle.retitled_acts(heading) == set()
    assert f"legaltime-index-4.{titles.RETITLE_DIGEST[:12]}" == INDEX_VERSION
    assert titles.RETITLE_DIGEST[:12] == "90da887272cf"
    assert re.search(titles.RETITLE, "paragrafoverskriftene") is not None


# Review of #1141: latent fail-open paths (none occurs in the pins), each now fails closed.

KLAGE_ITEM = (
    "1. I lov 17. juni 2016 nr. 29 om godkjenning av klageorganer for forbrukersaker gjøres "
    "følgende endringer:"
)


@pytest.mark.parametrize("number", ["2. ", ""])
def test_a_title_change_citing_another_act_untitles_that_act_not_the_bound_one(number: str) -> None:
    """Class 3: ``Tittelen på lov 25. mai 2012 nr. 27 … skal lyde:`` read while
    lov/2016-06-17-29 is bound retitles tidspartloven; the bound act is a bystander."""
    part = (
        _p(KLAGE_ITEM) + _p("§ 1 skal lyde:") + _l("Ny.")
        + _p(f"{number}Tittelen på lov 25. mai 2012 nr. 27 om avtaler om deltidsbruksrett skal "
             "lyde:")
        + _p("Lov om deltidsbruk (tidspartloven)")
    )  # fmt: skip
    document = _doc(("Kapittel 5", part), changes=(TIDSPART, KLAGE))
    assert retitle.retitled_acts(document) == {TIDSPART}


def test_an_act_named_title_change_inside_another_act_s_block_untitles_the_named_act() -> None:
    sentence = "Lov 13. juni 1969 nr. 26 om skadeserstatning får tittelen: Lov om skade"
    assert _under_vold(_p("§ 3 skal lyde:"), _l("Ny."), _p(sentence)) == {SKADE}


def test_a_title_change_citing_an_act_it_cannot_resolve_untitles_every_act() -> None:
    """A date alone (no number) names no act the header proves: fail closed."""
    sentence = "Tittelen på lov 5. mai 1961 om noe skal lyde:"
    assert _under_vold(_p(sentence), _p(NEW_TITLE)) == {SKADE, VOLD}


@pytest.mark.parametrize(
    ("articles", "expected"),
    [
        ((_p("Tittelen og § 1 skal lyde:"), _p(NEW_TITLE)), {VOLD}),
        ((_p("§ 3 oppheves. Tittelen skal lyde:"), _p(NEW_TITLE)), {VOLD}),
        ((_p("Ny tittel skal lyde: Lov om noe, jf. § 2."),), {VOLD}),
        ((_p("I tittelen og i § 3 skal «erstatning» endres til «oppreisning»."),), {SKADE, VOLD}),
        ((_p("Ordet «erstatning» endres til «oppreisning» i tittelen og § 3."),), {SKADE, VOLD}),
    ],
    ids=["title-and-section", "earlier-sentence", "payload-unit", "title-and-section-terms",
         "substitution-locations"],
)  # fmt: skip
def test_a_title_no_unit_governs_is_never_a_heading(
    articles: tuple[str, ...], expected: set[str]
) -> None:
    """A unit word elsewhere in the node (another location, an earlier sentence, the new title)
    does not make ``tittelen`` a unit's heading: the act's title, or fail closed."""
    assert _under_vold(*articles) == expected


@pytest.mark.parametrize(
    ("new_title", "expected"),
    [("Om erstatning fra staten", {SKADE, VOLD}), ("Midlertidig lov om erstatning", {VOLD})],
    ids=["heading-text", "law-title"],
)
def test_a_bare_title_deep_in_a_section_block_is_never_that_section_s_heading(
    new_title: str, expected: set[str]
) -> None:
    """``Tittelen skal lyde:`` three nodes after ``§ 3 endres slik:``: not that section's heading
    for certain. A law title as its new text makes it the act's own title; otherwise it fails
    closed."""
    articles = (
        _p("§ 3 endres slik:"), _p("Første ledd skal lyde:"), _l("Ny."),
        _p("Tittelen skal lyde:"), _p(new_title),
    )  # fmt: skip
    assert _under_vold(*articles) == expected


def test_the_law_getting_a_title_inside_a_section_block_is_own_title() -> None:
    articles = (
        _p("§ 3 endres slik:"), _p("Første ledd skal lyde:"), _l("Ny."),
        _p("Loven får tittelen: Midlertidig lov om erstatning"),
    )  # fmt: skip
    assert _under_vold(*articles) == {VOLD}


def test_an_own_title_after_a_short_name_intro_never_leaves_its_act_titled() -> None:
    part = (
        _l(VOLD_INTRO) + _p("§ 3 skal lyde:") + _l("Ny.")
        + _l("I skadeserstatningsloven gjøres følgende endringer:")
        + _p("Lovens tittel skal lyde:") + _p("Lov om skadeserstatning (skl.)")
    )  # fmt: skip
    assert SKADE in retitle.retitled_acts(_doc(("I", part)))


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        (("1. I lov 20. april 2001 nr. 13 om erstatning fra staten skal tittelen lyde: "
          f"{NEW_TITLE}.",), {VOLD}),
        (("1. Tittelen i lov 20. april 2001 nr. 13 om erstatning fra staten skal lyde: "
          f"{NEW_TITLE}.",), {VOLD, STRL}),
        (("1. Lov 20. april 2001 nr. 13 om erstatning fra staten skal ha tittelen: "
          f"{NEW_TITLE}.",), {VOLD, STRL}),
        (("1. I voldsoffererstatningsloven gjøres følgende endringer:",
          "Lovens tittel skal lyde:", NEW_TITLE), {VOLD, STRL}),
    ],
    ids=["inline-intro", "title-in-lov", "lov-har-tittelen", "short-name-intro"],
)  # fmt: skip
def test_a_title_sentence_with_no_operation_beside_another_act_s_part_fails_closed(
    lines: tuple[str, ...], expected: set[str]
) -> None:
    """#1140 F1 (probe3): a title sentence yielding no operation, in a part whose operations
    belong to straffeloven, never leaves voldsoffererstatningsloven titled."""
    part = (
        "".join(_l(line) for line in lines)
        + _l("2. I lov 20. mai 2005 nr. 28 om straff gjøres følgende endringer:")
        + _l("§ 27 oppheves.")
    )
    assert retitle.retitled_acts(_doc(("I", part), changes=(VOLD, STRL))) == expected


# Second review of #1141: every title word is classified on its own and untitles nothing only
# when that is proven (allowlist); everything unproven fails closed.

EVERY = {SKADE, VOLD}
LAW_X = "Lov om X (xloven)."
OTHER = "lov/2000-05-01-3"


@pytest.mark.parametrize(
    ("articles", "expected"),
    [
        ((_p("I lovtittelen endres «staten» til «Staten»."),), {VOLD}),
        ((_p("Lovtittelen og § 1 skal lyde:"), _p(LAW_X)), {VOLD}),
        ((_p("Lovens langtittel skal lyde:"), _p(LAW_X)), EVERY),
        ((_p("§ 3 overskriften skal lyde: Formål. Lovens tittel skal lyde: Lov om X."),), EVERY),
        ((_p("Overskrifta til § 2 skal lyde: «Formål». Tittelen til lova skal lyde: «Lov om X»."),),
         EVERY),
        ((_p("Titlene skal lyde:"), _p(LAW_X)), EVERY),
        ((_p("Lovtitlene skal lyde:"), _p(LAW_X)), EVERY),
        ((_p("I § 3 gjøres følgende endringer:"), _p("Overskriften skal lyde:"),
          _p("Midlertidig lov om X.")), EVERY),
    ],
    ids=["lovtittelen-substitution", "lovtittelen-and-section", "langtittel", "own-in-tail",
         "own-after-heading", "plural", "lovtitlene", "block-heading-with-law-title"],
)  # fmt: skip
def test_every_title_word_counts_on_its_own(articles: tuple[str, ...], expected: set[str]) -> None:
    """Compounds, a second instruction inline, plurals with a law title as new text, and a block
    heading whose new text is a law title: each word is either proven or fails closed."""
    assert _under_vold(*articles) == expected


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        ("Tittelen på lov 13. juni 1969 nr. 26 og lov 1. mai 2000 nr. 3 skal lyde:",
         {*EVERY, OTHER}),
        ("Lovens tittel skal, som følge av lov 13. juni 1969 nr. 26, lyde:", EVERY),
        ("Lovens tittel skal lyde (jf. lov 13. juni 1969 nr. 26):", EVERY),
        ("Tittelen på skadeserstatningsloven skal lyde:", EVERY),
        ("Tittelen på lov 13. juni 1969 nr. 26 skal lyde:", {SKADE}),
    ],
    ids=["two-citations", "incidental-citation", "jf-citation", "unresolved-short-name",
         "one-cited-possessor"],
)  # fmt: skip
def test_a_cited_act_is_credited_only_as_the_sole_resolved_possessor(
    sentence: str, expected: set[str]
) -> None:
    assert _under_vold(_p(sentence), _p(LAW_X)) == expected


SUBSTITUTION = "I følgende lover skal «staten» endres til «Staten»:"


@pytest.mark.parametrize(
    "articles",
    [
        (_p(SUBSTITUTION), _p("1. Lov 13. juni 1969 nr. 26 om skadeserstatning tittelen og § 3"),
         _p("2. Lov 20. april 2001 nr. 13 om erstatning fra staten § 4")),
        (_p(SUBSTITUTION), _p("1. Lov 13. juni 1969 nr. 26 om skadeserstatning § 3 og tittelen")),
        (_p(SUBSTITUTION), _p("1. Lov 13. juni 1969 nr. 26 om skadeserstatning: tittelen")),
        (_p("I følgende bestemmelser endres «staten» til «Staten»:"), _p("tittelen, § 1 og § 3.")),
        (_p("I følgende bestemmelser endres «staten» til «Staten»:"),
         _p("lovtittelen, § 1 og § 3.")),
    ],
    ids=["item-title-and-section", "item-section-and-title", "item-title-only",
         "locations-title", "locations-lovtittelen"],
)  # fmt: skip
def test_a_title_in_a_substitution_list_fails_closed(articles: tuple[str, ...]) -> None:
    assert retitle.retitled_acts(_doc(("I", "".join(articles)), _skade_part())) == EVERY


# Owner decision 2026-12-04 (#1134): a closed template list. A title word untitles nothing only
# when its whole clause matches one template; review of 64d4f2a2 (review-1141c) cases first.

LAW = "Lov om X."


@pytest.mark.parametrize(
    ("articles", "expected"),
    [
        ((_p("Lovens navn skal lyde:"), _p(LAW)), {VOLD}),
        ((_p("Lovens navn endres til «Lov om X»."),), {VOLD}),
        ((_p("Lova sitt namn skal lyde:"), _p(LAW)), {VOLD}),
        ((_p("Overskriften i loven skal lyde:"), _p(LAW)), {VOLD}),
        ((_p("Overskrifta i lova skal lyde:"), _p(LAW)), {VOLD}),
        ((_p("Overskriften i lov 13. juni 1969 nr. 26 skal lyde:"), _p(LAW)), {SKADE}),
        ((_p("I lov 13. juni 1969 nr. 26 skal tittelen lyde:"), _p(LAW)), {SKADE}),
        ((_p("I lov 13. juni 1969 nr. 26 får tittelen ny ordlyd:"), _p(LAW)), {SKADE}),
        ((_p("Tilvisinga til tittelen i § 2 vert endra. Lovens tittel skal lyde: Lov om X."),),
         {VOLD}),
        ((_p("Henvisningen til tittelen i § 2 endres, og lovens tittel skal lyde: Lov om X."),),
         {VOLD}),
        ((_p("Overskriften og § 1 skal lyde:"), _p("Om erstatning fra staten"), _p("§ 1 Formål")),
         EVERY),
        ((_p("Overskriften til skadeserstatningsloven og § 3 skal lyde:"), _p("Om skade"),
          _p("§ 3 Ny")), EVERY),
        ((_p("Titlene til lovene skal lyde:"), _p("1. Lov om X."), _p("2. Lov om Y.")), EVERY),
        ((_p("Titlane på lovene vert endra slik:"),
          _p("1. Lov 13. juni 1969 nr. 26 skal hete Lov om X.")), EVERY),
        ((_p("§ 3 skal lyde:"), _p("§ 3 Formål"), _p("Tittelen skal være «Lov om X».")), EVERY),
        ((_p("§ 3 skal lyde:"), _p("§ 3 Formål"), _p("Ny tittel: Lov om X.")), EVERY),
        ((_p("§ 3 skal lyde:"), _p("§ 3 Formål"), _p("Tittelen blir «Lov om X».")), EVERY),
        ((_p("Tittelen skal være «Lov om X»."),), EVERY),
        ((_p("Ny tittel: Lov om X."),), EVERY),
        ((_p("9. tittelen skal lyde:"), _p(LAW)), {VOLD}),
        ((_p("I lovens tittel og romertall I endres «a» til «b»."),), {VOLD}),
        ((_p("Hovedoverskriften skal lyde:"), _p(LAW)), EVERY),
        ((_p("Undertittelen skal lyde:"), _p(LAW)), EVERY),
        ((_p("Tittelen i del II skal lyde:"), _p("Om X.")), set()),
        ((_p("Kapittel 2 får ny tittel. Tittelen skal lyde: Lov om X."),), {VOLD}),
        ((_p("I § 3 tittelen og tittelen på lova endres «a» til «b»."),), {VOLD}),
        ((_p("Noten under tittelen og lovens tittel skal lyde:"), _p(LAW)), {VOLD}),
    ],
    ids=["navn", "navn-inline", "namn", "overskriften-i-loven", "overskrifta-i-lova",
         "overskriften-i-cited-lov", "i-lov-skal-tittelen", "i-lov-far-tittelen",
         "reference-and-own", "henvisning-and-own", "overskriften-og-section",
         "short-name-overskrift", "titlene-numbered", "titlane-vert-endra",
         "continuation-skal-vaere", "continuation-ny-tittel", "continuation-blir",
         "prose-skal-vaere", "prose-ny-tittel", "item-lowercase", "romertall-and-own",
         "hovedoverskrift", "undertittel", "tittelen-i-del", "chapter-then-own",
         "section-and-law-title", "note-and-own"],
)  # fmt: skip
def test_a_title_word_outside_the_template_list_never_untitles_nothing(
    articles: tuple[str, ...], expected: set[str]
) -> None:
    """review-1141c: each wording is either a proven own title (one act), a template, or fails
    closed; none of them leaves the retitled act titled."""
    assert _under_vold(*articles) == expected


@pytest.mark.parametrize(
    "clause",
    [
        "§ 66 overskriften skal lyde:",  # lti/2021/nl-20210611-072
        "Overskriften til § 2-3 skal lyde:",  # lti/2001/nl-20010615-043
        "Overskriften til kapittel 5 skal lyde:",  # lti/2001/nl-20010601-028
        "Kapittel 4 overskriften skal lyde:",  # lti/2006/nl-20060616-020
        "§ 2a-3 ny overskrift skal lyde:",  # lti/2003/nl-20030620-043
        "I § 5 skal overskriften lyde:",  # lti/2001/nl-20011221-117
        "§ 2-6 får tittelen:",  # lti/2001/nl-20010615-048
        "Nåværende § 2-2 blir ny § 2-7 som får tittelen:",  # lti/2001/nl-20010615-048
        "I kapittel 3 får § 3-1 tittelen: Andelseiernes rådighet og ansvar",  # same
        "§ 6-70 med deloverskrift skal lyde:",  # lti/2005/nl-20051209-113
        "Ny avsnittoverskrift foran ny § 11a skal lyde:",  # lti/2005/nl-20050617-097
        "Overskriften til fjerde kapittel skal lyde:",  # lti/2002/nl-20020830-067
        "Overskrifta romertall I vert oppheva.",  # lti/2006/nl-20060630-060
        "Avgiftsmyndigheten blir kapittel IV med samme overskrift.",  # lti/2005/nl-20050617-067
        "§§ 14-1 til 14-6 samt overskriften Utlegg oppheves.",  # lti/2025/nl-20250425-012
        "Overskriften til avsnitt IV i kapittel 14 flyttes til etter § 14-17.",  # 2026-040
        "Underoverskriften til kapittel 15 I Omsetningsoppgaven oppheves.",  # 2016-014
        "I kapittel 12 oppheves avsnittsoverskriften «I. Virksomhetskrav for regulerte markeder».",
        "Avsnittets tittel skal lyde:",  # lti/2001/nl-20010615-041
        "Noten under tittelen første punktum skal lyde:",  # lti/2004/nl-20041203-075
        "5-8 overskriften skal lyde:",  # lti/2011/nl-20110624-030, the § left out
        "I § 20 overskriften, § 20 tredje ledd første punktum, § 21 tredje ledd og § 22 nr. 1"
        " første ledd skal ordet «uførepensjon» erstattes med ordet «uføretrygd».",  # 2014-024
    ],
)  # fmt: skip
def test_every_heading_template_is_a_pinned_shape(clause: str) -> None:
    assert templates.instruction(clause)


@pytest.mark.parametrize(
    "clause",
    [
        "Tittelen i § 3 og lovens tittel skal lyde:",
        "Hovedoverskriften skal lyde:",
        "Overskriften og § 1 skal lyde:",
        "§ 3 overskriften skal lyde: Formål. Lovens tittel skal lyde:",
        "Overskriften til skadeserstatningsloven og § 3 skal lyde:",
    ],
)
def test_a_clause_beside_a_template_matches_none(clause: str) -> None:
    assert not templates.instruction(clause)


def test_a_location_list_is_read_word_by_word_and_every_heading_is_governed() -> None:
    """lti/2005/nl-20050617-094 and lti/2022/nl-20220218-005: long lists, linear time."""
    pinned = (
        "§§ 6-2 første ledd, 6-3 første ledd, 13-5 åttende ledd og niende ledd første punktum,"
        " 14-9 overskriften og 14-9 tredje ledd."
    )
    assert templates.locations(pinned)
    assert templates.locations(", ".join(["§ 3-5 overskriften, første ledd"] * 400))
    assert not templates.locations("§ 3 og tittelen")
    assert not templates.locations("tittelen og § 3")


@pytest.mark.parametrize(
    "clause",
    [
        "Bruk av beskyttet tittel",  # lti/2001/nl-20010615-075
        "(1) Den som har juridisk embetseksamen eller mastergrad i rettsvitenskap, kan bruke"
        " tittelen jurist.",  # lti/2022/nl-20220512-028
        "Valgmyndighetene skal kunngjøre hva som er overskriftene på valglistene og hvor"
        " listene er lagt ut.",  # lti/2023/nl-20230616-062
    ],
)
def test_the_enacting_law_s_prose_about_professional_titles_is_a_template(clause: str) -> None:
    assert templates.new_text(clause)
