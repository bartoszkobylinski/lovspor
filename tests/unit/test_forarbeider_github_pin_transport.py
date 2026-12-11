"""M9-2: the pin repository's reader and witness transports over HTTPS (#738; M9 design §3).

The engine's own TLS client (:class:`~lovspor.forarbeider.github_transport.AppClient`)
talks to AR7c-3's local HTTPS fixture, which here answers for three Apps the
way GitHub would: the reader and the witness installed on the pin repository,
and the runner installed on the publication repository only. Behind it is
the stub pin repository. This exercises the protocol code (JWT, token
exchange down-scoped to one repository, GETs, POSTs, GraphQL), not GitHub's
own authentication; no request leaves 127.0.0.1.
"""

import re
import secrets
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.message import Message
from functools import cache
from pathlib import Path
from typing import Any

import jwt
import pytest

from lovspor.forarbeider import github_transport
from lovspor.forarbeider.github_pin_transport import (
    PIN_READER_SCOPE,
    WITNESS_SCOPE,
    PinReader,
    PinTarget,
    PinWriter,
    reading,
    writing,
)
from lovspor.forarbeider.github_transport import TransportRefused
from lovspor.forarbeider.publication_execution_models import AppIdentity
from tests.unit.forarbeider_github_api_fixture import Api, Clock, Pki, Server, _key, _pem, make_pki
from tests.unit.forarbeider_github_pin_stub import PIN_REPO, PIN_REPO_ID, WITNESS_APP_ID, PinGitHub
from tests.unit.forarbeider_github_pin_support import PinWorld, make_pin_world
from tests.unit.forarbeider_github_protection_support import APP_ID, INSTALLATION_ID, REPO_ID

READER = AppIdentity(app_id=1_300_303, slug="lovspor-pin-reader", installation_id=88_000_303)
WITNESS = AppIdentity(app_id=WITNESS_APP_ID, slug="lovspor-witness", installation_id=88_000_101)
RUNNER = AppIdentity(app_id=APP_ID, slug="lovspor-runner", installation_id=INSTALLATION_ID)
MINT = re.compile(r"/app/installations/([0-9]+)/access_tokens")
UNPROCESSABLE = (422, {"message": "There is at least one repository that does not exist"})


@dataclass
class Installation:
    app: AppIdentity
    public: Any
    repositories: tuple[int, ...]
    permissions: dict[str, str]


@dataclass
class PinApps:
    """The fixture's ``other``: three Apps and their installations, in front of the stub."""

    github: PinGitHub
    clock: Clock
    installations: dict[int, Installation]
    tokens: dict[str, Installation] = field(default_factory=dict)
    grant_extra: dict[str, Any] = field(default_factory=dict)

    def _app(self, auth: str) -> Installation | None:
        for installation in self.installations.values():
            try:
                claims = jwt.decode(
                    auth.removeprefix("Bearer "),
                    installation.public,
                    algorithms=["RS256"],
                    options={"verify_exp": False, "verify_iat": False},
                )
            except jwt.InvalidTokenError:
                continue
            if claims.get("iss") == str(installation.app.app_id):
                return installation
        return None

    def answer(
        self, method: str, path: str, headers: Message, request: dict[str, Any] | None
    ) -> tuple[int, Any] | None:
        auth = headers.get("Authorization", "")
        signed = self._app(auth)
        minted = MINT.fullmatch(path)
        if signed is not None and method == "POST" and minted:
            return self._mint(signed, int(minted.group(1)), request or {})
        held = self.tokens.get(auth.removeprefix("Bearer "))
        if held is None:
            return None
        if method == "GET":
            return self.github.get(path)
        if held.permissions.get("contents") != "write":
            return 403, {"message": "Resource not accessible by integration"}
        return self.github.post(path, request or {})

    def _mint(
        self, app: Installation, installation: int, request: dict[str, Any]
    ) -> tuple[int, Any]:
        if installation != app.app.installation_id:
            return 404, {"message": "Not Found"}
        wanted, scope = tuple(request.get("repository_ids") or ()), request.get("permissions") or {}
        if not set(wanted) <= set(app.repositories) or not scope.items() <= app.permissions.items():
            return UNPROCESSABLE
        token = f"ghs_pin{secrets.token_hex(8)}"
        self.tokens[token] = Installation(app.app, app.public, wanted, dict(scope))
        repositories = [{"id": i} for i in wanted]
        grant = {
            "permissions": scope,
            "repository_selection": "selected",
            "repositories": repositories,
        }
        return 201, grant | self.grant_extra | {"token": token}


@dataclass
class Https:
    world: PinWorld
    apps: PinApps
    keys: dict[str, bytes]

    def client(self, kind: type[PinReader] | type[PinWriter], app: AppIdentity) -> Any:
        found = kind(PinTarget(app, PIN_REPO, PIN_REPO_ID), self.world.clock, self.keys[app.slug])
        found.mint()
        return found


