"""#1128: a punktum inside a numbered item inside a ledd, read and replayed exactly.

``I lov 28. mai 2010 nr. 16 … skal § 12 annet ledd nr. 2 første punktum lyde:`` names
four nested units: section, ledd, item ``nr. 2`` and a punktum counted from the item's own
text. The address keeps all four; the replay edits that punktum of that item and nothing
else, and refuses whenever the item is not one exact, numbered, paragraph-shaped unit. All
text below is synthetic; the § 12 shape is modelled on politiregisterloven § 12 annet ledd.
"""

from datetime import date

import pytest

from lovspor.legaltime import items, replay
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.instructions import Address, Operation, classify, interpret
from lovspor.legaltime.replay import Event, ReplayState
from lovspor.legaltime.units import Unit, relation

DATED = Timing(status="dated", effective=date(2022, 1, 1))
ENACTED = Timing(status="dated", effective=date(2021, 1, 1))
INTRO = "I lov 14. juni 2019 nr. 99 om prøving gjøres følgende endringer:"
LEAD = "I registeret kan føres den som"
ITEM_2 = "på grunn av reglene i § 4 ikke kan straffes. Det samme gjelder når skyld mangler,"


def _li(label: str, text: str) -> str:
    return (
        f'<li data-li-identifier="{label}" data-name="{label}"><article class="listArticle">'
        f'<article class="legalP">{text}</article></article></li>'
    )


_P = '<article class="legalP">{}</article>'
_ARTICLE = '<article class="listArticle">' + _P + "</article>"


def _raw(body: str) -> str:
    """A numbered list whose item 2 is ``body`` as written: shapes ``_li`` never produces."""
    one = _li("1.", "en.")
    return f'<ul class="defaultList">{one}<li data-name="2.">{body}</li></ul>'


def _list(*items: tuple[str, str]) -> str:
    return '<ul class="defaultList">' + "".join(_li(label, text) for label, text in items) + "</ul>"


def _section(name: str, *ledd: str) -> str:
    body = "".join(f'<article class="legalP">{text}</article>' for text in ledd)
    head = f'<h4 class="legalArticleHeader"><span class="legalArticleValue">§ {name}</span></h4>'
    return f'<article class="legalArticle" data-name="§{name}">{head}{body}</article>'


NUMBERED = _list(
    ("1.", "er dømt for en handling som kan gi fengsel."),
    ("2.", ITEM_2),
    ("3.", "oppholder seg i Norge."),
)
SECTIONS = (
    _section(
        "12",
        "Registeret består av tre deler. Det føres av politiet.",
        LEAD + NUMBERED,
        "Tredje ledd første punktum. Tredje ledd annet punktum.",
    ),
    _section("13", "Følgende gjelder:" + _list(("a)", "bokstav a. Mer a."), ("b)", "bokstav b."))),
    _section(
        "14", "Listen:" + _list(("1.", "en. To."), ("2.", "tre. Fire.")), "Står alene. Igjen."
    ),
    _section("15", "Dobbel:" + _list(("1.", "en."), ("2.", "to. Tre."), ("2.", "fire. Fem."))),
    _section("16", "Nestet:" + _list(("1.", "ytre." + _list(("2.", "indre. To."))), ("3.", "x."))),
    _section("17", "Blandet:" + _list(("1.", "en."), ("2.", "to. Tre."), ("b)", "bokstav."))),
    _section("18", "Lenke:" + _list(("1.", "en."), ("2.", 'etter <a href="lov/x">§ 4</a>. To.'))),
    _section("19", "Mellomrom:" + _list(("1.", "en."), ("2.", "to.\u00a0Tre. Fire."))),
    _section("20", "Klasse:" + _raw(_ARTICLE.replace("legalP", "defaultP").format("to. Tre."))),
    _section("21", "To deler:" + _raw(_ARTICLE.format("to. Tre.") + _ARTICLE.format("Fire."))),
    _section(
        "22",
        "Hale:" + _raw('<article class="listArticle">' + _P.format("A. B.") + " C. D.</article>"),
    ),
    _section("23", "Liste:" + _list(("1.", "en."), ("2.", "Først. Deretter. Til slutt."))),
)


