"""#1197 E2: a renumbering the reader cannot absorb takes its section from the source's move part.

lov/2026-06-19-35 part I (member ``lti/2026/nl-20260619-035.xml``) says "§ 10-17 andre til
fjerde ledd skal lyde:" and then, in its own change article, "Nåværende fjerde ledd blir nytt
femte ledd." The pair may mean an insertion or a lone renumbering; the reader absorbs neither,
so the renumbering had an empty address and ADR-0020 D7 counted it against the whole act.
Its change article carries ``data-move-part="lov/2021-06-18-97/§10-17/ledd/4;;…/ledd/5"``:
the source names the section. The renumbering now takes that section and nothing else. It is
still never applied (it is not absorbed), so the problem lands on § 10-17 instead of the act.

Sentences are quoted from that member; markup and headers are synthetic.
"""

from datetime import date, datetime

import pytest

from lovspor.legaltime import instructions, moved, replay, run, verify
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.instructions import Operation, interpret
from lovspor.legaltime.replay import Event
from tests.unit.test_legaltime_phase4_blanket import _load

BV = "lov/2021-06-18-97"
LAW = "lov/2026-06-19-35"
INTRO = "I lov 18. juni 2021 nr. 97 om barnevern gjøres følgende endringer:"
REPLACE = "§ 10-17 andre til fjerde ledd skal lyde:"
RENUMBER = "Nåværende fjerde ledd blir nytt femte ledd."
MOVE = f"{BV}/§10-17/ledd/4;;{BV}/§10-17/ledd/5"


def _ledd(text: str) -> str:
    return f'<article class="legalP">{text}</article>'


def _change(body: str, change: str | None = None, move: str | None = None) -> str:
    attrs = f' data-change-part="{change}"' if change else ""
    attrs += f' data-move-part="{move}"' if move is not None else ""
    return f'<article class="change"{attrs}>{body}</article>'


def _law(*articles: str, intro: str = INTRO) -> Document:
    listed = f"<li>{BV}</li>"
    xml = (
        f'<html><body><header><dl><dd class="refid">{LAW}</dd>'
        '<dd class="dateInForce">Kongen bestemmer</dd>'
        '<dd class="dateOfPublication">2026-06-19 15:00</dd>'
        '<dd class="title">Lov om endringer i barnevernsloven</dd>'
        f'<dd class="changesToDocuments"><ul>{listed}</ul></dd></dl></header><main>'
        '<section class="section"><h2>I</h2><article class="legalArticle">'
        + _ledd(intro)
        + "".join(articles)
        + "</article></section></main></body></html>"
    )
    return parse_document(xml.encode(), "lti/2026/nl-20260619-035.xml")


def _pair(move: str | None = MOVE, renumber: str = RENUMBER) -> Document:
    replace = _change(
        _ledd(REPLACE) + _ledd("Nytt andre ledd.") + _ledd("Nytt tredje ledd.")
        + _ledd("Nytt fjerde ledd."),
        change=f"{BV}/§10-17/ledd/2 {BV}/§10-17/ledd/3 {BV}/§10-17/ledd/4",
    )  # fmt: skip
    return _law(replace, _change(_ledd(renumber), move=move))


def _before(label: str) -> str:
    """An instruction naming ``label`` in its own change article, before a renumbering."""
    return _change(_ledd(f"{label} skal lyde:") + _ledd("Ny tekst."))


def _renumbers(document: Document) -> list[Operation]:
    return [op for op in interpret(document).operations if op.kind == "renumber"]


# 1. The proven move part names the section --------------------------------------------------


def test_the_move_part_gives_the_renumbering_its_section_only() -> None:
    (op,) = _renumbers(_pair())
    assert op.address.model_dump(exclude_defaults=True) == {"section": "§10-17"}
    assert (op.act, op.absorbed_by, op.instruction) == (BV, None, RENUMBER)


def test_the_replacement_before_it_is_unchanged() -> None:
    ops = interpret(_pair()).operations
    assert [(op.kind, op.address.section, op.address.ledd) for op in ops] == [
        ("replace_ledd", "§10-17", 2), ("renumber", "§10-17", None),
    ]  # fmt: skip


def test_a_punktum_move_part_names_its_section() -> None:
    move = f"{BV}/§3-2/setning/4;;{BV}/§3-2/setning/5"
    document = _law(
        _before("§ 3-2"),
        _change(_ledd("Nåværende fjerde punktum blir nytt femte punktum."), move=move),
    )
    (op,) = _renumbers(document)
    assert op.address.model_dump(exclude_defaults=True) == {"section": "§3-2"}


