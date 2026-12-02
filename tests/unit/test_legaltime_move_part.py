"""A renumbering whose prose names no section takes it from its ``data-move-part`` address.

``Nåværende fjerde ledd blir nytt femte ledd.`` names no section. Lovdata's markup around it
does: ``data-move-part="<from>;;<to>"``. The address supplies the missing section only when it
is one pair on one act and one section, its unit and ordinals equal the prose, and its act
passes the header proof ``data-change-part`` already passes and agrees with the operation's
act. Anything else fails closed: the operation stays as the prose alone reads it.

The three renumbering elements below are verbatim from ``lti/2026/nl-20260619-035.xml``
(``lov/2026-06-19-35``, sha256 ``7b78f095…``, in ``lovtidend-avd1-2026.tar.bz2`` sha256
``138fa4e0…``, a research-only copy). The header and surrounding markup are synthetic.
"""

import pytest

from lovspor.legaltime.document import parse_document
from lovspor.legaltime.instructions import Operation, interpret

BVL = "lov/2021-06-18-97"
OTHER = "lov/2005-06-17-62"
DATE_ONLY = "lov/2021-06-18"  # an unnumbered act's refid: identified only by header proof
DATE_ONLY_INTRO = "I lov 18. juni 2021 om barnevern gjøres følgende endringer:"
INTRO = "I lov 18. juni 2021 nr. 97 om barnevern gjøres følgende endringer:"
SHIFT_LEDD = "Nåværende fjerde ledd blir nytt femte ledd."
SHIFT_PUNKTUM = "Nåværende fjerde punktum blir nytt femte punktum."
VERBATIM_10_17 = (
    '<article class="change" data-move-part="lov/2021-06-18-97/§10-17/ledd/4;;'
    'lov/2021-06-18-97/§10-17/ledd/5" id="kapittel-1-dokumentendring-1-endring-15">'
    '<article class="defaultP">Nåværende fjerde ledd blir nytt femte ledd.</article></article>'
)
VERBATIM_8_3 = (
    '<article class="change" data-move-part="lov/2021-06-18-97/§8-3/ledd/4;;'
    'lov/2021-06-18-97/§8-3/ledd/5" id="kapittel-1-dokumentendring-1-endring-9">'
    '<article class="defaultP">Nåværende fjerde ledd blir nytt femte ledd.</article></article>'
)
VERBATIM_3_2 = (
    '<article class="change" data-move-part="lov/2021-06-18-97/§3-2/setning/4;;'
    'lov/2021-06-18-97/§3-2/setning/5" id="kapittel-1-dokumentendring-1-endring-3">'
    '<article class="defaultP">Nåværende fjerde punktum blir nytt femte punktum.</article>'
    "</article>"
)


def _law(body: str, changes: tuple[str, ...] = (BVL,)) -> bytes:
    items = "".join(f"<li>{refid}</li>" for refid in changes)
    return (
        '<html><body><header><dl><dd class="refid">lov/2026-06-19-35</dd>'
        '<dd class="dateInForce">2026-06-19, Kongen bestemmer</dd>'
        '<dd class="dateOfPublication">2026-06-19 12:05</dd>'
        '<dd class="title">Lov om endringer i barnevernsloven</dd>'
        f'<dd class="changesToDocuments"><ul>{items}</ul></dd>'
        f'</dl></header><main><section class="section" data-name="kapI"><h2>I</h2>'
        f'<article class="document-change" data-document="{BVL}">'
        f'<article class="defaultP">{INTRO}</article>{body}</article></section></main>'
        "</body></html>"
    ).encode()


def _change(prose: str, payload: str = "", **attributes: str) -> str:
    marks = "".join(f' data-{k.replace("_", "-")}="{v}"' for k, v in attributes.items())
    paragraph = f'<article class="defaultP">{prose}</article>'
    return f'<article class="change"{marks}>{paragraph}{payload}</article>'


def _move(prose: str, *pairs: str) -> str:
    return _change(prose, move_part=" ".join(pairs))


def _pair(section: str, unit: str, old: int, new: int, act: str = BVL) -> str:
    return f"{act}/{section}/{unit}/{old};;{act}/{section}/{unit}/{new}"


def _ops(body: str, changes: tuple[str, ...] = (BVL,)) -> tuple[Operation, ...]:
    return interpret(parse_document(_law(body, changes), "lti/2026/nl-20260619-035.xml")).operations


def _renumber(body: str, changes: tuple[str, ...] = (BVL,)) -> Operation:
    (op,) = [op for op in _ops(body, changes) if op.kind == "renumber"]
    return op


