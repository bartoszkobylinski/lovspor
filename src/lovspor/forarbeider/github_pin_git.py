"""M9-2: a witness pin's Git objects on GitHub, read and written through the Git Data API (#738).

:class:`PinGit` reads one ref of the pin repository and its whole first-parent
history (``GET /repos/<pin>/git/ref|commits|trees|blobs``), and creates the
root commit of a new pin (``POST /repos/<pin>/git/blobs|trees|commits``). It
builds every path itself from the repository and the ref the owner-signed
bootstrap names, and trusts no answer it can check:

- every object it asked for by id answers with that id;
- a blob's bytes hash to its id, and a tree's entries hash to the tree's id,
  so a commit's files are exactly what its tree names;
- a tree is complete (not ``truncated``) and holds only regular-file blobs;
- the walk ends at a root commit, never at a cycle or past
  :data:`MAX_LINEAGE` commits.

A commit's own id cannot be recomputed from the API's JSON (it omits the raw
object), so the commit graph rests on the authenticated TLS session with
``api.github.com``; :mod:`~lovspor.forarbeider.witness_checkpoint` then checks
the lineage it returns is linked, rooted and ends at the tip read.

Anything unreadable or inconsistent raises
:class:`~lovspor.forarbeider.pin_authority.PinAuthorityUnavailableError`; it
never answers short.
"""

import base64
import binascii
import re
from collections.abc import Mapping
from hashlib import sha1
from typing import Any, Final, Protocol

from lovspor.forarbeider.pin_authority import PinAuthorityUnavailableError, PinCommit

#: The longest first-parent history a pin may have before it is refused as unreadable.
MAX_LINEAGE: Final = 100_000
_OID: Final = re.compile(r"[0-9a-f]{40}")
_FILE: Final = re.compile(r"[A-Za-z0-9_.-]{1,255}")
_OK: Final = 200
_CREATED: Final = 201
_NOT_FOUND: Final = 404


class Get(Protocol):
    """A GET on the pin repository; raises ``PinAuthorityUnavailableError`` when refused."""

    def __call__(self, path: str) -> tuple[int, Any]: ...


class Post(Protocol):
    """A POST for the witness; raises ``PinAuthorityUnavailableError`` when refused."""

    def __call__(self, path: str, payload: dict[str, Any]) -> tuple[int, Any]: ...


def git_hash(kind: str, data: bytes) -> str:
    """The Git object id of ``data`` as an object of ``kind``."""
    header = f"{kind} {len(data)}\0".encode()
    return sha1(header + data, usedforsecurity=False).hexdigest()


def tree_hash(entries: Mapping[str, str]) -> str:
    """The id of a tree of regular files (``100644``), from each path's blob id."""
    data = b"".join(
        b"100644 " + path.encode() + b"\0" + bytes.fromhex(blob)
        for path, blob in sorted(entries.items())
    )
    return git_hash("tree", data)


def _unavailable(detail: str) -> PinAuthorityUnavailableError:
    return PinAuthorityUnavailableError(f"github pin: {detail}")


def _oid(value: Any, what: str) -> str:
    if not isinstance(value, str) or not _OID.fullmatch(value):
        raise _unavailable(f"{what} is not an object id")
    return value


