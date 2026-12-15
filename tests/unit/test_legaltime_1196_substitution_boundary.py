"""The act-wide intro ends a preceding located-substitution list."""

import pytest

from lovspor.legaltime.instructions import interpret
from tests.unit.test_legaltime_1196_actwide_substitution import (
    BV,
    INTRO,
    ITEMS,
    _law,
    _ledd,
    _list,
)


@pytest.mark.parametrize("css", ["legalP", "defaultP"])
def test_actwide_intro_clears_pending_located_substitution(css: str) -> None:
    old_intro = _ledd("I følgende lover skal ordet «a» endres til «b»:")
    pending_act = _ledd(ITEMS[5][0])
    shape = f'<article class="{css}">{INTRO}{_list(ITEMS[3][0])}</article>'
    body = old_intro + pending_act + shape + _ledd("§ 13-2") + _ledd("§ 5 oppheves.")
    document = _law(f'<article class="legalArticle">{body}</article>')

    ops = [op for op in interpret(document).operations if op.part == "II"]
    assert [(op.kind, op.act) for op in ops] == [
        ("substitute_term_act", "lov/2005-06-17-64" if css == "legalP" else None),
        ("repeal_section", None),
    ]
    assert all(op.act != BV for op in ops)
