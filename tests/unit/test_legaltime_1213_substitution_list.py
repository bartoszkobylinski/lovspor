"""#1213 F-a: a term-substitution list inside one act's amendment block is never dropped.

lov/2025-12-22-129 part I (member ``lti/2025/nl-20251222-129.xml``, sha256 ``0eb93732…``)
amends lov/2020-04-17-29 and ends with two lists: "I følgende bestemmelser skal
«Dagligvaretilsynet» endres til «Konkurransetilsynet»:" over seven items and "… «Markedsrådet»
endres til «Konkurranseklagenemnda»:" over four. Each item names sections and no act, so
``_substitution_item`` found no act and filed nothing: no operation, no event, no problem, and
ADR-0020 D7 never saw the eleven instructions.

Now each item is one operation per substitution pair, of kind ``unsupported``: always refused,
never applied, no text replaced. Its act is the block's only when the block's intro, the
header's ``changesToDocuments`` and the item's own ``data-change-part`` name the same act;
otherwise it is an operation of no act (D7's unattributed leg). A list some item of which names
an act (F-b), an item that does not follow the list, and an item outside any amendment block
are read as before. The sentences are quoted from the member; the markup around them is
synthetic and keeps the member's structure, so the node indices and ids are the member's.
"""

from datetime import date

import pytest

from lovspor.legaltime import instructions, run
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.instructions import Operation, interpret
from lovspor.legaltime.replay import ReplayState
from tests.unit.test_legaltime_1243_unresolved_insert_section import _event, _state
from tests.unit.test_legaltime_phase4_blanket import _proven

LAW = "lov/2025-12-22-129"
MEMBER = "lti/2025/nl-20251222-129.xml"
ACT = "lov/2020-04-17-29"
OTHER = "lov/2005-06-17-62"
INTRO = (
    "I lov 17. april 2020 nr. 29 om god handelsskikk i dagligvarekjeden gjøres følgende endringer:"
)
LIST_1 = "I følgende bestemmelser skal «Dagligvaretilsynet» endres til «Konkurransetilsynet»:"
LIST_2 = "I følgende bestemmelser skal «Markedsrådet» endres til «Konkurranseklagenemnda»:"
ITEMS_1 = (
    "§ 11 første ledd første punktum, andre ledd, tredje ledd og fjerde ledd",
    "§ 12 første ledd første punktum og tredje punktum",
    "§ 13 første ledd",
    "§ 14 første ledd og tredje ledd",
    "§ 15 første ledd og andre ledd",
    "§ 17 første ledd",
    "§ 21 andre ledd",
)
ITEMS_2 = (
    "§ 11 andre ledd",
    "§ 12 første ledd første punktum og tredje punktum",
    "§ 13 første ledd",
    "§ 18 første ledd og andre ledd andre punktum",
)
CP_1 = " ".join(
    f"{ACT}/{p}"
    for p in (
        "§11/ledd/1/setning/1", "§11/ledd/2", "§11/ledd/3", "§11/ledd/4", "§12/ledd/1/setning/1",
        "§12/ledd/1/setning/3", "§13/ledd/1", "§14/ledd/1", "§14/ledd/3", "§15/ledd/1",
        "§15/ledd/2", "§17/ledd/1", "§21/ledd/2",
    )
)  # fmt: skip
CP_2 = " ".join(
    f"{ACT}/{p}"
    for p in (
        "§11/ledd/2", "§12/ledd/1/setning/1", "§12/ledd/1/setning/3", "§13//ledd/1",
        "§18/ledd/1", "§18/ledd/2/setning/2",
    )
)  # fmt: skip
CLAUSE = (
    "Loven gjelder fra den tiden Kongen bestemmer. Kongen kan sette i kraft de enkelte "
    "bestemmelsene til forskjellig tid."
)
EXPECTED = tuple(
    (f"{LAW}#1:I:{index}.0", item, terms)
    for index, item, terms in (
        *((12 + k, item, ("Dagligvaretilsynet", "Konkurransetilsynet")) for k, item in
          enumerate(ITEMS_1)),
        *((20 + k, item, ("Markedsrådet", "Konkurranseklagenemnda")) for k, item in
          enumerate(ITEMS_2)),
    )
)  # fmt: skip
EARLIER = (  # part I's operations before the lists, as main reads them
    ("1.0", "replace_heading"), ("2.0", "unsupported"), ("3.0", "repeal_ledd"),
    ("3.1", "renumber"), ("3.2", "unsupported"), ("5.0", "replace_heading"),
    ("6.0", "unsupported"), ("7.0", "replace_punktum"), ("9.0", "replace_punktum"),
)  # fmt: skip


