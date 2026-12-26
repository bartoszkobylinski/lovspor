"""How a raised character reaches the corpus.

``1 x 10<sup>9</sup>`` was published as ``1 x 109``. Every expected value here
is written by hand from what the source prints, never taken from the renderer.
"""

import pytest

from lovspor.rendering.markdown_renderer import render_markdown
from lovspor.rendering.superscript import canonical_superscripts


def _paragraph(source: str) -> str:
    html = f"<!DOCTYPE html><html><body><main><p>{source}</p></main></body></html>"
    return render_markdown(html.encode()).removesuffix("\n")


@pytest.mark.parametrize(
    ("source", "published"),
    [
        ("1 x 10<sup>9</sup> Bq", "1 x 10^9 Bq"),
        ("1 x 10<sup>0</sup> Bq", "1 x 10^0 Bq"),
        ("22 x 10<sup>23</sup> enheter", "22 x 10^23 enheter"),
        ("2 x 10<sup>-7</sup> lux", "2 x 10^-7 lux"),
        ("10<sup>\N{EN DASH}15</sup> m", "10^\N{EN DASH}15 m"),
        ("1 x 10<sup>n</sup>, der n er", "1 x 10^n, der n er"),
        ("≥ 150 x 10<sup>9</sup> /l", "≥ 150 x 10^9 /l"),
    ],
)
def test_a_power_keeps_its_exponent_apart(source: str, published: str) -> None:
    assert _paragraph(source) == published


@pytest.mark.parametrize(
    ("source", "published"),
    [
        ("J K<sup>-1</sup>", "J K^-1"),
        ("W m<sup>-2</sup> sr<sup>-1</sup>", "W m^-2 sr^-1"),
        ("S = 0,1 V + (v<sup>2</sup> /45)", "S = 0,1 V + (v^2 /45)"),
        ("D = k x Q<sup>n</sup> der", "D = k x Q^n der"),
        ("√((LOD/2)<sup>2</sup>)", "√((LOD/2)^2)"),
        ("der |x|<sup>2</sup> er", "der |x|^2 er"),
        ("3,7 N<sup>4</sup> kg", "3,7 N^4 kg"),
    ],
)
def test_a_quantity_keeps_its_exponent_apart(source: str, published: str) -> None:
    assert _paragraph(source) == published


@pytest.mark.parametrize(
    ("source", "published"),
    [
        ("Melkeprotein<sup>1</sup>", "Melkeprotein^1"),
        ("Ag-108m<sup>a</sup>", "Ag-108m^a"),
        ("maks 7,0 %<sup>1</sup> av", "maks 7,0 %^1 av"),
        ("posisjon<sup>(1)</sup>.", "posisjon^{(1)}."),
        ("ACCUTRACE<sup>TM</sup> PLUS", "ACCUTRACE^TM PLUS"),
    ],
)
def test_a_raised_character_does_not_join_its_word(source: str, published: str) -> None:
    # The source does not say whether a raised 1 after a word is a note mark,
    # so it is only written as raised.
    assert _paragraph(source) == published


@pytest.mark.parametrize(
    ("source", "published"),
    [
        ("grenseverdi 50<sup>1</sup>", "grenseverdi 50[^1]"),
        ("50/75<sup>2,3,4</sup>", "50/75[^2,3,4]"),
        ("15-25<br/>over &gt;30<sup>1</sup><br/>30", "15-25\nover >30[^1]\n30"),
        ("5 <sup>2</sup>", "5 [^2]"),
        ("0,10<sup>1</sup>", "0,10[^1]"),
        ("110<sup>1</sup>", "110[^1]"),
        ("den 01.11.2016<sup>1</sup>", "den 01.11.2016[^1]"),
        ("maks 20<sup>2</sup>", "maks 20[^2]"),
        ("<i>20<sup>2</sup></i>", "*20[^2]*"),
        ("20<sup>2</sup><sup class='footnotereference'>1</sup>", "20[^2][^1]"),
        ("<span>5<br/>20</span><sup>2</sup>", "5\n20[^2]"),
    ],
)
def test_a_figure_that_ends_the_line_after_a_number_marks_a_note(
    source: str, published: str
) -> None:
    # The limit 20 with note 2 is not 20 squared.
    assert _paragraph(source) == published