def _baseline() -> Document:
    body = (
        '<html><body><header><dl><dd class="refid">lov/2019-06-14-99</dd>'
        '<dd class="title">Lov om prøving (prøveloven)</dd></dl></header>'
        f'<main><section class="section" data-name="kap1">{"".join(SECTIONS)}</section></main>'
        "</body></html>"
    )
    return parse_document(body.encode(), "lti/2019/nl-20190614-099.xml")


def _amending(*articles: str) -> Document:
    body = (
        '<html><body><header><dl><dd class="refid">lov/2021-06-01-7</dd></dl></header>'
        f'<main><section class="section"><h2>I</h2><article class="defaultP">{INTRO}</article>'
        f"{''.join(articles)}</section></main></body></html>"
    )
    return parse_document(body.encode(), "lti/2021/x.xml")


def _p(text: str) -> str:
    return f'<article class="defaultP">{text}</article>'


def _t(text: str) -> str:
    return f'<article class="legalP">{text}</article>'


def _ops(*articles: str) -> tuple[Operation, ...]:
    return interpret(_amending(*articles)).operations


def _state(*articles: str) -> ReplayState:
    events = [
        Event(
            sequence=i,
            law="lov/2021-06-01-7",
            member="m",
            operation=op,
            timing=DATED,
            published_at=None,
        )
        for i, op in enumerate(_ops(*articles))
    ]
    return replay.replay(_baseline(), ENACTED, events, date(2023, 1, 1))


def _xml(state: ReplayState, key: str) -> list[str]:
    return [ledd.xml for p in state.provisions if p.key == key for ledd in p.ledd]


def _problems(state: ReplayState) -> list[str]:
    return [problem for _, problem in state.unresolved]


BEFORE = replay.replay(_baseline(), ENACTED, [], date(2023, 1, 1))


# ---------------------------------------------------------------- the nested address


@pytest.mark.parametrize(
    "sentence, kind, address",
    [
        (
            "§ 12 annet ledd nr. 2 første punktum lyde:",
            "replace_item_punktum",
            Address(section="§12", ledd=2, item="2", punktum=1),
        ),
        (
            "§ 3-1 første ledd nr. 8 første punktum skal lyde:",
            "replace_item_punktum",
            Address(section="§3-1", ledd=1, item="8", punktum=1),
        ),
        (
            "§ 288 annet ledd nr. 2 siste punktum skal lyde:",
            "replace_item_punktum",
            Address(section="§288", ledd=2, item="2", last_punktum=True),
        ),
        (
            "§ 5 b første ledd nr. 3 annet punktum oppheves.",
            "repeal_item_punktum",
            Address(section="§5b", ledd=1, item="3", punktum=2),
        ),
        (
            "§ 4 annet ledd nr. 3 annet og tredje punktum oppheves.",
            "repeal_item_punktum",
            Address(section="§4", ledd=2, item="3", punktum=2, punktum_end=3),
        ),
    ],
)
def test_a_punktum_in_a_numbered_item_keeps_all_four_levels(
    sentence: str, kind: str, address: Address
) -> None:
    assert classify(sentence)[0] == kind
    (op,) = _ops(_p(sentence), _t("x."))
    assert (op.kind, op.address, op.act) == (kind, address, "lov/2019-06-14-99")


