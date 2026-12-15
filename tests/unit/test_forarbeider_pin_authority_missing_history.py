"""The pin authority must fail closed when an ancestor object is missing."""

from pathlib import Path

import pytest

from lovspor.forarbeider.pin_authority import LocalBareAuthority, PinAuthorityUnavailableError
from tests.unit.forarbeider_authorization_support import CHECKED_AT
from tests.unit.forarbeider_checkpoint_support import REF, make_authority


def test_missing_ancestor_refuses_the_whole_lineage(tmp_path: Path) -> None:
    bare = make_authority(tmp_path / "pins.git")
    authority = LocalBareAuthority(bare, REF)
    assert authority.advance(None, {"checkpoint.json": b"first"}, CHECKED_AT) == "advanced"
    first = authority.tip()
    assert first is not None
    assert authority.advance(first, {"checkpoint.json": b"second"}, CHECKED_AT) == "advanced"
    tip = authority.tip()
    assert tip is not None

    # The tip remains readable, but its first-parent history is incomplete.
    (bare / "objects" / first[:2] / first[2:]).unlink()
    assert authority.tip() == tip
    with pytest.raises(PinAuthorityUnavailableError):
        authority.lineage(tip)
