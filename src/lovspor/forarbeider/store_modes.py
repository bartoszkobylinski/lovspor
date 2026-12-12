"""M9-3: explicit permission modes of the witness's stores, and the checks that refuse unsafe ones.

The offline witness keeps private stores: directories ``0700``, records
``0600``. The production witness runs as its own account and lets the runner
account read, never write: directories ``0750`` and records ``0640`` with a
configured group, locks ``0600``, and its key ``0600`` in a directory only it
can open (design ``forarbeider-m9-witness.md`` §3, "Store permissions"). Every
mode is set explicitly on the created path, so the umask never decides it.

A store whose directories a group or anyone can write, or a key another
account can read, refuses to start the service: whoever can write the store or
read the key can forge witness history.
"""

import os
import stat
from pathlib import Path
from typing import NamedTuple

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason

LOCK_MODE = 0o600
KEY_MODE = 0o600
_WRITABLE_BY_OTHERS = stat.S_IWGRP | stat.S_IWOTH
_OPEN_TO_OTHERS = stat.S_IRWXG | stat.S_IRWXO


class StoreModes(NamedTuple):
    """The modes a store gives what it creates, and the group that owns it (``None``: unchanged)."""

    directory: int = 0o700
    record: int = 0o600
    group: int | None = None


PRIVATE = StoreModes()


def production(group: int) -> StoreModes:
    """The production witness's modes: the runner's group reads records and lists directories."""
    return StoreModes(0o750, 0o640, group)


def make_directories(root: Path, folder: Path, modes: StoreModes) -> None:
    """Create ``folder`` and each missing directory between it and ``root`` with ``modes``.

    Raises:
        OSError: a directory cannot be created or given its mode.
    """
    missing: list[Path] = []
    current = folder
    while current != root and not current.is_dir():
        missing.append(current)
        current = current.parent
    for path in reversed(missing):
        path.mkdir(mode=modes.directory, exist_ok=True)
        path.chmod(modes.directory)
        if modes.group is not None:
            os.chown(path, -1, modes.group, follow_symlinks=False)


def seal(descriptor: int, modes: StoreModes) -> None:
    """Give an open record its mode and group before it is linked to its final name.

    Raises:
        OSError: the mode or group cannot be set.
    """
    os.fchmod(descriptor, modes.record)
    if modes.group is not None:
        os.fchown(descriptor, -1, modes.group)


def _unsafe(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.RELEASE_NOT_ELIGIBLE, f"witness_{detail}")


def require_safe_store(root: Path) -> None:
    """Refuse a store that is no real directory, or holds a directory others can write.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible: witness_store_unsafe``
            or ``witness_store_unavailable``.
    """
    try:
        os.lstat(root)
        for directory, _, _ in os.walk(root, onerror=_raise):
            status = os.lstat(directory)
            if not stat.S_ISDIR(status.st_mode) or status.st_mode & _WRITABLE_BY_OTHERS:
                raise _unsafe("store_unsafe")
    except OSError as error:
        raise _unsafe("store_unavailable") from error


def _raise(error: OSError) -> None:
    raise error


def require_private_key(key: Path) -> None:
    """Refuse a key that is no regular file of mode ``0600`` in a directory only its owner opens.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible: witness_key_unsafe``.
    """
    try:
        status = os.lstat(key)
        folder = os.lstat(key.parent)
    except OSError as error:
        raise _unsafe("key_unsafe") from error
    regular = stat.S_ISREG(status.st_mode) and stat.S_IMODE(status.st_mode) == KEY_MODE
    if not regular or folder.st_mode & _OPEN_TO_OTHERS:
        raise _unsafe("key_unsafe")
