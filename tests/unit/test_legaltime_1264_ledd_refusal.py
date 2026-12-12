"""#1264: a ledd replacement whose ledd the next renumbering moves is never applied as read.

``§ N X ledd skal lyde`` followed by ``Nåværende X … ledd blir X+1 …`` is an insertion
(``_as_insertion``). Any other renumbering that moves a replaced ledd used to leave the
``replace_ledd`` as read: it was applied as a replacement and overwrote the ledd the
renumbering says survives. It is now refused on its provision, as #1098 does for punktum.
Reading such pairs as replace-plus-insert would add insertions; that is left to its own change.

Sentences are quoted from the pinned members; markup and legal text are synthetic.
"""

import pytest

from lovspor.legaltime.instructions import Operation
from tests.unit.test_legaltime_1098_punktum_insertion import (
    _instruction,
    _ops,
    _part,
    _section_one,
    _state,
    _text,
)  # fmt: skip

LEDD_REFUSED = "a later renumbering moves the replaced ledd: not provably an insertion"
OLD_FIRST = (
    "Loven gjelder prøving av fylkesmannen. Den gjelder også retting. Den gjelder ikke klage."
)
OLD_SECOND = "Annet ledd første punktum. Annet ledd annet punktum."


def _pair(replace: str, renumber: str, payload: tuple[str, ...] = ("Ny tekst.",)) -> str:
    texts = [_text(ledd) for ledd in payload]
    return _part("I", _instruction(replace), *texts, _instruction(renumber))


def _replacement(
    replace: str, renumber: str, payload: tuple[str, ...] = ("Ny tekst.",)
) -> Operation:
    ops = _ops(_pair(replace, renumber, payload))
    assert ops[0].kind in ("replace_ledd", "insert_ledd") and ops[1].kind == "renumber"
    return ops[0]


@pytest.mark.parametrize(
    ("replace", "renumber", "payload"),
    [
        # lov/2001-06-15-63 II:3.0 (§ 282): range, its last ledd moved on
        ("§ 1 første til annet ledd skal lyde:", "Nåværende annet ledd blir nytt tredje ledd.",
         ("Ny en.", "Ny to.")),
        # lov/2002-06-21-36 I:11.0 (§ 50): range, the last two moved
        ("§ 1 første og annet ledd skal lyde:",
         "Nåværende annet og tredje ledd blir tredje og nytt fjerde ledd.", ("Ny en.", "Ny to.")),
        # lov/2003-01-10-1 III:31.0 (§ 4-2): a replaced ledd moved by two
        ("§ 1 første og annet ledd skal lyde:", "Nåværende første ledd blir nytt tredje ledd.",
         ("Ny en.", "Ny to.")),
        # one ledd replaced, moved by two
        ("§ 1 første ledd skal lyde:", "Nåværende første ledd blir nytt tredje ledd.", ("Ny en.",)),
        # an earlier ledd moved onto the replaced one
        ("§ 1 annet ledd skal lyde:", "Nåværende første ledd blir annet ledd.", ("Ny to.",)),
        # a later ledd moved onto the replaced one
        ("§ 1 annet ledd skal lyde:", "Nåværende tredje ledd blir annet ledd.", ("Ny to.",)),
        # a move wholly before the replacement can shift its position
        ("§ 1 tredje ledd skal lyde:", "Nåværende første ledd blir annet ledd.", ("Ny tre.",)),
    ],
    ids=[
        "range-last-moved", "range-two-moved", "moved-by-two", "single-by-two", "earlier-onto",
        "later-onto", "earlier-move",
    ],
)  # fmt: skip
def test_a_renumbering_that_moves_a_replaced_ledd_refuses_the_replacement(
    replace: str, renumber: str, payload: tuple[str, ...]
) -> None:
    op = _replacement(replace, renumber, payload)
    assert op.kind == "replace_ledd" and op.refusal == LEDD_REFUSED
    state = _state(_pair(replace, renumber, payload))
    assert [ledd.text for ledd in _section_one(state).ledd] == [OLD_FIRST, OLD_SECOND]
    assert f"{op.id}: {LEDD_REFUSED}" in _section_one(state).problems
    assert op.id not in state.applied


def test_the_proven_ledd_insertion_is_unchanged() -> None:
    op = _replacement("§ 1 annet ledd skal lyde:", "Nåværende annet ledd blir nytt tredje ledd.")
    assert op.kind == "insert_ledd" and op.refusal is None


@pytest.mark.parametrize(
    "renumber",
    [
        "Nåværende tredje ledd blir nytt fjerde ledd.",  # only a later ledd moves
        "§ 2 nåværende første ledd blir annet ledd.",  # another section
        "Nåværende annet punktum blir nytt tredje punktum.",  # punktum, not ledd
    ],
    ids=["later", "other-section", "punktum"],
)
def test_a_renumbering_that_leaves_the_replaced_ledd_keeps_the_replacement(renumber: str) -> None:
    op = _replacement("§ 1 annet ledd skal lyde:", renumber)
    assert op.kind == "replace_ledd" and op.refusal is None


def test_a_section_replacement_before_a_ledd_renumbering_is_not_refused() -> None:
    ops = _ops(_pair("§ 1 skal lyde:", "Nåværende første ledd blir nytt annet ledd."))
    assert ops[0].kind == "replace_section" and ops[0].refusal is None
