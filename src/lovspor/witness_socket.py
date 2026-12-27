"""M9-3: the Unix-socket transport between the runner and the witness service (design §3).

A local, length-framed byte channel and nothing else: one request, one reply,
then the connection closes. It knows no anchor, signs nothing and judges
nothing; the witness's codec (:mod:`lovspor.forarbeider.witness_wire`) does,
so the trust package itself never opens a socket (its boundary admits none).

The socket file belongs to the witness account and is created ``0660`` with
the group the runner is in, the design's "Unix socket (group rw)", and it
appears at its path only once the server listens. A frame is
a 4-byte big-endian length and at most :data:`MAX_FRAME` bytes; anything
longer, shorter or slower than the timeout closes the connection unanswered.
The server answers one connection at a time; the service serializes
submissions anyway.
"""

import os
import socket
import stat
import threading
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from lovspor.errors import LovsporError

MAX_FRAME = 64 * 1024
_HEADER = 4
_POLL_SECONDS = 0.2
_CONNECTION_SECONDS = 10.0


class WitnessSocketError(LovsporError, ConnectionError):
    """The witness socket could not be reached, or answered no whole frame."""


class SocketModes(NamedTuple):
    """The socket file's mode and group (``None``: the server's own)."""

    mode: int = 0o660
    group: int | None = None


def _exactly(connection: socket.socket, size: int) -> bytes:
    received = bytearray()
    while len(received) < size:
        chunk = connection.recv(size - len(received))
        if not chunk:
            raise WitnessSocketError("connection closed inside a frame")
        received += chunk
    return bytes(received)


def receive_frame(connection: socket.socket) -> bytes:
    """One whole frame from ``connection``.

    Raises:
        WitnessSocketError: a frame over :data:`MAX_FRAME`, or a closed connection.
        OSError: the connection failed or timed out.
    """
    size = int.from_bytes(_exactly(connection, _HEADER), "big")
    if size > MAX_FRAME:
        raise WitnessSocketError("frame too large")
    return _exactly(connection, size)


def send_frame(connection: socket.socket, payload: bytes) -> None:
    """Send ``payload`` as one frame.

    Raises:
        WitnessSocketError: a payload over :data:`MAX_FRAME`.
        OSError: the connection failed.
    """
    if len(payload) > MAX_FRAME:
        raise WitnessSocketError("frame too large")
    connection.sendall(len(payload).to_bytes(_HEADER, "big") + payload)


def request(path: Path, payload: bytes, timeout: float = 60.0) -> bytes:
    """Send one request to the socket at ``path`` and return its reply.

    Raises:
        WitnessSocketError: the socket cannot be reached or gave no whole reply.
    """
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(timeout)
            connection.connect(str(path))
            send_frame(connection, payload)
            return receive_frame(connection)
    except OSError as error:
        raise WitnessSocketError(str(error)) from error


def _bind(path: Path, modes: SocketModes) -> socket.socket:
    if path.is_symlink() or (path.exists() and not stat.S_ISSOCK(path.lstat().st_mode)):
        raise WitnessSocketError(f"{path}: not a socket")
    path.unlink(missing_ok=True)
    pending = path.with_name(f".{path.name}.binding")
    pending.unlink(missing_ok=True)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(pending))
    pending.chmod(modes.mode)
    if modes.group is not None:
        os.chown(pending, -1, modes.group)
    server.listen(8)
    server.settimeout(_POLL_SECONDS)
    pending.rename(path)
    return server


def _answer(connection: socket.socket, handle: Callable[[bytes], bytes]) -> None:
    with connection:
        connection.settimeout(_CONNECTION_SECONDS)
        try:
            send_frame(connection, handle(receive_frame(connection)))
        except (OSError, LovsporError):
            return


def serve(
    path: Path,
    handle: Callable[[bytes], bytes],
    stop: threading.Event,
    modes: SocketModes = SocketModes(),  # noqa: B008 (an immutable NamedTuple)
) -> None:
    """Answer each request on the socket at ``path`` with ``handle`` until ``stop`` is set.

    Raises:
        WitnessSocketError: ``path`` exists and is no socket.
        OSError: the socket cannot be bound.
    """
    server = _bind(path, modes)
    try:
        while not stop.is_set():
            try:
                connection, _ = server.accept()
            except TimeoutError:
                continue
            _answer(connection, handle)
    finally:
        server.close()
        path.unlink(missing_ok=True)
