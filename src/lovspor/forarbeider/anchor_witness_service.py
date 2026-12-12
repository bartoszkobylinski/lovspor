"""M9-3: the witness-side service: the anchor store under the pinned ``anchors`` log (§6, P2-2).

The service runs under the witness account (owner authority). It wraps the
existing :class:`~lovspor.forarbeider.control_plane_witness.OfflineAnchorWitness`
(compare-and-swap, create-only records) and AR7a ``advance`` (exact CAS on the
pin), so every anchor it signs becomes one entry of the pinned log.

Idempotency is indexed by the anchor's digest, never by the log head: the
store and the log are judged as a whole (:func:`correspond`) on every call, so
``submit(anchor)``

1. returns the stored anchor when its digest is pinned, whatever the head is
   and whichever families advanced since (crash window W3);
2. completes the entry when the digest is stored but not pinned (P-A, and the
   pending checkpoint of P-B): ``advance`` finishes ``pending_advance`` first
   (W2), else appends the digest (W1);
3. otherwise refuses a key that still has an unpinned anchor
   (``anchor_head_moved``), and else stores, signs and pins the new anchor.

Every reply is the exact stored record, so a retry returns identical bytes
and the log never holds an entry twice. One service process serializes
submissions with its own lock; the store's and the checkpoint store's locks
stay leaves under it. :meth:`AnchorWitnessService.start` refuses unsafe store
or key permissions, then completes whatever a crash left pending.

The runner reaches :meth:`AnchorWitnessService.submit` through a
:class:`~lovspor.forarbeider.pinned_anchor_witness.WitnessChannel`; in
production that is the Unix socket of :mod:`lovspor.witness_socket`, which
lives outside this package (whose boundary admits no socket) and carries the
bytes :mod:`lovspor.forarbeider.witness_wire` encodes.
"""

import fcntl
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from lovspor.forarbeider.anchor_correspondence import Correspondence, Refusal, correspond
from lovspor.forarbeider.control_plane_anchor_models import (
    ControlPlaneAnchor,
    WitnessedAnchor,
    anchor_digest,
)
from lovspor.forarbeider.control_plane_witness import (
    HEAD_MOVED,
    OfflineAnchorWitness,
    WitnessRefusedError,
    key_of,
)
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.publication_path_b import Signer
from lovspor.forarbeider.store_modes import (
    LOCK_MODE,
    StoreModes,
    require_private_key,
    require_safe_store,
)
from lovspor.forarbeider.witness_checkpoint import Witnessing, advance

_LOCK = ".service.lock"


class ServiceConfig(NamedTuple):
    """Where the service keeps its anchors, its pinned log, its key, its modes and its clock.

    ``witnessing.at`` is not used: every operation takes its own time from
    ``clock`` once, so a long-running service never judges at its start-up time.
    """

    anchors: Path
    witnessing: Witnessing
    key: Path
    modes: StoreModes
    clock: Callable[[], datetime]


class AnchorWitnessService:
    """The production witness: the store, its pinned log and the signer that extends both."""

    __slots__ = ("_config", "_signer", "_store")

    def __init__(self, config: ServiceConfig, signer: Signer) -> None:
        self._config = config
        self._signer = signer
        self._store = OfflineAnchorWitness(config.anchors, signer, config.modes)

    @classmethod
    def start(cls, config: ServiceConfig, signer: Signer) -> "AnchorWitnessService":
        """Check the stores' and the key's permissions, then complete what a crash left pending.

        Raises:
            ForarbeiderRefusedError: ``witness_store_unsafe``, ``witness_key_unsafe``,
                and every refusal of :meth:`recover`.
        """
        require_safe_store(config.anchors)
        require_safe_store(config.witnessing.store.location)
        require_private_key(config.key)
        service = cls(config, signer)
        service.recover()
        return service

    def recover(self) -> int:
        """Pin every stored anchor a crash left unpinned (W1, W2); how many there were."""
        with self._locked():
            now = self._now()
            found = self._corresponding(now)
            completed = len(found.pending)
            while found.pending:
                advance(now, self._signer, next(iter(found.pending.values())))
                found = self._corresponding(now)
        return completed

    def submit(self, anchor: ControlPlaneAnchor) -> WitnessedAnchor:
        """Witness ``anchor``, or return it again when it is already stored (§6).

        Raises:
            WitnessRefusedError: the store and the pinned log do not correspond.
            ForarbeiderRefusedError: ``anchor_head_moved`` for an anchor that does
                not extend its key's head, or whose key has an unpinned anchor;
                ``checkpoint_<reason>`` when the pin cannot be moved.
        """
        digest = anchor_digest(anchor)
        with self._locked():
            now = self._now()
            found = self._corresponding(now)
            stored = found.stored.get(digest)
            if stored is None:
                if key_of(anchor) in found.pending:
                    raise ForarbeiderRefusedError(RefusalReason.RELEASE_CONFLICT, HEAD_MOVED)
                witnessed = self._store.submit(anchor)
                advance(now, self._signer, digest)
                return witnessed
            if digest in found.pending.values():
                advance(now, self._signer, digest)
            return WitnessedAnchor.model_validate_json(stored.raw)

    def _now(self) -> Witnessing:
        """The pinned log judged at this operation's time, read once from the clock."""
        return self._config.witnessing._replace(at=self._config.clock())

    def _corresponding(self, now: Witnessing) -> Correspondence:
        found = correspond(now, self._config.anchors)
        if isinstance(found, Refusal):
            raise WitnessRefusedError(found.status, found.reason)
        return found

    @contextmanager
    def _locked(self) -> Iterator[None]:
        flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW
        try:
            descriptor = os.open(self._config.anchors / _LOCK, flags, LOCK_MODE)
        except OSError as error:
            raise WitnessRefusedError("store_unavailable", "witness_lock_unavailable") from error
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            os.close(descriptor)