@cache
def _app_key(slug: str) -> Any:
    del slug
    return _key()


@pytest.fixture(scope="module")
def pki(tmp_path_factory: pytest.TempPathFactory) -> Pki:
    return make_pki(tmp_path_factory.mktemp("pki"))


@pytest.fixture
def https(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pki: Pki) -> Iterator[Https]:
    world = make_pin_world(tmp_path / "world", monkeypatch)
    clock = Clock(world.clock.now)
    installs: dict[int, Installation] = {}
    keys: dict[str, bytes] = {}
    for app, repositories, scope in (
        (READER, (PIN_REPO_ID,), PIN_READER_SCOPE),
        (WITNESS, (PIN_REPO_ID,), WITNESS_SCOPE),
        (RUNNER, (REPO_ID,), {"contents": "write", "metadata": "read"}),
    ):
        key = _app_key(app.slug)
        keys[app.slug] = _pem(key)
        installs[app.installation_id] = Installation(app, key.public_key(), repositories, scope)
    apps = PinApps(world.github, clock, installs)
    server = Server(Api(pki, clock, other=apps), None)  # type: ignore[arg-type]
    monkeypatch.setattr(github_transport, "_ADDRESS", server.address)
    monkeypatch.setattr(github_transport, "_CA_FILE", str(pki.ca_file))
    try:
        yield Https(world, apps, keys)
    finally:
        server.close()


def test_the_logs_bootstrap_observe_and_advance_over_https(https: Https) -> None:
    reader = https.client(PinReader, READER)
    writer = https.client(PinWriter, WITNESS)
    https.world.transport = (reading(reader), writing(writer))
    https.world.ready()

    assert https.world.advance(https.world.anchors, 1).status == "advanced"
    assert https.world.current(https.world.anchors).status == "verified"


def test_each_app_mints_exactly_its_scope_on_exactly_the_pin_repository(https: Https) -> None:
    reader = PinReader(
        PinTarget(READER, PIN_REPO, PIN_REPO_ID), https.world.clock, https.keys[READER.slug]
    )
    writer = PinWriter(
        PinTarget(WITNESS, PIN_REPO, PIN_REPO_ID), https.world.clock, https.keys[WITNESS.slug]
    )

    assert reader.mint()["permissions"] == PIN_READER_SCOPE
    assert writer.mint()["permissions"] == WITNESS_SCOPE
    assert "administration" not in WITNESS_SCOPE


def test_the_runner_installation_cannot_mint_a_token_for_the_pin_repository(https: Https) -> None:
    runner = PinWriter(
        PinTarget(RUNNER, PIN_REPO, PIN_REPO_ID), https.world.clock, https.keys[RUNNER.slug]
    )

    with pytest.raises(TransportRefused, match="no token"):
        runner.mint()


def test_a_grant_wider_than_the_requested_scope_is_refused(https: Https) -> None:
    https.apps.grant_extra = {"permissions": WITNESS_SCOPE | {"administration": "write"}}
    writer = PinWriter(
        PinTarget(WITNESS, PIN_REPO, PIN_REPO_ID), https.world.clock, https.keys[WITNESS.slug]
    )

    with pytest.raises(TransportRefused, match="token grant"):
        writer.mint()


def test_a_reader_token_cannot_write_and_the_reader_has_no_post(https: Https) -> None:
    reader = https.client(PinReader, READER)

    assert not hasattr(reader, "post")
    with pytest.raises(TransportRefused, match="not a path of the pin repository"):
        reader.get("/repos/bartoszkobylinski/lovverk-forarbeider/rulesets")


@pytest.mark.parametrize("suffix", ["-other/rulesets", ".git/rulesets"])
def test_reader_refuses_repository_names_sharing_the_pin_prefix(
    monkeypatch: pytest.MonkeyPatch, suffix: str
) -> None:
    reader = PinReader(PinTarget(READER, PIN_REPO, PIN_REPO_ID), lambda: datetime.now(UTC), b"")
    monkeypatch.setattr(reader, "_token", "synthetic-token")
    monkeypatch.setattr(reader, "_request", lambda *args: (200, {}))

    with pytest.raises(TransportRefused, match="not a path of the pin repository"):
        reader.get(f"/repos/{PIN_REPO}{suffix}")


@pytest.mark.parametrize(
    "path",
    [
        f"/repos/{PIN_REPO}/git/refs",
        f"/repos/{PIN_REPO}/git/refs/heads/witness/anchors",
        f"/repos/{PIN_REPO}/rulesets",
        "/repos/bartoszkobylinski/lovverk-forarbeider/git/blobs",
    ],
)
def test_the_witness_writes_no_ref_and_no_other_repository(https: Https, path: str) -> None:
    writer = https.client(PinWriter, WITNESS)

    with pytest.raises(TransportRefused, match="the witness writes no such path"):
        writer.post(path, {"sha": "0" * 40, "force": True})
