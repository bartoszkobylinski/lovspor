"""#1290: the boundary of the renumbering guard, pinned as strict expected failures.

The guard of #1098/#1279 (renumbering.py) protects a punktum replacement only against the run
of renumbering or unsupported sentences directly after it, in the shapes it reads. Each case
below loses old text, or hides why, outside that boundary. They are ``xfail(strict=True)``: the
suite stays green while they fail, and the day one passes, pytest fails it, so the boundary is
re-decided rather than silently widened. Verdicts stay fail-closed through ADR-0020 D7 (the
unabsorbed renumbering is an act-level problem), but D7 says nothing about whether the replayed
text is right; these tests are about the text.

Owner decision 2026-12-12: do not widen the heuristic to every earlier and later instruction of
the act; read addresses precisely instead (plan: docs/research/legal-time-replay-1290-renumbering
-boundary-2026-12-12.md). Shapes follow the reviews of #1267; legal text is synthetic.
"""

import pytest

from tests.unit.test_legaltime_1098_punktum_insertion import (
    BVL,
    FIRST,
    NEW,
    REPLACE,
    SECOND,
    THIRD,
    _bvl,
    _instruction,
    _ops,
    _part,
    _section_one,
    _state,
    _text,
)  # fmt: skip

KEPT = f"{FIRST} {SECOND} {THIRD}"
B2 = "#1290 B2: the run ends at another kind of operation; a later renumbering is not read"
N1 = "#1290 N1: a renumbering before the replacement is never examined"
N2 = "#1290 N2: a wording outside the move/punktum detector"
N3 = "#1290 N3: an unabsorbed renumbering is visible only at act level"
EXPLICIT = "#1290: an explicit insertion is not checked against the run after it"


def _refused_and_kept(parts: str) -> None:
    ops = _ops(parts)
    assert ops[0].refusal is not None
    assert _section_one(_state(parts)).ledd[0].text == KEPT


@pytest.mark.xfail(strict=True, reason=B2)
def test_b2_a_renumbering_behind_an_insertion_still_moves_the_replaced_punktum() -> None:
    _refused_and_kept(_part(
        "I", _instruction(REPLACE), _text(NEW),
        _instruction("§ 1 første ledd nytt tredje punktum skal lyde:"), _text("Enda ny."),
        _instruction("Nåværende annet og tredje punktum blir fjerde og femte punktum."),
    ))  # fmt: skip


@pytest.mark.xfail(strict=True, reason=B2)
def test_b2_a_renumbering_behind_a_repeal_still_moves_the_replaced_punktum() -> None:
    _refused_and_kept(_part(
        "I", _instruction(REPLACE), _text(NEW),
        _instruction("§ 2 oppheves."),
        _instruction("§ 1 første ledd nåværende annet punktum blir nytt tredje punktum."),
    ))  # fmt: skip


@pytest.mark.xfail(strict=True, reason=N1)
def test_n1_a_renumbering_before_the_replacement_moves_the_replaced_punktum() -> None:
    _refused_and_kept(_part(
        "I", _instruction("§ 1 første ledd nåværende annet punktum blir nytt tredje punktum."),
        _instruction(REPLACE), _text(NEW),
    ))  # fmt: skip


@pytest.mark.xfail(strict=True, reason=N2)
@pytest.mark.parametrize(
    "renumber",
    [
        "Annet og tredje punktum omnummereres til tredje og fjerde punktum.",
        "Annet punktum blir stående som nytt tredje punktum.",
        "Annet pkt. blir nytt tredje pkt.",
        "Andre setning blir ny tredje setning.",
    ],
    ids=["omnummereres", "staaende-som", "pkt", "setning"],
)
def test_n2_a_wording_outside_the_detector_moves_the_replaced_punktum(renumber: str) -> None:
    _refused_and_kept(_bvl(renumber))


@pytest.mark.xfail(strict=True, reason=N3)
def test_n3_an_unabsorbed_renumbering_marks_the_provision_it_moves() -> None:
    renumber = (
        "Nåværende tredje punktum blir nytt fjerde punktum."  # later only: replacement stands
    )
    ops = _ops(_bvl(renumber))
    state = _state(_bvl(renumber))
    assert any(problem.startswith(f"{ops[1].id}: ") for problem in _section_one(state).problems)


@pytest.mark.xfail(strict=True, reason=EXPLICIT)
def test_an_explicit_insertion_followed_by_an_unread_move_is_refused() -> None:
    _refused_and_kept(_part(
        "I", _instruction("§ 1 første ledd nytt annet punktum skal lyde:"), _text(NEW),
        _instruction(BVL),
        _instruction("Nåværende annet punktum blir nye tredje punktum."),
    ))  # fmt: skip
