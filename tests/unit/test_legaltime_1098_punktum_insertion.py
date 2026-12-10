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

from lovspor.legaltime import replay, run
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.instructions import Operation, interpret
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


def _baseline() -> Document:
    """The blanket fixture, with a third punktum in § 1 første ledd."""
    enacting = (FIXTURES / "enacting.xml").read_bytes()
    three = enacting.replace(SECOND.encode(), f"{SECOND} {THIRD}".encode(), 1)
    return parse_document(three, "lti/x/enacting.xml")


def _ops(*parts: str) -> tuple[Operation, ...]:
    return interpret(_amending(*parts)).operations


def _state(*parts: str) -> ReplayState:
    events = [
        Event(sequence=i, law=LAW, member="m", operation=op, timing=DATED, published_at=None)
        for i, op in enumerate(_ops(*parts))
    ]
    return replay.replay(_baseline(), ENACTED, events, date(2023, 1, 1))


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
        "Nåværende annet punktum blir nytt tredje punktum.",
        "Gjeldende annet punktum blir tredje punktum.",
        "Nåværende annet til tredje punktum blir tredje til nytt fjerde punktum.",
        "§ 1 nåværende annet og tredje punktum blir tredje og nytt fjerde punktum.",
    ],
    ids=["one-punktum", "gjeldende", "til-range", "section-named"],
)
def test_other_wordings_of_the_same_shift_insert_too(renumber: str) -> None:
    ops = _ops(_bvl(renumber))
    assert [op.kind for op in ops] == ["insert_punktum", "renumber"]
    assert ops[1].absorbed_by == ops[0].id
    assert _section_one(_state(_bvl(renumber))).ledd[0].text == f"{FIRST} {NEW} {SECOND} {THIRD}"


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


def test_a_renumbering_before_the_replaced_punktum_leaves_it_alone() -> None:
    replace = "§ 1 første ledd tredje punktum skal lyde:"
    renumber = "Nåværende annet punktum blir nytt tredje punktum."
    ops = _ops(_bvl(renumber, replace))
    assert [op.kind for op in ops] == ["replace_punktum", "renumber"]
    assert ops[0].refusal is None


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
    assert run.REPLAY_VERSION == "legaltime-replay-28"
