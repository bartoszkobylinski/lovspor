"""#1134 closed template list (owner decision 2026-12-04, recorded on #1134).

A title word untitles nothing only when its whole clause matches one template of
``retitle_templates``, each a shape seen in the pinned members. Reviews of 64d4f2a2
(review-1141c) and 676b8f93 (review-1141d) supplied the cases; the members around each
sentence are synthetic, from ``test_legaltime_1134_retitle_attribution``.
"""

import re

import pytest

from lovspor.legaltime import retitle
from lovspor.legaltime import retitle_templates as templates
from lovspor.legaltime.retitle_prose import PINNED_PROSE, PINNED_SENTENCES
from tests.unit.test_legaltime_1134_amended_act_titles import SKADE, VOLD
from tests.unit.test_legaltime_1134_retitle_attribution import (
    EVERY,
    _doc,
    _p,
    _skade_part,
    _under_vold,
)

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
        "§ 16. Bruk av beskyttet tittel",  # lti/2001/nl-20010615-075
        "(1) Den som har juridisk embetseksamen eller mastergrad i rettsvitenskap, kan bruke"
        " tittelen jurist.",  # lti/2022/nl-20220512-028
        "Valgmyndighetene skal kunngjøre hva som er overskriftene på valglistene og hvor"
        " listene er lagt ut.",  # lti/2023/nl-20230616-062
    ],
)
def test_the_enacting_law_s_prose_about_professional_titles_is_a_template(clause: str) -> None:
    assert templates.new_text(clause)


# Review of 676b8f93 (review-1141d): three proof templates that kept a title change inert.


@pytest.mark.parametrize(
    "articles",
    [
        (_p("Betegnelsen «a» endres i følgende paragrafer til «b»: § 3, i tittelen og § 5."),),
        (_p("I § 5, i tittelen og § 7 skal ordet «a» erstattes med ordet «b»."),),
        (_p("Ordet «a» endres til «b» i følgende bestemmelser:"), _p("§ 3, i tittelen og § 5")),
        (_p("Betegnelsen «a» endres i følgende paragrafer til «b»: §§ 3 og 4 i tittelen."),),
        (_p("Ordet «a» endres til «b» i følgende bestemmelser:"), _p("tittelen og § 5")),
        (_p("Betegnelsen «a» endres i følgende paragrafer til «b»: tittelen og § 3."),),
        (_p("§ 5 i tittelen skal lyde:"), _p("Formål")),
    ],
    ids=["comma-i-tittelen", "i-section-i-tittelen", "listed-i-tittelen", "sections-i-tittelen",
         "control-listed", "control-locations", "section-letter-i"],
)  # fmt: skip
def test_the_preposition_i_is_never_a_section_letter(articles: tuple[str, ...]) -> None:
    """F1: "i tittelen" is the act's own title, never a heading of the § before it."""
    assert _under_vold(*articles) == EVERY


def test_a_section_letter_still_attaches_to_its_number() -> None:
    assert templates.locations("§ 52 a overskriften og § 52 b første ledd")
    assert templates.locations("§ 3 bokstav a, e og f og § 4 overskriften")


REFERENCE_HEAD = (
    "Tilvisinga til tittelen på gjeldande lov endrast til tittelen på den nye lova i følgjande"
    " lover:"
)


@pytest.mark.parametrize(
    "tail",
    [
        " lov 20. april 2001 nr. 13. Lovens tittel skal lyde: Annetloven.",
        "\nOg tittelen på lov 20. april 2001 nr. 13 skal lyde: Annetloven.",
    ],
)
def test_the_reference_template_accepts_only_a_list_of_laws_after_its_colon(tail: str) -> None:
    """F2: anything after the cited laws fails closed, under an act's intro or none."""
    assert _under_vold(_p(REFERENCE_HEAD + tail)) == EVERY
    assert retitle.retitled_acts(_doc(("I", _p(REFERENCE_HEAD + tail)), _skade_part())) == EVERY


def test_the_pinned_reference_update_is_still_inert() -> None:
    """lti/2005/nl-20050527-031 kapittel 5 item 3, verbatim."""
    pinned = (
        "3. Tilvisinga til tittelen på gjeldande skogbrukslov endrast til tittelen på den nye lova"
        " i følgjande lover: lov 21. desember 1979 nr. 77 om jordskifte o.a. § 93, lov 19. juni"
        " 1992 nr. 60 om skogsdrift m.v. i statsallmenningene § 2-8 første ledd, lov 24. november"
        " 2000 nr. 82 om vassdrag og grunnvann § 12 fjerde ledd."
    )
    assert templates.REFERENCE.fullmatch(pinned)


