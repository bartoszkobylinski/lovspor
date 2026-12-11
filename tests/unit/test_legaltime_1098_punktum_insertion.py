"""#1098: ``X punktum skal lyde`` + ``Nåværende X punktum blir X+1`` inserts, never replaces.

lov/2025-12-22-115 part IV amends barnevernsloven (lov/2021-06-18-97) § 14-22 første ledd:
``#4:IV:16.0`` "§ 14-22 første ledd annet punktum skal lyde: …" and, right after it,
``#4:IV:18.0`` "Nåværende annet og tredje punktum blir tredje og nytt fjerde punktum." Read
together they insert a new second punktum: the old second and third move to third and fourth.
The replay applied 16.0 as a replacement, so the old second punktum was lost, and refused 18.0
("renumbering not implied by the operation before it").

The reading "insertion" is taken only when the text proves it: the two sentences are consecutive
operations of one part and one act, in one section, the replaced punktum is a single one, and
the renumbering moves exactly that punktum and the ones after it, each by one. A renumbering
that moves the replaced punktum in any other way refuses the replacement on its provision:
the text is never rewritten as if nothing moved.

Sentences are quoted from the pinned members; markup, headers and legal text are synthetic.
"""

from datetime import date
from pathlib import Path

import pytest

from lovspor.legaltime import renumbering, replay, run
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.instructions import Operation, _shift, interpret
from lovspor.legaltime.replay import Event, ProvisionState, ReplayState

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "legaltime"
ENACTED = Timing(status="dated", effective=date(2021, 1, 1))
DATED = Timing(status="dated", effective=date(2022, 1, 1))
LAW = "lov/2021-06-01-7"
INTRO = "I lov 14. juni 2019 nr. 99 om prøving gjøres følgende endringer:"
FIRST = "Loven gjelder prøving av fylkesmannen."
SECOND = "Den gjelder også retting."
THIRD = "Den gjelder ikke klage."
NEW = "Den gjelder også omgjøring."
REPLACE = "§ 1 første ledd annet punktum skal lyde:"
BVL = "Nåværende annet og tredje punktum blir tredje og nytt fjerde punktum."
REFUSED = "a later renumbering moves the replaced punktum: not provably an insertion"


def _instruction(text: str) -> str:
    return f'<article class="defaultP">{text}</article>'


def _text(text: str) -> str:
    return f'<article class="legalP">{text}</article>'


def _part(label: str, *articles: str) -> str:
    body = _instruction(INTRO) + "".join(articles)
    return f'<section class="section"><h2>{label}</h2>{body}</section>'


def _amending(*parts: str) -> Document:
    body = (
        f'<html><body><header><dl><dd class="refid">{LAW}</dd></dl></header>'
        f"<main>{''.join(parts)}</main></body></html>"
    )
    return parse_document(body.encode(), "lti/2021/x.xml")


def _baseline(third: bool = True) -> Document:
    """The blanket fixture, with a third punktum in § 1 første ledd unless ``third`` is off."""
    enacting = (FIXTURES / "enacting.xml").read_bytes()
    if third:
        enacting = enacting.replace(SECOND.encode(), f"{SECOND} {THIRD}".encode(), 1)
    return parse_document(enacting, "lti/x/enacting.xml")


def _ops(*parts: str) -> tuple[Operation, ...]:
    return interpret(_amending(*parts)).operations


def _state(*parts: str, third: bool = True) -> ReplayState:
    events = [
        Event(sequence=i, law=LAW, member="m", operation=op, timing=DATED, published_at=None)
        for i, op in enumerate(_ops(*parts))
    ]
    return replay.replay(_baseline(third), ENACTED, events, date(2023, 1, 1))


def _section_one(state: ReplayState) -> ProvisionState:
    return next(p for p in state.provisions if p.key == "§1")


def _bvl(renumber: str = BVL, replace: str = REPLACE, payload: str = NEW) -> str:
    return _part("I", _instruction(replace), _text(payload), _instruction(renumber))


# 1. The barnevernsloven § 14-22 shape: an insertion -----------------------------------------