def _p(text: str) -> str:
    return f'<article class="defaultP">{text}</article>'


def _l(text: str) -> str:
    return f'<article class="legalP">{text}</article>'


def _change(parts: str, *inner: str, extra: str = "") -> str:
    return f'<article class="change" data-change-part="{parts}"{extra}>{"".join(inner)}</article>'


def _list(intro: str, items: tuple[str, ...]) -> str:
    entries = "".join(f'<li><article class="listArticle">{_l(i)}</article></li>' for i in items)
    return _p(intro) + f'<ul class="defaultList">{entries}</ul>'


def _lists(
    items_1: tuple[str, ...] = ITEMS_1, cp_1: str = CP_1, items_2: tuple[str, ...] = ITEMS_2
) -> str:
    return _change(cp_1, _list(LIST_1, items_1)) + _change(CP_2, _list(LIST_2, items_2))


EARLIER_MARKUP = (
    _change(f"{ACT}/§11", _p("§ 11 overskriften skal lyde:"),
            _p("<i>Konkurransetilsynets oppgaver etter loven</i>"))
    + _change(
        f"{ACT}/§11/ledd/4",
        _p("§ 11 fjerde ledd oppheves. Nåværende femte og sjette ledd blir fjerde og femte ledd. "
           "Femte ledd skal lyde:"),
        _l("Kongen eller departementet kan ikke omgjøre Konkurransetilsynets vedtak etter loven "
           "her."),
        extra=f' data-move-part="{ACT}/§11/ledd/5;;{ACT}/§11/ledd/4"'
        f' data-repeal-part="{ACT}/§11/ledd/4"',
    )
    + _change(f"{ACT}/§18", _p("§ 18 overskriften skal lyde:"),
              _p("<i>Konkurranseklagenemndas kompetanse etter loven</i>"))
    + _change(f"{ACT}/§18/ledd/2/setning/1", _p("§ 18 andre ledd første punktum skal lyde:"),
              _l("Konkurranseklagenemnda kan ikke av eget tiltak omgjøre Konkurransetilsynets "
                 "vedtak."))
    + _change(f"{ACT}/§19/setning/1", _p("§ 19 første punktum skal lyde:"),
              _l("Søksmål om Konkurransetilsynets eller Konkurranseklagenemndas vedtak etter "
                 "loven her skal rettes mot staten ved Konkurransetilsynet."))
)  # fmt: skip


def _section(label: str, body: str) -> str:
    return f'<section class="section" data-name="kap{label}"><h2>{label}</h2>{body}</section>'


def _law(
    part_i: str, part_ii: str = _l(CLAUSE), changes: tuple[str, ...] = (ACT,), intro: str = INTRO
) -> Document:
    listed = "".join(f"<li>{refid}</li>" for refid in changes)
    xml = (
        f'<html><body><header><dl><dd class="refid">{LAW}</dd>'
        '<dd class="dateInForce">Kongen bestemmer</dd>'
        '<dd class="dateOfPublication">2025-12-22 17:10</dd>'
        '<dd class="title">Lov om endringer i lov om god handelsskikk i dagligvarekjeden</dd>'
        f'<dd class="changesToDocuments"><ul>{listed}</ul></dd></dl></header><main>'
        + _p('Endringer i følgende lov:<ul class="defaultList"><li><article class="listArticle">'
             + _l("Lov 17. april 2020 nr. 29 om god handelsskikk i dagligvarekjeden.")
             + "</article></li></ul>")
        + _section("I", f'<article class="document-change" data-document="{ACT}">'
                   f"{_p(intro) if intro else ''}{part_i}</article>")
        + _section("II", part_ii)
        + "</main></body></html>"
    )  # fmt: skip
    return parse_document(xml.encode(), MEMBER)


