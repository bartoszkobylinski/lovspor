"""AR7c-3 test support: a local HTTPS fixture that speaks GitHub's REST protocol (#1046).

**This is a fixture, not GitHub.** It runs on 127.0.0.1 with a certificate
for ``api.github.com`` issued by a test authority made here. The engine's
transport reaches it only because the test wiring points the socket at it
(``github_transport._ADDRESS``) and adds the test authority
(``github_transport._CA_FILE``). It exercises the transport's protocol code:
TLS with hostname checks, the App JWT, the token exchange, the GETs, and the
header checks. It proves nothing about GitHub's own authentication.

What it does as GitHub does:

- verifies the App JWT (RS256 under the App's public key, ``iss`` the App id)
  on ``POST /app/installations/<id>/access_tokens``, ``GET /app`` and
  ``GET /repos/<repo>/installation``;
- answers 404 for an installation it does not have;
- issues a fresh token and requires it, as ``Bearer``, on every other GET;
- serves the read-only view of a configuration from
  ``forarbeider_github_protection_support``: no ``bypass_actors``;
- sends ``Date``, ``X-GitHub-Request-Id`` and ``Content-Type`` headers.

Tests change :class:`Api` fields to make it misbehave.
"""

import json
import secrets
import ssl
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import jwt
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from lovspor.forarbeider.github_protection_models import ProtectionExpectation
from lovspor.forarbeider.github_reader_config import READER_SCOPE
from lovspor.forarbeider.publication_execution_models import AppIdentity
from tests.unit.forarbeider_github_protection_support import (
    OBSERVED,
    READER_APP_ID,
    REPO,
    REPO_ID,
    read_only,
    responses,
    safe_config,
)

#: The engine's own read-only reader App: neither the observer nor the runner.
RECHECK_READER = AppIdentity(
    app_id=READER_APP_ID + 7, slug="lovspor-recheck-reader", installation_id=77_000_303
)


class Clock:
    """The engine clock in tests: it starts just after the capture and advances per call."""

    def __init__(self, start: datetime = OBSERVED + timedelta(seconds=5)) -> None:
        self.now = start

    def __call__(self) -> datetime:
        self.now += timedelta(milliseconds=500)
        return self.now