def test_the_pair_reads_as_an_insertion_and_an_absorbed_renumbering() -> None:
    ops = _ops(_bvl())
    assert [op.kind for op in ops] == ["insert_punktum", "renumber"]
    assert ops[0].address.model_dump(exclude_defaults=True) == {
        "section": "§1", "ledd": 1, "punktum": 2,
    }  # fmt: skip
    assert ops[1].absorbed_by == ops[0].id
    assert ops[1].address.model_dump(exclude_defaults=True) == {"section": "§1", "ledd": 1}
    assert ops[0].renumbered == (2, 3)  # the replay checks the ledd has exactly 3 punktum


def test_the_new_second_punktum_goes_in_and_the_old_ones_move_up_nothing_lost() -> None:
    state = _state(_bvl())
    assert state.unresolved == () and state.act_level_problems == ()
    first_ledd = _section_one(state).ledd[0].text
    assert first_ledd == f"{FIRST} {NEW} {SECOND} {THIRD}"
    assert _section_one(state).status == "replayed"
    assert len(_section_one(state).applied) == 2


@pytest.mark.parametrize(
    "renumber",
    [
        "Nåværende annet til tredje punktum blir tredje til nytt fjerde punktum.",
        "§ 1 nåværende annet og tredje punktum blir tredje og nytt fjerde punktum.",
    ],
    ids=["til-range", "section-named"],
)
def test_other_wordings_of_the_same_shift_insert_too(renumber: str) -> None:
    ops = _ops(_bvl(renumber))
    assert [op.kind for op in ops] == ["insert_punktum", "renumber"]
    assert ops[1].absorbed_by == ops[0].id
    assert _section_one(_state(_bvl(renumber))).ledd[0].text == f"{FIRST} {NEW} {SECOND} {THIRD}"


@pytest.mark.parametrize(
    "renumber",
    [
        "Nåværende annet punktum blir nytt tredje punktum.",
        "Gjeldende annet punktum blir tredje punktum.",
    ],
    ids=["one-punktum", "gjeldende"],
)
def test_a_renumbering_naming_every_later_punktum_inserts(renumber: str) -> None:
    state = _state(_bvl(renumber), third=False)
    assert _section_one(state).ledd[0].text == f"{FIRST} {NEW} {SECOND}"
    assert _section_one(state).status == "replayed" and state.unresolved == ()


UNNAMED = "the renumbering names punktum 2 to 2, the ledd has 3: not provably an insertion"


def test_an_old_punktum_the_renumbering_does_not_name_refuses_the_insertion() -> None:
    """``Nåværende annet punktum blir nytt tredje punktum`` on three punktum: the old third is
    not said to move, so the source does not prove the insertion; nothing is rewritten."""
    renumber = "Nåværende annet punktum blir nytt tredje punktum."
    ops = _ops(_bvl(renumber))
    assert ops[0].kind == "insert_punktum"
    state = _state(_bvl(renumber))
    assert _section_one(state).ledd[0].text == f"{FIRST} {SECOND} {THIRD}"
    assert f"{ops[0].id}: {UNNAMED}" in _section_one(state).problems
    assert (ops[0].id, UNNAMED) in state.unresolved


def test_a_renumbering_naming_a_punktum_the_ledd_lacks_refuses_the_insertion() -> None:
    state = _state(_bvl(), third=False)
    assert _section_one(state).ledd[0].text == f"{FIRST} {SECOND}"
    assert _section_one(state).status == "unresolved"


def test_a_payload_of_two_sentences_is_refused_and_the_text_kept() -> None:
    state = _state(_bvl(payload=f"{NEW} Den gjelder også klage."))
    assert _section_one(state).ledd[0].text == f"{FIRST} {SECOND} {THIRD}"
    assert _section_one(state).status == "unresolved"


# 2. A renumbering that moves the replaced punktum otherwise: the replacement is refused -----