def _member(**kwargs: object) -> Document:
    return _law(EARLIER_MARKUP + _lists(**kwargs))  # type: ignore[arg-type]


def _ops(document: Document) -> list[Operation]:
    return list(interpret(document).operations)


def _listed(document: Document) -> list[Operation]:
    """The operations read from a substitution list's items: no address, a quoted term pair."""
    return [op for op in _ops(document) if op.term_old is not None]


# 1. The member: every item is one refused operation, nothing else changes -------------------


def test_the_member_keeps_its_node_indices() -> None:
    nodes = _member().parts[1].nodes
    assert (nodes[11].text, nodes[19].text) == (LIST_1, LIST_2)
    assert tuple(n.text for n in nodes[12:19]) == ITEMS_1
    assert tuple(n.text for n in nodes[20:24]) == ITEMS_2
    assert {n.kind for n in nodes[12:19] + nodes[20:24]} == {"ledd"}


def test_every_item_is_one_refused_operation_of_the_amended_act() -> None:
    ops = _listed(_member())
    assert [(op.id, op.instruction, (op.term_old, op.term_new)) for op in ops] == list(EXPECTED)
    for op in ops:
        assert (op.kind, op.act, op.part, op.locations) == ("unsupported", ACT, "I", op.instruction)
        assert op.address.model_dump(exclude_defaults=True) == {}
        assert op.refusal is None  # refused by its kind alone, so it is filed once (#1326)


def test_the_operations_before_the_lists_are_unchanged() -> None:
    before = [op for op in _ops(_member()) if op.term_old is None]
    assert [(op.id, op.kind, op.act) for op in before] == [
        (f"{LAW}#1:I:{tag}", kind, ACT) for tag, kind in EARLIER
    ]
    assert before == _ops(_law(EARLIER_MARKUP))  # every field: refusal, renumbered, address


def test_the_list_intros_stay_no_operation_and_no_clause() -> None:
    reading = interpret(_member())
    assert reading.clauses == (CLAUSE,)
    assert not any(op.instruction in (LIST_1, LIST_2) for op in reading.operations)


def test_ids_are_unique() -> None:
    ids = [op.id for op in _ops(_member())]
    assert len(ids) == len(set(ids)) == len(EARLIER) + len(EXPECTED)


def test_a_two_pair_intro_gives_one_operation_per_pair() -> None:
    intro = "I følgende bestemmelser skal «a» og «b» endres til henholdsvis «c» og «d»:"
    document = _law(_change(CP_1, _list(intro, ITEMS_1[:1])))
    assert [(op.id, op.term_old, op.term_new) for op in _listed(document)] == [
        (f"{LAW}#1:I:2.0", "a", "c"), (f"{LAW}#1:I:2.1", "b", "d"),
    ]  # fmt: skip


# 2. Attribution only where the block, the header and the item agree ------------------------


def test_an_item_whose_markup_names_another_act_is_of_no_act() -> None:
    document = _law(_change(f"{OTHER}/§2", _list(LIST_1, ITEMS_1[:1])), changes=(ACT, OTHER))
    assert [(op.kind, op.act) for op in _listed(document)] == [("unsupported", None)]


def test_an_item_without_markup_is_of_no_act() -> None:
    document = _law(_list(LIST_1, ITEMS_1[:1]))
    assert [(op.kind, op.act) for op in _listed(document)] == [("unsupported", None)]


def test_a_block_act_the_header_does_not_list_is_of_no_act() -> None:
    document = _law(_change(CP_1, _list(LIST_1, ITEMS_1[:1])), changes=(OTHER,))
    assert [op.act for op in _listed(document)] == [None]


def test_an_unproven_block_intro_does_not_borrow_the_markup_act() -> None:
    intro = "I lov 1. januar 1999 om noe gjøres følgende endringer:"
    document = _law(_change(CP_1, _list(LIST_1, ITEMS_1[:1])), intro=intro)
    assert [(op.kind, op.act, op.instruction) for op in _listed(document)] == [
        ("unsupported", None, ITEMS_1[0]),
    ]