@pytest.mark.parametrize(
    "sentence",
    [
        "Lova får heretter tittelen «Annetlova».",
        "Loven får som ny tittel: Lov om noe annet.",
        "Tittelen erstattes med Annetloven.",
        "Tittelen endres.",
    ],
)
def test_own_title_prose_in_an_unparsed_node_fails_closed(sentence: str) -> None:
    """F3: neither the professional-title prose nor a heading line keeps these."""
    assert retitle.retitled_acts(_doc(("I", _p(sentence)), _skade_part())) == EVERY
    assert not templates.new_text(sentence)


@pytest.mark.parametrize(
    "clause",
    [
        "§ 16. Bruk av beskyttet tittel",  # lti/2001/nl-20010615-075
        "§ 6-7. Enerett til bruk av visse stillingstitler",  # lti/2005/nl-20050401-015
        "Tittelen statsautorisert regnskapsfører kan bare benyttes av person som har godkjenning"
        " etter første ledd.",  # lti/2022/nl-20221216-090
        "(3) Tittelen «eiendomsmeglerfullmektig» kan bare benyttes av personer med"
        " eiendomsmeglereksamen, jf.",  # lti/2007/nl-20070629-073
    ],
)  # fmt: skip
def test_the_pinned_professional_title_prose_stays_a_template(clause: str) -> None:
    assert templates.new_text(clause)


# Re-review of 8c6013ae (review-1141d notes2): free-text slots, prose, commas.

REF = (
    "Tilvisinga til tittelen på gjeldande lov endrast til tittelen på den nye lova i følgjande"
    " lover: "
)


@pytest.mark.parametrize(
    "tail",
    [
        "lov 20. april 2001 nr. 13 om erstatning. Tittelen endres til Annetloven.",
        "lov 20. april 2001 nr. 13 om erstatning. Lovtittelen endres til Annetloven.",
        "lov 20. april 2001 nr. 13 om erstatning. Overskrifta vert Annetlova.",
        "lov 20. april 2001 nr. 13 om erstatning der Tittelen blir Annetloven.",
    ],
)
def test_a_free_text_slot_never_crosses_a_sentence_or_holds_a_title_word(tail: str) -> None:
    """G1: the citation's "om …" stops at ".", ":", ";" and a newline, and refuses a title
    word in any case or compound; the node fails closed."""
    assert _under_vold(_p(REF + tail)) == EVERY
    assert retitle.retitled_acts(_doc(("I", _p(REF + tail)), _skade_part())) == EVERY


def test_a_list_of_cited_laws_after_the_reference_is_still_inert() -> None:
    tail = (
        "lov 20. april 2001 nr. 13 om erstatning fra staten (voldsloven) og lov 13. juni 1969"
        " nr. 26 om skadeserstatning."
    )
    assert _under_vold(_p(REF + tail)) == set()


@pytest.mark.parametrize(
    "sentence",
    [
        "Fra 1. januar 2027 gis lova slik tittel: Annetlova.",
        "Departementet gir loven en annen tittel.",
        "Kongen kan gi lova ny tittel.",
        "Med virkning fra 1. juli gis loven samme tittel som forskriften.",
        "Tittelen «Annetloven» kan bare brukes om denne lova.",
        "Heretter gjelder tittelen «Annetloven».",
        "(1) Loven har tittelen «Annetloven».",
        "Tittel",
        "§ 3. Titler",
    ],
)
def test_prose_is_never_a_pattern_only_a_pinned_sentence(sentence: str) -> None:
    """G2: outside an act block, prose that is not exactly a pinned sentence fails closed."""
    assert retitle.retitled_acts(_doc(("I", _p(sentence)), _skade_part())) == EVERY
    assert not templates.new_text(sentence)


