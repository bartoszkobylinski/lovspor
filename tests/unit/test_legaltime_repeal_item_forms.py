"""Supported whole-act repeal forms retain their own attribution."""

import pytest

from tests.unit.test_legaltime_whole_act_repeal_item import AMENDING, SIIS, _ops


@pytest.mark.parametrize("verb", ["oppheves", "opphevast", "blir oppheva", "vert oppheva"])
@pytest.mark.parametrize("title", ["", " for Statens innkrevingssentral", " til innkreving"])
def test_repeal_forms_bind_the_leading_act(verb: str, title: str) -> None:
    ops = _ops(f"57. Lov 11. januar 2013 nr. 3{title} {verb}.")
    assert len(ops) == 1
    assert (ops[0].act, ops[0].instruction) == (
        SIIS,
        f"lov 11. januar 2013 nr. 3 {verb}",
    )


def test_unproven_repeal_after_proven_repeal_does_not_inherit_its_act() -> None:
    ops = _ops(
        "45. Lov 17. juni 2005 nr. 89 oppheves.",
        "57. Lov 11. januar 2013 nr. 3 oppheves.",
        "§ 5 oppheves.",
        changes=(AMENDING,),
    )
    assert [op.act for op in ops] == [AMENDING, None, None]