@pytest.mark.parametrize(
    ("source", "published"),
    [
        ("10<sup>1</sup>", "10^1"),
        ("<span>5<br/>10</span><sup>2</sup>", "5\n10^2"),
        ("2 x <i>20</i><sup>2</sup>", "2 x *20*^2"),
        ("1,2.10<sup>5</sup>", "1,2.10^5"),
        ("over 1 10<sup>10</sup>", "over 1 10^10"),
        ("2 x 20<sup>2</sup>", "2 x 20^2"),
        ("2 · 20<sup>2</sup>", "2 · 20^2"),
        ("2 \N{MULTIPLICATION SIGN} 20<sup>2</sup>", "2 \N{MULTIPLICATION SIGN} 20^2"),
        ("2 \N{DOT OPERATOR} 20<sup>2</sup>", "2 \N{DOT OPERATOR} 20^2"),
        ("2 * 20<sup>2</sup>", "2 \\* 20^2"),
        ("2 x 0,7<sup>2</sup>", "2 x 0,7^2"),
        ("x<sub>1</sub><sup>2</sup>", "x1^2"),
        ("frekvens 2<sup>10</sup> Hz", "frekvens 2^10 Hz"),
        ("RSDR = 2<sup>(1-0,5logC)</sup>", "RSDR = 2^{(1-0,5logC)}"),
        ("1,26 g/cm3<sup>-3</sup>", "1,26 g/cm3^-3"),
        ("8-etyl-13<sup>2</sup> -metoksy", "8-etyl-13^2 -metoksy"),
        ("tasyklo[5.2.1.0<sup>2,6</sup> .0", "tasyklo[5.2.1.0^{2,6} .0"),
    ],
)
def test_a_power_is_not_taken_for_a_note(source: str, published: str) -> None:
    assert _paragraph(source) == published


@pytest.mark.parametrize(
    ("source", "published"),
    [
        ("10<sup>0,02·(450-λ)</sup> W", "10^{0,02·(450-λ)} W"),
        ("(x:7,7)<sup>2/3</sup>.", "(x:7,7)^{2/3}."),
        ("E<sub>1cm</sub><sup>1 %</sup> )", "E1cm^{1 %} )"),
        ("10<sup>-6</sup>K<sup>-1</sup>", "10^{-6}K^-1"),
        ("R<sup>1</sup>R<sup>2</sup> N", "R^{1}R^2 N"),
        ("SO<sub>4</sub><sup>2-</sup>", "SO4^{2-}"),
        ("3,7 N<sup>0.1667</sup>", "3,7 N^{0.1667}"),
        ("kW<sup>m-</sup> <sup>2</sup>", "kW^{m-} ^2"),
        ("<span>10<sup>6</sup></span>5", "10^{6}5"),
        ("x<sup>2</sup><sub>1</sub> og", "x^{2}_1 og"),
    ],
)
def test_an_exponent_whose_end_would_not_show_is_put_in_braces(source: str, published: str) -> None:
    assert _paragraph(source) == published


@pytest.mark.parametrize(
    ("source", "published"),
    [
        ("N<sup>-0,25,</sup> der", "N^{-0,25}, der"),
        ("ACCUTRACE<sup>TM,</sup> og", "ACCUTRACE^TM, og"),
    ],
)
def test_punctuation_raised_with_the_exponent_stays_punctuation(
    source: str, published: str
) -> None:
    assert _paragraph(source) == published


