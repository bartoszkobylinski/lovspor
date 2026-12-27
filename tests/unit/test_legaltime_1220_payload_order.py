"""Sentence validation applies regardless of the order of supplied sentences."""

import pytest

from lovspor.legaltime.instructions import Address, OpKind
from tests.unit.test_legaltime_replay import ENACTED_TEXT, _event, _op, _run, texts


@pytest.mark.parametrize("kind", ["replace_punktum", "insert_punktum"])
def test_unreadable_first_sentence_refuses_the_entire_payload(kind: OpKind) -> None:
    op = _op(kind, Address(section="§1", ledd=1, punktum=1, punktum_end=2), ("«». Ny.",))
    state = _run([_event(op)])
    reason = "incomplete payload: a supplied sentence holds no letter or digit"
    assert state.unresolved == (("x#I:0.0", reason),)
    assert state.applied == ()
    assert texts(state, "§1") == ENACTED_TEXT


@pytest.mark.parametrize("kind", ["replace_punktum", "insert_punktum"])
def test_missing_target_takes_precedence_over_incomplete_payload(kind: OpKind) -> None:
    op = _op(kind, Address(section="§1", ledd=5, punktum=1), ("Ny. «»",))
    state = _run([_event(op)])
    assert state.unresolved == (("x#I:0.0", "ledd 5 does not exist"),)
    assert state.applied == ()
    assert texts(state, "§1") == ENACTED_TEXT
