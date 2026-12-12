"""M9-1: one contract for every AR7a pin authority (#738; M9 design §2, §10).

A pin authority holds one ref whose commits pin a witness log. The contract is
what :mod:`lovspor.forarbeider.witness_checkpoint` relies on, whatever the
transport: the tip, the whole first-parent lineage oldest first, the monotonic
proof, a create-once bootstrap and an **exact** compare-and-swap advance (a
pin that moved anywhere, even to a descendant of the expected commit, refuses
the move). An authority that cannot be read says so and never answers short.

The suite runs against the real local bare repository, a synthetic
in-memory reference, so the contract does not lean on Git's own behaviour,
and (M9-2) the GitHub authority on the stub pin repository, with its
protection log bootstrapped and first observed. A GitHub authority's
"without its monotonic settings" is a ruleset the reader no longer sees
active, and it says why (a ``NotMonotonic``) rather than a bare ``False``.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha1
from pathlib import Path

import pytest

from lovspor.forarbeider.github_pin_authority import GitHubPinAuthority
from lovspor.forarbeider.pin_authority import (
    LocalBareAuthority,
    MoveOutcome,
    NotMonotonic,
    PinAuthority,
    PinAuthorityUnavailableError,
    PinCommit,
)
from lovspor.forarbeider.witness_checkpoint_models import GitHubRefLocator
from tests.unit.forarbeider_authorization_support import CHECKED_AT
from tests.unit.forarbeider_checkpoint_support import REF, make_authority
from tests.unit.forarbeider_github_pin_stub import PIN_REPO
from tests.unit.forarbeider_github_pin_support import make_pin_world


@dataclass
class MemoryAuthority:
    """A synthetic pin authority: one ref, exact CAS, no Git."""

    monotonic_settings: bool = True
    reachable: bool = True
    commits: dict[str, PinCommit] = field(default_factory=dict)
    head: str | None = None

    @property
    def location(self) -> Path | None:
        return None

    def _reach(self) -> None:
        if not self.reachable:
            raise PinAuthorityUnavailableError("memory authority unreachable")

    def monotonic(self) -> bool | NotMonotonic:
        self._reach()
        return self.monotonic_settings

    def tip(self) -> str | None:
        self._reach()
        return self.head

    def lineage(self, tip: str) -> tuple[PinCommit, ...]:
        self._reach()
        found = [self._commit(tip)]
        while found[-1].parents:
            found.append(self._commit(found[-1].parents[0]))
        return tuple(reversed(found))

    def _commit(self, commit: str) -> PinCommit:
        if commit not in self.commits:
            raise PinAuthorityUnavailableError("memory authority lost an object")
        return self.commits[commit]

    def advance(
        self, expected: str | None, files: Mapping[str, bytes], at: datetime
    ) -> MoveOutcome:
        if not self.reachable:
            return "unknown"
        if self.head != expected:
            return "moved"
        parents = () if expected is None else (expected,)
        body = repr((parents, sorted(files.items()), at.isoformat())).encode()
        commit = sha1(body, usedforsecurity=False).hexdigest()
        self.commits[commit] = PinCommit(commit, parents, dict(files))
        self.head = commit
        return "advanced"


@dataclass
class Rig:
    authority: PinAuthority
    breaks: Callable[[], None]
    rewinds: Callable[[str], None]


def _local(tmp_path: Path, monotonic: bool) -> Rig:
    bare = make_authority(tmp_path / "authority" / "witness.git", monotonic=monotonic)
    authority = LocalBareAuthority(bare, REF)

    def breaks() -> None:
        for path in sorted(bare.rglob("*"), reverse=True):
            path.unlink() if path.is_file() else path.rmdir()
        bare.rmdir()

    def rewinds(commit: str) -> None:
        (bare / REF).parent.mkdir(parents=True, exist_ok=True)
        (bare / REF).write_text(commit + "\n")

    return Rig(authority, breaks, rewinds)


def _memory(_: Path, monotonic: bool) -> Rig:
    authority = MemoryAuthority(monotonic_settings=monotonic)

    def breaks() -> None:
        authority.reachable = False

    def rewinds(commit: str) -> None:
        authority.head = commit

    return Rig(authority, breaks, rewinds)


def _github(tmp_path: Path, monotonic: bool, monkeypatch: pytest.MonkeyPatch) -> Rig:
    world = make_pin_world(tmp_path, monkeypatch)
    world.ready()
    authority = GitHubPinAuthority(GitHubRefLocator(repository=PIN_REPO, ref=REF), world.access)
    if not monotonic:
        world.github.rulesets[0]["enforcement"] = "disabled"

    def breaks() -> None:
        world.github.reachable = False

    def rewinds(commit: str) -> None:
        world.github.refs[REF] = commit

    return Rig(authority, breaks, rewinds)


KINDS = {"local_bare": _local, "memory": _memory}


@pytest.fixture(params=[*sorted(KINDS), "github"])
def make(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[..., Rig]:
    def build(monotonic: bool = True) -> Rig:
        if request.param == "github":
            return _github(tmp_path, monotonic, monkeypatch)
        return KINDS[request.param](tmp_path, monotonic)

    return build


def _files(n: int) -> dict[str, bytes]:
    return {"checkpoint.json": f"checkpoint {n}\n".encode()}


def _grown(rig: Rig, count: int) -> list[str]:
    commits: list[str] = []
    for n in range(count):
        assert rig.authority.advance(commits[-1] if commits else None, _files(n), CHECKED_AT) == (
            "advanced"
        )
        tip = rig.authority.tip()
        assert tip is not None
        commits.append(tip)
    return commits


def test_a_fresh_authority_has_no_tip_and_proves_its_settings(make: Callable[..., Rig]) -> None:
    rig = make()

    assert rig.authority.tip() is None
    assert rig.authority.monotonic() is True


def test_an_authority_without_its_monotonic_settings_says_so(make: Callable[..., Rig]) -> None:
    found = make(monotonic=False).authority.monotonic()

    assert found is False or (isinstance(found, NotMonotonic) and found.reason)


def test_create_once_then_exact_advances_grow_one_first_parent_lineage(
    make: Callable[..., Rig],
) -> None:
    rig = make()
    commits = _grown(rig, 3)

    lineage = rig.authority.lineage(commits[-1])
    assert [c.commit for c in lineage] == commits
    assert [c.parents for c in lineage] == [(), (commits[0],), (commits[1],)]
    assert [c.files for c in lineage] == [_files(0), _files(1), _files(2)]


def test_a_second_create_is_refused_and_moves_nothing(make: Callable[..., Rig]) -> None:
    rig = make()
    first = _grown(rig, 1)[0]

    assert rig.authority.advance(None, _files(9), CHECKED_AT) == "moved"
    assert rig.authority.tip() == first


def test_a_stale_expected_head_is_refused_even_when_the_pin_descends_from_it(
    make: Callable[..., Rig],
) -> None:
    rig = make()
    commits = _grown(rig, 2)

    assert rig.authority.advance(commits[0], _files(9), CHECKED_AT) == "moved"
    assert rig.authority.tip() == commits[1]


def test_a_pin_rewound_behind_the_writer_refuses_the_writers_move(
    make: Callable[..., Rig],
) -> None:
    rig = make()
    commits = _grown(rig, 3)
    rig.rewinds(commits[0])

    assert rig.authority.advance(commits[2], _files(9), CHECKED_AT) != "advanced"
    assert rig.authority.tip() == commits[0]


def test_an_unreachable_authority_raises_and_never_answers_short(
    make: Callable[..., Rig],
) -> None:
    rig = make()
    commits = _grown(rig, 2)
    rig.breaks()

    for read in (rig.authority.monotonic, rig.authority.tip):
        with pytest.raises(PinAuthorityUnavailableError):
            read()
    with pytest.raises(PinAuthorityUnavailableError):
        rig.authority.lineage(commits[-1])
    assert rig.authority.advance(commits[-1], _files(9), CHECKED_AT) == "unknown"


def test_an_unknown_commit_has_no_lineage(make: Callable[..., Rig]) -> None:
    rig = make()
    _grown(rig, 1)

    with pytest.raises(PinAuthorityUnavailableError):
        rig.authority.lineage("0" * 40)


def test_the_local_bare_authority_is_located_on_this_host(tmp_path: Path) -> None:
    rig = _local(tmp_path, monotonic=True)

    assert rig.authority.location == tmp_path / "authority" / "witness.git"