class PinGit:
    """One pin repository's Git objects, read with ``get`` and created with ``post``."""

    __slots__ = ("_get", "_post", "_repository")

    def __init__(self, repository: str, get: Get, post: Post | None = None) -> None:
        self._repository, self._get, self._post = repository, get, post

    def _read(self, path: str) -> dict[str, Any]:
        status, body = self._get(path)
        if status != _OK or not isinstance(body, dict):
            raise _unavailable(f"{path}: status {status}")
        return body

    def _object(self, kind: str, oid: str) -> dict[str, Any]:
        body = self._read(f"/repos/{self._repository}/git/{kind}/{oid}")
        if body.get("sha") != oid:
            raise _unavailable(f"{kind} {oid} answered as another object")
        return body

    def tip(self, ref: str) -> str | None:
        """The commit ``ref`` names; ``None`` when GitHub has no such ref."""
        path = f"/repos/{self._repository}/git/ref/{ref.removeprefix('refs/')}"
        status, body = self._get(path)
        if status == _NOT_FOUND:
            return None
        named = body.get("object") if isinstance(body, dict) else None
        if status != _OK or not isinstance(named, dict) or body.get("ref") != ref:
            raise _unavailable(f"{path}: status {status}, not the ref asked for")
        if named.get("type") != "commit":
            raise _unavailable(f"{ref} does not name a commit")
        return _oid(named.get("sha"), ref)

    def lineage(self, tip: str) -> tuple[PinCommit, ...]:
        """``tip`` and its whole first-parent history, oldest first."""
        found: list[PinCommit] = []
        seen: set[str] = set()
        oid: str | None = tip
        while oid is not None:
            if oid in seen or len(found) >= MAX_LINEAGE:
                raise _unavailable(f"the history of {tip} loops or exceeds {MAX_LINEAGE} commits")
            seen.add(oid)
            found.append(self.commit(oid))
            oid = found[-1].parents[0] if found[-1].parents else None
        return tuple(reversed(found))

    def commit(self, oid: str) -> PinCommit:
        """One commit, its parents and every file of its tree."""
        body = self._object("commits", oid)
        parents = body.get("parents")
        tree = body.get("tree")
        if not isinstance(parents, list) or not isinstance(tree, dict):
            raise _unavailable(f"commit {oid} is malformed")
        ids = tuple(_oid(p.get("sha") if isinstance(p, dict) else None, "parent") for p in parents)
        return PinCommit(oid, ids, self._files(_oid(tree.get("sha"), "tree")))

    def _files(self, oid: str) -> dict[str, bytes]:
        body = self._object("trees", oid)
        entries = body.get("tree")
        if body.get("truncated") is not False or not isinstance(entries, list):
            raise _unavailable(f"tree {oid} is truncated or malformed")
        blobs = dict(self._entry(entry) for entry in entries)
        if len(blobs) != len(entries) or tree_hash(blobs) != oid:
            raise _unavailable(f"tree {oid} does not hash to its id")
        return {path: self._blob(blob) for path, blob in blobs.items()}

    @staticmethod
    def _entry(entry: Any) -> tuple[str, str]:
        if not isinstance(entry, dict) or (entry.get("type"), entry.get("mode")) != (
            "blob",
            "100644",
        ):
            raise _unavailable("a pin tree holds only regular files")
        path = entry.get("path")
        if not isinstance(path, str) or not _FILE.fullmatch(path):
            raise _unavailable("a pin tree entry has no plain file name")
        return path, _oid(entry.get("sha"), path)

    def _blob(self, oid: str) -> bytes:
        body = self._object("blobs", oid)
        content = body.get("content")
        if body.get("encoding") != "base64" or not isinstance(content, str):
            raise _unavailable(f"blob {oid} is not base64")
        try:
            data = base64.b64decode(content.replace("\n", ""), validate=True)
        except (binascii.Error, ValueError) as error:
            raise _unavailable(f"blob {oid} is not base64") from error
        if git_hash("blob", data) != oid:
            raise _unavailable(f"blob {oid} does not hash to its id")
        return data

    def node_id(self, repository_id: int) -> str:
        """The GraphQL id of the pin repository, when its numeric id is the pinned one."""
        body = self._read(f"/repos/{self._repository}")
        node = body.get("node_id")
        if body.get("id") != repository_id or not isinstance(node, str) or not node:
            raise _unavailable(f"{self._repository} is not repository {repository_id}")
        return node

    # --- creating a root commit (the witness App only) -------------------------------------------

    def _created(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        if self._post is None:
            raise _unavailable("no writer: this pin access only reads")
        post, path = self._post, f"/repos/{self._repository}/git/{kind}"
        status, body = post(path, payload)
        if status != _CREATED or not isinstance(body, dict):
            raise _unavailable(f"{path}: status {status}")
        return body

    def _write_blob(self, path: str, data: bytes) -> str:
        encoded = base64.b64encode(data).decode("ascii")
        body = self._created("blobs", {"content": encoded, "encoding": "base64"})
        oid = git_hash("blob", data)
        if body.get("sha") != oid:
            raise _unavailable(f"blob for {path} answered with another id")
        return oid

    def root(self, files: Mapping[str, bytes], message: str) -> str:
        """A new parentless commit holding exactly ``files``; its id, checked."""
        blobs = {path: self._write_blob(path, data) for path, data in sorted(files.items())}
        items = [{"path": p, "mode": "100644", "type": "blob", "sha": b} for p, b in blobs.items()]
        tree = self._created("trees", {"tree": items})
        oid = tree_hash(blobs)
        if tree.get("sha") != oid:
            raise _unavailable("tree answered with another id")
        made = self._created("commits", {"message": message, "tree": oid, "parents": []})
        if made.get("parents") != [] or (made.get("tree") or {}).get("sha") != oid:
            raise _unavailable("the root commit is not the one asked for")
        return _oid(made.get("sha"), "root commit")
