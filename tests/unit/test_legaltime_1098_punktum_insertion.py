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
        # lov/2004-12-17-94 I:6.0 (§ 224): plural "nye" reads like "nytt" (#861)
        "Nåværende annet og tredje punktum blir nye tredje og fjerde punktum.",
    ],
    ids=["til-range", "section-named", "nye"],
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
    assert run.REPLAY_VERSION == "legaltime-replay-43"


# 4. #1279: a sentence the grammar cannot read fails closed -----------------------------------
#
# After a punktum replacement, any following renumbering or unsupported sentence of the same act
# that speaks of punktum refuses it, unless that sentence opens with another section and never
# names the replaced one. Reading the unread sentence any further would be a guess (two reviews
# found shapes every finer reading missed: digits, "ny §", a ledd moved into a punktum, "vert").

UNREAD = "a renumbering the replay cannot read follows: the replaced punktum may move"


@pytest.mark.parametrize(
    "renumber",
    [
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
        # lov/2017-06-21-78 II:10.0: Nynorsk "vert"
        "Noverande andre og tredje punktum vert tredje og nytt fjerde punktum.",
        # lov/2026-06-12-24 I:3.0: a later punktum moves; not read further, so refused
        "Nåværende første ledd tredje punktum blir annet ledd nytt tredje punktum.",
        # review 2 B1: digit ordinals
        "Nåværende 2. og 3. punktum blir 3. og 4. punktum.",
        # review 2 B2: a punktum moved to a new section
        "Nåværende annet punktum blir ny § 1 a.",
        # review 2 B3: a ledd moved into the punktum's place
        "Nåværende annet ledd blir nytt annet punktum.",
        # review 2 N2: opens with another section but names this one too
        "§ 2 annet ledd blir § 1 første ledd nytt annet punktum.",
        # review 2 N3: another verb
        "Annet punktum flyttes til nytt annet ledd.",
        # review 1 F2: compound
        "Nåværende annet ledd blir tredje ledd, og første ledd annet punktum blir nytt tredje "
        "punktum.",
        # no number at all
        "Nåværende punktum blir nytt tredje punktum.",
        # another ledd: not read further, so refused
        "§ 1 annet ledd nåværende annet punktum blir nytt tredje punktum.",
    ],
    ids=[
        "naagjeldende", "section-ledd-first", "section-ledd-after", "comma", "to-ledd",
        "vert", "later-punktum", "digits", "new-section", "ledd-into-punktum",
        "other-head-names-this", "flyttes", "compound", "no-number", "other-ledd",
    ],
)  # fmt: skip
def test_an_unread_sentence_about_punktum_refuses_the_replacement(renumber: str) -> None:
    ops = _ops(_bvl(renumber))
    assert ops[0].kind == "replace_punktum" and ops[0].refusal == UNREAD
    state = _state(_bvl(renumber))
    assert _section_one(state).ledd[0].text == f"{FIRST} {SECOND} {THIRD}"
    assert f"{ops[0].id}: {UNREAD}" in _section_one(state).problems
    assert ops[0].id not in state.applied


@pytest.mark.parametrize(
    ("label", "refused"), [("§ 9 A-1", True), ("§ 9A-1", True), ("§ 9 A-2", False)]
)
def test_a_section_with_a_chapter_letter_is_read_whole(label: str, refused: bool) -> None:
    """Review 3 B1: ``§ 9 A-1`` must not be read as ``§ 9``."""
    replace = "§ 9 A-1 første ledd annet punktum skal lyde:"
    renumber = f"{label} første ledd annet og tredje punktum blir tredje og fjerde punktum."
    ops = _ops(_bvl(renumber, replace))
    assert ops[0].address.section == "§9A-1"
    assert (ops[0].refusal == UNREAD) is refused


@pytest.mark.parametrize(
    "renumber",
    [
        "§§ 2 og 1 første ledd annet og tredje punktum blir tredje og fjerde punktum.",
        "§ 2 og 1 første ledd annet og tredje punktum blir tredje og fjerde punktum.",
        "§§ 0 til 2 første ledd annet punktum blir nytt tredje punktum.",
        "§ 2, 1 første ledd annet punktum blir nytt tredje punktum.",
        "§ 2 nr. 1 annet punktum blir nytt tredje punktum.",
        "§ første ledd annet punktum blir nytt tredje punktum.",
    ],
    ids=[
        "paragraphs-og",
        "section-og",
        "paragraphs-til",
        "section-comma",
        "other-number",
        "no-label",
    ],
)
def test_a_sentence_naming_more_than_its_head_section_refuses(renumber: str) -> None:
    """Review 4 B1: a list of sections is not "another section"."""
    assert _ops(_bvl(renumber))[0].refusal == UNREAD


@pytest.mark.parametrize(
    "renumber",
    [
        "Noverande § 2 første ledd annet punktum vert nytt tredje punktum.",
        "Gjeldende § 2 første ledd annet punktum blir nytt tredje punktum.",
        "Tidligere § 2 annet punktum blir nytt tredje punktum.",
    ],
)
def test_other_openings_before_another_section_keep_the_replacement(renumber: str) -> None:
    assert _ops(_bvl(renumber))[0].refusal is None


@pytest.mark.parametrize("word", ["oppheva", "opphevet", "opphevd", "endret", "endra"])
def test_a_verb_that_moves_nothing_keeps_the_replacement(word: str) -> None:
    assert _ops(_bvl(f"Annet punktum i første ledd blir {word}."))[0].refusal is None


def test_an_unread_sentence_after_a_replaced_last_punktum_refuses_it() -> None:
    replace = "§ 1 første ledd siste punktum skal lyde:"
    ops = _ops(_bvl("Någjeldende fjerde og femte punktum blir femte og sjette punktum.", replace))
    assert ops[0].refusal == UNREAD