def _ops_under(intro: str, body: str, changes: tuple[str, ...]) -> tuple[Operation, ...]:
    law = _law(body, changes).replace(INTRO.encode(), intro.encode())
    return interpret(parse_document(law, "m.xml")).operations


def _ledd(text: str) -> str:
    return f'<article class="legalP">{text}</article>'


# 1. The markup is read -----------------------------------------------------------------------


def test_every_node_of_a_change_element_carries_its_move_part_pairs() -> None:
    body = _move(SHIFT_LEDD, _pair("§1", "ledd", 1, 2), _pair("§2", "ledd", 3, 4))
    document = parse_document(_law(body), "m.xml")
    node = document.parts[0].nodes[-1]
    assert node.move_part == (_pair("§1", "ledd", 1, 2), _pair("§2", "ledd", 3, 4))
    assert node.change_part == ()


def test_a_change_part_element_carries_no_move_part() -> None:
    body = _change(
        "§ 1-2 fjerde ledd skal lyde:", _ledd("Tekst."), change_part=f"{BVL}/§1-2/ledd/4"
    )
    nodes = parse_document(_law(body), "m.xml").parts[0].nodes
    assert {node.move_part for node in nodes} == {()}
    assert nodes[-1].change_part == (f"{BVL}/§1-2/ledd/4",)


# 2. The member's three renumberings ----------------------------------------------------------


def test_the_verbatim_10_17_renumbering_takes_its_section_from_the_address() -> None:
    rewrite = _change(
        "§ 10-17 andre til fjerde ledd skal lyde:",
        _ledd("A.") + _ledd("B.") + _ledd("C."),
        change_part=f"{BVL}/§10-17/ledd/2 {BVL}/§10-17/ledd/3 {BVL}/§10-17/ledd/4",
    )
    op = _renumber(rewrite + VERBATIM_10_17)
    assert (op.act, op.address.section, op.absorbed_by) == (BVL, "§10-17", None)
    assert op.instruction == SHIFT_LEDD


def test_the_verbatim_10_17_renumbering_alone_takes_its_section() -> None:
    assert _renumber(VERBATIM_10_17).address.section == "§10-17"


def test_the_8_3_sibling_keeps_its_absorbed_reading() -> None:
    rewrite = _change("§ 8-3 fjerde ledd skal lyde:", _ledd("A."), change_part=f"{BVL}/§8-3/ledd/4")
    ops = _ops(rewrite + VERBATIM_8_3)
    assert [op.kind for op in ops] == ["insert_ledd", "renumber"]
    assert ops[1].address.section == "§8-3"
    assert ops[1].absorbed_by == ops[0].id


def test_the_3_2_sibling_keeps_its_absorbed_reading() -> None:
    insert = _change("§ 3-2 nytt fjerde punktum skal lyde:", _ledd("A."))
    ops = _ops(insert + VERBATIM_3_2)
    assert ops[1].address.model_dump(exclude_defaults=True) == {"section": "§3-2"}
    assert ops[1].absorbed_by == ops[0].id


@pytest.mark.parametrize("element", [VERBATIM_8_3, VERBATIM_3_2], ids=["§8-3", "§3-2"])
def test_the_siblings_alone_take_their_section_from_the_address(element: str) -> None:
    op = _renumber(element)
    assert op.address.section == ("§8-3" if "§8-3" in element else "§3-2")
    assert op.absorbed_by is None


@pytest.mark.parametrize(
    ("prose", "unit", "old", "new"),
    [
        ("Noverande fjerde ledd blir nytt femte ledd.", "ledd", 4, 5),
        ("Noverande fyrste ledd blir nytt andre ledd.", "ledd", 1, 2),
        ("Tidlegare andre punktum blir nytt tredje punktum.", "setning", 2, 3),
        ("Nåværende annet ledd blir nytt tredje ledd.", "ledd", 2, 3),
    ],
)
def test_nynorsk_and_bokmal_ordinals_are_matched(prose: str, unit: str, old: int, new: int) -> None:
    assert _renumber(_move(prose, _pair("§5-1", unit, old, new))).address.section == "§5-1"


def test_a_lettered_section_is_supplied_in_its_key_form() -> None:
    assert _renumber(_move(SHIFT_LEDD, _pair("§5a", "ledd", 4, 5))).address.section == "§5a"