def test_a_move_part_inside_a_ledd_names_its_section() -> None:
    move = f"{BV}/§8-1/ledd/2/setning/3;;{BV}/§8-1/ledd/2/setning/4"
    document = _law(
        _before("§ 8-1"),
        _change(_ledd("Nåværende tredje punktum blir nytt fjerde punktum."), move=move),
    )
    (op,) = _renumbers(document)
    assert op.address.model_dump(exclude_defaults=True) == {"section": "§8-1"}


# 2. Fail-closed: anything the move part does not prove leaves the address empty ---------------


@pytest.mark.parametrize(
    "move",
    [
        None,  # no move part
        "",  # an empty one
        f"{BV}/§10-17/ledd/4",  # one side only
        f"{MOVE} garbage",  # a proven entry beside one it cannot read
        f"{BV}/§10-17/ledd/4;;{BV}/§10-17/ledd/5;;{BV}/§10-17/ledd/6",  # three sides
        "lov/2005-06-17-64/§10-17/ledd/4;;lov/2005-06-17-64/§10-17/ledd/5",  # another act
        f"{BV}/§10-17/ledd/4;;lov/2005-06-17-64/§10-17/ledd/5",  # two acts
        f"{BV}/§10-17/ledd/4;;{BV}/§10-18/ledd/5",  # two sections
        f"{BV}/§10-17/ledd/3;;{BV}/§10-17/ledd/5",  # numbers the sentence does not state
        f"{BV}/§10-17/ledd/4;;{BV}/§10-17/ledd/6",
        f"{BV}/§10-17/setning/4;;{BV}/§10-17/setning/5",  # punktum for a ledd sentence
        f"{BV}/§10-17;;{BV}/§10-17",  # no unit at all
        f"{BV}/kap10/ledd/4;;{BV}/kap10/ledd/5",  # not a section
        f"{BV}/§10-17/ledd/4;;{BV}/§10-17/ledd/5 {BV}/§10-18/ledd/4;;{BV}/§10-18/ledd/5",
    ],
)
def test_an_unproven_move_part_leaves_the_address_empty(move: str | None) -> None:
    (op,) = _renumbers(_pair(move))
    assert op.address.model_dump(exclude_defaults=True) == {}


TWO = "Nåværende fjerde og femte ledd blir nytt femte og sjette ledd."


def test_two_moves_in_one_section_name_it() -> None:
    move = f"{BV}/§10-17/ledd/4;;{BV}/§10-17/ledd/5 {BV}/§10-17/ledd/5;;{BV}/§10-17/ledd/6"
    (op,) = _renumbers(_law(_before("§ 10-17"), _change(_ledd(TWO), move=move)))
    assert op.address.model_dump(exclude_defaults=True) == {"section": "§10-17"}


@pytest.mark.parametrize(
    "move",
    [
        f"{BV}/§10-17/ledd/4;;{BV}/§10-17/ledd/5",
        f"{BV}/§10-17/ledd/5;;{BV}/§10-17/ledd/6 {BV}/§10-17/ledd/4;;{BV}/§10-17/ledd/5",
        f"{BV}/§10-17/ledd/4;;{BV}/§10-17/ledd/5 "
        f"{BV}/§10-17/ledd/5;;{BV}/§10-17/ledd/6 "
        f"{BV}/§10-17/ledd/6;;{BV}/§10-17/ledd/7",
    ],
    ids=["missing-pair", "reversed-pairs", "extra-pair"],
)
def test_move_pairs_must_match_the_sentence_exactly(move: str) -> None:
    (op,) = _renumbers(_law(_before("§ 10-17"), _change(_ledd(TWO), move=move)))
    assert op.address.model_dump(exclude_defaults=True) == {}


def test_only_the_immediately_preceding_instruction_can_agree() -> None:
    document = _law(
        _before("§ 10-17"),
        _before("§ 10-18"),
        _change(_ledd(RENUMBER), move=MOVE),
    )
    (op,) = _renumbers(document)
    assert op.address.model_dump(exclude_defaults=True) == {}


@pytest.mark.parametrize(
    "move",
    [
        f"{BV}/§10-17/ledd/4;;{BV}/§10-17/ledd/5 {BV}/§10-18/ledd/5;;{BV}/§10-18/ledd/6",
        f"{BV}/§10-17/ledd/4;;{BV}/§10-17/ledd/5 garbage",
    ],
    ids=["two-sections", "one-entry-unreadable"],
)
def test_two_moves_that_do_not_agree_leave_the_address_empty(move: str) -> None:
    (op,) = _renumbers(_law(_before("§ 10-17"), _change(_ledd(TWO), move=move)))
    assert op.address.model_dump(exclude_defaults=True) == {}