@pytest.mark.parametrize(
    ("source", "published"),
    [
        ("over 500 m<sup>2</sup> og", "over 500 m2 og"),
        ("6.500 Sm<sup>3</sup> pr. døgn", "6.500 Sm3 pr. døgn"),
        ("0,2 W/(m<sup>2</sup>K)", "0,2 W/(m2K)"),
        ("2,5 m/s<sup>2</sup>", "2,5 m/s2"),
        ("34 kg/m<sup>2.</sup>", "34 kg/m2."),
        ("CO<sub>2</sub>-utslipp", "CO2-utslipp"),
        ("13<sup>th</sup> Edition", "13th Edition"),
        ("(CE) N<sup>o</sup> 1234/2009", "(CE) No 1234/2009"),
        ("(CE) n.<sup>o</sup> 1234/2009", "(CE) n.o 1234/2009"),
        ("mindre enn 50 mg/Nm<sup>3</sup>", "mindre enn 50 mg/Nm3"),
        ("etter 3 sek<sup>2</sup>", "etter 3 sek2"),
        ("et areal på 4 hm<sup>2</sup>", "et areal på 4 hm2"),
        ("5 gram/cm<sup>3</sup>", "5 gram/cm3"),
        ("trykk 5 N/mm<sup>2</sup>", "trykk 5 N/mm2"),
        ("over 20 mg/dm<sup>3</sup>", "over 20 mg/dm3"),
        ("et tverrsnitt på 40 nm<sup>2</sup>", "et tverrsnitt på 40 nm2"),
        ("40 \N{GREEK SMALL LETTER MU}m<sup>2</sup>", "40 \N{GREEK SMALL LETTER MU}m2"),
        ("40 \N{MICRO SIGN}m<sup>2</sup>", "40 \N{MICRO SIGN}m2"),
        ("1<sup>st</sup> og 2<sup>nd</sup> og 3<sup>rd</sup>", "1st og 2nd og 3rd"),
    ],
)
def test_the_joined_forms_people_write_stay_joined(source: str, published: str) -> None:
    assert _paragraph(source) == published


@pytest.mark.parametrize(
    ("source", "published"),
    [
        ("m<sup>2/3</sup>", "m^{2/3}"),
        ("m<sup>4</sup>", "m^4"),
        ("m<sup>23</sup>", "m^23"),
        ("areal m<sup>2</sup>5", "areal m^{2}5"),
        ("Bimuno<sup>th</sup>", "Bimuno^th"),
        ("fem<sup>2</sup>", "fem^2"),
        ("Italia<sup>o</sup>", "Italia^o"),
    ],
)
def test_only_the_square_and_cube_of_a_unit_are_joined(source: str, published: str) -> None:
    assert _paragraph(source) == published


@pytest.mark.parametrize(
    ("source", "published"),
    [
        ("alle 17 <sup>13</sup>C-merkede", "alle 17 13C-merkede"),
        ("(<sup>16</sup> O \N{EN DASH} <sup>18</sup> O)", "(16 O \N{EN DASH} 18 O)"),
        ("og <sup>5</sup> /<sub>12</sub> av", "og 5 /12 av"),
        ("benzo(<sup>a</sup>)pyren", "benzo(a)pyren"),
        ("se<br/><sup>1</sup> Rådsforordning", "se\n1 Rådsforordning"),
        ("<sup>1</sup> Rådsforordning", "1 Rådsforordning"),
        ("«<sup>1</sup> Rådsforordning", "«1 Rådsforordning"),
        ('"<sup>1</sup> Rådsforordning', '"1 Rådsforordning'),
        ("(s<sub>R</sub>/<sup>X</sup>) x 100", "(sR/X) x 100"),
        ("a = <sup>1</sup> Se", "a = 1 Se"),
        ("a + <sup>1</sup> Se", "a + 1 Se"),
        ("a \N{MULTIPLICATION SIGN} <sup>1</sup> Se", "a \N{MULTIPLICATION SIGN} 1 Se"),
        ("a · <sup>1</sup> Se", "a · 1 Se"),
        ("a &lt; <sup>1</sup> Se", "a < 1 Se"),
        ("a &gt; <sup>1</sup> Se", "a > 1 Se"),
        ("a =<sup>1</sup> Se", "a =1 Se"),
        ("a +<sup>1</sup> Se", "a +1 Se"),
        ("a \N{MULTIPLICATION SIGN}<sup>1</sup> Se", "a \N{MULTIPLICATION SIGN}1 Se"),
        ("a ·<sup>1</sup> Se", "a ·1 Se"),
        ("a &lt;<sup>1</sup> Se", "a <1 Se"),
        ("a &gt;<sup>1</sup> Se", "a >1 Se"),
        ("etter [<sup>1</sup> Se", "etter [1 Se"),
        ("etter {<sup>1</sup> Se", "etter {1 Se"),
        (
            "etter \N{DOUBLE LOW-9 QUOTATION MARK}<sup>1</sup> Se",
            "etter \N{DOUBLE LOW-9 QUOTATION MARK}1 Se",
        ),
        (
            "etter \N{LEFT DOUBLE QUOTATION MARK}<sup>1</sup> Se",
            "etter \N{LEFT DOUBLE QUOTATION MARK}1 Se",
        ),
        ("8 <sup>1</sup>\N{FRACTION SLASH}<sub>3</sub> prosent", "8 1\N{FRACTION SLASH}3 prosent"),
    ],
)
def test_a_raised_prefix_belongs_to_what_follows_it(source: str, published: str) -> None:
    assert _paragraph(source) == published