def test_a_date_only_act_proven_by_the_header_supplies_its_section() -> None:
    body = _move(SHIFT_LEDD, _pair("§2", "ledd", 4, 5, act=DATE_ONLY))
    ops = _ops_under(DATE_ONLY_INTRO, body, (DATE_ONLY,))
    assert [(op.act, op.address.section) for op in ops] == [(DATE_ONLY, "§2")]


# 3. Every condition fails closed -------------------------------------------------------------


@pytest.mark.parametrize(
    "move_part",
    [
        pytest.param(_pair("§10-17", "ledd", 3, 5), id="old-ordinal-mismatch"),
        pytest.param(_pair("§10-17", "ledd", 4, 6), id="new-ordinal-mismatch"),
        pytest.param(_pair("§10-17", "setning", 4, 5), id="unit-mismatch"),
        pytest.param(f"{BVL}/§10-17/ledd/4;;{BVL}/§10-18/ledd/5", id="cross-section"),
        pytest.param(f"{BVL}/§10-17/ledd/4;;{OTHER}/§10-17/ledd/5", id="cross-act"),
        pytest.param(f"{BVL}/§10-17/ledd/4;;{BVL}/§10-17/setning/5", id="cross-unit"),
        pytest.param(f"{BVL}/§10-17/ledd/4", id="no-pair"),
        pytest.param(f"{BVL}/§10-17/ledd/4;;{BVL}/§10-17/ledd/5;;{BVL}/§10-17/ledd/6", id="three"),
        pytest.param(f"{BVL}/§10-17/ledd/2/setning/4;;{BVL}/§10-17/ledd/2/setning/5", id="deep"),
        pytest.param(f"{BVL}/kap10/ledd/4;;{BVL}/kap10/ledd/5", id="not-a-section"),
        pytest.param(f"{BVL}/§ 10-17/ledd/4;;{BVL}/§ 10-17/ledd/5", id="not-key-form"),
        pytest.param(
            "forskrift/2021-06-18-97/§1/ledd/4;;forskrift/2021-06-18-97/§1/ledd/5", id="regulation"
        ),
    ],
)
def test_an_address_that_does_not_equal_the_prose_supplies_nothing(move_part: str) -> None:
    assert _renumber(_move(SHIFT_LEDD, move_part)).address.section is None


def test_two_pairs_supply_nothing_even_when_one_matches() -> None:
    body = _move(SHIFT_LEDD, _pair("§10-17", "ledd", 4, 5), _pair("§10-18", "ledd", 4, 5))
    assert _renumber(body).address.section is None


def test_two_identical_pairs_supply_nothing() -> None:
    pair = _pair("§10-17", "ledd", 4, 5)
    assert _renumber(_move(SHIFT_LEDD, pair, pair)).address.section is None


def test_a_prose_range_is_never_matched_against_a_single_pair() -> None:
    prose = "Nåværende fjerde og femte ledd blir nytt femte og sjette ledd."
    assert _renumber(_move(prose, _pair("§10-17", "ledd", 4, 5))).address.section is None


def test_an_unproven_date_only_act_supplies_nothing() -> None:
    body = _move(SHIFT_LEDD, _pair("§10-17", "ledd", 4, 5, act="lov/2021-06-18"))
    assert _renumber(body).address.section is None


def test_an_act_other_than_the_operations_supplies_nothing() -> None:
    body = _move(SHIFT_LEDD, _pair("§10-17", "ledd", 4, 5, act=OTHER))
    assert _renumber(body, changes=(BVL, OTHER)).address.section is None


def test_an_unattributed_operation_is_not_attributed_by_the_address() -> None:
    body = _move(SHIFT_LEDD, _pair("§10-17", "ledd", 4, 5))
    ops = _ops_under(DATE_ONLY_INTRO, body, (BVL,))  # the date alone is unproven: no act
    assert [(op.act, op.address.section) for op in ops] == [(None, None)]


def test_a_section_the_prose_names_is_never_overridden() -> None:
    prose = "§ 10-18 nåværende fjerde ledd blir nytt femte ledd."
    op = _renumber(_move(prose, _pair("§10-17", "ledd", 4, 5)))
    assert op.address.section == "§10-18"


def test_a_section_renumbering_is_never_given_a_section_by_the_address() -> None:
    op = _renumber(_move("Nåværende § 5 blir § 6.", _pair("§10-17", "ledd", 4, 5)))
    assert op.address.section is None


def test_a_non_renumber_operation_ignores_the_address() -> None:
    body = _move("Fjerde ledd oppheves.", _pair("§10-17", "ledd", 4, 5))
    assert [(op.kind, op.address.section) for op in _ops(body)] == [("unsupported", None)]


