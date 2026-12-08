"""#1212: a punktum rewrite or insertion whose new text was not read never edits the text.

``split_sentences("")`` is one empty sentence, so a ``replace_punktum`` with no payload used
to pass the count check for a single punktum and replace the sentence with nothing, and an
``insert_punktum`` with no payload inserted an empty sentence. ADR-0020 D7 is fail-closed: a
rewrite whose new text was not read leaves its target ``unresolved`` with a named problem,
and the operation stays in the state's audit trail. Every text here is the synthetic fixture.
"""

import pytest

from lovspor.legaltime import run
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.instructions import Address, OpKind
from lovspor.legaltime.replay import ProvisionState, ReplayState
from lovspor.legaltime.verify import PROVEN, verify
from tests.unit.test_legaltime_replay import ENACTED_TEXT, _event, _op, _run, load, texts

NO_PAYLOAD = "no payload supplied"
OP_ID = "x#I:0.0"
LAST = "Loven gjelder fra den tid Kongen bestemmer."
EMPTY_PAYLOADS = [(), ("",), ("   ",), ("", " \n\t ")]
PUNKTUM_KINDS: list[OpKind] = ["replace_punktum", "insert_punktum"]


def _section(state: ReplayState, key: str) -> ProvisionState:
    return next(p for p in state.provisions if p.key == key)


def _assert_untouched(state: ReplayState) -> None:
    assert state.unresolved == ((OP_ID, NO_PAYLOAD),)
    assert state.applied == ()
    assert texts(state, "§1") == ENACTED_TEXT
    target = _section(state, "§1")
    assert (target.status, target.problems, target.applied) == (
        "unresolved",
        (f"{OP_ID}: {NO_PAYLOAD}",),
        (),
    )


@pytest.mark.parametrize("kind", PUNKTUM_KINDS)
@pytest.mark.parametrize("payload", EMPTY_PAYLOADS)
def test_a_punktum_op_without_payload_edits_nothing(kind: OpKind, payload: tuple[str, ...]) -> None:
    op = _op(kind, Address(section="§1", ledd=1, punktum=2), payload)
    _assert_untouched(_run([_event(op)]))


@pytest.mark.parametrize("kind", PUNKTUM_KINDS)
def test_the_single_punktum_of_a_single_ledd_is_not_emptied(kind: OpKind) -> None:
    state = _run([_event(_op(kind, Address(section="§3", punktum=1)))])
    assert texts(state, "§3") == [LAST]
    assert _section(state, "§3").problems == (f"{OP_ID}: {NO_PAYLOAD}",)


def test_a_last_punktum_rewrite_without_payload_edits_nothing() -> None:
    op = _op("replace_punktum", Address(section="§1", ledd=1, last_punktum=True))
    _assert_untouched(_run([_event(op)]))


@pytest.mark.parametrize("kind", PUNKTUM_KINDS)
def test_a_range_without_payload_names_the_missing_payload(kind: OpKind) -> None:
    op = _op(kind, Address(section="§1", ledd=1, punktum=1, punktum_end=2))
    _assert_untouched(_run([_event(op)]))


def test_a_supplied_sentence_still_replaces_its_punktum() -> None:
    op = _op("replace_punktum", Address(section="§1", ledd=1, punktum=2), ("Ny.",))
    state = _run([_event(op)])
    assert (state.unresolved, state.applied) == ((), (OP_ID,))
    assert texts(state, "§1") == ["Loven gjelder prøving av fylkesmannen. Ny.", ENACTED_TEXT[1]]


def test_a_supplied_sentence_is_still_inserted_after_the_last() -> None:
    op = _op("insert_punktum", Address(section="§1", ledd=2, punktum=3), ("Tre.",))
    state = _run([_event(op)])
    assert state.applied == (OP_ID,)
    assert texts(state, "§1") == [ENACTED_TEXT[0], f"{ENACTED_TEXT[1]} Tre."]


def test_blank_ledd_around_a_sentence_leave_only_that_sentence() -> None:
    op = _op("replace_punktum", Address(section="§1", ledd=1, punktum=2), ("", "Ny.", " "))
    state = _run([_event(op)])
    assert state.applied == (OP_ID,)
    assert texts(state, "§1")[0] == "Loven gjelder prøving av fylkesmannen. Ny."


@pytest.mark.parametrize(
    ("address", "reason"),
    [
        (Address(section="§1", ledd=5, punktum=1), "ledd 5 does not exist"),
        (Address(section="§1", ledd=1, punktum=4), "punktum 4-4: 2 existing, 1 supplied"),
    ],
)
def test_a_wrong_target_with_a_payload_keeps_its_own_reason(address: Address, reason: str) -> None:
    state = _run([_event(_op("replace_punktum", address, ("Ny.",)))])
    assert state.unresolved == ((OP_ID, reason),)
    assert texts(state, "§1") == ENACTED_TEXT


def test_a_missing_section_without_payload_is_an_act_level_problem() -> None:
    state = _run([_event(_op("replace_punktum", Address(section="§9", punktum=1)))])
    assert state.unresolved == ((OP_ID, NO_PAYLOAD),)
    assert state.act_level_problems == (f"{OP_ID}: {NO_PAYLOAD}",)


def test_the_unedited_section_is_unresolved_never_proven_or_differing() -> None:
    op = _op("replace_punktum", Address(section="§1", ledd=1, punktum=2))
    verification = verify(_run([_event(op)]), load("enacting.xml"))
    section = next(s for s in verification.sections if s.key == "§1")
    assert section.verdict == "unresolved"
    assert section.problems == (f"{OP_ID}: {NO_PAYLOAD}",)
    assert section.verdict not in PROVEN


def test_under_a_d7_blanket_the_op_level_problem_and_text_stay_visible() -> None:
    empty = _op("replace_punktum", Address(section="§1", ledd=1, punktum=2))
    stray = _op("unsupported", Address(), id="y#I:0.0", instruction="Lovens tittel skal lyde:")
    stray = stray.model_copy(update={"act": None})
    state = _run([_event(empty), _event(stray, sequence=1)])
    assert state.act_level_problems == ("y#I:0.0: unattributed operation, act unknown (m)",)
    _assert_untouched(state)
    verification = verify(state, load("enacting.xml"))
    assert {s.verdict for s in verification.sections} == {"unresolved"}
    assert verification.counts_before_blanket.get("text_differs", 0) == 0


def test_an_undated_empty_payload_op_is_listed_and_edits_nothing() -> None:
    op = _op("replace_punktum", Address(section="§1", ledd=1, punktum=2))
    state = _run([_event(op, Timing(status="pending"))])
    assert state.pending == (OP_ID,)
    assert texts(state, "§1") == ENACTED_TEXT
    assert _section(state, "§1").pending == (OP_ID,)


def test_the_replay_version_moves_with_the_texts() -> None:
    assert run.REPLAY_VERSION == "legaltime-replay-22"