@pytest.mark.parametrize(
    ("member", "sentence"),
    [
        ("lti/2009/nl-20090619-071", "Tittelen apoteker må ikke brukes av noen som ikke er apoteker"
         " etter denne loven."),
        ("lti/2022/nl-20220512-028", "§ 67. Bruk av juristtittelen"),
        ("lti/2024/nl-20240308-009", "§ 7-9. Enerett til bruk av visse stillingstitler"),
        ("lti/2023/nl-20230616-062", "Valgmyndighetene skal kunngjøre hva som er overskriftene"
         " på valglistene og hvor listene er lagt ut."),
    ],
)  # fmt: skip
def test_a_pinned_prose_sentence_is_inert_after_whitespace_normalisation(
    member: str, sentence: str
) -> None:
    assert templates.new_text(sentence)
    assert templates.new_text("  " + sentence.replace(" ", "  \n ") + " ")
    assert (member.removeprefix("lti/"), " ".join(sentence.split())) in {
        (m, s) for cited, s in PINNED_PROSE for m in cited.split(", ")
    }


def test_every_pinned_prose_entry_cites_its_member_and_is_plain_text() -> None:
    """101 entries, readable, each citing the pinned member(s) it was read from; the dead
    lti/2001/nl-20010615-062 sentence (review-1141d L3) is gone."""
    assert len(PINNED_PROSE) == len(PINNED_SENTENCES) == 101
    for cited, sentence in PINNED_PROSE:
        assert re.fullmatch(r"\d{4}/nl-\d{8}-\d{3,4}(?:, \d{4}/nl-\d{8}-\d{3,4})*", cited)
        assert sentence == " ".join(sentence.split())
        assert not re.search(
            r"(?i)\blov(?:ens|as) (?:tittel|navn)|tittelen (?:på|til) lov", sentence
        )
    assert not any("dommerens tittel" in sentence for _, sentence in PINNED_PROSE)


@pytest.mark.parametrize(
    "articles",
    [
        (_p("Betegnelsen «a» endres i følgende paragrafer til «b»: § 3, tittelen og § 5."),),
        (_p("I § 3, tittelen og § 5 skal ordet «a» erstattes med ordet «b»."),),
        (_p("Ordet «a» endres til «b» i følgende bestemmelser:"), _p("§ 3, tittelen og § 5")),
        (_p("Betegnelsen «a» endres i følgende paragrafer til «b»: §§ 3 og 4 I tittelen."),),
    ],
    ids=["comma-locations", "comma-term", "comma-listed", "uppercase-I"],
)
def test_a_heading_word_after_a_comma_is_never_the_unit_s_heading(
    articles: tuple[str, ...],
) -> None:
    """G3: ``§ 3, tittelen`` names the act's title as a location of its own."""
    assert _under_vold(*articles) == EVERY


def test_a_heading_word_right_after_its_unit_is_still_governed() -> None:
    assert templates.locations("§ 3 overskriften, § 4 første ledd og § 5 overskriften")
    assert templates.locations("Overskriften i kapittel 1 § 1 første, annet og tredje ledd")


# Final review of a17c052a (review-1141d notes3).


@pytest.mark.parametrize("abbreviation", ["m.m.", "o.a.", "m.v.", "mv."])
def test_an_abbreviation_before_a_capital_letter_ends_the_free_slot(abbreviation: str) -> None:
    """L1: ``… om erstatning m.m. Lova heiter heretter Annetlova.`` is a second sentence."""
    tail = f"lov 20. april 2001 nr. 13 om erstatning {abbreviation} Lova heiter heretter Annetlova."
    assert _under_vold(_p(REF + tail)) == EVERY
    assert retitle.retitled_acts(_doc(("I", _p(REF + tail)), _skade_part())) == EVERY


@pytest.mark.parametrize("numeral", ["I", "II", "III", "IV"])
def test_a_heading_word_after_a_roman_numeral_is_never_governed(numeral: str) -> None:
    """L2: ``§§ 3 og 4 II tittelen`` fails closed for every roman numeral."""
    clause = f"Betegnelsen «a» endres i følgende paragrafer til «b»: §§ 3 og 4 {numeral} tittelen."
    assert _under_vold(_p(clause)) == EVERY


def test_a_roman_numeral_of_its_own_unit_still_governs() -> None:
    """lti/2026/nl-20260619-045: ``kapittel 8 avsnitt III overskriften`` is that avsnitt's
    heading; only a numeral that is no unit's number (``§§ 3 og 4 II``) blocks."""
    assert templates.locations("kapittel 8 avsnitt III overskriften, §§ 8-1 og 8-2")
    assert not templates.locations("§§ 3 og 4 II tittelen")