def test_the_part_iv_shape_reads_from_its_intro_with_the_payload_it_carries() -> None:
    intro = "I lov 14. juni 2019 nr. 99 om prøving skal § 12 annet ledd nr. 2 første punktum lyde:"
    body = (
        '<html><body><header><dl><dd class="refid">lov/2021-06-01-7</dd></dl></header>'
        f'<main><section class="section"><h2>IV</h2><article class="defaultP">{intro}</article>'
        f"{_t('ny første setning.')}</section></main></body></html>"
    )
    (op,) = interpret(parse_document(body.encode(), "lti/2021/x.xml")).operations
    assert op.kind == "replace_item_punktum"
    assert op.address == Address(section="§12", ledd=2, item="2", punktum=1)
    assert [ledd.text for ledd in op.ledd] == ["ny første setning."]


@pytest.mark.parametrize(
    "sentence",
    [
        "§ 12 annet ledd nr. 2 bokstav a første punktum skal lyde:",
        "§ 9 nr. 2 andre punktum bokstav a skal lyde:",
        "§ 12 annet ledd nr. 2 a første punktum skal lyde:",
        "§ 54 første ledd nr. 7 andre punktum bli nytt andre ledd.",
        "§ 12 annet og tredje ledd nr. 2 første punktum skal lyde:",
        "§ 12 annet ledd nr. 2 første punktum utgår.",
        "§ 12 annet ledd nr. 2 nytt tredje punktum skal lyde:",
        "§ 54 nr. 2 tredje punktum oppheves.",
        "§ 15 nr. 1 første punktum skal lyde:",
    ],
)
def test_shapes_beside_the_nested_address_stay_unsupported(sentence: str) -> None:
    assert classify(sentence)[0] == "unsupported"


# ---------------------------------------------------------------- the replay


def test_replace_the_first_punktum_of_item_2_in_the_second_ledd() -> None:
    state = _state(_p("§ 12 annet ledd nr. 2 første punktum lyde:"), _t("ny regel om § 20."))
    assert state.unresolved == ()
    old, new = _xml(BEFORE, "§12"), _xml(state, "§12")
    assert new[0] == old[0] and new[2] == old[2]  # the other ledd, byte for byte
    edited = old[1].replace(
        ITEM_2, "ny regel om § 20. Det samme gjelder når skyld mangler,"
    )  # the item's second punktum, the lead-in and items 1 and 3 untouched
    assert new[1] == edited
    (provision,) = [p for p in state.provisions if p.key == "§12"]
    assert "ny regel om § 20. Det samme gjelder" in provision.ledd[1].text
    assert provision.ledd[1].text.startswith(LEAD + " er dømt for en handling")


def test_replace_the_last_punktum_of_an_item() -> None:
    state = _state(_p("§ 12 annet ledd nr. 2 siste punktum skal lyde:"), _t("Siste er ny."))
    assert state.unresolved == ()
    assert _xml(state, "§12")[1] == _xml(BEFORE, "§12")[1].replace(
        "Det samme gjelder når skyld mangler,", "Siste er ny."
    )


def test_repeal_one_punktum_of_an_item() -> None:
    state = _state(_p("§ 12 annet ledd nr. 2 annet punktum oppheves."))
    assert state.unresolved == ()
    assert _xml(state, "§12")[1] == _xml(BEFORE, "§12")[1].replace(
        ITEM_2, "på grunn av reglene i § 4 ikke kan straffes."
    )


def test_replace_a_range_of_item_punktum_preserves_the_other_item() -> None:
    state = _state(
        _p("§ 14 første ledd nr. 2 første og annet punktum skal lyde:"),
        _t("Ny første. Ny annen."),
    )
    assert state.unresolved == ()
    assert _xml(state, "§14") == [
        _xml(BEFORE, "§14")[0].replace("tre. Fire.", "Ny første. Ny annen."),
        _xml(BEFORE, "§14")[1],
    ]


def test_repeal_a_range_of_item_punktum_preserves_the_remaining_sentence() -> None:
    state = _state(_p("§ 23 første ledd nr. 2 første og annet punktum oppheves."))
    assert state.unresolved == ()
    assert _xml(state, "§23") == [
        _xml(BEFORE, "§23")[0].replace("Først. Deretter. Til slutt.", "Til slutt.")
    ]


