"""The control-plane transaction and the reconciled triple (ADR-0014 Decision 6).

What is live is never a pointer. Three sources say which release Caddy
serves — **R**, the running configuration read from the admin endpoint;
**D**, the same pair adapted from the composed Caddyfile on disk; **M**,
the marker — and ``live_release()`` is the id iff ``release_id_R ==
release_id_D == M.active`` and ``config_hash_R == config_hash_D``. The
hash equality is what proves the root, the redirect map and the proxy
handlers Caddy runs are the ones the fragment on disk composes: one
release, not a mix. Anything else is *unreconciled*, and every mutating
command refuses and prints the three values; an unreachable admin
endpoint is *unobservable*, a state of its own, in which nothing can be
compared and every command refuses with the named precondition.

The transaction (``commit_release``) starts only on a finalized
``<releases>/<id>/``, never on a ``.build-*``, and under
``continuity.transaction_lock``: (0) *judge* — the candidate must answer
every URL the reconciled live release serves (``continuity``, #820), and
the triple is read again and must be unchanged; (1) *stage* the release's
own fragment as ``<fragment>.next``, ``caddy validate`` the composed
configuration and ``caddy adapt`` it, asserting its ``release_id`` is
the candidate's; (2) *commit* — rename ``.next`` over the active
fragment (D = new), ``systemctl reload caddy`` (R = new), read R back to
confirm, and only then write M = new with ``previous`` = the release that
was active; (3) on reload failure Caddy keeps serving the old
configuration (R = old), the old release's own fragment — kept immutable
in ``<previous>/release.caddy`` — is put back (D = old), Caddy reloaded,
M unchanged, and the command exits non-zero.

``reconcile`` and ``prune``, the resolutions of the crash table, live in
``lovspor.release.reconcile`` on top of the same triple.
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from lovspor.atomic_io import atomic_write_text
from lovspor.release.caddy import AdminClient, ConfigPair, Runner, adapt, config_pair
from lovspor.release.caddy import reload as reload_caddy
from lovspor.release.caddy import validate as validate_caddy
from lovspor.release.continuity import require_continuity, transaction_lock
from lovspor.release.envelope import (
    FRAGMENT_NAME,
    WORLD_READABLE,
    Marker,
    fragment_release_id,
    is_complete,
    read_fragment,
    read_fragment_file,
    read_marker,
    release_dir,
    write_marker,
)
from lovspor.release.errors import (
    CommitRefusedError,
    ContinuityRefusedError,
    ControlPlaneError,
    IncompleteEnvelopeError,
    ReloadFailedError,
    UnobservableError,
    UnreconciledError,
)
from lovspor.release.observed import note_switched

Checkpoint = Callable[[str], None]

TRANSACTION_STEPS = ("staged", "validated", "committed", "reloaded", "marked")
"""The checkpoint names of one commit, in order."""
NEXT_SUFFIX = ".next"
PREVIOUS_SUFFIX = ".previous"
"""A copy of a foreign active fragment, taken when no marker names its release."""


@dataclass(frozen=True)
class ControlPlane:
    """Where the three sources live, and the two injected boundaries."""

    releases: Path
    caddyfile: Path
    fragment: Path
    runner: Runner
    admin: AdminClient

    @property
    def next_fragment(self) -> Path:
        return self.fragment.with_name(self.fragment.name + NEXT_SUFFIX)

    @property
    def previous_fragment(self) -> Path:
        return self.fragment.with_name(self.fragment.name + PREVIOUS_SUFFIX)


class Triple(BaseModel):
    """R, D and M as read."""

    model_config = ConfigDict(frozen=True)

    running: ConfigPair
    disk: ConfigPair
    marker: Marker | None

    def describe(self) -> str:
        active = self.marker.active if self.marker else "none"
        previous = (self.marker.previous or "none") if self.marker else "none"
        return (
            f"R={self.running.describe()} D={self.disk.describe()} "
            f"M=(active {active}, previous {previous})"
        )

    @property
    def marked(self) -> str | None:
        return self.marker.active if self.marker else None


class Situation(StrEnum):
    reconciled = "reconciled"
    staged = "staged_not_reloaded"
    reloaded = "reloaded_marker_missing"
    foreign = "foreign"


class CommitReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    active: str
    previous: str | None
    already_live: bool


def _no_checkpoint(step: str) -> None:
    del step


def _disk_and_marker(plane: ControlPlane) -> tuple[ConfigPair, Marker | None]:
    return adapt(plane.runner, plane.caddyfile, plane.fragment), read_marker(plane.releases)


def read_triple(plane: ControlPlane) -> Triple:
    """D and M from disk, then R from Caddy; unreachable prints D and M for the operator."""
    disk, marker = _disk_and_marker(plane)
    try:
        running = config_pair(plane.admin.running_config())
    except UnobservableError as error:
        active = marker.active if marker else "none"
        detail = f"{error.detail}; D={disk.describe()} M=(active {active})"
        raise UnobservableError(error.reason, detail) from error
    return Triple(running=running, disk=disk, marker=marker)


def situation(triple: Triple) -> Situation:
    """The row of the crash table this host is on.

    With R and D apart, the crash after the fragment rename is recognised by
    release id alone: D names a release, R names M's — none while no marker
    exists — and D's is another. No hash can say R is M's fragment: Caddy hides
    the fragment by the path it imported it from, and D's holds that path now
    (#317). Both resolutions reload and compare R before they report.
    """
    running, disk = triple.running, triple.disk
    if running == disk:
        if running.release_id == triple.marked:
            return Situation.reconciled
        if running.release_id is not None:
            return Situation.reloaded
        return Situation.foreign
    if disk.release_id not in (None, running.release_id) and running.release_id == triple.marked:
        return Situation.staged
    return Situation.foreign


def live_release(plane: ControlPlane) -> str | None:
    """The reconciled live release, ``None`` when nothing is live; else a named refusal."""
    triple = read_triple(plane)
    if situation(triple) != Situation.reconciled:
        raise UnreconciledError(f"host is {situation(triple)}: {triple.describe()}")
    return triple.running.release_id


def _stage(plane: ControlPlane, text: str, marker: Marker | None) -> None:
    """``.next`` beside the active fragment; a foreign active fragment is kept for a revert."""
    if marker is None and plane.fragment.is_file():
        atomic_write_text(plane.previous_fragment, read_fragment_file(plane.fragment))
    # The rename in _commit carries this mode to the active fragment, which the
    # reload line reads as User=caddy — under any umask the operator's shell set.
    atomic_write_text(plane.next_fragment, text, mode=WORLD_READABLE)


def _check_candidate(plane: ControlPlane, content_id: str) -> None:
    """``.next`` validates and composes the candidate, before anything public moves.

    Only its content is asked here. Caddy hides the fragment by the path it
    imported it from (#317), so no pair adapted at ``.next`` is ever R.
    """
    validate_caddy(plane.runner, plane.caddyfile, plane.next_fragment)
    named = adapt(plane.runner, plane.caddyfile, plane.next_fragment).release_id
    if named != content_id:
        raise CommitRefusedError(
            f"the composed configuration names {named or 'no release'}, "
            f"not {content_id}; does the Caddyfile import the fragment?"
        )


def revert_source(plane: ControlPlane, marker: Marker | None) -> str:
    if marker is not None:
        return read_fragment(release_dir(plane.releases, marker.active))
    if plane.previous_fragment.is_file():
        return read_fragment_file(plane.previous_fragment)
    raise ControlPlaneError("no previous fragment to restore: nothing was live before")


def reload_expecting(plane: ControlPlane, expected: ConfigPair) -> str | None:
    """Reload, then read R back: the failure text, or ``None`` when R is ``expected``."""
    done = reload_caddy(plane.runner)
    if done.returncode != 0:
        return f"systemctl reload caddy failed: {done.stderr.strip() or done.returncode}"
    running = config_pair(plane.admin.running_config())
    if running != expected:
        return f"after the reload Caddy runs {running.describe()}, not {expected.describe()}"
    return None


def _restore(plane: ControlPlane, marker: Marker | None) -> None:
    """D = old, then R = old; the previous fragment is immutable inside its release.

    R is compared with the old fragment adapted once it is back at the active
    fragment's path, the one the reload reads (#317). With no marker the kept
    copy is reloaded without a comparison.
    """
    atomic_write_text(plane.next_fragment, revert_source(plane, marker), mode=WORLD_READABLE)
    plane.next_fragment.replace(plane.fragment)
    if marker is None:
        reload_caddy(plane.runner)
        return
    failure = reload_expecting(plane, adapt(plane.runner, plane.caddyfile, plane.fragment))
    if failure is not None:
        raise ReloadFailedError(f"revert did not restore the previous configuration: {failure}")


def _commit(plane: ControlPlane, content_id: str, triple: Triple, checkpoint: Checkpoint) -> None:
    """Steps (1) stage and (2) commit of the transaction, (3) the revert on failure.

    The pair R must equal is adapted after the rename, from the path the reload
    reads (#317). Adapting writes nothing: a kill after ``committed``, that adapt
    included, leaves D = new and R = M = old, the row ``reconcile`` resolves.
    """
    _stage(plane, read_fragment(release_dir(plane.releases, content_id)), triple.marker)
    checkpoint("staged")
    _check_candidate(plane, content_id)
    checkpoint("validated")
    plane.next_fragment.replace(plane.fragment)
    checkpoint("committed")
    failure = reload_expecting(plane, adapt(plane.runner, plane.caddyfile, plane.fragment))
    if failure is not None:
        _restore(plane, triple.marker)
        raise ReloadFailedError(f"release {content_id[:12]} not switched: {failure}")
    checkpoint("reloaded")
    marker = Marker(active=content_id, previous=triple.marked)
    write_marker(plane.releases, marker)
    note_switched(plane.releases, marker, triple.marker)
    checkpoint("marked")


def _require_reconciled(triple: Triple) -> None:
    if situation(triple) != Situation.reconciled:
        raise UnreconciledError(f"host is {situation(triple)}: {triple.describe()}")


def _require_candidate(plane: ControlPlane, content_id: str) -> None:
    release = release_dir(plane.releases, content_id)
    if not is_complete(release):
        raise IncompleteEnvelopeError(f"{content_id} is not a complete envelope; not staged")
    if fragment_release_id(read_fragment(release)) != content_id:
        raise CommitRefusedError(f"{content_id}/{FRAGMENT_NAME} does not name its release")


def _require_unmoved(plane: ControlPlane, triple: Triple) -> None:
    """The triple the continuity check was judged against is still the host's (#820)."""
    now = read_triple(plane)
    if now != triple:
        raise ContinuityRefusedError(
            f"the live state changed while continuity was checked: was {triple.describe()}, "
            f"now {now.describe()}; nothing is committed, run the release again"
        )


Judge = Callable[[ControlPlane, Triple, str], None]
"""What a commit asks of the candidate, against the triple it read, before staging."""


def _judge_continuity(plane: ControlPlane, triple: Triple, content_id: str) -> None:
    """URL continuity against the live release, then the host unchanged since (#820)."""
    require_continuity(plane.releases, triple.running.release_id, content_id)
    _require_unmoved(plane, triple)


def _restoring_previous(plane: ControlPlane, triple: Triple, content_id: str) -> None:
    """A rollback restores the release served immediately before: not judged (#820)."""
    del plane, triple, content_id


def _commit_locked(
    plane: ControlPlane, content_id: str, checkpoint: Checkpoint, judge: Judge
) -> CommitReport:
    """The transaction, the caller holding ``transaction_lock``."""
    triple = read_triple(plane)
    _require_reconciled(triple)
    if triple.running.release_id == content_id:
        return CommitReport(active=content_id, previous=triple.marked, already_live=True)
    _require_candidate(plane, content_id)
    judge(plane, triple, content_id)
    _commit(plane, content_id, triple, checkpoint)
    return CommitReport(active=content_id, previous=triple.marked, already_live=False)


def commit_release(
    plane: ControlPlane, content_id: str, checkpoint: Checkpoint = _no_checkpoint
) -> CommitReport:
    """Make the finalized ``<releases>/<content_id>/`` live through the transaction.

    Refused, with nothing moved, unless the candidate answers every URL the
    reconciled live release serves (#820); a proven bootstrap has none.
    """
    with transaction_lock(plane.releases):
        return _commit_locked(plane, content_id, checkpoint, _judge_continuity)


def rollback(plane: ControlPlane, checkpoint: Checkpoint = _no_checkpoint) -> CommitReport:
    """The marker's ``previous`` through the same transaction; rolling forward is the same.

    The one commit not judged by URL continuity (#820): it restores the
    release that was served immediately before, so URLs only the current
    release introduced answer 404 again until a new release is committed.
    """
    with transaction_lock(plane.releases):
        triple = read_triple(plane)
        _require_reconciled(triple)
        if triple.marker is None or triple.marker.previous is None:
            raise ControlPlaneError("no previous release in the marker; nothing to roll back to")
        return _commit_locked(plane, triple.marker.previous, checkpoint, _restoring_previous)
