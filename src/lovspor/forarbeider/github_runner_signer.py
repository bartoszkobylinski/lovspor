"""AR7c-12: the runner's concrete runner-identity signer (#1071, #738).

:func:`~lovspor.forarbeider.github_runner_report.produce_report` signs the
runner's report through a :class:`~lovspor.forarbeider.github_runner_report.Signer`;
until now only tests implemented one. :class:`RunnerKeySigner` is the concrete
one a runner host uses, and nothing more:

- **The format is the engine's own.** It runs ``ssh-keygen -Y sign`` with the
  key file and :data:`~lovspor.forarbeider.policy_trust.RUNNER_IDENTITY_NAMESPACE`
  over the exact bytes it is given: the armored Ed25519 SSHSIG that
  :func:`~lovspor.forarbeider.policy_trust.check_signature` verifies with
  ``ssh-keygen -Y verify``. There is no second format and no second verifier.
- **One namespace.** It refuses to sign in any other, so it can never sign
  as the bot (release, publication) or as anyone else.
- **The runner's own key file.** :func:`load_runner_signer` takes the path
  from the runner's configuration: a regular file, not a symlink, owned by
  the runner's user, readable by nobody else (AR7c-3's rule for App keys),
  holding exactly one unencrypted OpenSSH Ed25519 private key. The App's PEM
  key is not one, so the two credentials cannot be the same file.
- **The key file signs, or nothing does.** No agent is reachable from the
  signing process, and the signature must name the key the file holds.
  ``sign`` re-reads the file first and refuses a file replaced since loading.

It never holds or shows the private key's bytes: they are read to check the
file and dropped, and no refusal or representation includes them. Whether the
key is the runner's is not its question. The engine decides that from its
trust root (bound to ``runner-app-<id>``, not revoked, not shared with
another namespace), at authorization and again before the send. Nothing here
generates, registers or rotates a key.
"""

import base64
import os
import stat
from pathlib import Path
from typing import Final

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.policy_trust import RUNNER_IDENTITY_NAMESPACE, Envelope, envelope
from lovspor.ssh_signature import ssh_sign

#: An unencrypted OpenSSH Ed25519 key file is about 400 bytes.
MAX_KEY_BYTES: Final = 4096
_ARMOR: Final = ("-----BEGIN OPENSSH PRIVATE KEY-----", "-----END OPENSSH PRIVATE KEY-----")
_MAGIC: Final = b"openssh-key-v1\x00"
_MIN_LINES: Final = 3
_NOT_A_KEY: Final = "not an unencrypted OpenSSH Ed25519 private key"


def _refused(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.RELEASE_NOT_ELIGIBLE, f"runner_signer: {detail}")


def _string(blob: bytes, at: int) -> tuple[bytes, int] | None:
    """One SSH wire-format string at ``at``, and where the next field starts."""
    if at + 4 > len(blob):
        return None
    size = int.from_bytes(blob[at : at + 4], "big")
    end = at + 4 + size
    return (blob[at + 4 : end], end) if end <= len(blob) else None


def _fields(blob: bytes) -> list[bytes] | None:
    """Cipher, KDF, KDF options, the key count (as bytes) and the first public key."""
    found: list[bytes] = []
    at = len(_MAGIC)
    for width in (None, None, None, 4, None):
        taken = (blob[at : at + width], at + width) if width else _string(blob, at)
        if taken is None:
            return None
        found.append(taken[0])
        at = taken[1]
    return found


def _public_blob(data: bytes) -> bytes | None:
    """The public key an unencrypted OpenSSH Ed25519 key file holds, read from its header."""
    try:
        lines = data.decode("ascii").strip().splitlines()
        blob = base64.b64decode("".join(lines[1:-1]), validate=True)
    except (UnicodeDecodeError, ValueError):
        return None
    if len(lines) < _MIN_LINES or (lines[0], lines[-1]) != _ARMOR or not blob.startswith(_MAGIC):
        return None
    fields = _fields(blob)
    if fields is None or fields[:4] != [b"none", b"none", b"", (1).to_bytes(4, "big")]:
        return None
    kind = _string(fields[4], 0)
    return fields[4] if kind is not None and kind[0] == b"ssh-ed25519" else None


def _read(location: str) -> tuple[bytes, tuple[int, int]]:
    """The key file's bytes and identity: a regular file of this user's, readable only by it."""
    path = Path(location)
    try:
        info = path.lstat()
    except OSError as error:
        raise _refused("key file not readable") from error
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.geteuid():
        raise _refused("key file is not a private regular file")
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as error:
        raise _refused("key file not readable") from error
    with os.fdopen(descriptor, "rb") as handle:
        opened = os.fstat(handle.fileno())
        data = handle.read(MAX_KEY_BYTES + 1)
    if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
        raise _refused("key file is not a private regular file")
    return data, (opened.st_dev, opened.st_ino)


class RunnerKeySigner:
    """Runner-identity signatures with the runner's own key file; see :func:`load_runner_signer`."""

    __slots__ = ("_identity", "_location", "_public")

    def __init__(self, location: str, identity: tuple[int, int], public: bytes) -> None:
        self._location = location
        self._identity = identity
        self._public = public

    def __repr__(self) -> str:
        return "RunnerKeySigner(<runner-identity key file>)"

    def sign(self, payload: bytes, namespace: str) -> bytes:
        """The SSHSIG over ``payload`` in the runner-identity namespace, by the loaded key only.

        Raises:
            ForarbeiderRefusedError: ``runner_signer: ...``, another namespace,
                a key file changed or no longer private, ``ssh-keygen`` failing,
                or a signature that is not the file's key's.
        """
        if namespace != RUNNER_IDENTITY_NAMESPACE:
            raise _refused("not the runner-identity namespace")
        data, identity = _read(self._location)
        if identity != self._identity or _public_blob(data) != self._public:
            raise _refused("key file changed since it was loaded")
        signature = ssh_sign(self._location, RUNNER_IDENTITY_NAMESPACE, payload)
        if signature is None:
            raise _refused("ssh-keygen did not sign")
        if envelope(signature) != Envelope(self._public, RUNNER_IDENTITY_NAMESPACE):
            raise _refused("the signature is not the key file's")
        return signature


def load_runner_signer(location: str) -> RunnerKeySigner:
    """The runner's signer from its own key file, a path from the runner's configuration.

    Raises:
        ForarbeiderRefusedError: ``runner_signer: key file not readable``,
            ``runner_signer: key file is not a private regular file`` or
            ``runner_signer: not an unencrypted OpenSSH Ed25519 private key``.
    """
    absolute = str(Path(location).absolute())  # never resolved: a symlink stays one
    data, identity = _read(absolute)
    public = _public_blob(data) if len(data) <= MAX_KEY_BYTES else None
    if public is None:
        raise _refused(_NOT_A_KEY)
    return RunnerKeySigner(absolute, identity, public)