@pytest.mark.parametrize(
    ("source", "published"),
    [
        ("T = 10 <sup>-9</sup> s", "T = 10 ^-9 s"),
        ("0,1 x LOA <sup>2,43</sup> [kg]", "0,1 x LOA ^{2,43} [kg]"),
        ("[n]<sub>D</sub> <sup>20</sup> mellom", "[n]D ^20 mellom"),
        ("≥ 8,0 kWm- <sup>2</sup>", "≥ 8,0 kWm- ^2"),
    ],
)
def test_an_exponent_set_off_by_a_space_is_still_an_exponent(source: str, published: str) -> None:
    assert _paragraph(source) == published


@pytest.mark.parametrize(
    ("source", "published"),
    [
        ("NeOpuntia<sup>®</sup> på", "NeOpuntia® på"),
        ("NH<sub>4</sub><sup>+</sup>)", "NH4+)"),
        ("Fløte<sup>*</sup>", "Fløte\\*"),
    ],
)
def test_a_raised_sign_has_nothing_to_join(source: str, published: str) -> None:
    assert _paragraph(source) == published


@pytest.mark.parametrize(
    ("source", "published"),
    [
        ("<i>10</i><sup>6</sup> m", "*10*^6 m"),
        ("<i>L</i><i><sup>2/3</sup></i> eller", "*L**^{2/3}* eller"),
        ('<a href="eu/32013r1308">1308/2013</a><sup>1</sup> og', "[1308/2013](eu/32013r1308)^1 og"),
        ("areal i <i>m</i><sup>2</sup>", "areal i *m*2"),
        ("<strong>10 <sup>-3</sup></strong> s", "**10 ^-3** s"),
        ("10<sup>5</sup><sup class='footnotereference'>1</sup> KDE", "10^5[^1] KDE"),
        ("10<small><sup>9</sup></small> Bq", "10^9 Bq"),
        ("10<unknown><sup>9</sup></unknown> Bq", "10^9 Bq"),
        ("x'<sup>2</sup> og", "x'^2 og"),
    ],
)
def test_the_base_is_found_through_inline_markup(source: str, published: str) -> None:
    assert _paragraph(source) == published


def test_a_limit_alone_in_a_table_cell_keeps_its_exponent() -> None:
    # Nothing beside the number hints at a power there.
    html = (
        "<!DOCTYPE html><html><body><main><table>"
        "<thead><tr><th>Nuklide</th><th>Bq</th></tr></thead>"
        "<tr><td>H-3</td><td>1 x 10<sup>9</sup></td></tr>"
        "<tr><td>Cs-137</td><td><sup>1</sup></td></tr></table></main></body></html>"
    )

    assert render_markdown(html.encode()) == (
        "| Nuklide | Bq |\n| --- | --- |\n| H-3 | 1 x 10^9 |\n| Cs-137 | 1 |\n"
    )