def test_markup_naming_two_acts_is_of_no_act() -> None:
    parts = f"{ACT}/§11 {OTHER}/§2"
    document = _law(_change(parts, _list(LIST_1, ITEMS_1[:1])), changes=(ACT, OTHER))
    assert [op.act for op in _listed(document)] == [None]


def test_the_amending_act_itself_is_never_the_target() -> None:
    acts = {op.act for op in _ops(_member())}
    assert LAW not in acts and acts == {ACT}


# 3. What stays as it was: F-b lists, own-act items, non-items, ends of lists ----------------


def test_an_item_naming_its_own_act_is_read_as_before_and_not_doubled() -> None:
    item = "lov 17. april 2020 nr. 29 § 11 første ledd"
    ops = _listed(_law(_change(CP_1, _list(LIST_1, (item,)))))
    assert [(op.id, op.kind, op.act) for op in ops] == [(f"{LAW}#1:I:2.0", "substitute_term", ACT)]


def test_a_multi_act_list_is_not_read_as_the_block_act_f_b() -> None:
    """An item naming an act makes the list a list of acts (#1213 F-b): not this change."""
    items = ("lov 17. juni 2005 nr. 62 om arbeidsmiljø", "§ 2 første ledd", "§ 3")
    ops = _listed(_law(_change(CP_1, _list(LIST_1, items)), changes=(ACT, OTHER)))
    assert [(op.kind, op.act, op.instruction) for op in ops] == [
        ("substitute_term", OTHER, "§ 2 første ledd"),
    ]  # the pending act is used once; "§ 3" stays F-b's, unread as on main


def test_after_an_item_of_an_unproven_act_no_item_takes_the_block_act() -> None:
    items = ("lov 1. januar 1999 om noe", "§ 2 første ledd")  # a date alone: unproven
    ops = _listed(_law(_change(CP_1, _list(LIST_1, items))))
    assert [(op.kind, op.act) for op in ops] == [("substitute_term", None)]  # as on main (#872)


def test_an_item_without_a_section_gives_nothing() -> None:
    assert _listed(_law(_change(CP_1, _list(LIST_1, ("kapittel 3 overskriften",))))) == []


def test_an_empty_list_gives_nothing() -> None:
    assert _listed(_law(_change(CP_1, _list(LIST_1, ())))) == []


def test_a_section_in_the_next_change_article_is_not_an_item() -> None:
    """The list ends with its change article, even where the next node follows at once."""
    after = _change(f"{ACT}/§30", _l("§ 30 første ledd"))
    document = _law(_change(CP_1, _list(LIST_1, ITEMS_1[:1])) + after)
    nodes = document.parts[1].nodes
    assert nodes[3].text == "§ 30 første ledd" and nodes[3].change != nodes[2].change
    assert [op.instruction for op in _listed(document)] == [ITEMS_1[0]]


def test_a_section_after_the_list_has_ended_is_not_an_item() -> None:
    after = _change(f"{ACT}/§20", _p("§ 20 skal lyde:"), _l("Ny tekst.")) + _l("§ 30 første ledd")
    ops = _listed(_law(_change(CP_1, _list(LIST_1, ITEMS_1[:1])) + after))
    assert [op.instruction for op in ops] == [ITEMS_1[0]]


@pytest.mark.parametrize("gap", [1, 2])
def test_a_list_broken_by_a_node_it_did_not_read_stays_broken(gap: int) -> None:
    """A node the list never reads (a consumed payload, an intro) ends it; nothing resumes it.

    The reader's loop is driven directly here: within one part, the grammar consumes the node
    after such a gap before it can reach the list, so only the guard itself can be shown.
    """
    document = _law(_list(LIST_1, ITEMS_1[:3]))
    reader, part, nodes = instructions._Reader(document), ("I", "1:I"), document.parts[1].nodes
    reader.act = ACT
    reader._paragraph(part, 1, nodes[1], ())
    reader._loose(nodes[2], True, part, 2)
    reader._loose(nodes[2 + gap], True, part, 2 + gap)
    if gap == 1:
        reader._loose(nodes[4], True, part, 4)
    assert [op.instruction for op in reader.operations] == list(ITEMS_1[: 3 if gap == 1 else 1])


