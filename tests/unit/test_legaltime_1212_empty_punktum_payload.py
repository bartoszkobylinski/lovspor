"""#1212: a punktum rewrite or insertion whose new text was not read never edits the text.

``split_sentences("")`` is one empty sentence, so a ``replace_punktum`` with no payload used
to pass the count check for a single punktum and replace the sentence with nothing, and an
``insert_punktum`` with no payload inserted an empty sentence. ADR-0020 D7 is fail-closed: a
rewrite whose new text was not read leaves its target ``unresolved`` with a named problem,
and the operation stays in the state's audit trail. A payload with no letter or digit (only
whitespace, invisible format characters or punctuation) is no text either, and neither is a
payload one of whose sentences holds no letter or digit (#1220). The target is located
first, so a missing target keeps its own reason. Every text here is synthetic.
"""

import pytest

from lovspor.legaltime import run
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.instructions import Address, OpKind
from lovspor.legaltime.replay import ProvisionState, ReplayState, _supplied
from lovspor.legaltime.text import split_sentences
from lovspor.legaltime.verify import PROVEN, verify
from tests.unit.test_legaltime_replay import ENACTED_TEXT, _event, _op, _run, load, texts

NO_PAYLOAD = "no payload supplied"
INCOMPLETE = "incomplete payload: a supplied sentence holds no letter or digit"
OP_ID = "x#I:0.0"
LAST = "Loven gjelder fra den tid Kongen bestemmer."
EMPTY_PAYLOADS = [
    (),
    ("",),
    ("   ",),
    ("", " \n\t "),
    ("\u00a0",),  # no-break space
    ("\u3000",),  # ideographic space
    ("\u2028",),  # line separator
    ("\u200b",),  # zero-width space
    ("\ufeff",),  # byte-order mark
    ("\u00ad",),  # soft hyphen
    (".",),
    ("\u2013 \u2013 \u2013",),  # Lovdata's omitted-text marker
]
TEXT_PAYLOADS = [
    ("Første ny. Andre ny.",),
    ("§ 3.",),
    ("Dette gjelder også (jf. § 2).",),
    ("2).",),
    ("Ny.", "\u200b"),
    ("A. (B) C.",),
    ("Ny. 12",),
    ("Ny. (2)",),
    ("Ny.", "\u2013 \u2013 \u2013"),
]
PARTLY_UNREADABLE = [
    ("Ny.", "(\u2026)"),
    ("Ny. \u00ab\u00bb",),
    ("Ny.", "\u00ab\u00bb"),
    ("Ny. (.)",),
]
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


@pytest.mark.parametrize("payload", EMPTY_PAYLOADS)
def test_an_insertion_after_the_last_punktum_without_payload_edits_nothing(
    payload: tuple[str, ...],
) -> None:
    op = _op("insert_punktum", Address(section="§1", ledd=2, punktum=3), payload)
    _assert_untouched(_run([_event(op)]))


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


def test_a_payload_of_several_sentences_still_replaces_as_many() -> None:
    op = _op(
        "replace_punktum", Address(section="§1", ledd=1, punktum=1, punktum_end=2), TEXT_PAYLOADS[0]
    )
    state = _run([_event(op)])
    assert state.applied == (OP_ID,)
    assert texts(state, "§1") == ["Første ny. Andre ny.", ENACTED_TEXT[1]]


def test_a_payload_over_two_ledd_is_two_sentences() -> None:
    address = Address(section="§1", ledd=1, punktum=1, punktum_end=2)
    state = _run([_event(_op("replace_punktum", address, ("Første ny.", "Andre ny.")))])
    assert state.applied == (OP_ID,)
    assert texts(state, "§1") == ["Første ny. Andre ny.", ENACTED_TEXT[1]]


@pytest.mark.parametrize("payload", TEXT_PAYLOADS)
def test_a_payload_with_text_is_split_as_before(payload: tuple[str, ...]) -> None:
    op = _op("replace_punktum", Address(section="§1", ledd=1, punktum=2), payload)
    assert _supplied(op) == split_sentences(" ".join(payload))


@pytest.mark.parametrize("kind", PUNKTUM_KINDS)
@pytest.mark.parametrize("payload", PARTLY_UNREADABLE)
def test_a_payload_with_one_sentence_without_text_edits_nothing(
    kind: OpKind, payload: tuple[str, ...]
) -> None:
    assert len(split_sentences(" ".join(payload))) == 2  # one readable, one not
    op = _op(kind, Address(section="§1", ledd=1, punktum=1, punktum_end=2), payload)
    state = _run([_event(op)])
    assert (state.unresolved, state.applied) == (((OP_ID, INCOMPLETE),), ())
    assert texts(state, "§1") == ENACTED_TEXT
    assert _section(state, "§1").problems == (f"{OP_ID}: {INCOMPLETE}",)


@pytest.mark.parametrize("mark", ["\u2013 \u2013 \u2013", "\u200b"])
def test_a_mark_the_splitter_absorbs_into_a_sentence_with_text_is_kept(mark: str) -> None:
    """The omission mark or a U+200B after "Ny." joins it: one sentence with text, kept."""
    op = _op("replace_punktum", Address(section="§1", ledd=1, punktum=2), ("Ny.", mark))
    assert _supplied(op) == [f"Ny. {mark}"]
    state = _run([_event(op)])
    assert state.applied == (OP_ID,)
    assert texts(state, "§1")[0] == f"Loven gjelder prøving av fylkesmannen. Ny. {mark}"


def test_a_sentence_of_digits_only_is_text() -> None:
    """Letter-or-digit, not E1's two-letter word: ``12`` can be a whole punktum (a number)."""
    op = _op(
        "replace_punktum", Address(section="§1", ledd=1, punktum=1, punktum_end=2), ("Ny. 12",)
    )
    state = _run([_event(op)])
    assert state.applied == (OP_ID,)
    assert texts(state, "§1")[0] == "Ny. 12"


@pytest.mark.parametrize("payload", [("§ 3.",), ("Dette gjelder også (se § 2).",), ("2).",)])
def test_a_sentence_of_digits_or_closing_brackets_is_still_applied(
    payload: tuple[str, ...],
) -> None:
    op = _op("replace_punktum", Address(section="§1", ledd=1, punktum=2), payload)
    state = _run([_event(op)])
    assert state.applied == (OP_ID,)
    assert texts(state, "§1")[0] == f"Loven gjelder prøving av fylkesmannen. {payload[0]}"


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


@pytest.mark.parametrize("kind", PUNKTUM_KINDS)
@pytest.mark.parametrize(
    ("address", "reason"),
    [
        (Address(section="§1", ledd=5, punktum=1), "ledd 5 does not exist"),
        (Address(section="§1", punktum=1), "punktum without ledd on a provision with several ledd"),
        (Address(section="§2", punktum=1), "punktum operation on a ledd that carries a list"),
    ],
)
def test_a_missing_target_reason_wins_over_the_missing_payload(
    kind: OpKind, address: Address, reason: str
) -> None:
    state = _run([_event(_op(kind, address))])
    assert state.unresolved == ((OP_ID, reason),)
    assert texts(state, "§1") == ENACTED_TEXT


def test_a_missing_section_without_payload_is_an_act_level_problem() -> None:
    state = _run([_event(_op("replace_punktum", Address(section="§9", punktum=1)))])
    reason = "target provision missing or repealed"
    assert state.unresolved == ((OP_ID, reason),)
    assert state.act_level_problems == (f"{OP_ID}: {reason}",)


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
    assert run.REPLAY_VERSION == "legaltime-replay-24"