def test_a_move_between_ledd_is_not_a_punktum_move() -> None:
    move = f"{BV}/§8-1/ledd/2/setning/3;;{BV}/§8-1/ledd/3/setning/4"
    document = _law(
        _before("§ 8-1"),
        _change(_ledd("Nåværende tredje punktum blir nytt fjerde punktum."), move=move),
    )
    (op,) = _renumbers(document)
    assert op.address.model_dump(exclude_defaults=True) == {}


def test_a_section_the_sentence_names_is_never_replaced() -> None:
    sentence = "§ 10-17 nåværende fjerde ledd blir nytt femte ledd."
    move = f"{BV}/§10-18/ledd/4;;{BV}/§10-18/ledd/5"
    (op,) = _renumbers(_law(_change(_ledd(sentence), move=move)))
    assert op.address.section == "§10-17"


def test_a_move_part_naming_another_section_than_the_text_is_not_trusted() -> None:
    # lov/2025-04-25-13 and lov/2025-06-20-67 part III (lov/1999-07-02-63): the text rewrites
    # § 3-3, the markup's move part names § 3-1. Neither source alone proves the section.
    replace = _change(_ledd("§ 3-3 andre og tredje ledd skal lyde:") + _ledd("Ny tekst."))
    move = f"{BV}/§3-1/ledd/3;;{BV}/§3-1/ledd/4"
    sentence = "Nåværende tredje ledd blir nytt fjerde ledd."
    (op,) = _renumbers(_law(replace, _change(_ledd(sentence), move=move)))
    assert op.address.model_dump(exclude_defaults=True) == {}


def test_without_an_instruction_before_it_the_move_part_alone_is_not_enough() -> None:
    (op,) = _renumbers(_law(_change(_ledd(RENUMBER), move=MOVE)))
    assert op.address.model_dump(exclude_defaults=True) == {}


def test_an_instruction_before_it_without_a_section_is_not_enough() -> None:
    before = _change(_ledd("Lovens tittel skal lyde:") + _ledd("Ny tittel."))
    (op,) = _renumbers(_law(before, _change(_ledd(RENUMBER), move=MOVE)))
    assert op.address.model_dump(exclude_defaults=True) == {}


def test_a_member_with_no_operations_reads_as_before() -> None:
    assert interpret(_law(_ledd("Loven trer i kraft straks."))).operations == ()


def test_a_section_the_sentence_names_beats_an_agreeing_move_part() -> None:
    sentence = "§ 10-17 nåværende fjerde ledd blir nytt femte ledd."
    move = f"{BV}/§10-18/ledd/4;;{BV}/§10-18/ledd/5"
    (op,) = _renumbers(_law(_before("§ 10-18"), _change(_ledd(sentence), move=move)))
    assert op.address.section == "§10-17"


def test_an_instruction_of_another_act_before_it_is_not_agreement() -> None:
    other = "I lov 17. juni 2005 nr. 64 om barnehager gjøres følgende endringer:"
    articles = (_ledd(other), _before("§ 10-17"), _ledd(INTRO), _change(_ledd(RENUMBER), move=MOVE))
    (op,) = _renumbers(_law(*articles, intro="Følgende endringer gjøres:"))
    assert (op.act, op.address.model_dump(exclude_defaults=True)) == (BV, {})


def test_an_instruction_of_another_part_before_it_is_not_agreement() -> None:
    part_two = (
        '</article></section><section class="section"><h2>II</h2><article class="legalArticle">'
        + _ledd(INTRO)
    )
    (op,) = _renumbers(_law(_before("§ 10-17"), part_two, _change(_ledd(RENUMBER), move=MOVE)))
    assert (op.part, op.address.model_dump(exclude_defaults=True)) == ("II", {})


def test_a_sentence_the_shift_grammar_cannot_read_is_not_addressed() -> None:
    # the lov/2024-06-21-51 § 5-11 shape: section inside the sentence, after "Nåværende"
    sentence = "Nåværende § 5-11 andre ledd tredje punktum blir nytt fjerde punktum."
    move = f"{BV}/§5-11/ledd/2/setning/3;;{BV}/§5-11/ledd/2/setning/4"
    (op,) = _renumbers(_law(_change(_ledd(sentence), move=move)))
    assert op.address.model_dump(exclude_defaults=True) == {}