def test_a_new_part_ends_the_list() -> None:
    document = _law(_change(CP_1, _list(LIST_1, ITEMS_1[:1])), part_ii=_l("§ 5 første ledd"))
    assert [op.part for op in _listed(document)] == ["I"]


def test_an_intro_naming_another_act_never_lends_the_block_act() -> None:
    """Main reads an intro inside an open list as an item naming its act (the F-b path): the
    section after it is that act's, never the block's, and no refused item is added there."""
    other = "I lov 17. juni 2005 nr. 62 om arbeidsmiljø gjøres følgende endringer:"
    part = _change(CP_1, _list(LIST_1, ITEMS_1[:1])) + _p(other) + _l("§ 2 første ledd")
    ops = _listed(_law(part, changes=(ACT, OTHER)))
    assert [(op.kind, op.act, op.instruction) for op in ops] == [
        ("unsupported", ACT, ITEMS_1[0]), ("substitute_term", OTHER, "§ 2 første ledd"),
    ]  # fmt: skip


def test_a_list_outside_any_amendment_block_is_refused_of_no_act() -> None:
    """#1331: no longer prose; the markup alone proves no act without the block's intro."""
    ops = _listed(_law(_change(CP_1, _list(LIST_1, ITEMS_1[:1])), intro=""))
    assert [(op.kind, op.act, op.instruction) for op in ops] == [
        ("unsupported", None, ITEMS_1[0]),
    ]


# 4. A refused item is nobody's neighbour: renumbering reads past it (review of e91fede8) ----

REPLACED = _change(
    f"{ACT}/§19/setning/2", _p("§ 19 andre punktum skal lyde:"), _l("Ny tekst.")
)  # fmt: skip
RENUMBERED = _change(f"{ACT}/§19", _l("§ 19 nåværende andre punktum blir nytt tredje punktum."))


def _proof(between: str, changes: tuple[str, ...] = (ACT,)) -> list[tuple[str, str | None]]:
    ops = _ops(_law(REPLACED + between + RENUMBERED, changes=changes))
    return [(op.kind, op.refusal) for op in ops if op.term_old is None]


@pytest.mark.parametrize(
    ("markup", "changes"),
    [(f"{ACT}/§13/ledd/1", (ACT,)), ("", (ACT,)), (f"{OTHER}/§2", (ACT, OTHER))],
)
def test_an_item_between_a_punktum_and_its_renumbering_changes_nothing(
    markup: str, changes: tuple[str, ...]
) -> None:
    """Without the list the renumbering proves an insertion; with it, still exactly that."""
    listed = _list(LIST_1, ("§ 13 første ledd",))
    between = _change(markup, listed) if markup else listed
    assert _proof("") == [("insert_punktum", None), ("renumber", None)]
    assert _proof(between, changes) == _proof("")
    assert len(_listed(_law(REPLACED + between + RENUMBERED, changes=changes))) == 1


def test_an_item_naming_a_moving_punktum_refuses_no_replacement() -> None:
    item = _change(CP_1, _list(LIST_1, ("§ 19 andre punktum, som blir tredje punktum",)))
    ops = _ops(_law(REPLACED + item))
    assert [(op.kind, op.refusal) for op in ops] == [
        ("replace_punktum", None), ("unsupported", None),
    ]  # fmt: skip


def test_an_item_before_the_first_act_of_a_list_of_acts_is_withdrawn() -> None:
    """The list turns out to name acts (F-b): it reads as on main, its act-less head unread."""
    items = ("§ 9 første ledd", "lov 17. juni 2005 nr. 62 om arbeidsmiljø", "§ 2 første ledd")
    ops = _listed(_law(_change(CP_1, _list(LIST_1, items)), changes=(ACT, OTHER)))
    assert [(op.kind, op.act, op.instruction) for op in ops] == [
        ("substitute_term", OTHER, "§ 2 første ledd"),
    ]  # fmt: skip


