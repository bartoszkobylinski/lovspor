"""M9-2: the authenticated transports of the GitHub pin repository (#738; M9 design §3).

Both reuse AR7c-3's :class:`~lovspor.forarbeider.github_transport.AppClient`
(verified TLS to ``api.github.com``, the App's RS256 JWT, no redirect, no
unread page, a fresh ``Date``), and each mints a token down-scoped to exactly
its scope on exactly the pin repository, refusing any other grant:

- :class:`PinReader`, the reader App: :data:`PIN_READER_SCOPE`, GET only, and
  only below ``/repos/<pin>``;
- :class:`PinWriter`, the witness App: :data:`WITNESS_SCOPE` (no
  Administration), POST only, and only to ``/repos/<pin>/git/blobs``,
  ``/git/trees``, ``/git/commits`` and ``/graphql``. It has no verb or path that
  updates or deletes a ref; the mutations it carries are ``createRef`` and
  ``createCommitOnBranch`` (:mod:`~lovspor.forarbeider.github_pin_authority`).

Every App is installed by the owner; the runner App is never installed on
the pin repository, so its installation cannot mint a token for it.
Configuring them is an owner act (runbook R5, R7); nothing here does it.

:func:`reading` and :func:`writing` hand a client to
:class:`~lovspor.forarbeider.github_pin_authority.PinAccess`, turning every
refusal into ``PinAuthorityUnavailableError``: the authority stays fail-closed
without importing this network transport.
"""

import re
from collections.abc import Callable
from datetime import datetime
from typing import Any, Final, NamedTuple

from lovspor.forarbeider.github_pin_git import Get, Post
from lovspor.forarbeider.github_transport import (
    CREATED,
    AppClient,
    TransportRefused,
    _granted,
)
from lovspor.forarbeider.pin_authority import PinAuthorityUnavailableError
from lovspor.forarbeider.publication_execution_models import AppIdentity

#: The reader App on the pin repository: refs and objects, and the rulesets' rules.
PIN_READER_SCOPE: Final = {"administration": "read", "contents": "read", "metadata": "read"}
#: The witness App on the pin repository: contents only, never Administration.
WITNESS_SCOPE: Final = {"contents": "write", "metadata": "read"}
_WRITES: Final = ("blobs", "trees", "commits")


class PinTarget(NamedTuple):
    """One App's installation, and the pin repository it may reach."""

    app: AppIdentity
    repository: str
    repository_id: int


class _PinClient(AppClient):
    _SCOPE: dict[str, str] = PIN_READER_SCOPE

    def __init__(self, target: PinTarget, clock: Callable[[], datetime], key: bytes) -> None:
        super().__init__(target.app.app_id, clock, key)
        self._target = target

    def mint(self) -> dict[str, Any]:
        """A token of exactly this client's scope on exactly the pin repository; its grant."""
        installation = self._target.app.installation_id
        repository_id = self._target.repository_id
        status, grant = self._request(
            "POST",
            f"/app/installations/{installation}/access_tokens",
            f"Bearer {self._jwt()}",
            {"repository_ids": [repository_id], "permissions": self._SCOPE},
        )
        if status != CREATED or not isinstance(grant, dict):
            raise TransportRefused(f"installation {installation}: no token ({status})")
        self._token = _granted(grant, repository_id, self._SCOPE)
        return {key: value for key, value in grant.items() if key != "token"}

    def _bearer(self) -> str:
        if self._token is None:
            raise TransportRefused("no token minted")
        return f"Bearer {self._token}"


class PinReader(_PinClient):
    """The reader App's GETs on the pin repository."""

    _AGENT = "lovspor-forarbeider-pin-reader"

    def get(self, path: str) -> tuple[int, Any]:
        base = f"/repos/{self._target.repository}"
        if path != base and not path.startswith(f"{base}/"):
            raise TransportRefused(f"{path}: not a path of the pin repository")
        return self._request("GET", path, self._bearer())


class PinWriter(_PinClient):
    """The witness App's POSTs: Git objects of the pin repository, and GraphQL."""

    _AGENT = "lovspor-forarbeider-witness"
    _SCOPE = WITNESS_SCOPE

    def post(self, path: str, payload: dict[str, Any]) -> tuple[int, Any]:
        objects = f"/repos/{re.escape(self._target.repository)}/git/({'|'.join(_WRITES)})"
        if path != "/graphql" and not re.fullmatch(objects, path):
            raise TransportRefused(f"{path}: the witness writes no such path")
        return self._request("POST", path, self._bearer(), payload)


def reading(reader: PinReader) -> Get:
    """The reader's GET for ``PinAccess.reads``; a refused read is an unavailable authority."""

    def get(path: str) -> tuple[int, Any]:
        try:
            return reader.get(path)
        except TransportRefused as error:
            raise PinAuthorityUnavailableError(f"github pin: {error}") from error

    return get


def writing(writer: PinWriter) -> Post:
    """The witness's POST for ``PinAccess.writes``; a refused write is an unknown move."""

    def post(path: str, payload: dict[str, Any]) -> tuple[int, Any]:
        try:
            return writer.post(path, payload)
        except TransportRefused as error:
            raise PinAuthorityUnavailableError(f"github pin: {error}") from error

    return post
