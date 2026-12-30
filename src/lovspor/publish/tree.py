"""The files a build writes, beside the live release it may share files with.

A file whose bytes are those of the live release's file of the same name is made as a
hard link to it and never written: it keeps the inode and the mtime, which is what keeps
Caddy's ``ETag`` and ``Last-Modified`` truthful per page (ADR-0013 Decision 8). The live
file is read to decide that. No list of what the live release should hold is believed, so
a damaged live file is not the same bytes and is not carried over.
"""

import hashlib
import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from lovspor.publish.inventory import PublishError
from lovspor.site.fingerprint import Known


@dataclass
class Tree:
    """``root`` as it is being written; ``live`` is the served tree of the same shape."""

    root: Path
    live: Path | None = None
    digests: dict[str, Known] = field(default_factory=dict)
    """The SHA-256 of each file's bytes as the build made them, by name below ``root``."""

    def write(self, name: str, data: bytes) -> None:
        """``data`` at ``name``: the live file itself when that has these bytes."""
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if self.live is None:
            target.write_bytes(data)
        else:
            _beside(self.live / name, target, data)
        self.digests[name] = Known(hashlib.sha256(data).hexdigest(), None)


def _beside(twin: Path, target: Path, data: bytes) -> None:
    """Create ``target``, never open one that is there: it could be a link to a live file."""
    with _refused(target):
        if _holds(twin, data):
            os.link(twin, target)
        else:
            with target.open("xb") as handle:
                handle.write(data)


def _holds(twin: Path, data: bytes) -> bool:
    """Whether ``twin`` is a regular file, not a symlink to one, of exactly these bytes."""
    try:
        found = twin.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    if not stat.S_ISREG(found.st_mode) or found.st_size != len(data):
        return False
    return twin.read_bytes() == data


@contextmanager
def _refused(target: Path) -> Iterator[None]:
    try:
        yield
    except OSError as error:
        raise PublishError(f"cannot make {target} beside the live release: {error}") from error