def test_a_withdrawn_list_keeps_the_items_of_an_earlier_list() -> None:
    first = _change(CP_1, _list(LIST_1, ITEMS_1[:1]))
    items = ("§ 9 første ledd", "lov 17. juni 2005 nr. 62 om arbeidsmiljø", "§ 2 første ledd")
    second = _change(CP_2, _list(LIST_2, items))
    ops = _listed(_law(first + second, changes=(ACT, OTHER)))
    assert [(op.kind, op.instruction) for op in ops] == [
        ("unsupported", ITEMS_1[0]), ("substitute_term", "§ 2 første ledd"),
    ]  # fmt: skip


def test_first_named_act_withdraws_every_pair_from_each_preceding_item() -> None:
    intro = "I følgende bestemmelser skal «a» og «b» endres til henholdsvis «c» og «d»:"
    items = (
        "§ 9 første ledd",
        "§ 10 første ledd",
        "lov 17. juni 2005 nr. 62 om arbeidsmiljø",
        "§ 2 første ledd",
    )
    ops = _listed(_law(_change(CP_1, _list(intro, items)), changes=(ACT, OTHER)))
    assert [(op.kind, op.act, op.instruction, op.term_old, op.term_new) for op in ops] == [
        ("substitute_term", OTHER, "§ 2 første ledd", "a", "c"),
        ("substitute_term", OTHER, "§ 2 første ledd", "b", "d"),
    ]


# 5. The replay: always refused, never applied, never lifting another problem -----------------

BLANKET = "lov/2019-06-14-99"  # the blanket fixtures' act; the item's kind decides, not its act
REASON = "partial decision outside the grammar"


def _item(act: str | None = BLANKET) -> Operation:
    return _listed(_member())[0].model_copy(update={"act": act})


def _text(state: ReplayState) -> dict[str, tuple[str, ...]]:
    return {p.key: tuple(ledd.text for ledd in p.ledd) for p in state.provisions}


def test_a_dated_item_in_force_is_an_act_level_problem_and_replaces_nothing() -> None:
    op = _item()
    state = _state(_event(op, Timing(status="dated", effective=date(2022, 1, 1))))
    assert state.act_level_problems == (f"{op.id}: unsupported instruction: {ITEMS_1[0]}",)
    assert state.applied == ()
    assert _text(state) == _text(_state())
    assert _proven(_state()) and _proven(state) == set()


def test_an_unresolved_item_is_an_act_level_problem_at_any_d() -> None:
    op = _item()
    timing = Timing(status="unresolved", reason=REASON, known_from=date(2025, 12, 22))
    state = _state(_event(op, timing), at=date(2023, 1, 1))  # before known_from: D9
    assert state.act_level_problems == (f"{op.id}: target unknown, commencement {REASON}",)
    assert _text(state) == _text(_state(at=date(2023, 1, 1)))


def test_a_pending_item_is_pending_and_a_future_one_is_future() -> None:
    op = _item()
    pending = _state(_event(op, Timing(status="pending", reason="Kongen bestemmer")))
    future = _state(_event(op, Timing(status="dated", effective=date(2030, 1, 1))))
    assert (pending.pending, pending.act_level_problems) == ((op.id,), ())
    assert (future.future, future.act_level_problems) == ((op.id,), ())


def test_an_item_of_no_act_is_unattributed() -> None:
    op = _item(act=None)
    state = _state(_event(op, Timing(status="dated", effective=date(2022, 1, 1))))
    assert state.act_level_problems == (
        f"{op.id}: unattributed operation, act unknown (lti/2022/nl-20220101-001.xml)",
    )


def test_an_item_keeps_every_other_problem() -> None:
    op, other = _item(), _item().model_copy(update={"id": "y#I:0.0", "instruction": "z"})
    dated = Timing(status="dated", effective=date(2022, 1, 1))
    state = _state(_event(other, dated), _event(op, dated))
    assert set(_state(_event(other, dated)).act_level_problems) < set(state.act_level_problems)


@pytest.mark.parametrize("version", [run.REPLAY_VERSION])
def test_the_replay_version_names_this_change(version: str) -> None:
    assert version == "legaltime-replay-42"
