"""#1335 N1: putting refused list items back is checked, never a silent shift.

``list_items.restored`` (#1213 F-a) takes the operations the renumbering passes and the move
addresses read, and puts the refused list items back among them in document order. It paired
them by position without checking: a pass that dropped, added or reordered an operation would
have misplaced every operation after it, silently, or ended in a bare ``StopIteration``. Now
the operations handed to the passes must come back as the same ids in the same order, with no
id twice, and anything else is a ``LegalTimeReadingError``: the member is refused, not read.
"""

import pytest

from lovspor.errors import LovsporError
from lovspor.legaltime import list_items
from lovspor.legaltime.errors import LegalTimeError, LegalTimeReadingError
from lovspor.legaltime.instructions import Address, Operation

REFUSED = "x#1:I:2.0"


def _op(
    op_id: str, kind: str = "replace_section", act: str | None = "lov/2020-04-17-29"
) -> Operation:
    return Operation(
        id=op_id, kind=kind, act=act, address=Address(), instruction=op_id, part="I",  # type: ignore[arg-type]
    )  # fmt: skip


STATED = (_op("x#1:I:1.0"), _op(REFUSED, "unsupported"), _op("x#1:I:3.0"), _op("x#1:I:4.0"))
READ = (STATED[0], STATED[2], STATED[3])  # what the passes were given and must give back


def _ids(operations: tuple[Operation, ...]) -> list[str]:
    return [op.id for op in operations]


def test_a_faithful_pass_restores_document_order() -> None:
    assert list_items.restored(STATED, READ, {REFUSED}) == STATED


def test_a_pass_may_change_an_operation_but_not_its_identity() -> None:
    changed = READ[0].model_copy(update={"kind": "insert_punktum", "refusal": "r"})
    result = list_items.restored(STATED, (changed, *READ[1:]), {REFUSED})
    assert result[0] is changed and _ids(result) == _ids(STATED)


def test_nothing_refused_returns_the_read_operations() -> None:
    assert list_items.restored(READ, READ, set()) == READ


def test_every_operation_refused_restores_the_original_operations() -> None:
    assert list_items.restored(STATED, (), set(_ids(STATED))) == STATED


def test_duplicate_ids_among_refused_operations_are_rejected() -> None:
    stated = (STATED[1], STATED[1])
    with pytest.raises(LegalTimeReadingError, match="twice"):
        list_items.restored(stated, (), {REFUSED})


@pytest.mark.parametrize(
    ("name", "read"),
    [
        ("dropped", READ[:2]),
        ("added", (*READ, _op("x#1:I:5.0"))),
        ("reordered", (READ[1], READ[0], READ[2])),
        ("duplicated", (READ[0], READ[0], READ[2])),
        ("renamed", (READ[0], _op("x#1:I:9.0"), READ[2])),
        ("refused item fed back", (READ[0], STATED[1], READ[1], READ[2])),
        ("empty", ()),
    ],
)
def test_a_pass_that_breaks_identity_is_refused(name: str, read: tuple[Operation, ...]) -> None:
    with pytest.raises(LegalTimeReadingError, match="renumbering passes"):
        list_items.restored(STATED, read, {REFUSED})


def test_a_duplicate_id_in_the_reading_is_refused_before_any_pass() -> None:
    stated = (*STATED, _op("x#1:I:3.0"))
    with pytest.raises(LegalTimeReadingError, match="twice"):
        list_items.restored(stated, (*READ, stated[-1]), {REFUSED})


def test_a_refused_id_the_reading_does_not_hold_is_refused() -> None:
    with pytest.raises(LegalTimeReadingError, match="not in the reading"):
        list_items.restored(STATED, READ, {REFUSED, "x#1:I:7.0"})


def test_the_error_is_a_legal_time_refusal() -> None:
    """Callers that refuse a member on ``LegalTimeError`` refuse it here too; never a bare
    ``StopIteration`` or ``RuntimeError``."""
    assert issubclass(LegalTimeReadingError, LegalTimeError)
    assert issubclass(LegalTimeReadingError, LovsporError)
    with pytest.raises(LegalTimeReadingError) as caught:
        list_items.restored(STATED, READ[:1], {REFUSED})
    assert not isinstance(caught.value, (StopIteration, RuntimeError))
