"""#1301: a ledd insertion read from a renumbering needs full proof of count and position.

``§ N X [til E] ledd skal lyde`` + ``Nåværende X … ledd blir X+1 …`` used to become an
``insert_ledd`` of the whole replaced range whenever the renumbering started at X and moved by
one, ignoring ``ledd_end``. A range of two ledd with only one renumbered by one inserted two
ledd the source does not prove. Now:

- the renumbering must move X, X+1, … contiguously, each by the number of ledd the sentence
  writes (k = E - X + 1); then it is an insertion of k ledd;
- the insertion applies only when the provision has exactly the ledd the renumbering names
  (``renumbered``), as #1098 requires for punktum;
- a renumbering starting at X that moves by anything else refuses the replacement: the text
  is never changed on an unproven reading.

Sentences follow the pinned members' shapes; markup and legal text are synthetic.
"""

import pytest

from lovspor.legaltime import run
from lovspor.legaltime.instructions import Operation
from tests.unit.test_legaltime_1098_punktum_insertion import (
    _instruction,
    _ops,
    _part,
    _section_one,
    _state,
    _text,
)  # fmt: skip

OLD_FIRST = (
    "Loven gjelder prøving av fylkesmannen. Den gjelder også retting. Den gjelder ikke klage."
)
OLD_SECOND = "Annet ledd første punktum. Annet ledd annet punktum."
RANGE_REFUSED = (
    "a later renumbering moves the replaced ledd range otherwise: not provably an insertion"
)


def _parts(replace: str, renumber: str, payload: tuple[str, ...]) -> str:
    return _part("I", _instruction(replace), *[_text(t) for t in payload], _instruction(renumber))


def _first(replace: str, renumber: str, payload: tuple[str, ...]) -> Operation:
    ops = _ops(_parts(replace, renumber, payload))
    assert ops[1].kind == "renumber"
    return ops[0]


def test_a_two_ledd_range_with_one_ledd_moved_by_one_is_refused() -> None:
    """The issue's probe: two ledd written, the renumbering moves one ledd by one."""
    parts = _parts(
        "§ 1 første til annet ledd skal lyde:", "Nåværende første ledd blir annet ledd.",
        ("Ny en.", "Ny to."),
    )  # fmt: skip
    op = _ops(parts)[0]
    assert op.kind != "insert_ledd" and op.refusal == RANGE_REFUSED
    state = _state(parts)
    assert [ledd.text for ledd in _section_one(state).ledd] == [OLD_FIRST, OLD_SECOND]
    assert op.id not in state.applied


def test_a_two_ledd_range_with_every_later_ledd_moved_by_two_inserts_both() -> None:
    parts = _parts(
        "§ 1 første og annet ledd skal lyde:",
        "Nåværende første og annet ledd blir tredje og nytt fjerde ledd.",
        ("Ny en.", "Ny to."),
    )  # fmt: skip
    op = _ops(parts)[0]
    assert op.kind == "insert_ledd" and op.refusal is None
    assert op.renumbered == (1, 2)
    state = _state(parts)
    assert [ledd.text for ledd in _section_one(state).ledd] == [
        "Ny en.", "Ny to.", OLD_FIRST, OLD_SECOND,
    ]  # fmt: skip


def test_a_single_ledd_insertion_still_inserts_and_carries_its_span() -> None:
    op = _first(
        "§ 1 annet ledd skal lyde:", "Nåværende annet ledd blir nytt tredje ledd.", ("Ny.",)
    )
    assert op.kind == "insert_ledd" and op.renumbered == (2, 2)
    state = _state(
        _parts("§ 1 annet ledd skal lyde:", "Nåværende annet ledd blir nytt tredje ledd.", ("Ny.",))
    )
    assert [ledd.text for ledd in _section_one(state).ledd] == [OLD_FIRST, "Ny.", OLD_SECOND]


def test_an_old_ledd_the_renumbering_does_not_name_refuses_the_insertion() -> None:
    """§ 1 has two ledd; the renumbering names only the first: the second's move is unproven."""
    parts = _parts(
        "§ 1 første ledd skal lyde:", "Nåværende første ledd blir nytt annet ledd.", ("Ny.",)
    )
    op = _ops(parts)[0]
    assert op.kind == "insert_ledd" and op.renumbered == (1, 1)
    state = _state(parts)
    assert [ledd.text for ledd in _section_one(state).ledd] == [OLD_FIRST, OLD_SECOND]
    message = "the renumbering names ledd 1 to 1, the provision has 2: not provably an insertion"
    assert f"{op.id}: {message}" in _section_one(state).problems


@pytest.mark.parametrize(
    "renumber",
    [
        "Nåværende første og annet ledd blir annet og tredje ledd.",  # two written, moved by one
        "Nåværende første ledd blir nytt fjerde ledd.",  # moved by three
    ],
    ids=["range-by-one", "range-by-three"],
)
def test_a_range_moved_by_a_wrong_count_is_refused(renumber: str) -> None:
    op = _first("§ 1 første og annet ledd skal lyde:", renumber, ("Ny en.", "Ny to."))
    assert op.refusal == RANGE_REFUSED


def test_the_replay_version_moves() -> None:
    assert run.REPLAY_VERSION == "legaltime-replay-38"


def test_a_renumbering_naming_a_ledd_the_provision_lacks_refuses_the_insertion() -> None:
    """§ 1 has two ledd; the renumbering names a third: the insertion is not proven."""
    parts = _parts(
        "§ 1 annet ledd skal lyde:",
        "Nåværende annet og tredje ledd blir tredje og nytt fjerde ledd.",
        ("Ny.",),
    )  # fmt: skip
    op = _ops(parts)[0]
    assert op.kind == "insert_ledd" and op.renumbered == (2, 3)
    state = _state(parts)
    assert [ledd.text for ledd in _section_one(state).ledd] == [OLD_FIRST, OLD_SECOND]
    assert op.id not in state.applied


@pytest.mark.parametrize(
    "renumber",
    [
        "Nåværende tredje ledd blir nytt fjerde ledd.",  # a later ledd only
        "§ 2 nåværende annet ledd blir nytt tredje ledd.",  # another section
        "Nåværende annet punktum blir nytt tredje punktum.",  # punktum, not ledd
    ],
    ids=["later-ledd", "other-section", "punktum"],
)
def test_a_renumbering_that_proves_nothing_about_the_replaced_ledd_leaves_it(renumber: str) -> None:
    op = _first("§ 1 annet ledd skal lyde:", renumber, ("Ny.",))
    assert op.kind == "replace_ledd" and op.refusal is None
