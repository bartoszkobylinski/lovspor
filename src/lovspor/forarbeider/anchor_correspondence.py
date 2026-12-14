"""M9-3: correspondence of the pinned ``anchors`` log and the witness's anchor store (P1-1).

An AR5 verdict is usable only when every pinned log entry maps to a stored
anchor and every stored anchor maps to a pinned entry, apart from the two
accepted pending states (design ``forarbeider-m9-witness.md`` §5):

* **P-A**: per key at most one stored anchor not yet pinned, the next
  sequence after the highest pinned one and naming it as previous; it counts
  as not anchored until it is pinned;
* **P-B**: the checkpoint store holds exactly one checkpoint beyond the pin,
  and its entry is the digest of a P-A anchor.

Anything else refuses with an existing AR5 status: a pinned entry without its
anchor, or a key whose stored head is below its pinned one, is
``anchor_rolled_back`` (a store restored or lost); two pinned entries of one
key that do not run 1..k, or a stored anchor neither pinned nor P-A, is
``diverged`` (equivocation, a second store); a checkpoint store that is not
``verified`` or ``pending_advance`` against the pin is ``store_unavailable``.

Reading is lock-free and read-only: every record is opened ``O_RDONLY``
without following links, and create-only records never change once linked.
A store directory a group or anyone can write is refused, since its contents
prove nothing. The whole log and store are read on every call; a cache of a
verified prefix is later hardening.
"""

import os
import stat
from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

from pydantic import ValidationError

from lovspor.errors import LovsporError
from lovspor.forarbeider.control_plane_anchor_models import (
    FAMILIES,
    Status,
    WitnessedAnchor,
    anchor_digest,
)
from lovspor.forarbeider.control_plane_witness import AnchorKey, key_of
from lovspor.forarbeider.witness_checkpoint import Witnessing, current

#: The ``anchors`` log's purpose: every AR5 anchor of every family (design §4).
ANCHORS_PURPOSE = "control_plane_anchors"
_READ = os.O_RDONLY | os.O_NOFOLLOW
_SKIPPED = (".tmp-", ".")
_ATTEMPTS = 8
_WRITABLE_BY_OTHERS = stat.S_IWGRP | stat.S_IWOTH


class Refusal(NamedTuple):
    """Why the store and the log do not correspond, as the AR5 status a verifier reports."""

    status: Status
    reason: str


class Stored(NamedTuple):
    """One stored anchor: its key, sequence, previous digest and exact bytes."""

    key: AnchorKey
    sequence: int
    previous: str | None
    raw: bytes


class Correspondence(NamedTuple):
    """The store judged against the log: pinned anchors per key, and the P-A ones."""

    pinned: dict[AnchorKey, list[str]]
    pending: dict[AnchorKey, str]
    stored: dict[str, Stored]

    def history(self, key: AnchorKey) -> tuple[bytes, ...]:
        """The key's pinned anchors in order, as stored: all an AR5 verdict may see."""
        return tuple(self.stored[digest].raw for digest in self.pinned.get(key, []))


class _LogState(NamedTuple):
    entries: tuple[str, ...]
    pending: str | None


def _log_state(witnessing: Witnessing) -> _LogState | Refusal:
    verdict = current(witnessing)
    if verdict.status not in ("verified", "pending_advance") or verdict.pinned is None:
        return Refusal("store_unavailable", f"checkpoint_{verdict.status}")
    size = verdict.pinned.sequence + 1
    entries = tuple(c.entry_sha256 for c in verdict.chain[1:size] if c.entry_sha256)
    extra = verdict.chain[size].entry_sha256 if len(verdict.chain) > size else None
    return _LogState(entries, extra)


def _open_directory(path: Path) -> list[str]:
    status = os.lstat(path)
    if not stat.S_ISDIR(status.st_mode) or status.st_mode & _WRITABLE_BY_OTHERS:
        raise _UnsafeStoreError(str(path))
    return sorted(p.name for p in path.iterdir() if not p.name.startswith(_SKIPPED))


class _UnsafeStoreError(LovsporError):
    """A directory that is no real directory, or that others can write."""


def _read(path: Path) -> bytes:
    descriptor = os.open(path, _READ)
    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise _UnsafeStoreError(str(path))
        return stream.read()


