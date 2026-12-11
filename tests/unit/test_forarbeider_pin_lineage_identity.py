"""M9-2: the verifier, not the authority, proves a complete lineage (#738; M9 design §4, §10).

A remote authority answers with whatever its transport returns. AR7a must not
trust that the answer is the whole first-parent history of the tip it read,
so :mod:`~lovspor.forarbeider.witness_checkpoint` itself requires, of every
authority's answer:

- the oldest commit is a root (no parent): nothing hidden beneath genesis;
- each later commit's only parent is the commit before it: no gap, no splice;
- the newest commit is the tip the authority read: no older or other history.

Each case wraps the real local bare authority and changes only its answer.
"""

from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import witness_checkpoint
from lovspor.forarbeider.pin_authority import (
    LocalBareAuthority,
    MoveOutcome,
    PinCommit,
    resolve,
)
from tests.unit.forarbeider_checkpoint_support import REF, World, make_world

Lineage = tuple[PinCommit, ...]


class Lying:
    """The local authority, with its lineage answer rewritten by ``change``."""

    def __init__(self, inner: LocalBareAuthority, change: Callable[[Lineage], Lineage]) -> None:
        self._inner, self._change = inner, change

    @property
    def location(self) -> Path | None:
        return self._inner.location

    def monotonic(self) -> bool:
        return self._inner.monotonic()

    def tip(self) -> str | None:
        return self._inner.tip()

    def lineage(self, tip: str) -> Lineage:
        return self._change(self._inner.lineage(tip))

    def advance(
        self, expected: str | None, files: Mapping[str, bytes], at: datetime
    ) -> MoveOutcome:
        return self._inner.advance(expected, files, at)


def _lying(
    monkeypatch: pytest.MonkeyPatch, world: World, change: Callable[[Lineage], Lineage]
) -> None:
    def resolved(locator: Any, *_: Any) -> Any:
        found = resolve(locator)
        assert isinstance(found, LocalBareAuthority)
        return Lying(LocalBareAuthority(world.bare, REF), change)

    monkeypatch.setattr(witness_checkpoint, "resolve", resolved)


def _grown(tmp_path: Path) -> World:
    world = make_world(tmp_path)
    for n in range(2):
        assert world.advance(n).status == "advanced"
    assert world.current().status == "verified"
    return world


def test_a_genesis_commit_with_a_hidden_parent_is_not_a_complete_lineage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _grown(tmp_path)

    def hidden(commits: Lineage) -> Lineage:
        return (commits[0]._replace(parents=("f" * 40,)), *commits[1:])

    _lying(monkeypatch, world, hidden)
    verdict = world.current()

    assert (verdict.status, verdict.reasons) == ("pin_invalid", ("pin_lineage_truncated",))


def test_a_commit_whose_parent_is_not_the_one_before_it_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _grown(tmp_path)

    def spliced(commits: Lineage) -> Lineage:
        return (*commits[:2], commits[2]._replace(parents=("e" * 40,)))

    _lying(monkeypatch, world, spliced)
    verdict = world.current()

    assert (verdict.status, verdict.reasons) == ("pin_invalid", ("pin_lineage_unlinked",))


def test_a_lineage_that_ends_before_the_tip_read_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _grown(tmp_path)

    def older(commits: Lineage) -> Lineage:
        return commits[:-1]

    _lying(monkeypatch, world, older)
    verdict = world.current()

    assert (verdict.status, verdict.reasons) == ("pin_invalid", ("pin_lineage_tip_mismatch",))


def test_a_lying_lineage_denies_the_advance_and_moves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _grown(tmp_path)
    before = world.tip()
    _lying(monkeypatch, world, lambda commits: commits[:-1])

    with pytest.raises(witness_checkpoint.ForarbeiderRefusedError, match="checkpoint_pin_invalid"):
        world.advance(9)
    assert world.tip() == before


def test_the_honest_local_lineage_still_verifies(tmp_path: Path) -> None:
    assert _grown(tmp_path).current().reasons == ()
