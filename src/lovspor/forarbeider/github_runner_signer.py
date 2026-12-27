"""AR7c-12: the runner's concrete runner-identity signer (#1071, #738).

:func:`~lovspor.forarbeider.github_runner_report.produce_report` signs the
runner's report through a :class:`~lovspor.forarbeider.github_runner_report.Signer`;
until now only tests implemented one. :class:`RunnerKeySigner` is the concrete
one a runner host uses, and nothing more:

- **The format is the engine's own.** It writes the armored Ed25519 SSHSIG
  (OpenSSH ``PROTOCOL.sshsig``, SHA-512 message hash) in
  :data:`~lovspor.forarbeider.policy_trust.RUNNER_IDENTITY_NAMESPACE` over the
  exact bytes it is given: what
  :func:`~lovspor.forarbeider.policy_trust.check_signature` verifies with
  ``ssh-keygen -Y verify``. Ed25519 is deterministic, so it is byte for byte
  what ``ssh-keygen -Y sign`` writes for the same key and message. There is no
  second format and no second verifier.
- **One namespace.** It refuses to sign in any other, so it can never sign
  as the bot (release, publication) or as anyone else.
- **The runner's own key file.** :func:`load_runner_signer` takes the path
  from the runner's configuration: a regular file, not a symlink, owned by
  the runner's user, readable by nobody else (AR7c-3's rule for App keys),
  holding exactly one unencrypted OpenSSH Ed25519 private key. The App's PEM
  key is not one, so the two credentials cannot be the same file.
- **The checked bytes sign, and nothing else does.** Each signature opens the
  file once (``O_NOFOLLOW``), checks what it opened (``fstat``: the same file
  as at loading, still private, still the same key), and signs with the key
  in exactly the bytes read through that descriptor. No pathname is opened
  again, no process is started and no executable is chosen (review findings
  F1, F2): signing runs in this process with ``cryptography``, already the
  App key's JWT signer, so no agent and no program on ``PATH`` takes part.

It never shows the private key: the file's bytes and the loaded key live
only for one call, and no refusal or representation includes them. Whether
the key is the runner's is not its question. The engine decides that from
its trust root (bound to ``runner-app-<id>``, not revoked, not shared with
another namespace), at authorization and again before the send. Nothing here
generates, registers or rotates a key.
"""

import base64
import hashlib
import os
import stat
from pathlib import Path
from typing import Final

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
    load_ssh_private_key,
)

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.policy_trust import RUNNER_IDENTITY_NAMESPACE

#: An unencrypted OpenSSH Ed25519 key file is about 400 bytes.
MAX_KEY_BYTES: Final = 4096
_ARMOR: Final = ("-----BEGIN OPENSSH PRIVATE KEY-----", "-----END OPENSSH PRIVATE KEY-----")
_MAGIC: Final = b"openssh-key-v1\x00"
_MIN_LINES: Final = 3
_NOT_A_KEY: Final = "not an unencrypted OpenSSH Ed25519 private key"
_ED25519: Final = b"ssh-ed25519"
#: PROTOCOL.sshsig: magic preamble, version, hash, armor and line width as ssh-keygen writes them.
_SSHSIG: Final = b"SSHSIG"
_VERSION: Final = (1).to_bytes(4, "big")
_HASH: Final = b"sha512"
_SIG_ARMOR: Final = ("-----BEGIN SSH SIGNATURE-----", "-----END SSH SIGNATURE-----")
_LINE: Final = 70


def _refused(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.RELEASE_NOT_ELIGIBLE, f"runner_signer: {detail}")


def _wire(*fields: bytes) -> bytes:
    """SSH wire-format strings, each prefixed with its length."""
    return b"".join(len(field).to_bytes(4, "big") + field for field in fields)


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
    return fields[4] if kind is not None and kind[0] == _ED25519 else None


def _private(data: bytes, public: bytes) -> Ed25519PrivateKey | None:
    """The Ed25519 key in ``data`` if it is the key ``public`` names; no error carries it."""
    try:
        key = load_ssh_private_key(data, password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        return None
    if not isinstance(key, Ed25519PrivateKey):
        return None
    raw = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return key if _wire(_ED25519, raw) == public else None


def _sshsig(key: Ed25519PrivateKey, public: bytes, payload: bytes) -> bytes:
    """The armored SSHSIG over ``payload`` in the runner-identity namespace (PROTOCOL.sshsig)."""
    namespace = RUNNER_IDENTITY_NAMESPACE.encode("ascii")
    digest = hashlib.sha512(payload).digest()
    signature = _wire(_ED25519, key.sign(_SSHSIG + _wire(namespace, b"", _HASH, digest)))
    blob = _SSHSIG + _VERSION + _wire(public, namespace, b"", _HASH, signature)
    text = base64.b64encode(blob).decode("ascii")
    lines = [text[at : at + _LINE] for at in range(0, len(text), _LINE)]
    return "\n".join([_SIG_ARMOR[0], *lines, _SIG_ARMOR[1], ""]).encode("ascii")


def _private_file(info: os.stat_result) -> bool:
    return stat.S_ISREG(info.st_mode) and not info.st_mode & 0o077 and info.st_uid == os.geteuid()


def _read(location: str) -> tuple[bytes, tuple[int, int]]:
    """The key file's bytes and identity, read through one descriptor that is checked itself.

    The name is ``lstat``ed (no symlink), opened once with ``O_NOFOLLOW`` (and
    ``O_NONBLOCK``, so a FIFO swapped in cannot hang it), and
    the open file is ``fstat``ed: a regular file of this user's, readable only
    by it, the very file the name showed. The bytes come from that descriptor.
    """
    path = Path(location)
    try:
        info = path.lstat()
    except OSError as error:
        raise _refused("key file not readable") from error
    if not _private_file(info):
        raise _refused("key file is not a private regular file")
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        raise _refused("key file not readable") from error
    with os.fdopen(descriptor, "rb") as handle:
        opened = os.fstat(handle.fileno())
        data = handle.read(MAX_KEY_BYTES + 1)
    same = (opened.st_dev, opened.st_ino) == (info.st_dev, info.st_ino)
    if not same or not _private_file(opened):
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
                or a key file changed, no longer private or no longer the key
                it was at loading.
        """
        if namespace != RUNNER_IDENTITY_NAMESPACE:
            raise _refused("not the runner-identity namespace")
        data, identity = _read(self._location)
        key = _private(data, self._public) if len(data) <= MAX_KEY_BYTES else None
        if identity != self._identity or _public_blob(data) != self._public or key is None:
            raise _refused("key file changed since it was loaded")
        return _sshsig(key, self._public, payload)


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
    if public is None or _private(data, public) is None:
        raise _refused(_NOT_A_KEY)
    return RunnerKeySigner(absolute, identity, public)
