"""The publication toolchain and the two release identifiers (ADR-0014 Decision 4).

* ``toolchain_fingerprint`` (ADR:711, ADR:645-668): SHA-256 over the exact
  interpreter (implementation and ``major.minor.patch``), the resolved
  Jinja2 version and the SHA-256 of ``uv.lock`` at ``lovspor_commit``, its
  components recorded beside it. A renderer that participates in byte
  output is a determinism input, so the fingerprint is a component of
  ``release_key`` and byte-identity is compared only between equal
  fingerprints. The ``uv.lock`` hash is build provenance only — what runs
  is attested by ``environment_sha256`` (``lovspor.runtime_identity``).
* ``release_key`` (ADR:1003-1006): ``(corpus_commit, lovspor_commit,
  state_sha256, toolchain_fingerprint)`` — the semantic trigger. It names
  the meaning of a release, never its bytes.
* ``release_content_id`` (ADR:1012-1020): SHA-256 over the canonical
  listing of the release's served content, ``<release>/corpus/`` and
  ``<release>/site/`` — one line per regular file, release-relative path
  and the file's SHA-256, ``path\\0sha256\\n``, sorted bytewise, nothing
  else. ``site/site-facts.json`` is hashed in canonical JSON form with its
  own ``release_content_id`` field removed, because a file cannot carry
  its own hash — the only exclusion. ``write_release_content_id`` fills
  that placeholder in place, atomically; the release script wires it (PR 2).

Nothing here calls a clock.
"""

import hashlib
import importlib.metadata
import json
import os
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import NamedTuple

from pydantic import BaseModel, ConfigDict

from lovspor.atomic_io import atomic_write_text
from lovspor.publish.companion import companion_json_bytes
from lovspor.runtime_identity import Interpreter, interpreter
from lovspor.site.capabilities import State, state_sha256
from lovspor.site.errors import SiteBuildError

_FACTS_NAME = "site/site-facts.json"
_ID_FIELD = "release_content_id"


class Toolchain(BaseModel):
    """The fingerprint with the components it was computed from."""

    model_config = ConfigDict(frozen=True)

    fingerprint: str
    interpreter: Interpreter
    jinja2_version: str
    uv_lock_sha256: str


class ReleaseKey(BaseModel):
    """The semantic trigger of a release: same key, same meaning."""

    model_config = ConfigDict(frozen=True)

    corpus_commit: str
    lovspor_commit: str
    state_sha256: str
    toolchain_fingerprint: str


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def toolchain_fingerprint(checkout: Path) -> Toolchain:
    """Fingerprint the environment this build runs in, against ``checkout``'s lock."""
    lock = checkout / "uv.lock"
    try:
        uv_lock_sha256 = _sha256(lock.read_bytes())
    except OSError as error:
        raise SiteBuildError(f"uv.lock not readable at the checkout: {error}") from error
    found = interpreter()
    jinja2_version = importlib.metadata.version("jinja2")
    canonical = f"interpreter\0{found.label}\njinja2\0{jinja2_version}\nuv.lock\0{uv_lock_sha256}\n"
    return Toolchain(
        fingerprint=_sha256(canonical.encode("utf-8")),
        interpreter=found,
        jinja2_version=jinja2_version,
        uv_lock_sha256=uv_lock_sha256,
    )


def release_key(
    corpus_commit: str, lovspor_commit: str, state: State, toolchain: Toolchain
) -> ReleaseKey:
    return ReleaseKey(
        corpus_commit=corpus_commit,
        lovspor_commit=lovspor_commit,
        state_sha256=state_sha256(state),
        toolchain_fingerprint=toolchain.fingerprint,
    )


def _facts_sha256(raw: bytes) -> str:
    """The facts' digest with their own id left out; a non-object is a ``ValueError``."""
    facts = json.loads(raw)
    if not isinstance(facts, dict):
        raise ValueError(f"{_FACTS_NAME} is not a JSON object")
    facts.pop(_ID_FIELD, None)
    canonical = json.dumps(facts, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return _sha256(canonical.encode("utf-8"))


class Known(NamedTuple):
    """The SHA-256 a caller has of a file, and what the file was when its bytes were read."""

    sha256: str
    stamp: tuple[int, int] | None
    """:func:`stamp_of` before the read; ``None`` takes the digest without looking."""


def stamp_of(path: Path) -> tuple[int, int]:
    """Which file it is and when it last changed: no write leaves both as they were.

    The change time and not the modification time, which any program can set back.
    """
    found = path.lstat()
    return found.st_ino, found.st_ctime_ns


def _digest(path: Path, name: str) -> str:
    raw = path.read_bytes()
    return _facts_sha256(raw) if name == _FACTS_NAME else _sha256(raw)


def _files(root: Path) -> Iterator[Path]:
    """Every regular file below ``root``; a symlink is not one."""
    with os.scandir(root) as entries:
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                yield from _files(Path(entry.path))
            elif entry.is_file(follow_symlinks=False):
                yield Path(entry.path)


def _listing(root: Path, prefix: str, known: Mapping[str, Known]) -> Iterator[str]:
    for path in _files(root):
        below = path.relative_to(root).as_posix()
        name = f"{prefix}/{below}"
        have = known.get(below)
        if have is None or have.stamp not in (None, stamp_of(path)):
            yield f"{name}\0{_digest(path, name)}\n"
        else:
            yield f"{name}\0{have.sha256}\n"


def release_content_id(
    corpus_dir: Path, site_dir: Path, corpus_read: Mapping[str, Known] | None = None
) -> str:
    """The provenance identity: the bytes of the two served trees, nothing else.

    Which files there are is always read from the disk. ``corpus_read`` holds the SHA-256
    of corpus files, by path below ``corpus_dir``, that the caller has: of the bytes it has
    just read from there (the final check) or just made (the build, which that check then
    proves). Any other file, and one that changed since it was read, is read here.
    """
    corpus = _listing(corpus_dir, "corpus", corpus_read or {})
    lines = sorted([*corpus, *_listing(site_dir, "site", {})])
    return _sha256("".join(lines).encode("utf-8"))


def write_release_content_id(facts_path: Path, content_id: str) -> None:
    """Fill the ``release_content_id: null`` placeholder of ``site-facts.json``.

    Idempotent for the same id; any other value already present means the
    file is not the one this id was computed over, and is refused.
    """
    facts: dict[str, object] = json.loads(facts_path.read_bytes())
    if _ID_FIELD not in facts:
        raise SiteBuildError(f"{facts_path.name} carries no {_ID_FIELD} placeholder")
    if facts[_ID_FIELD] not in (None, content_id):
        raise SiteBuildError(f"{facts_path.name} already carries another {_ID_FIELD}")
    facts[_ID_FIELD] = content_id
    atomic_write_text(facts_path, companion_json_bytes(facts).decode("utf-8"))