def test_repeal_of_every_punktum_of_an_item_is_refused() -> None:
    state = _state(_p("§ 12 annet ledd nr. 2 første og annet punktum oppheves."))
    assert _problems(state) == ["repealing punktum 1-2 leaves item nr. 2 without text"]
    assert _xml(state, "§12") == _xml(BEFORE, "§12")


@pytest.mark.parametrize(
    "instruction, problem",
    [
        ("§ 12 annet ledd nr. 7 første punktum skal lyde:", "item nr. 7 is not in the ledd"),
        ("§ 12 fjerde ledd nr. 2 første punktum skal lyde:", "ledd 4 does not exist"),
        ("§ 12 første ledd nr. 2 første punktum skal lyde:", "the ledd carries no list"),
        ("§ 14 annet ledd nr. 1 første punktum skal lyde:", "the ledd carries no list"),
        (
            "§ 12 annet ledd nr. 2 tredje punktum skal lyde:",
            "punktum 3-3 of item nr. 2: 2 existing, 1 supplied",
        ),
        ("§ 13 første ledd nr. 1 første punktum skal lyde:", "item nr. 1 is not in the ledd"),
        ("§ 15 første ledd nr. 2 første punktum skal lyde:", "item nr. 2 is in 2 places"),
        ("§ 16 første ledd nr. 2 første punktum skal lyde:", "item nr. 2 sits in a nested list"),
        (
            "§ 16 første ledd nr. 1 første punktum skal lyde:",
            "item nr. 1 is not one paragraph of text",
        ),
        (
            "§ 17 første ledd nr. 2 første punktum skal lyde:",
            "item nr. 2 is in a list not numbered",
        ),
        ("§ 18 første ledd nr. 2 første punktum skal lyde:", "item nr. 2 carries inline markup"),
    ],
)
def test_an_item_punktum_that_is_not_exactly_there_is_refused(
    instruction: str, problem: str
) -> None:
    state = _state(_p(instruction), _t("erstatning."))
    assert _problems(state) == [problem]
    key = "§" + instruction.split()[1]
    assert _xml(state, key) == _xml(BEFORE, key)  # never the ledd's own sentences instead
    assert state.applied == ()


def test_a_payload_carrying_markup_is_refused() -> None:
    state = _state(
        _p("§ 12 annet ledd nr. 2 første punktum skal lyde:"), _t('ny <a href="lov/y">§ 20</a>.')
    )
    assert _problems(state) == ["item punktum payload carries markup"]
    assert _xml(state, "§12") == _xml(BEFORE, "§12")


def test_a_payload_of_two_punktum_for_one_is_refused() -> None:
    state = _state(_p("§ 12 annet ledd nr. 2 første punktum skal lyde:"), _t("En. To."))
    assert _problems(state) == ["punktum 1-1 of item nr. 2: 2 existing, 2 supplied"]


def test_an_unsupported_nested_shape_changes_nothing() -> None:
    state = _state(_p("§ 12 annet ledd nr. 2 bokstav a første punktum skal lyde:"), _t("x."))
    assert state.applied == ()
    assert _xml(state, "§12") == _xml(BEFORE, "§12")
    assert all(problem.startswith("unsupported instruction") for problem in _problems(state))


def test_an_address_missing_a_level_is_refused_by_the_replay() -> None:
    ops = _ops(_p("§ 12 annet ledd nr. 2 første punktum lyde:"), _t("x."))
    for missing in ({"ledd": None}, {"item": None}, {"punktum": None}):
        op = ops[0].model_copy(update={"address": ops[0].address.model_copy(update=missing)})
        event = Event(
            sequence=0,
            law="lov/2021-06-01-7",
            member="m",
            operation=op,
            timing=DATED,
            published_at=None,
        )
        state = replay.replay(_baseline(), ENACTED, [event], date(2023, 1, 1))
        assert _problems(state) == ["item punktum address lacks its ledd, item or punktum"]
        assert _xml(state, "§12") == _xml(BEFORE, "§12")