def _records(root: Path) -> Iterator[tuple[str, str, str, bytes]]:
    for family in _open_directory(root):
        for folder in _open_directory(root / family):
            for name in _open_directory(root / family / folder):
                yield family, folder, name, _read(root / family / folder / name)


def _parsed(family: str, folder: str, name: str, raw: bytes) -> tuple[str, Stored] | str:
    try:
        anchor = WitnessedAnchor.model_validate_json(raw).anchor
    except ValidationError:
        return "stored_anchor_unreadable"
    key = key_of(anchor)
    place = sha256(f"{key.repository}\n{key.scope}".encode()).hexdigest()
    expected = (anchor.family, place, f"{anchor.anchor_sequence:06d}.json")
    if family not in FAMILIES or (family, folder, name) != expected:
        return "stored_anchor_misplaced"
    stored = Stored(key, anchor.anchor_sequence, anchor.previous_anchor_sha256, raw)
    return anchor_digest(anchor), stored


def read_store(root: Path) -> dict[str, Stored] | Refusal:
    """Every stored anchor by digest, read without a lock and without writing.

    A store whose root does not exist is unavailable, never empty.
    """
    found: dict[str, Stored] = {}
    try:
        for family, folder, name, raw in _records(root):
            parsed = _parsed(family, folder, name, raw)
            if isinstance(parsed, str):
                return Refusal("anchor_invalid", parsed)
            found[parsed[0]] = parsed[1]
    except _UnsafeStoreError:
        return Refusal("store_unavailable", "anchor_store_unsafe")
    except OSError:
        return Refusal("store_unavailable", "anchor_store_unavailable")
    return found


def _pinned(
    entries: tuple[str, ...], stored: dict[str, Stored]
) -> dict[AnchorKey, list[str]] | Refusal:
    pinned: dict[AnchorKey, list[str]] = {}
    for digest in entries:
        anchor = stored.get(digest)
        if anchor is None:
            return Refusal("anchor_rolled_back", "pinned_anchor_missing")
        chain = pinned.setdefault(anchor.key, [])
        if digest in chain or anchor.sequence != len(chain) + 1:
            return Refusal("diverged", "pinned_sequence_not_contiguous")
        chain.append(digest)
    return pinned


def _pending(
    pinned: dict[AnchorKey, list[str]], stored: dict[str, Stored]
) -> dict[AnchorKey, str] | Refusal:
    pinned_digests = {digest for chain in pinned.values() for digest in chain}
    pending: dict[AnchorKey, str] = {}
    for digest, anchor in stored.items():
        if digest in pinned_digests:
            continue
        chain = pinned.get(anchor.key, [])
        follows = (anchor.sequence, anchor.previous) == (
            len(chain) + 1,
            chain[-1] if chain else None,
        )
        if not follows or anchor.key in pending:
            return Refusal("diverged", "stored_anchor_not_pinned")
        pending[anchor.key] = digest
    return pending


def correspond(witnessing: Witnessing, root: Path) -> Correspondence | Refusal:
    """The witness store at ``root`` judged against the pinned ``anchors`` log.

    The log is read before and after the store, and the store is judged only
    when the log did not move in between: a reader takes no lock, so a writer
    may pin and store while it reads. With the log unchanged the store can only
    have gained one unpinned anchor per key, which P-A admits. A log that keeps
    moving is ``store_unavailable``.
    """
    for _ in range(_ATTEMPTS):
        log = _log_state(witnessing)
        if isinstance(log, Refusal):
            return log
        stored = read_store(root)
        if isinstance(stored, Refusal):
            return stored
        if _log_state(witnessing) == log:
            return _judged(log, stored)
    return Refusal("store_unavailable", "anchor_log_moving")


def _judged(log: _LogState, stored: dict[str, Stored]) -> Correspondence | Refusal:
    pinned = _pinned(log.entries, stored)
    if isinstance(pinned, Refusal):
        return pinned
    pending = _pending(pinned, stored)
    if isinstance(pending, Refusal):
        return pending
    if log.pending is not None and log.pending not in pending.values():
        return Refusal("diverged", "pending_checkpoint_not_a_pending_anchor")
    return Correspondence(pinned, pending, stored)