def _key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _pem(key: rsa.RSAPrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def _certificate(
    name: str, key: rsa.RSAPrivateKey, issuer: x509.Name, signer: rsa.RSAPrivateKey, ca: bool
) -> x509.Certificate:
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    start = datetime.now().astimezone() - timedelta(days=1)
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer if not ca else subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(start)
        .not_valid_after(start + timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        # Python 3.13+ verifies with VERIFY_X509_STRICT, which wants both key identifiers.
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()),
            critical=False,
        )
    )
    if ca:
        builder = builder.add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_cert_sign=True,
                crl_sign=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
    else:
        builder = builder.add_extension(
            x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False
        ).add_extension(
            x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
    return builder.sign(signer, hashes.SHA256())


@dataclass
class Pki:
    """A test authority, server certificates, and the reader App's key pair, on disk.

    The certificates carry what a real chain does (key identifiers, usages),
    so the transport's default strict verification needs no relaxing.
    """

    directory: Path
    ca_file: Path
    app_key_file: Path
    app_public: Any
    servers: dict[str, tuple[Path, Path]]


def make_pki(directory: Path) -> Pki:
    directory.mkdir(parents=True, exist_ok=True)
    ca_key = _key()
    ca = _certificate("lovspor test authority", ca_key, x509.Name([]), ca_key, ca=True)
    ca_file = directory / "ca.pem"
    ca_file.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    servers: dict[str, tuple[Path, Path]] = {}
    rogue_key = _key()
    rogue_ca = _certificate("rogue authority", rogue_key, x509.Name([]), rogue_key, ca=True)
    for label, name, issuer, signer in (
        ("github", "api.github.com", ca.subject, ca_key),
        ("other-host", "evil.example", ca.subject, ca_key),
        ("untrusted", "api.github.com", rogue_ca.subject, rogue_key),
    ):
        key = _key()
        cert = _certificate(name, key, issuer, signer, ca=False)
        cert_file, key_file = directory / f"{label}.crt", directory / f"{label}.key"
        cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        key_file.write_bytes(_pem(key))
        servers[label] = (cert_file, key_file)
    app = _key()
    app_key_file = directory / "reader-app.pem"
    app_key_file.write_bytes(_pem(app))
    app_key_file.chmod(0o600)
    return Pki(directory, ca_file, app_key_file, app.public_key(), servers)


@dataclass
class Api:
    """What the fixture GitHub holds and how it answers; tests change it to misbehave."""

    pki: Pki
    clock: Clock
    config: dict[str, Any] = field(default_factory=lambda: read_only(safe_config()))
    app: AppIdentity = RECHECK_READER
    installation_id: int = RECHECK_READER.installation_id
    grant: dict[str, Any] | None = None
    #: What the App is installed with; a token minted without a scope gets all of it.
    installed: dict[str, str] = field(default_factory=lambda: READER_SCOPE | {"contents": "read"})
    #: Who ``GET /app`` names after the first time (a changed answer mid-read).
    app_later: AppIdentity | None = None
    app_reads: int = 0
    redirect: set[str] = field(default_factory=set)
    next_page: set[str] = field(default_factory=set)
    date_shift: timedelta = timedelta(0)
    request_id: bool = True
    second_date: bool = False
    body_override: dict[str, Any] = field(default_factory=dict)
    tokens: set[str] = field(default_factory=set)
    requests: list[tuple[str, str]] = field(default_factory=list)
    #: A second App on the same fixture GitHub (AR7c-7: the runner); it answers first, if it will.
    other: Any = None

    def table(self, expectation: ProtectionExpectation) -> dict[str, tuple[int, Any]]:
        found = responses(self.config, expectation)
        found.update({path: (200, body) for path, body in self.body_override.items()})
        return found

    def jwt_ok(self, header: str) -> bool:
        token = header.removeprefix("Bearer ")
        try:
            claims = jwt.decode(
                token,
                self.pki.app_public,
                algorithms=["RS256"],
                options={"verify_exp": False, "verify_iat": False},
            )
        except jwt.InvalidTokenError:
            return False
        now = self.clock.now.timestamp()
        return claims.get("iss") == str(self.app.app_id) and claims["iat"] <= now < claims["exp"]

    def mint(self, installation: int, request: dict[str, Any]) -> tuple[int, Any]:
        if installation != self.installation_id:
            return 404, {"message": "Not Found"}
        token = f"ghs_fixture{secrets.token_hex(8)}"
        self.tokens.add(token)
        granted = {
            "token": token,
            "expires_at": (self.clock.now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "permissions": dict(request.get("permissions") or self.installed),
            "repository_selection": "selected",
            "repositories": [{"id": i, "full_name": REPO} for i in request["repository_ids"]],
        }
        return 201, granted | (self.grant or {})


def _handler(api: Api, expectation: ProtectionExpectation) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_: Any) -> None:
            return

        def date_time_string(self, timestamp: float | None = None) -> str:
            """The one ``Date`` header: the fixture GitHub's clock, not the host's."""
            return format_datetime(api.clock.now + api.date_shift, usegmt=True)

        def _send(self, status: int, body: Any, extra: dict[str, str] | None = None) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            if api.request_id:
                self.send_header("X-GitHub-Request-Id", secrets.token_hex(8).upper())
            if api.second_date:
                self.send_header("Date", "Sun, 29 Nov 2026 11:00:00 GMT")
            for name, value in (extra or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self) -> None:
            api.requests.append(("POST", self.path))
            length = int(self.headers.get("Content-Length") or 0)
            request = json.loads(self.rfile.read(length) or b"{}")
            prefix, suffix = "/app/installations/", "/access_tokens"
            if not (self.path.startswith(prefix) and self.path.endswith(suffix)):
                return self._send(404, {"message": "Not Found"})
            if api.other is not None:
                answer = api.other.answer("POST", self.path, self.headers, request)
                if answer is not None:
                    return self._send(*answer)
            if not api.jwt_ok(self.headers.get("Authorization", "")):
                return self._send(401, {"message": "A JSON web token could not be decoded"})
            installation = int(self.path.removeprefix(prefix).removesuffix(suffix))
            return self._send(*api.mint(installation, request))

        def do_GET(self) -> None:
            api.requests.append(("GET", self.path))
            auth = self.headers.get("Authorization", "")
            if self.path in api.redirect:
                return self._send(301, {"message": "Moved Permanently"}, {"Location": "/x"})
            extra = {"Link": f'<https://api.github.com{self.path}&page=2>; rel="next"'}
            link = extra if self.path in api.next_page else None
            if api.other is not None:
                answer = api.other.answer("GET", self.path, self.headers, None)
                if answer is not None:
                    return self._send(*answer, link)
            if self.path in {"/app", f"/repos/{REPO}/installation"}:
                if not api.jwt_ok(auth):
                    return self._send(401, {"message": "A JSON web token could not be decoded"})
                if self.path == "/app":
                    api.app_reads += 1
                    named = api.app_later if api.app_later and api.app_reads > 1 else api.app
                    body = {"id": named.app_id, "slug": named.slug, "name": "reader"}
                else:
                    body = {"id": api.installation_id, "app_id": api.app.app_id}
                return self._send(200, api.body_override.get(self.path, body), link)
            if auth.removeprefix("Bearer ") not in api.tokens:
                return self._send(401, {"message": "Bad credentials"})
            status, body = api.table(expectation).get(self.path, (404, {"message": "Not Found"}))
            return self._send(status, body, link)

    return Handler


class Server:
    """The fixture on 127.0.0.1, presenting one of the PKI's server certificates."""

    def __init__(self, api: Api, expectation: ProtectionExpectation, cert: str = "github") -> None:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        cert_file, key_file = api.pki.servers[cert]
        context.load_cert_chain(cert_file, key_file)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _handler(api, expectation))
        self.httpd.socket = context.wrap_socket(self.httpd.socket, server_side=True)
        self.address = ("127.0.0.1", self.httpd.server_address[1])
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


__all__ = ["RECHECK_READER", "REPO_ID", "Api", "Clock", "Pki", "Server", "make_pki"]
