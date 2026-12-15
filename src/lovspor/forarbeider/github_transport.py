"""AR7c-3: the engine's own authenticated, read-only GitHub REST transport (#1046).

:class:`GitHubReader` is how the trusted send recheck reads GitHub. Its
caller gives it nothing but the engine-pinned
:class:`~lovspor.forarbeider.github_reader_config.ReaderConfig` and the
engine's clock; it builds every URL itself.

**How the origin is authenticated.** Two things, and only these two:

- **Server: TLS.** Every request goes over HTTPS to ``api.github.com``, port
  443, with certificate and hostname verification against the system trust
  store (``ssl.create_default_context``). Another host, a certificate for
  another name, or one from an untrusted authority fails the handshake.
- **Client: the reader App's private key.** The transport signs an RS256
  JWT with the key from the configured file and exchanges it, at
  ``POST /app/installations/<id>/access_tokens``, for a token down-scoped to
  :data:`~lovspor.forarbeider.github_reader_config.READER_SCOPE` on the one
  repository id. Only GitHub, which holds the App's public key, issues that
  token, and only to that App's installation.

A response is therefore GitHub's because it arrived on a verified TLS
session with ``api.github.com``. GitHub does not sign REST responses, so
nothing proves it to a third party afterwards. A GET-only interface proves
nothing about origin by itself.

**What it refuses** (:class:`TransportRefused`, never a partial read):

- any path it did not build: one not starting with ``/``, with ``//``,
  ``..``, a scheme, a host, a fragment or a character outside the REST path
  alphabet;
- a redirect: ``http.client`` follows none, and a ``3xx`` is refused;
- a body that is not JSON, larger than :data:`MAX_BODY_BYTES`, or without
  ``X-GitHub-Request-Id``;
- a ``Link: rel="next"``: a list with a page it did not read;
- a ``Date`` more than :data:`MAX_SKEW_SECONDS` away from the engine clock: a
  replayed or cached response;
- a token whose permissions, repository selection or repositories are not
  exactly the requested ones; an installation that is not the configured one;
  an ``/app`` that is not the configured App.

**Trusted wiring for tests.** :data:`_ADDRESS` (where to connect) and
:data:`_CA_FILE` (an extra trust anchor) are ``None`` in the engine. Tests
set them, beside the other engine pins, to talk TLS to a local fixture
server that presents a certificate for ``api.github.com`` from a test
authority. That exercises this protocol code, not GitHub's authentication:
no test here has reached the real ``api.github.com``.
"""

import http.client
import json
import re
import socket
import ssl
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Final

import jwt

from lovspor.forarbeider.github_reader_config import API_HOST, READER_SCOPE, ReaderConfig

PORT: Final = 443
TIMEOUT_SECONDS: Final = 15
MAX_BODY_BYTES: Final = 4 * 1024 * 1024
MAX_SKEW_SECONDS: Final = 60
MAX_KEY_BYTES: Final = 16 * 1024
API_VERSION: Final = "2022-11-28"
REDIRECTS: Final = range(300, 400)
CREATED: Final = 201
_PATH: Final = re.compile(r"^/[A-Za-z0-9_.~/-]+(?:\?[A-Za-z0-9_.~=&-]*)?$")
_NEXT: Final = re.compile(r'rel="next"')

#: Trusted test wiring only; ``None`` in the engine: connect to ``api.github.com:443``.
_ADDRESS: tuple[str, int] | None = None
#: Trusted test wiring only; ``None`` in the engine: the system trust store alone.
_CA_FILE: str | None = None


class TransportRefused(Exception):  # noqa: N818 - a refusal, not a programming error
    """The read is refused; nothing it read may be used."""


def _context() -> ssl.SSLContext:
    context = ssl.create_default_context()
    if _CA_FILE is not None:
        context.load_verify_locations(cafile=_CA_FILE)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


class _Connection(http.client.HTTPSConnection):
    """HTTPS to ``api.github.com``; the test wiring may only change where the socket goes."""

    def connect(self) -> None:
        address = _ADDRESS or (API_HOST, PORT)
        raw = socket.create_connection(address, self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=API_HOST)  # type: ignore[attr-defined]


def _checked_path(path: str) -> str:
    if not _PATH.fullmatch(path) or "//" in path or ".." in path:
        raise TransportRefused(f"not a path this transport builds: {path!r}")
    return path


def read_private_key(location: str, app: str = "reader") -> bytes:
    """An App's PEM key from its host: a regular file only its owner reads.

    ``app`` names whose key it is in a refusal (the reader's on the engine
    host, the runner's on the runner); it changes nothing else.
    """
    path = Path(location)
    try:
        info = path.lstat()
    except OSError as error:
        raise TransportRefused(f"{app} private key not readable") from error
    if not path.is_file() or path.is_symlink() or info.st_mode & 0o077:
        raise TransportRefused(f"{app} private key is not a private regular file")
    data = path.read_bytes()[: MAX_KEY_BYTES + 1]
    if len(data) > MAX_KEY_BYTES or b"PRIVATE KEY-----" not in data:
        raise TransportRefused(f"{app} private key is not a PEM private key")
    return data


def _granted(
    grant: dict[str, Any], repository_id: int, scope: dict[str, str] = READER_SCOPE
) -> str:
    """The token, when its grant is exactly ``scope`` on exactly the one repository."""
    repositories = [r.get("id") for r in grant.get("repositories") or [] if isinstance(r, dict)]
    wanted = (scope, "selected", [repository_id])
    found = (grant.get("permissions"), grant.get("repository_selection"), repositories)
    if found != wanted or not isinstance(grant.get("token"), str):
        raise TransportRefused(f"the token grant is {found!r}, not {wanted!r}")
    return str(grant["token"])