def test_a_sectioned_operation_keeps_its_own_section_beside_an_address() -> None:
    body = _move("§ 4-4 fjerde ledd oppheves.", _pair("§10-17", "ledd", 4, 5))
    assert [(op.kind, op.address.section) for op in _ops(body)] == [("repeal_ledd", "§4-4")]


def test_absorption_in_the_same_section_still_decides() -> None:
    insert = _change("§ 8-3 nytt fjerde ledd skal lyde:", _ledd("A."))
    ops = _ops(insert + _move(SHIFT_LEDD, _pair("§8-3", "ledd", 4, 5)))
    assert (ops[1].address.section, ops[1].absorbed_by) == ("§8-3", ops[0].id)


def test_an_address_against_absorption_leaves_no_section() -> None:
    """Address §10-17, predecessor §8-3: conflicting evidence, so neither wins."""
    insert = _change("§ 8-3 nytt fjerde ledd skal lyde:", _ledd("A."))
    ops = _ops(insert + _move(SHIFT_LEDD, _pair("§10-17", "ledd", 4, 5)))
    assert (ops[1].address.section, ops[1].absorbed_by) == (None, None)
    assert ops[0].address.section == "§8-3"


def test_an_address_against_an_implied_insertion_converts_nothing() -> None:
    rewrite = _change("§ 8-3 fjerde ledd skal lyde:", _ledd("A."), change_part=f"{BVL}/§8-3/ledd/4")
    ops = _ops(rewrite + _move(SHIFT_LEDD, _pair("§10-17", "ledd", 4, 5)))
    assert [(op.kind, op.address.section, op.absorbed_by) for op in ops] == [
        ("replace_ledd", "§8-3", None), ("renumber", None, None),
    ]  # fmt: skip


def test_an_address_beside_a_predecessor_that_implies_nothing_is_kept() -> None:
    insert = _change("§ 8-3 andre ledd oppheves.")
    ops = _ops(insert + _move(SHIFT_LEDD, _pair("§10-17", "ledd", 4, 5)))
    assert ops[1].address.section == "§10-17"  # a repealed ledd 2 implies 3→2, not 4→5


@pytest.mark.parametrize(
    "move_part",
    [
        pytest.param("", id="empty"),
        pytest.param(";;", id="separator-alone"),
        pytest.param(f"{BVL}/§10-17/ledd/x;;{BVL}/§10-17/ledd/5", id="non-integer-ordinal"),
        pytest.param(f"{_pair('§10-17', 'ledd', 4, 5)};;", id="trailing-separator"),
        pytest.param(f"{BVL}/§10-17/ledd/4 ;; {BVL}/§10-17/ledd/5", id="spaced-separator"),
        pytest.param(f"{BVL}/kap10;;{BVL}/kap11", id="chapter"),
        pytest.param(f"{BVL}/§10-17/ledd/1/bokstav/d;;{BVL}/§10-17/ledd/1/bokstav/e", id="bokstav"),
        pytest.param(f"{BVL}/§10-17/bokstav/4;;{BVL}/§10-17/bokstav/5", id="bokstav-unit"),
    ],
)
def test_a_malformed_address_supplies_nothing(move_part: str) -> None:
    assert _renumber(_move(SHIFT_LEDD, move_part)).address.section is None


def test_nested_changes_replace_addresses_without_leaking_to_siblings() -> None:
    outer_move = _pair("§1", "ledd", 4, 5)
    inner_move = _pair("§2", "ledd", 4, 5)
    outer_change = f"{BVL}/§1/ledd/4"
    inner_change = f"{BVL}/§2/ledd/4"
    body = (
        f'<article class="change" data-move-part="{outer_move}" '
        f'data-change-part="{outer_change}">'
        '<article class="defaultP">Before.</article>'
        f'<article class="change" data-move-part="{inner_move}" '
        f'data-change-part="{inner_change}"><article class="defaultP">Inner.</article></article>'
        '<article class="change"><article class="defaultP">Empty.</article></article>'
        '<article class="defaultP">After.</article></article>'
    )
    nodes = parse_document(_law(body), "m.xml").parts[0].nodes
    addresses = {node.text: (node.move_part, node.change_part) for node in nodes}
    assert addresses["Before."] == ((outer_move,), (outer_change,))
    assert addresses["Inner."] == ((inner_move,), (inner_change,))
    assert addresses["Empty."] == ((), ())
    assert addresses["After."] == ((outer_move,), (outer_change,))