def test_an_absorbed_renumbering_keeps_its_own_address() -> None:
    insert = _change(_ledd("§ 10-17 nytt fjerde ledd skal lyde:") + _ledd("Nytt fjerde ledd."))
    (op,) = _renumbers(_law(insert, _change(_ledd(RENUMBER), move=MOVE)))
    assert op.absorbed_by is not None
    assert op.address.model_dump(exclude_defaults=True) == {"section": "§10-17"}


def test_a_renumbering_of_no_act_is_not_addressed() -> None:
    document = _law(_change(_ledd(RENUMBER), move=MOVE), intro="Følgende endringer gjøres:")
    (op,) = _renumbers(document)
    assert (op.act, op.address.model_dump(exclude_defaults=True)) == (None, {})


# 3. Replay: never applied; the problem is the section's, not the act's ------------------------

ACT = "lov/2019-06-14-99"  # the blanket fixtures' act
ENACTED = Timing(status="dated", effective=date(2021, 1, 1))
UNRESOLVED = Timing(status="unresolved", reason="commencement sentence outside the grammar")


def _event(section: str | None, timing: Timing) -> Event:
    address = {"section": section} if section else {}
    op = Operation(
        id=f"{LAW}#1:I:30.0", kind="renumber", act=ACT, address=address, instruction=RENUMBER,
        part="I",
    )  # type: ignore[arg-type]  # fmt: skip
    return Event(
        sequence=0, law=LAW, member="lti/2026/nl-20260619-035.xml", operation=op, timing=timing,
        published_at=datetime(2026, 6, 19, 15, 0),
    )  # fmt: skip


@pytest.mark.parametrize(
    ("timing", "reason"),
    [
        (UNRESOLVED, "commencement commencement sentence outside the grammar"),
        (
            Timing(status="dated", effective=date(2022, 1, 1)),
            "renumbering not implied by the operation before it",
        ),
    ],
)
def test_an_addressed_renumbering_is_a_problem_of_its_section_only(
    timing: Timing, reason: str
) -> None:
    state = replay.replay(_load("enacting.xml"), ENACTED, [_event("§3", timing)], date(2023, 1, 1))
    assert state.act_level_problems == ()
    assert state.applied == ()
    (target,) = [p for p in state.provisions if p.key == "§3"]
    assert target.problems == (f"{LAW}#1:I:30.0: {reason}",)
    verdicts = {s.key: s.verdict for s in verify.verify(state, _load("consolidated.xml")).sections}
    assert verdicts["§3"] == "unresolved"
    assert any(v != "unresolved" for k, v in verdicts.items() if k != "§3")


def test_without_an_address_it_stays_an_act_level_problem() -> None:
    state = replay.replay(
        _load("enacting.xml"), ENACTED, [_event(None, UNRESOLVED)], date(2023, 1, 1)
    )
    assert state.act_level_problems == (
        f"{LAW}#1:I:30.0: target unknown, commencement commencement sentence outside the grammar",
    )


def test_the_replay_version_moves() -> None:
    assert run.REPLAY_VERSION == "legaltime-replay-35"


def test_moves_in_two_sections_name_no_section_whatever_the_text_before_says() -> None:
    stated = instructions._shift(TWO)
    assert stated is not None
    entries = (f"{BV}/§10-17/ledd/4;;{BV}/§10-17/ledd/5", f"{BV}/§10-18/ledd/5;;{BV}/§10-18/ledd/6")
    assert moved._section(entries, BV, stated) is None  # neither of two sections


def test_nested_change_articles_keep_their_own_move_parts() -> None:
    inner_move = f"{BV}/§3-2/ledd/1;;{BV}/§3-2/ledd/2"
    document = _law(
        _change(
            _ledd("Outer before.")
            + _change(_ledd("Inner with move."), move=inner_move)
            + _change(_ledd("Inner without move."))
            + _ledd("Outer after."),
            move=f"{MOVE}  {inner_move}",
        )
    )
    nodes = {node.text: node for part in document.parts for node in part.nodes}
    assert nodes["Outer before."].move_part == (MOVE, inner_move)
    assert nodes["Outer after."].move_part == (MOVE, inner_move)
    assert nodes["Inner with move."].move_part == (inner_move,)
    assert nodes["Inner without move."].move_part == ()
    assert nodes["Outer before."].change == nodes["Outer after."].change
    assert (
        len(
            {
                nodes[text].change
                for text in ("Outer before.", "Inner with move.", "Inner without move.")
            }
        )
        == 3
    )