# ---------------------------------------------------------------- commencement units


@pytest.mark.parametrize(
    "unit, expected",
    [
        (Unit(section="§12"), "covers"),
        (Unit(section="§12", ledd=2), "covers"),
        (Unit(section="§12", ledd=2, bokstav="2"), "covers"),
        (Unit(section="§12", ledd=2, bokstav="3"), "disjoint"),
        (Unit(section="§12", ledd=3), "disjoint"),
        (Unit(section="§12", ledd=1, punktum=1), "disjoint"),
        (Unit(section="§12", ledd=2, punktum=1), "unknown"),
        (Unit(section="§12", bokstav="2"), "unknown"),
        (Unit(section="§13"), "disjoint"),
    ],
)
def test_a_unit_reaches_the_item_before_its_punktum(unit: Unit, expected: str) -> None:
    (op,) = _ops(_p("§ 12 annet ledd nr. 2 første punktum lyde:"), _t("x."))
    assert relation(unit, op) == expected


# ---------------------------------------------------------------- review of #1133


@pytest.mark.parametrize(
    "articles",
    [
        (_p("§ 12 annet ledd nr. 2 første punktum skal lyde:"),),
        (
            _p("§ 12 annet ledd nr. 2 første punktum skal lyde:"),
            _p("§ 12 tredje ledd skal lyde:"),
            _t("Ny."),
        ),
        (_p("§ 12 annet ledd nr. 2 første punktum skal lyde:"), _t("Ny del"), _t("fortsatt.")),
    ],
)
def test_a_payload_that_is_not_one_paragraph_of_text_is_refused(articles: tuple[str, ...]) -> None:
    state = _state(*articles)
    item_problems = [p for p in _problems(state) if "item punktum payload" in p]
    assert len(item_problems) == 1
    assert _xml(state, "§12")[1] == _xml(BEFORE, "§12")[1]


@pytest.mark.parametrize(
    "instruction, problem",
    [
        (
            "§ 19 første ledd nr. 2 tredje punktum skal lyde:",
            "item nr. 2 text is not single-spaced: its punktum cannot be cut exactly",
        ),
        (
            "§ 12 annet ledd nr. 2 annet og tredje punktum oppheves.",
            "punktum 2-3 of item nr. 2 does not exist among 2",
        ),
        (
            "§ 20 første ledd nr. 2 første punktum skal lyde:",
            "item nr. 2 is not one paragraph of text",
        ),
        (
            "§ 21 første ledd nr. 2 første punktum skal lyde:",
            "item nr. 2 is not one paragraph of text",
        ),
        (
            "§ 22 første ledd nr. 2 siste punktum skal lyde:",
            "item nr. 2 holds text outside its paragraph",
        ),
    ],
)
def test_review_shapes_are_refused_and_leave_the_ledd_as_it_was(
    instruction: str, problem: str
) -> None:
    state = _state(_p(instruction), _t("Erstatning."))
    assert _problems(state) == [problem]
    key = "§" + instruction.split()[1]
    assert _xml(state, key) == _xml(BEFORE, key)
    assert state.applied == ()


def test_an_item_whose_markup_does_not_spell_its_text_is_refused() -> None:
    xml = (
        'Liste:<ul class="defaultList"><li data-name="1."><article class="listArticle">'
        '<article class="legalP">en.</article></article></li><li data-name="2.">'
        '<article class="listArticle"><article class="legalP">to &quot;x&quot;. Tre.</article>'
        "</article></li></ul>"
    )
    (op,) = _ops(_p("§ 12 annet ledd nr. 2 første punktum skal lyde:"), _t("Ny."))
    assert items.edit_item_punktum(xml, op) == "item punktum not located exactly in the ledd markup"