@pytest.mark.parametrize(
    ("replace", "renumber"),
    [
        # lov/1999-03-26-14 (§ 8-1 replaced, § 16-10 renumbered): opens with another section
        (REPLACE, "§ 2 nåværende første ledd annet punktum blir nytt tredje punktum."),
        (REPLACE, "Nåværende § 2 første ledd annet punktum blir nytt tredje punktum."),
        # no punktum spoken of
        (REPLACE, "Nåværende første ledd blir nye annet ledd."),
        # punktum spoken of, nothing moved
        (REPLACE, "Annet punktum gjelder tilsvarende."),
        (REPLACE, "Annet punktum blir stående."),
        (REPLACE, "Annet punktum vert ståande."),
        # a ledd replacement is not a punktum replacement
        ("§ 1 første ledd skal lyde:", "Nåværende annet punktum blir nye tredje punktum."),
    ],
    ids=[
        "other-section",
        "other-section-after-naavaerende",
        "ledd-only",
        "no-move",
        "blir-staaende",
        "vert-staaande",
        "ledd-replaced",
    ],
)
def test_an_unread_sentence_that_cannot_reach_the_punktum_keeps_the_replacement(
    replace: str, renumber: str
) -> None:
    ops = _ops(_bvl(renumber, replace))
    assert ops[0].refusal is None


def test_an_unread_sentence_of_another_section_keeps_the_replacement_applied() -> None:
    renumber = "§ 2 nåværende første ledd annet punktum blir nytt tredje punktum."
    assert _section_one(_state(_bvl(renumber))).ledd[0].text == f"{FIRST} {NEW} {THIRD}"


def test_a_repeal_after_a_replacement_is_not_an_unread_renumbering() -> None:
    ops = _ops(_bvl("§ 1 første ledd tredje punktum blir oppheva."))
    assert ops[1].kind == "repeal_punktum" and ops[0].refusal is None


def test_only_a_renumbering_or_unsupported_sentence_can_refuse_the_replacement() -> None:
    replace, sentence = _ops(_bvl("Nåværende annet punktum blir nye tredje punktum."))
    assert sentence.kind in ("renumber", "unsupported")
    other = sentence.model_copy(update={"kind": "repeal_punktum"})
    plain = replace.model_copy(update={"refusal": None})
    assert renumbering.with_insertions([plain, other], _shift)[0].refusal is None


# 5. The whole run of renumbering sentences after the replacement counts (review 2 N1) ---------


def test_a_punktum_renumbering_behind_a_ledd_renumbering_refuses_the_replacement() -> None:
    parts = _part(
        "I", _instruction(REPLACE), _text(NEW),
        _instruction("Nåværende annet ledd blir tredje ledd."), _instruction(BVL),
    )  # fmt: skip
    ops = _ops(parts)
    assert ops[0].kind == "replace_punktum" and ops[0].refusal == REFUSED
    assert _section_one(_state(parts)).ledd[0].text == f"{FIRST} {SECOND} {THIRD}"


def test_an_unread_sentence_behind_a_ledd_renumbering_refuses_the_replacement() -> None:
    parts = _part(
        "I", _instruction(REPLACE), _text(NEW),
        _instruction("Nåværende annet ledd blir tredje ledd."),
        _instruction("Någjeldende annet punktum blir nytt tredje punktum."),
    )  # fmt: skip
    assert _ops(parts)[0].refusal == UNREAD


def test_an_unread_sentence_after_a_proven_insertion_refuses_it() -> None:
    parts = _part(
        "I",
        _instruction(REPLACE),
        _text(NEW),
        _instruction(BVL),
        _instruction("Någjeldende annet punktum blir nytt tredje punktum."),
    )
    ops = _ops(parts)
    assert ops[0].refusal == UNREAD
    state = _state(parts)
    assert _section_one(state).ledd[0].text == f"{FIRST} {SECOND} {THIRD}"
    assert (ops[0].id, UNREAD) in state.unresolved


def test_a_parsed_shift_after_a_proven_insertion_refuses_it() -> None:
    parts = _part(
        "I",
        _instruction(REPLACE),
        _text(NEW),
        _instruction(BVL),
        _instruction("Nåværende første punktum blir annet punktum."),
    )
    ops = _ops(parts)
    assert ops[0].kind == "insert_punktum"
    assert ops[1].absorbed_by == ops[0].id
    assert ops[0].refusal == REFUSED
    state = _state(parts)
    assert _section_one(state).ledd[0].text == f"{FIRST} {SECOND} {THIRD}"
    assert (ops[0].id, REFUSED) in state.unresolved
    assert ops[0].id not in state.applied


def test_the_run_ends_at_the_first_other_operation() -> None:
    parts = _part(
        "I", _instruction(REPLACE), _text(NEW),
        _instruction("§ 1 første ledd tredje punktum oppheves."),
        _instruction("Nåværende annet punktum blir nye tredje punktum."),
    )  # fmt: skip
    assert _ops(parts)[0].refusal is None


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


def test_a_parsed_renumbering_onto_the_replaced_punktum_refuses_it() -> None:
    """Review 2 B4: ``Nåværende fjerde punktum blir tredje punktum`` lands on the replaced one."""
    replace = "§ 1 første ledd tredje punktum skal lyde:"
    ops = _ops(_bvl("Nåværende fjerde punktum blir tredje punktum.", replace))
    assert [op.kind for op in ops] == ["replace_punktum", "renumber"]
    assert ops[0].refusal == REFUSED
    assert (
        _section_one(_state(_bvl("Nåværende fjerde punktum blir tredje punktum.", replace)))
        .ledd[0]
        .text
        == f"{FIRST} {SECOND} {THIRD}"
    )