@pytest.mark.parametrize(
    ("replace", "renumber"),
    [
        # lov/2025-06-10-31 I:36.0: first and second rewritten, old second becomes third
        ("§ 1 første ledd første og annet punktum skal lyde:", BVL),
        # lov/2015-12-18-115 IV:35.0: two rewritten, the first of them moved by two
        ("§ 1 første ledd annet og tredje punktum skal lyde:",
         "Nåværende annet punktum blir nytt fjerde punktum."),
        # the replaced punktum moved by two
        (REPLACE, "Nåværende annet punktum blir nytt fjerde punktum."),
        # a gap in the moved punktum
        (REPLACE, "Nåværende annet og fjerde punktum blir tredje og femte punktum."),
        # the last punktum, whatever its number
        ("§ 1 første ledd siste punktum skal lyde:",
         "Nåværende tredje punktum blir nytt fjerde punktum."),
        # two rewritten, both moved up by one: not one inserted punktum
        ("§ 1 første ledd annet og tredje punktum skal lyde:", BVL),
    ],
    ids=["range-ending-at-shift", "range-delta-two", "delta-two", "gap", "siste", "range-up-one"],
)  # fmt: skip
def test_a_shift_of_the_replaced_punktum_that_proves_no_insertion_refuses_it(
    replace: str, renumber: str
) -> None:
    ops = _ops(_bvl(renumber, replace))
    assert ops[0].kind == "replace_punktum"
    state = _state(_bvl(renumber, replace))
    assert _section_one(state).ledd[0].text == f"{FIRST} {SECOND} {THIRD}"
    assert f"{ops[0].id}: {REFUSED}" in _section_one(state).problems
    assert ops[0].id not in state.applied
    assert (ops[0].id, REFUSED) in state.unresolved


def test_a_renumbering_in_another_part_proves_no_insertion() -> None:
    parts = (
        _part("I", _instruction(REPLACE), _text(NEW)),
        _part("II", _instruction(BVL)),
    )
    ops = _ops(*parts)
    assert [op.kind for op in ops] == ["replace_punktum", "renumber"]
    state = _state(*parts)
    assert _section_one(state).ledd[0].text == f"{FIRST} {SECOND} {THIRD}"
    assert f"{ops[0].id}: {REFUSED}" in _section_one(state).problems


# 3. Unchanged: renumberings that do not move the replaced punktum -----------------------------


def test_a_renumbering_of_another_section_leaves_the_replacement_alone() -> None:
    renumber = "§ 2 nåværende annet punktum blir nytt tredje punktum."
    ops = _ops(_bvl(renumber))
    assert [op.kind for op in ops] == ["replace_punktum", "renumber"]
    assert ops[1].absorbed_by is None
    state = _state(_bvl(renumber))
    assert _section_one(state).ledd[0].text == f"{FIRST} {NEW} {THIRD}"


def test_a_renumbering_of_ledd_leaves_a_punktum_replacement_alone() -> None:
    ops = _ops(_bvl("Nåværende annet ledd blir nytt tredje ledd."))
    assert [op.kind for op in ops] == ["replace_punktum", "renumber"]


def test_a_renumbering_after_the_replaced_punktum_leaves_it_alone() -> None:
    ops = _ops(_bvl("Nåværende tredje punktum blir nytt fjerde punktum."))
    assert [op.kind for op in ops] == ["replace_punktum", "renumber"]
    assert (
        _section_one(_state(_bvl("Nåværende tredje punktum blir nytt fjerde punktum.")))
        .ledd[0]
        .text
        == f"{FIRST} {NEW} {THIRD}"
    )


def test_a_renumbering_before_the_replaced_punktum_refuses_it() -> None:
    """Moving an earlier punktum may shift the replaced one (review F3): not provable."""
    replace = "§ 1 første ledd tredje punktum skal lyde:"
    for renumber in ("Nåværende annet punktum blir nytt tredje punktum.",
                     "Nåværende første punktum blir annet punktum."):  # fmt: skip
        ops = _ops(_bvl(renumber, replace))
        assert [op.kind for op in ops] == ["replace_punktum", "renumber"]
        assert ops[0].refusal == REFUSED


def test_a_ledd_replacement_before_a_punktum_renumbering_is_not_refused() -> None:
    replace = "§ 1 første ledd skal lyde:"
    ops = _ops(_bvl("Nåværende annet punktum blir nytt tredje punktum.", replace))
    assert [op.kind for op in ops] == ["replace_ledd", "renumber"]
    assert ops[0].refusal is None


def test_a_replacement_with_no_renumbering_after_it_is_still_a_replacement() -> None:
    parts = _part("I", _instruction(REPLACE), _text(NEW))
    assert [op.kind for op in _ops(parts)] == ["replace_punktum"]
    assert _section_one(_state(parts)).ledd[0].text == f"{FIRST} {NEW} {THIRD}"


