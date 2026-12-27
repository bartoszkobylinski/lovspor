"""AR7c-7 test support: the runner App on the fixture GitHub, beside the engine's reader (#1071).

**A fixture, not GitHub.** :class:`RunnerSide` is the runner App on the same
local HTTPS fixture as the engine's reader
(``forarbeider_github_api_fixture``). The real transport reaches it over TLS
only through the test wiring there. It answers with AR7c-4A's recorded-shape
bodies (:class:`~tests.unit.forarbeider_github_runner_support.RunnerGitHub`)
and applies the same token rules:

- the runner's RS256 JWT (``iss`` the runner App id, verified under the
  runner App's public key) on ``POST /app/installations/<id>/access_tokens``,
  ``GET /app``, ``GET /app/installations/<id>`` and
  ``GET /repos/<repo>/installation``;
- an installation token it issued on ``GET /installation/repositories``.

Anything else it leaves to the reader's side of the fixture. The runner App
key and the runner-identity signing keys are throwaway keys made here and in
``forarbeider_github_observation_support``; none is a production credential.
"""

import secrets
from dataclasses import dataclass, field
from email.message import Message
from pathlib import Path
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from lovspor.forarbeider.github_runner_report import RunnerCredentials
from tests.unit.forarbeider_execution_support import KeySigner
from tests.unit.forarbeider_github_api_fixture import Clock
from tests.unit.forarbeider_github_runner_support import RUNNER, RUNNER_PERMISSIONS, RunnerGitHub

MINT = f"/app/installations/{RUNNER.installation_id}/access_tokens"


@dataclass(frozen=True)
class AppKey:
    """A throwaway App key pair: the private PEM on disk (0600), the public half in memory."""

    file: Path
    public: Any


def make_app_key(directory: Path, name: str) -> AppKey:
    directory.mkdir(parents=True, exist_ok=True)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    file = directory / f"{name}.pem"
    file.write_bytes(pem)
    file.chmod(0o600)
    return AppKey(file, key.public_key())


@dataclass
class RunnerSide:
    """The runner App as the fixture GitHub holds it; tests change ``github`` to misbehave."""

    key: AppKey
    clock: Clock
    github: RunnerGitHub = field(default_factory=RunnerGitHub)
    installed: dict[str, str] = field(default_factory=lambda: dict(RUNNER_PERMISSIONS))
    tokens: set[str] = field(default_factory=set)
    #: Every request the runner's credentials made, in order.
    requests: list[tuple[str, str]] = field(default_factory=list)
    #: The body of every token request.
    mints: list[dict[str, Any]] = field(default_factory=list)

    def _jwt(self, header: str) -> bool:
        try:
            claims = jwt.decode(
                header.removeprefix("Bearer "),
                self.key.public,
                algorithms=["RS256"],
                options={"verify_exp": False, "verify_iat": False},
            )
        except jwt.InvalidTokenError:
            return False
        now = self.clock.now.timestamp()
        return claims.get("iss") == str(RUNNER.app_id) and claims["iat"] <= now < claims["exp"]

    def answer(
        self, method: str, path: str, headers: Message, request: dict[str, Any] | None
    ) -> tuple[int, Any] | None:
        """The runner's answer, or ``None`` when the request is not the runner's."""
        auth = headers.get("Authorization", "")
        if self._jwt(auth):
            kind = "jwt"
        elif auth.removeprefix("Bearer ") in self.tokens:
            kind = "installation"
        else:
            return None
        self.requests.append((method, path))
        if method == "POST":
            return self._mint(path, kind, request or {})
        return self.github.read(path, kind)

    def _mint(self, path: str, kind: str, request: dict[str, Any]) -> tuple[int, Any]:
        if path != MINT or kind != "jwt":
            return 404, {"message": "Not Found"}
        self.mints.append(request)
        token = f"ghs_runner{secrets.token_hex(8)}"
        self.tokens.add(token)
        granted = {"permissions": dict(request.get("permissions") or self.installed)}
        return 201, granted | dict(self.github.grant) | {"token": token}


def credentials(key: AppKey, signing: Any, principal: str = "runner") -> RunnerCredentials:
    """The runner's two credentials: its App key, and its runner-identity signing key."""
    return RunnerCredentials(key.file.read_bytes(), KeySigner(principal, signing))
