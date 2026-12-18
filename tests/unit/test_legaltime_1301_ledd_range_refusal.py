"""#1301: a replaced ledd RANGE is never read as an insertion; it falls to #1264's refusal.

``_as_insertion`` compared only the first replaced ledd with the first renumbered one and
ignored ``ledd_end``: ``§ 1 første til annet ledd skal lyde`` + ``Nåværende første ledd blir
annet ledd`` became an insertion of both ledd, which the source does not prove. Owner decision
2026-12-12: a range X..E (E > X) is never converted, not even when the renumbering moves by
exactly k = E - X + 1; when the renumbering moves a replaced ledd the replacement is refused
with #1264's REFUSED_LEDD, the operation kept, the problem explicit and the text unchanged.
The grammar for a single ledd (``§ N X ledd skal lyde`` + ``Nåværende X … blir X+1 …``) is
unchanged, and no new condition (such as naming every later ledd) is added to it.

Sentences follow the pinned members; markup and legal text are synthetic.
"""

import pytest

from lovspor.legaltime import run
from lovspor.legaltime.renumbering import REFUSED_LEDD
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


def _parts(replace: str, renumber: str, payload: tuple[str, ...]) -> str:
    return _part("I", _instruction(replace), *[_text(t) for t in payload], _instruction(renumber))


def _refused_and_untouched(*parts: str) -> None:
    op = _ops(*parts)[0]
    assert op.kind == "replace_ledd" and op.refusal == REFUSED_LEDD
    state = _state(*parts)
    assert [ledd.text for ledd in _section_one(state).ledd] == [OLD_FIRST, OLD_SECOND]
    assert f"{op.id}: {REFUSED_LEDD}" in _section_one(state).problems
    assert op.id not in state.applied


@pytest.mark.parametrize(
    ("replace", "renumber", "payload"),
    [
        # the issue's probe: two ledd written, one moved by one (was a two-ledd insertion)
        ("§ 1 første til annet ledd skal lyde:", "Nåværende første ledd blir annet ledd.",
         ("Ny en.", "Ny to.")),
        # k > 1, moved by exactly k = 2: still not an insertion (owner decision)
        ("§ 1 første og annet ledd skal lyde:",
         "Nåværende første og annet ledd blir tredje og nytt fjerde ledd.", ("Ny en.", "Ny to.")),
        # lov/2003-01-10-1 III:31.0 (§ 4-2): range, its first ledd moved by two
        ("§ 1 første og annet ledd skal lyde:", "Nåværende første ledd blir nytt tredje ledd.",
         ("Ny en.", "Ny to.")),
        # a payload that does not match the range
        ("§ 1 første og annet ledd skal lyde:", "Nåværende første ledd blir annet ledd.",
         ("Bare en.",)),
        # moving the other member of the range also refuses the replacement
        ("§ 1 første og annet ledd skal lyde:", "Nåværende annet ledd blir tredje ledd.",
         ("Ny en.", "Ny to.")),
        # the renumbering names the section explicitly
        ("§ 1 første og annet ledd skal lyde:", "§ 1 nåværende første ledd blir annet ledd.",
         ("Ny en.", "Ny to.")),
        # no address: two ledd that are not a range leave the ledd unresolved
        ("§ 1 første og tredje ledd skal lyde:", "Nåværende første ledd blir annet ledd.",
         ("Ny en.", "Ny to.")),
    ],
    ids=[
        "probe-range-by-one", "range-by-k", "section-4-2-shape", "payload-mismatch",
        "second-member", "named", "no-address",
    ],
)  # fmt: skip
def test_a_replaced_ledd_range_moved_by_a_renumbering_is_refused_untouched(
    replace: str, renumber: str, payload: tuple[str, ...]
) -> None:
    _refused_and_untouched(_parts(replace, renumber, payload))


def test_a_range_renumbering_in_another_part_is_not_an_insertion() -> None:
    _refused_and_untouched(
        _part("I", _instruction("§ 1 første og annet ledd skal lyde:"), _text("Ny en."),
              _text("Ny to.")),
        _part("II", _instruction("Nåværende første ledd blir annet ledd.")),
    )  # fmt: skip


def test_a_range_in_a_section_the_state_lacks_is_refused_and_files_at_act_level() -> None:
    parts = _parts(
        "§ 9 første og annet ledd skal lyde:", "Nåværende første ledd blir annet ledd.",
        ("Ny en.", "Ny to."),
    )  # fmt: skip
    op = _ops(parts)[0]
    assert op.kind == "replace_ledd" and op.refusal == REFUSED_LEDD
    state = _state(parts)
    assert f"{op.id}: {REFUSED_LEDD}" in state.act_level_problems
    assert [ledd.text for ledd in _section_one(state).ledd] == [OLD_FIRST, OLD_SECOND]


@pytest.mark.parametrize(
    ("replace", "renumber"),
    [
        # lov/2012-04-27-22 I:22.0 (§ 29): later ledd named only in part
        ("§ 1 første ledd skal lyde:",
         "§ 1 nåværende første og annet ledd blir annet og tredje ledd."),
        # lov/2025-04-10-10 I:13.0 (§ 6-7): one later ledd named
        ("§ 1 første ledd skal lyde:", "Nåværende første ledd blir nytt annet ledd."),
        # lov/2014-04-04-10 I:1.0 (§ 78), lov/2018-11-23-87 IV:17.0 (§ 16-2): a til range
        ("§ 1 første ledd skal lyde:",
         "Nåværende første til annet ledd blir annet til tredje ledd."),
    ],
    ids=["section-29-shape", "section-6-7-shape", "section-78-shape"],
)  # fmt: skip
def test_a_single_ledd_insertion_still_applies_unchanged(replace: str, renumber: str) -> None:
    """Regression (§ 29, § 78, § 16-2, § 6-7): no new refusal for one ledd."""
    parts = _parts(replace, renumber, ("Ny.",))
    op = _ops(parts)[0]
    assert op.kind == "insert_ledd" and op.refusal is None
    assert [ledd.text for ledd in _section_one(_state(parts)).ledd] == [
        "Ny.",
        OLD_FIRST,
        OLD_SECOND,
    ]


def test_the_replay_version_moves() -> None:
    assert run.REPLAY_VERSION == "legaltime-replay-50"


def test_a_span_of_one_ledd_is_a_single_ledd() -> None:
    """``første til første ledd`` names one ledd: the single-ledd grammar still applies."""
    parts = _parts(
        "§ 1 første til første ledd skal lyde:", "Nåværende første ledd blir nytt annet ledd.",
        ("Ny.",),
    )  # fmt: skip
    op = _ops(parts)[0]
    assert (op.address.ledd, op.address.ledd_end) == (1, 1)
    assert op.kind == "insert_ledd" and op.refusal is None
    state = _state(parts)
    assert [ledd.text for ledd in _section_one(state).ledd] == ["Ny.", OLD_FIRST, OLD_SECOND]
    assert op.id in state.applied