def test_a_section_title_keeps_its_exponent_apart() -> None:
    html = (
        "<!DOCTYPE html><html><body><main>"
        '<h3 class="legalArticleHeader"><span class="legalArticleValue">§ 4</span>. '
        '<span class="legalArticleTitle">Over 10<sup>6</sup> Bq per m<sup>2</sup></span></h3>'
        "</main></body></html>"
    )

    assert render_markdown(html.encode()) == "### § 4. Over 10^6 Bq per m2\n"


def test_a_lowered_digit_does_not_extend_the_number_before_it() -> None:
    assert _paragraph("som NaNO3<sub>3</sub> )") == "som NaNO3_3 )"


def test_a_lowered_text_that_opens_with_a_sign_joins_its_number() -> None:
    assert _paragraph("parafiner C20<sub>-24</sub> og") == "parafiner C20-24 og"


@pytest.mark.parametrize(
    ("written", "read"),
    [
        # After a number the mark stays, always with its end showing.
        ("1 x 10^9 Bq", "1 x 10^{9} Bq"),
        ("1 x 10\N{SUPERSCRIPT NINE} Bq", "1 x 10^{9} Bq"),
        ("1 x 10^{9} Bq", "1 x 10^{9} Bq"),
        ("10^-6", "10^{-6}"),
        ("10\N{SUPERSCRIPT MINUS}\N{SUPERSCRIPT SIX}", "10^{\N{MINUS SIGN}6}"),
        ("(LOD/2)^2", "(LOD/2)^{2}"),
        ("10 ^-9 s", "10^{-9} s"),
        # An exponent without braces ends at its last letter or digit.
        ("10^2-3 uker", "10^{2}-3 uker"),
        ("10^2, 10^3.", "10^{2}, 10^{3}."),
        # After a letter no number can change: the raise is not compared.
        ("CO^2-utslipp", "CO2-utslipp"),
        ("CO\N{SUPERSCRIPT TWO}-utslipp", "CO2-utslipp"),
        ("\N{GREEK CAPITAL LETTER DELTA}^9-THC", "\N{GREEK CAPITAL LETTER DELTA}9-THC"),
        ("PrP^{Sc}", "PrPSc"),
        ("10^{-6}K^-1", "10^{-6}K-1"),
        ("W m^-2", "W m-2"),
        # Forms the corpus joins, and what is no exponent at all.
        ("500 m\N{SUPERSCRIPT TWO}", "500 m2"),
        ("13\N{MODIFIER LETTER SMALL T}\N{MODIFIER LETTER SMALL H} Edition", "13th Edition"),
        ("17 \N{SUPERSCRIPT ONE}\N{SUPERSCRIPT THREE}C-merkede", "17 13C-merkede"),
        ("8 \N{SUPERSCRIPT ONE}/3 prosent", "8 1/3 prosent"),
        ("8 \N{SUPERSCRIPT ONE}/\N{SUBSCRIPT THREE} pst", "8 1/\N{SUBSCRIPT THREE} pst"),
        ("10 \N{SUPERSCRIPT NINE} /l", "10^{9} /l"),
        ("tekst[^1] og § 5 a", "tekst[^1] og § 5 a"),
        ("ACCUTRACE\N{TRADE MARK SIGN} PLUS", "ACCUTRACETM PLUS"),
        ("$$x^{", "$$x^{"),
    ],
)
def test_every_notation_of_a_superscript_is_read_as_one(written: str, read: str) -> None:
    assert canonical_superscripts(written) == read
    assert canonical_superscripts(read) == read


def test_the_figure_of_a_note_is_not_read_as_no_figure() -> None:
    # The limit 20 with note 2 is written 20[^2]. A caller who quotes 20 squared
    # does not quote it, wherever the quote ends.
    assert canonical_superscripts("20\N{SUPERSCRIPT TWO}") == "20^{2}"


def test_a_long_hostile_text_is_read_in_one_pass() -> None:
    # Any step that looks back over the whole text would take minutes here.
    commas = "x^{" + "," * 100_000 + "a}"
    carets = "10^9 " * 40_000
    assert canonical_superscripts(commas) == "x" + "," * 100_000 + "a"
    assert canonical_superscripts(carets) == "10^{9} " * 40_000
