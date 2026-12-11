"""M9-1: the seam between AR7a's checkpoint logic and the authority that pins it (#738).

:mod:`~lovspor.forarbeider.witness_checkpoint` judges a pin (bootstrap,
lineage from genesis, store comparison, known pins); a :class:`PinAuthority`
only reads and moves one ref. The contract every authority keeps:

- :meth:`~PinAuthority.monotonic` reports whether the authority itself refuses
  a rewind and a deletion of the ref; the caller refuses a pin without it;
- :meth:`~PinAuthority.tip` and :meth:`~PinAuthority.lineage` read the ref and
  its whole first-parent history, oldest first; an authority, or any object of
  it, that cannot be read raises :class:`PinAuthorityUnavailableError` and
  never answers short;
- :meth:`~PinAuthority.advance` is create-once (``expected`` ``None`` only
  while there is no ref) and an **exact** compare-and-swap: the ref moves only
  from ``expected`` itself, to a child of it; a ref anywhere else, a descendant
  included, refuses the move (``moved``).

The authority is named by the owner-signed bootstrap's locator, never by a
caller. :func:`resolve` maps a locator to its authority: ``git_ref`` to the
local bare repository (:mod:`lovspor.git_checkpoint`, unchanged), and
``github_ref`` to ``authority_unsupported`` until its transport and monotonic
proof exist (M9-2). An unsupported authority fails closed.
"""

from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Literal, NamedTuple, Protocol

from lovspor import git_checkpoint
from lovspor.errors import LovsporError
from lovspor.forarbeider.witness_checkpoint_models import AuthorityLocator, GitHubRefLocator

MoveOutcome = Literal["advanced", "moved", "unknown"]
Unresolved = Literal["authority_not_independent", "authority_unsupported"]


class PinAuthorityUnavailableError(LovsporError):
    """The authority, or an object of its history, cannot be read."""


class PinCommit(NamedTuple):
    """One commit of the pinning ref: its id, its parents and its files."""

    commit: str
    parents: tuple[str, ...]
    files: dict[str, bytes]


class PinAuthority(Protocol):
    @property
    def location(self) -> Path | None:
        """The authority's path on this host, which must lie apart from the store and
        the workspace; ``None`` for an authority that is not on this host."""
        ...

    def monotonic(self) -> bool: ...

    def tip(self) -> str | None: ...

    def lineage(self, tip: str) -> tuple[PinCommit, ...]: ...

    def advance(
        self, expected: str | None, files: Mapping[str, bytes], at: datetime
    ) -> MoveOutcome: ...


class LocalBareAuthority:
    """A local bare repository whose own receive settings keep the ref monotonic."""

    __slots__ = ("_bare", "_ref")

    def __init__(self, bare: Path, ref: str) -> None:
        self._bare = bare
        self._ref = ref

    @property
    def location(self) -> Path | None:
        return self._bare

    def monotonic(self) -> bool:
        try:
            flags = git_checkpoint.settings(self._bare)
        except git_checkpoint.GitCheckpointError as error:
            raise PinAuthorityUnavailableError(str(error)) from error
        return flags.deny_non_fast_forwards and flags.deny_deletes

    def tip(self) -> str | None:
        try:
            return git_checkpoint.tip(self._bare, self._ref)
        except git_checkpoint.GitCheckpointError as error:
            raise PinAuthorityUnavailableError(str(error)) from error

    def lineage(self, tip: str) -> tuple[PinCommit, ...]:
        try:
            commits = git_checkpoint.lineage(self._bare, tip)
        except git_checkpoint.GitCheckpointError as error:
            raise PinAuthorityUnavailableError(str(error)) from error
        return tuple(PinCommit(*commit) for commit in commits)

    def advance(
        self, expected: str | None, files: Mapping[str, bytes], at: datetime
    ) -> MoveOutcome:
        target = git_checkpoint.Target(self._bare, self._ref)
        return git_checkpoint.advance(target, expected, files, at)


def resolve(locator: AuthorityLocator | GitHubRefLocator) -> PinAuthority | Unresolved:
    """The authority ``locator`` names, or why there is none to read."""
    if isinstance(locator, GitHubRefLocator):
        return "authority_unsupported"
    if not git_checkpoint.allowed(("ls-remote", locator.remote, locator.ref)):
        return "authority_not_independent"
    return LocalBareAuthority(Path(locator.remote), locator.ref)