class AppClient:
    """One App's requests: its RS256 JWT, then requests over verified TLS, checked as above.

    It builds no URL a caller names: subclasses decide which paths they request.
    """

    _AGENT: str = "lovspor-forarbeider"

    def __init__(self, app_id: int, clock: Callable[[], datetime], key: bytes) -> None:
        self._app_id, self._clock, self._key = app_id, clock, key
        self._token: str | None = None

    def _jwt(self) -> str:
        now = int(self._clock().timestamp())
        claims = {"iat": now - 30, "exp": now + 300, "iss": str(self._app_id)}
        return jwt.encode(claims, self._key, algorithm="RS256")

    def _request(
        self, method: str, path: str, authorization: str, payload: Any = None
    ) -> tuple[int, Any]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": self._AGENT,
            "Authorization": authorization,
        }
        body = None if payload is None else json.dumps(payload).encode()
        if body is not None:
            headers["Content-Type"] = "application/json"
        connection = _Connection(API_HOST, PORT, timeout=TIMEOUT_SECONDS, context=_context())
        try:
            connection.request(method, _checked_path(path), body=body, headers=headers)
            response = connection.getresponse()
            data = response.read(MAX_BODY_BYTES + 1)
        except (OSError, http.client.HTTPException) as error:
            raise TransportRefused(f"{path}: {type(error).__name__}: {error}") from error
        finally:
            connection.close()
        return response.status, self._parsed(path, response, data)

    def _parsed(self, path: str, response: http.client.HTTPResponse, data: bytes) -> Any:
        if response.status in REDIRECTS:
            raise TransportRefused(f"{path}: redirected ({response.status}); never followed")
        if len(data) > MAX_BODY_BYTES:
            raise TransportRefused(f"{path}: body larger than {MAX_BODY_BYTES} bytes")
        if not response.getheader("X-GitHub-Request-Id"):
            raise TransportRefused(f"{path}: no X-GitHub-Request-Id")
        if _NEXT.search(response.getheader("Link") or ""):
            raise TransportRefused(f"{path}: a next page exists and was not read")
        dates = response.headers.get_all("Date") or []
        if len(dates) != 1:
            raise TransportRefused(f"{path}: {len(dates)} Date headers, not one")
        self._fresh(path, dates[0])
        if not (response.getheader("Content-Type") or "").startswith("application/json"):
            raise TransportRefused(f"{path}: not a JSON response")
        try:
            return json.loads(data)
        except ValueError as error:
            raise TransportRefused(f"{path}: body is not JSON") from error

    def _fresh(self, path: str, date: str) -> None:
        try:
            sent = parsedate_to_datetime(date)
        except (TypeError, ValueError) as error:
            raise TransportRefused(f"{path}: no usable Date header") from error
        # An HTTP-date is always GMT; ``email.utils`` reads "GMT" as "no zone".
        sent = sent if sent.tzinfo is not None else sent.replace(tzinfo=UTC)
        if abs(sent - self._clock()) > timedelta(seconds=MAX_SKEW_SECONDS):
            raise TransportRefused(f"{path}: response dated {date}, not now")


class GitHubReader(AppClient):
    """One recheck's read: a JWT, a down-scoped token, then GETs, all over verified TLS."""

    _AGENT = "lovspor-forarbeider-recheck"

    def __init__(self, config: ReaderConfig, clock: Callable[[], datetime], key: bytes) -> None:
        super().__init__(config.reader.app_id, clock, key)
        self._config = config

    def mint(self) -> dict[str, Any]:
        """A token down-scoped to the reader scope on the one repository; its grant, tokenless."""
        installation = self._config.reader.installation_id
        repository_id = self._config.expectation.protection.repository_id
        status, grant = self._request(
            "POST",
            f"/app/installations/{installation}/access_tokens",
            f"Bearer {self._jwt()}",
            {"repository_ids": [repository_id], "permissions": READER_SCOPE},
        )
        if status != CREATED or not isinstance(grant, dict):
            raise TransportRefused(f"installation {installation}: no token ({status})")
        self._token = _granted(grant, repository_id)
        return {key: value for key, value in grant.items() if key != "token"}

    def identify(self) -> None:
        """The JWT is the configured App's, and its installation on the repository is the one."""
        reader, repository = self._config.reader, self._config.expectation.protection.repository
        status, app = self._request("GET", "/app", f"Bearer {self._jwt()}")
        found = (status, app.get("id"), app.get("slug")) if isinstance(app, dict) else (status,)
        if found != (200, reader.app_id, reader.slug):
            raise TransportRefused(f"/app is {found!r}, not the configured reader")
        status, installation = self._request(
            "GET", f"/repos/{repository}/installation", f"Bearer {self._jwt()}"
        )
        got = installation.get("id") if isinstance(installation, dict) else None
        if (status, got) != (200, reader.installation_id):
            raise TransportRefused(f"installation on {repository} is {got!r} ({status})")

    def get(self, path: str) -> tuple[int, Any]:
        """One GET as the installation; ``/app`` as the App itself."""
        if path == "/app":
            return self._request("GET", path, f"Bearer {self._jwt()}")
        if self._token is None:
            raise TransportRefused("no token minted")
        return self._request("GET", path, f"Bearer {self._token}")
