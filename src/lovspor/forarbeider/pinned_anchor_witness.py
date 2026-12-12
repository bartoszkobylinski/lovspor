"""M9-3: the pinned AR5 witness, runner side (design ``forarbeider-m9-witness.md`` §§1, 5, 6).

:class:`PinnedAnchorWitness` is the ``AnchorWitness`` the runner uses in
production. It never signs and never writes: ``submit``
goes to the witness service (:mod:`lovspor.forarbeider.anchor_witness_service`)
through a :class:`WitnessChannel`, and ``history`` reads the witness's anchor
store read-only and lock-free, then returns only the anchors the pinned
``anchors`` log holds (:mod:`lovspor.forarbeider.anchor_correspondence`). A
store that does not correspond to the log raises
:class:`~lovspor.forarbeider.control_plane_witness.WitnessRefusedError` with
the AR5 status the verifier reports; AR5's statuses, operations and the M14
contract are unchanged.

There is no fallback: a channel or a pin authority that cannot be reached
refuses, and nothing falls back to the offline witness or to a grace period.
"""

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Protocol

from lovspor.forarbeider.anchor_correspondence import Correspondence, Refusal, correspond
from lovspor.forarbeider.control_plane_anchor_models import (
    ControlPlaneAnchor,
    Family,
    WitnessedAnchor,
)
from lovspor.forarbeider.control_plane_witness import AnchorKey, WitnessRefusedError
from lovspor.forarbeider.witness_checkpoint import Witnessing


class WitnessChannel(Protocol):
    """How the runner reaches the witness service: one anchor in, the witnessed anchor out.

    Raises ``ForarbeiderRefusedError`` for every refusal and for a service that
    cannot be reached.
    """

    def submit(self, anchor: ControlPlaneAnchor) -> WitnessedAnchor: ...


class PinnedAnchorWitness:
    """The runner's view of the production witness: pinned history, submissions by channel."""

    __slots__ = ("_channel", "_clock", "_root", "_witnessing")

    def __init__(
        self,
        root: Path,
        witnessing: Witnessing,
        channel: WitnessChannel,
        clock: Callable[[], datetime],
    ) -> None:
        """``witnessing.at`` is not used: each read is judged at ``clock()``, taken once."""
        self._root = root
        self._witnessing = witnessing
        self._channel = channel
        self._clock = clock

    @property
    def location(self) -> Path:
        return self._root

    def history(self, key: AnchorKey) -> tuple[bytes, ...]:
        """The key's pinned anchors, as stored, when the store corresponds to the pinned log.

        Raises:
            WitnessRefusedError: the AR5 status of a store that does not correspond.
        """
        return self._corresponding().history(key)

    def scopes(self, family: Family) -> tuple[str, ...]:
        """Every scope of ``family`` the pinned log holds (M9-4: unrelated budget ledgers).

        Raises:
            WitnessRefusedError: the AR5 status of a store that does not correspond.
        """
        pinned = self._corresponding().pinned
        return tuple(sorted({key.scope for key in pinned if key.family == family}))

    def _corresponding(self) -> Correspondence:
        found = correspond(self._witnessing._replace(at=self._clock()), self._root)
        if isinstance(found, Refusal):
            raise WitnessRefusedError(found.status, found.reason)
        return found

    def submit(self, anchor: ControlPlaneAnchor) -> WitnessedAnchor:
        """Hand ``anchor`` to the witness service; its refusals pass through unchanged."""
        return self._channel.submit(anchor)