def test_the_replay_version_moves() -> None:
    assert run.REPLAY_VERSION == "legaltime-replay-30"


# 4. #1279: a renumbering sentence the grammar cannot read fails closed --------------------
#
# The replacement stays a replacement only when the unread sentence provably leaves the
# replaced punktum where it is: another section, another ledd, or only later punktum named.

UNREAD = "a renumbering the replay cannot read follows: the replaced punktum may move"


@pytest.mark.parametrize(
    "renumber",
    [
        # lov/2004-12-17-94 I:6.0 (§ 224): plural "nye"
        "Nåværende annet og tredje punktum blir nye tredje og fjerde punktum.",
        # lov/2009-06-19-39 I:34.0: "Någjeldende"
        "Någjeldende annet punktum blir nytt tredje punktum.",
        # lov/2010-02-19-5 (§ 14): section and ledd before "nåværende"
        "§ 1 første ledd nåværende annet punktum blir nytt tredje punktum.",
        # lov/1990-06-29-50 (§ 4-2): section and ledd after "Nåværende"
        "Nåværende § 1 første ledd annet punktum blir nytt tredje punktum.",
        # forskrift/2021-03-24-1028 I:77.0: a comma list
        "Nåværende annet, tredje og fjerde punktum blir tredje, fjerde og femte punktum.",
        # forskrift/2025-06-19-2009 I:33.0: moved into another ledd
        "Nåværende annet og tredje punktum blir annet ledd.",
        # review F1: Nynorsk "vert"
        "Noverande andre og tredje punktum vert tredje og nytt fjerde punktum.",
        # review F2: a compound sentence, the punktum in its second clause
        "Nåværende annet ledd blir tredje ledd, og første ledd annet punktum blir nytt tredje "
        "punktum.",
        # review F2: a ledd moved into the replaced punktum's place
        "Annet ledd blir første ledd nytt annet punktum.",
        # review F3: an earlier punktum split in two shifts the replaced one
        "Nåværende første punktum blir nye første og annet punktum.",
        # review F4: a § in passing names no place
        "Nåværende annet punktum om vedtak etter § 7 blir nytt tredje punktum.",
        # review F5: plural unit on the new side
        "Nåværende annet og tredje punktum blir punktumene tre og fire.",
        # review F3: an earlier punktum moved out of the ledd shifts the replaced one down
        "Nåværende første punktum blir annet ledd.",
        # a punktum with no number: which one cannot be read
        "Annet ledd blir nytt punktum.",
        # a compound whose first clause names another section and the second this one
        "§ 2 annet ledd blir tredje ledd, og § 1 første ledd annet punktum blir nytt tredje "
        "punktum.",
    ],
    ids=[
        "nye",
        "naagjeldende",
        "section-ledd-first",
        "section-ledd-after",
        "comma",
        "to-ledd",
        "vert",
        "compound",
        "ledd-into-punktum",
        "earlier-split",
        "section-in-passing",
        "punktumene",
        "earlier-to-ledd",
        "no-number",
        "compound-sections",
    ],
)
def test_an_unread_renumbering_of_the_replaced_punktum_refuses_it(renumber: str) -> None:
    ops = _ops(_bvl(renumber))
    assert ops[0].kind == "replace_punktum" and ops[0].refusal == UNREAD
    state = _state(_bvl(renumber))
    assert _section_one(state).ledd[0].text == f"{FIRST} {SECOND} {THIRD}"
    assert f"{ops[0].id}: {UNREAD}" in _section_one(state).problems
    assert ops[0].id not in state.applied


def test_an_unread_renumbering_whose_numbers_cannot_be_read_refuses_too() -> None:
    ops = _ops(_bvl("Nåværende punktum blir nytt tredje punktum."))
    assert ops[0].refusal == UNREAD


def test_an_unread_renumbering_after_a_replaced_last_punktum_refuses_it() -> None:
    replace = "§ 1 første ledd siste punktum skal lyde:"
    ops = _ops(_bvl("Nåværende fjerde og femte punktum blir nye femte og sjette punktum.", replace))
    assert ops[0].refusal == UNREAD


@pytest.mark.parametrize(
    "renumber",
    [
        # lov/2026-06-12-24 I:3.0: only a later punktum moves (into another ledd)
        "Nåværende første ledd tredje punktum blir annet ledd nytt tredje punktum.",
        # lov/1999-03-26-14 (§ 8-1 replaced, § 16-10 renumbered): another section
        "§ 2 nåværende første ledd annet punktum blir nytt tredje punktum.",
        # another ledd of the same section
        "§ 1 annet ledd nåværende annet punktum blir nytt tredje punktum.",
        # another ledd, an earlier punktum there: the replaced ledd is not touched
        "§ 1 annet ledd nåværende første punktum blir nytt annet punktum.",
    ],
    ids=["later-punktum", "other-section", "other-ledd", "other-ledd-earlier"],
)
def test_an_unread_renumbering_that_leaves_the_replaced_punktum_keeps_the_replacement(
    renumber: str,
) -> None:
    ops = _ops(_bvl(renumber))
    assert ops[0].kind == "replace_punktum" and ops[0].refusal is None
    assert _section_one(_state(_bvl(renumber))).ledd[0].text == f"{FIRST} {NEW} {THIRD}"


def test_a_repeal_after_a_replacement_is_not_an_unread_renumbering() -> None:
    ops = _ops(_bvl("§ 1 første ledd tredje punktum blir oppheva."))
    assert ops[0].refusal is None


OTHER_INTRO = "I lov 1. januar 2020 nr. 1 om annet gjøres følgende endring:"


@pytest.mark.parametrize(
    "renumber", [BVL, "Nåværende annet og tredje punktum blir nye tredje og fjerde punktum."]
)
def test_a_renumbering_of_another_act_leaves_the_replacement_alone(renumber: str) -> None:
    body = _instruction(OTHER_INTRO) + _instruction(renumber)
    other = f'<section class="section"><h2>II</h2>{body}</section>'
    parts = (_part("I", _instruction(REPLACE), _text(NEW)), other)
    ops = _ops(*parts)
    assert ops[0].act != ops[1].act
    assert ops[0].kind == "replace_punktum" and ops[0].refusal is None
    assert ops[1].absorbed_by is None
    assert _section_one(_state(*parts)).ledd[0].text == f"{FIRST} {NEW} {THIRD}"


@pytest.mark.parametrize(
    ("replace", "renumber"),
    [
        # a punktum replaced without a ledd: a named ledd cannot place it elsewhere
        ("§ 1 annet punktum skal lyde:",
         "§ 1 annet ledd nåværende annet punktum blir nye tredje punktum."),
        # a span names every punktum in it
        (REPLACE, "Nåværende første til tredje punktum blir nye annet til fjerde punktum."),
        # the end of a replaced range moves
        ("§ 1 første ledd annet og tredje punktum skal lyde:",
         "Nåværende tredje punktum blir nye fjerde punktum."),
    ],
    ids=["no-ledd-replaced", "span", "range-end"],
)  # fmt: skip
def test_an_unread_renumbering_that_may_reach_the_replaced_punktum_refuses_it(
    replace: str, renumber: str
) -> None:
    assert _ops(_bvl(renumber, replace))[0].refusal == UNREAD


@pytest.mark.parametrize(
    ("replace", "renumber"),
    [
        # a ledd replacement is not a punktum replacement
        ("§ 1 første ledd skal lyde:", "Nåværende annet punktum blir nye tredje punktum."),
        # only ledd on the old side: no punktum renumbered
        (REPLACE, "Nåværende første ledd blir nye annet ledd."),
        # "blir" without a unit after it is no renumbering
        (REPLACE, "Nåværende annet punktum blir stående."),
    ],
    ids=["ledd-replaced", "ledd-renumbered", "no-unit-after"],
)
def test_an_unread_sentence_that_is_no_punktum_renumbering_refuses_nothing(
    replace: str, renumber: str
) -> None:
    assert _ops(_bvl(renumber, replace))[0].refusal is None


def test_only_a_renumbering_or_unsupported_sentence_can_refuse_the_replacement() -> None:
    replace, sentence = _ops(_bvl("Nåværende annet punktum blir nye tredje punktum."))
    assert sentence.kind in ("renumber", "unsupported")
    other = sentence.model_copy(update={"kind": "repeal_punktum"})
    plain = replace.model_copy(update={"refusal": None})
    assert renumbering.with_insertions([plain, other], _shift)[0].refusal is None
